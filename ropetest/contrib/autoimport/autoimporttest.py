import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from textwrap import dedent
from unittest.mock import ANY, patch

from rope.base.taskhandle import TaskHandle
from rope.contrib.autoimport import models
from rope.contrib.autoimport.sqlite import AutoImport
from ropetest import testutils


def database_list(connection):
    return list(connection.execute("PRAGMA database_list"))


class AutoImportSqliteTest(testutils.ProjectTestCase):
    def setUp(self):
        super().setUp()
        self.autoimport = self.make_autoimport(self.project, memory=True)

    def make_autoimport(self, project, **kwargs):
        autoimport = AutoImport(project, **kwargs)
        self.addCleanup(autoimport.close)
        return autoimport

    def assertInMemoryDatabase(self, connection, expected=True):
        db_list = database_list(connection)
        self.assertEqual([(0, "main", ANY)], db_list)
        self.assertEqual(expected, db_list[0][2] == "")

    def test_in_memory_database_share_cache(self):
        project2 = self.make_project("sample_project2")
        ai_1 = self.make_autoimport(self.project, memory=True)
        ai_2 = self.make_autoimport(self.project, memory=True)

        ai_3 = self.make_autoimport(project2, memory=True)

        with ai_1.connection:
            ai_1.connection.execute("CREATE TABLE shared(data)")
            ai_1.connection.execute("INSERT INTO shared VALUES(28)")
        self.assertEqual(
            (28,), ai_2.connection.execute("SELECT data FROM shared").fetchone()
        )
        with self.assertRaisesRegex(sqlite3.OperationalError, "no such table: shared"):
            ai_3.connection.execute("SELECT data FROM shared").fetchone()

    def test_autoimport_create_database_connection(self):
        with self.subTest(memory=True):
            connection = AutoImport.create_database_connection(memory=True)
            with closing(connection):
                self.assertInMemoryDatabase(connection, True)
        with self.subTest(project=True):
            connection = AutoImport.create_database_connection(project=self.project)
            with closing(connection):
                self.assertInMemoryDatabase(connection, False)
        with self.subTest(conflicting_parameter=True):
            with self.assertRaisesRegex(
                Exception, "if memory=False, project must be provided"
            ):
                AutoImport.create_database_connection(memory=False)

    def test_autoimport_memory_parameter(self):
        for memory in (True, False):
            with self.subTest(memory=memory):
                ai = self.make_autoimport(self.project, memory=memory)
                self.assertInMemoryDatabase(ai.connection, memory)
        with self.subTest(memory="default"):
            with self.assertWarns(DeprecationWarning):
                ai = self.make_autoimport(self.project)
            self.assertInMemoryDatabase(ai.connection, True)

    def _write_pkg1_init_with_foo(self):
        self.create_standard_layout()
        pkg1_init = self.pkg1.get_child("__init__.py")
        pkg1_init.write(dedent("""\
            def foo():
                pass
        """))
        self.mod1.write(dedent("""\
            foo
        """))
        return pkg1_init

    def test_init_py(self):
        pkg1_init = self._write_pkg1_init_with_foo()
        self.autoimport.generate_cache([pkg1_init])
        results = self.autoimport.search("foo", True)
        self.assertEqual([("from pkg1 import foo", "foo")], results)

    def test_single_thread_progress_counts_modules(self):
        tmp_path = testutils.make_tmp_dir(self)
        self.project.prefs.python_path = [str(tmp_path)]
        (tmp_path / "many_names.py").write_text("first = second = third = 1")
        (tmp_path / "no_names.py").write_text("")
        handle = TaskHandle()
        progress = []
        handle.add_observer(
            lambda: progress.append(handle.current_jobset().get_percent_done())
        )

        self.autoimport.generate_modules_cache(
            ["many_names", "no_names"], task_handle=handle, single_thread=True
        )

        self.assertEqual(2, handle.current_jobset().done)
        self.assertIn(50, progress)
        self.assertEqual(100, progress[-1])
        self.assertIsNone(handle.current_jobset().job_name)
        self.assertIn(
            ("from many_names import third", "third"), self.autoimport.search("third")
        )

    def test_multithreading(self):
        pkg1_init = self._write_pkg1_init_with_foo()
        autoimport = self.make_autoimport(self.project, memory=False)
        autoimport.generate_cache([pkg1_init])

        with ThreadPoolExecutor(1) as tp:
            results = tp.submit(autoimport.search, "foo", True).result()
        self.assertEqual([("from pkg1 import foo", "foo")], results)

    def test_connection(self):
        project2 = self.make_project("sample_project2")
        ai1 = self.make_autoimport(self.project, memory=True)
        ai2 = self.make_autoimport(self.project, memory=True)
        ai3 = self.make_autoimport(project2, memory=True)

        self.assertIsNot(ai1.connection, ai2.connection)
        self.assertIsNot(ai1.connection, ai3.connection)

    def test_resource_to_module_skips_non_package_folders(self):
        # Intermediate folders that are not packages (no ``__init__.py``) must not
        # be included in the derived module name.
        # Regression test for https://github.com/python-rope/rope/issues/823
        src = self.project.root.create_folder("src")
        pkg = src.create_folder("mypkg")
        pkg.create_file("__init__.py")
        documents = pkg.create_file("documents.py")

        module = self.autoimport._resource_to_module(documents)

        self.assertEqual("mypkg.documents", module.modname)

    @contextmanager
    def assertDatabaseReset(self, conn, reset):
        def names_ddl():
            ddl, = [ddl for ddl in conn.iterdump() if "CREATE TABLE names" in ddl]
            return ddl

        conn.execute("ALTER TABLE names ADD COLUMN deprecated_column")
        self.assertIn("deprecated_column", names_ddl())

        yield

        if reset:
            self.assertNotIn(
                "deprecated_column", names_ddl(), "Database did not get reset"
            )
        else:
            self.assertIn(
                "deprecated_column", names_ddl(), "Database was reset unexpectedly"
            )

    def test_setup_db_metadata_table_is_missing(self):
        conn = self.autoimport.connection
        conn.execute("DROP TABLE metadata")
        with self.assertDatabaseReset(conn, reset=True):
            self.autoimport._setup_db()

    def test_setup_db_metadata_table_is_outdated(self):
        conn = self.autoimport.connection
        data = ("outdated", "", "2020-01-01T00:00:00")  # (version_hash, hash_data, created_at)
        # _setup_db() only looks at the first row, so drop the current one
        self.autoimport._execute(models.Metadata.objects.delete_from())
        self.autoimport._execute(models.Metadata.objects.insert_into(), data)

        with patch(
            "rope.base.versioning.calculate_version_hash",
            return_value="up-to-date-value",
        ):
            with self.assertDatabaseReset(conn, reset=True):
                self.autoimport._setup_db()

            # The reset stored "up-to-date-value" as the only metadata row,
            # so the metadata is current now.
            with self.assertDatabaseReset(conn, reset=False):
                self.autoimport._setup_db()


class QueryUsesIndexesTest(testutils.ProjectTestCase):
    def setUp(self):
        super().setUp()
        self.autoimport = AutoImport(self.project, memory=True)
        self.addCleanup(self.autoimport.close)

    def explain(self, query):
        explanation = list(self.autoimport._execute(query.explain(), ("abc",)))[0][-1]
        # the explanation text varies, on some sqlite version
        explanation = explanation.replace("TABLE ", "")
        return explanation

    def test_query_uses_indexes(self):
        cases = [
            (
                "search_by_name",
                models.Name.search_by_name.select_star(),
                "SEARCH names USING INDEX names_name (name=?)",
            ),
            (
                "search_by_name_like",
                models.Name.search_by_name_like.select_star(),
                "SEARCH names USING INDEX names_name_nocase (name>? AND name<?)",
            ),
            (
                "search_module_like",
                models.Name.search_module_like.select_star(),
                "SEARCH names USING INDEX names_module_nocase (module>? AND module<?)",
            ),
            (
                "search_submodule_like",
                models.Name.search_submodule_like.select_star(),
                "SCAN names",  # FIXME: avoid full table scan
            ),
        ]
        for label, query, expected in cases:
            with self.subTest(query=label):
                self.assertEqual(expected, self.explain(query))
