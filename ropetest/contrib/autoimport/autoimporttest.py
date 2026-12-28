import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from textwrap import dedent
from threading import Event
from unittest.mock import ANY, patch

import pytest

from rope.base import exceptions
from rope.base.project import Project
from rope.base.resources import File, Folder
from rope.base.taskhandle import TaskHandle
from rope.contrib.autoimport import models
from rope.contrib.autoimport.sqlite import AutoImport


@pytest.fixture
def autoimport(project: Project):
    with closing(AutoImport(project)) as ai:
        yield ai


def is_in_memory_database(connection):
    db_list = database_list(connection)
    assert db_list == [(0, "main", ANY)]
    return db_list[0][2] == ""


def database_list(connection):
    return list(connection.execute("PRAGMA database_list"))


def test_in_memory_database_share_cache(project, project2):
    ai_1 = AutoImport(project, memory=True)
    ai_2 = AutoImport(project, memory=True)

    ai_3 = AutoImport(project2, memory=True)

    with ai_1.connection:
        ai_1.connection.execute("CREATE TABLE shared(data)")
        ai_1.connection.execute("INSERT INTO shared VALUES(28)")
    assert ai_2.connection.execute("SELECT data FROM shared").fetchone() == (28,)
    with pytest.raises(sqlite3.OperationalError, match="no such table: shared"):
        ai_3.connection.execute("SELECT data FROM shared").fetchone()


def test_autoimport_connection_parameter_with_in_memory(
    project: Project,
    autoimport: AutoImport,
):
    with closing(AutoImport.create_database_connection(memory=True)) as connection:
        assert is_in_memory_database(connection)


def test_autoimport_connection_parameter_with_project(
    project: Project,
    autoimport: AutoImport,
):
    with closing(AutoImport.create_database_connection(project=project)) as connection:
        assert not is_in_memory_database(connection)


def test_autoimport_create_database_connection_conflicting_parameter(
    project: Project,
    autoimport: AutoImport,
):
    with pytest.raises(Exception, match="if memory=False, project must be provided"):
        AutoImport.create_database_connection(memory=False)


def test_autoimport_memory_parameter_is_true(
    project: Project,
    autoimport: AutoImport,
):
    ai = AutoImport(project, memory=True)
    assert is_in_memory_database(ai.connection)


def test_autoimport_memory_parameter_is_false(
    project: Project,
    autoimport: AutoImport,
):
    ai = AutoImport(project, memory=False)
    assert not is_in_memory_database(ai.connection)


def test_init_py(
    autoimport: AutoImport,
    project: Project,
    pkg1: Folder,
    mod1: File,
):
    mod1_init = pkg1.get_child("__init__.py")
    mod1_init.write(dedent("""\
        def foo():
            pass
    """))
    mod1.write(dedent("""\
        foo
    """))
    autoimport.generate_cache([mod1_init])
    results = autoimport.search("foo", True)
    assert [("from pkg1 import foo", "foo")] == results


def test_single_thread_progress_counts_modules(autoimport, project, tmp_path):
    project.prefs.python_path = [str(tmp_path)]
    (tmp_path / "many_names.py").write_text("first = second = third = 1")
    (tmp_path / "no_names.py").write_text("")
    handle = TaskHandle()
    progress = []
    handle.add_observer(
        lambda: progress.append(handle.current_jobset().get_percent_done())
    )

    autoimport.generate_modules_cache(
        ["many_names", "no_names"], task_handle=handle, single_thread=True
    )

    assert handle.current_jobset().done == 2
    assert 50 in progress
    assert progress[-1] == 100
    assert handle.current_jobset().job_name is None
    assert ("from many_names import third", "third") in autoimport.search("third")


def test_multithreading(
    autoimport: AutoImport,
    project: Project,
    pkg1: Folder,
    mod1: File,
):
    mod1_init = pkg1.get_child("__init__.py")
    mod1_init.write(dedent("""\
        def foo():
            pass
    """))
    mod1.write(dedent("""\
        foo
    """))
    with AutoImport(project, memory=False) as autoimport:
        autoimport.generate_cache([mod1_init])
        with ThreadPoolExecutor(1) as tp:
            results = tp.submit(autoimport.search, "foo", True).result()
        assert [("from pkg1 import foo", "foo")] == results


def assert_closed(conn: sqlite3.Connection):
    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        conn.execute("SELECT 1")


@pytest.mark.parametrize("memory", [True, False])
def test_close_closes_worker_connections(project: Project, memory: bool):
    with AutoImport(project, memory=memory) as ai:
        workers = []
        for _ in range(3):
            with ThreadPoolExecutor(1) as tp:
                workers.append(tp.submit(lambda: ai.connection).result())
        # Connections of finished threads are reaped on registration.
        assert len(ai._connections) == 2
        for conn in workers[:-1]:
            assert_closed(conn)
        main = ai.connection
    for conn in [main, *workers]:
        assert_closed(conn)
    with pytest.raises(exceptions.RopeError, match="has been closed"):
        ai.connection
    ai.close()  # idempotent


def test_close_refuses_while_worker_owns_connection(project: Project):
    started, release, finish = Event(), Event(), Event()
    with AutoImport(project, memory=True) as ai:

        def worker():
            ai.connection.execute("SELECT 1")
            started.set()
            assert release.wait(timeout=5)
            ai.close_thread_connection()
            finish.set()

        with ThreadPoolExecutor(1) as tp:
            future = tp.submit(worker)
            assert started.wait(timeout=5)
            with pytest.raises(exceptions.RopeError, match="other threads"):
                ai.close()
            assert not ai._closed
            release.set()
            assert finish.wait(timeout=5)
            # The worker has released its connection, so closing succeeds.
            ai.close()
            assert ai._closed and not ai._connections
            future.result(timeout=5)


def run_in_thread(func, *args, **kwargs):
    """Run func in a thread that has finished by the time this returns."""
    with ThreadPoolExecutor(1) as tp:
        return tp.submit(func, *args, **kwargs).result()


@pytest.mark.parametrize("memory", [True, False])
@pytest.mark.parametrize("method", ["generate_cache", "generate_modules_cache"])
def test_cancelled_worker_does_not_lock_database(
    project: Project, mod1: File, memory: bool, method: str
):
    with AutoImport(project, memory=memory) as ai:
        ai.connection.execute("PRAGMA busy_timeout = 0")

        def cancelled_worker():
            handle = TaskHandle()
            handle.stop()
            kwargs = {"single_thread": True} if method != "generate_cache" else {}
            with pytest.raises(exceptions.InterruptedTaskError):
                getattr(ai, method)(task_handle=handle, **kwargs)
            return ai.connection

        conn = run_in_thread(cancelled_worker)
        assert not conn.in_transaction
        ai.update_resource(mod1)


def test_failed_update_keeps_transaction_of_caller(project: Project, mod1: File):
    with AutoImport(project, memory=True) as ai:
        ai.add_aliases([("some_alias", "some.module")])
        with patch(f"{AutoImport.__module__}.get_names", side_effect=RuntimeError):
            with pytest.raises(RuntimeError):
                ai.update_resource(mod1)
        assert ai.connection.in_transaction
        aliases = ai._execute(models.Alias.objects.select_star()).fetchall()
        assert ("some_alias", "some.module") in aliases


@pytest.mark.parametrize("reap", [True, False])
def test_uncommitted_changes_of_finished_worker_are_discarded(
    project: Project, reap: bool
):
    alias = ("uncommitted_alias", "some.module")
    with AutoImport(project, memory=False) as ai:
        run_in_thread(ai.add_aliases, [alias])
        if reap:
            run_in_thread(lambda: ai.connection)
    with AutoImport(project, memory=False) as ai:
        aliases = ai._execute(models.Alias.objects.select_star()).fetchall()
        assert alias not in aliases


@pytest.mark.parametrize("memory", [True, False])
def test_connections_closed_by_their_owner(project: Project, memory: bool):
    with AutoImport(project, memory=memory) as ai:
        run_in_thread(lambda: ai.connection.close())
        # Registering another connection reaps the closed one.
        assert run_in_thread(ai.search, "nonexistent", True) == []

        run_in_thread(lambda: ai.connection.close())
        ai.connection.close()
        ai.close()
        assert not ai._connections


def test_connection_setter_replaces_existing(project: Project):
    with AutoImport(project, memory=True) as ai:
        with closing(ai.connection) as old_conn:
            conn = AutoImport.create_database_connection(memory=True)
            ai.connection = conn
            assert ai.connection is conn
            assert old_conn not in ai._connections.values()
    assert_closed(conn)


def test_connection(project: Project, project2: Project):
    ai1 = AutoImport(project)
    ai2 = AutoImport(project)
    ai3 = AutoImport(project2)

    assert ai1.connection is not ai2.connection
    assert ai1.connection is not ai3.connection


def test_resource_to_module_skips_non_package_folders(
    autoimport: AutoImport,
    project: Project,
):
    # Intermediate folders that are not packages (no ``__init__.py``) must not
    # be included in the derived module name.
    # Regression test for https://github.com/python-rope/rope/issues/823
    src = project.root.create_folder("src")
    pkg = src.create_folder("mypkg")
    pkg.create_file("__init__.py")
    documents = pkg.create_file("documents.py")

    module = autoimport._resource_to_module(documents)

    assert module.modname == "mypkg.documents"


@contextmanager
def assert_database_is_reset(conn):
    conn.execute("ALTER TABLE names ADD COLUMN deprecated_column")
    names_ddl, = [ddl for ddl in conn.iterdump() if "CREATE TABLE names" in ddl]
    assert "deprecated_column" in names_ddl

    yield

    names_ddl, = [ddl for ddl in conn.iterdump() if "CREATE TABLE names" in ddl]
    assert "deprecated_column" not in names_ddl, "Database did not get reset"


@contextmanager
def assert_database_is_preserved(conn):
    conn.execute("ALTER TABLE names ADD COLUMN deprecated_column")
    names_ddl, = [ddl for ddl in conn.iterdump() if "CREATE TABLE names" in ddl]
    assert "deprecated_column" in names_ddl

    yield

    names_ddl, = [ddl for ddl in conn.iterdump() if "CREATE TABLE names" in ddl]
    assert "deprecated_column" in names_ddl, "Database was reset unexpectedly"


def test_setup_db_metadata_table_is_missing(autoimport):
    conn = autoimport.connection
    conn.execute("DROP TABLE metadata")
    with assert_database_is_reset(conn):
        autoimport._setup_db()


def test_setup_db_metadata_table_is_outdated(autoimport):
    conn = autoimport.connection
    data = ("outdated", "", "2020-01-01T00:00:00")  # (version_hash, hash_data, created_at)
    autoimport._execute(models.Metadata.objects.insert_into(), data)

    with assert_database_is_reset(conn), \
            patch("rope.base.versioning.calculate_version_hash", return_value="up-to-date-value"):
        autoimport._setup_db()

    with assert_database_is_preserved(conn), \
            patch("rope.base.versioning.calculate_version_hash", return_value="up-to-date-value"):
        autoimport._setup_db()


def test_setup_db_metadata_table_is_current(autoimport):
    conn = autoimport.connection
    data = ("up-to-date-value", "", "2020-01-01T00:00:00")  # (version_hash, hash_data, created_at)
    autoimport._execute(models.Metadata.objects.delete_from())
    autoimport._execute(models.Metadata.objects.insert_into(), data)

    with assert_database_is_preserved(conn), \
            patch("rope.base.versioning.calculate_version_hash", return_value="up-to-date-value"):
        autoimport._setup_db()


class TestQueryUsesIndexes:
    def explain(self, autoimport, query):
        explanation = list(autoimport._execute(query.explain(), ("abc",)))[0][-1]
        # the explanation text varies, on some sqlite version
        explanation = explanation.replace("TABLE ", "")
        return explanation

    def test_search_by_name_uses_index(self, autoimport):
        query = models.Name.search_by_name.select_star()
        assert (
            self.explain(autoimport, query)
            == "SEARCH names USING INDEX names_name (name=?)"
        )

    def test_search_by_name_like_uses_index(self, autoimport):
        query = models.Name.search_by_name_like.select_star()
        assert (
            self.explain(autoimport, query)
            == "SEARCH names USING INDEX names_name_nocase (name>? AND name<?)"
        )

    def test_search_module_like_uses_index(self, autoimport):
        query = models.Name.search_module_like.select_star()
        assert (
            self.explain(autoimport, query)
            == "SEARCH names USING INDEX names_module_nocase (module>? AND module<?)"
        )

    def test_search_submodule_like_uses_index(self, autoimport):
        query = models.Name.search_submodule_like.select_star()
        assert (
            self.explain(autoimport, query)
            == "SCAN names" # FIXME: avoid full table scan
        )
