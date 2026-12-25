"""Refactorings of names that a scope writes on behalf of another scope."""

import re
from textwrap import dedent

import pytest

from rope.base import exceptions
from rope.contrib import codeassist, findit
from rope.refactor import change_signature, inline, localtofield, move
from rope.refactor.importutils import ImportOrganizer
from rope.refactor.rename import Rename
from ropetest import testutils

LIB = "def join(a, b=0):\n    return a\n"


@pytest.fixture
def project():
    project = testutils.sample_project()
    yield project
    testutils.remove_project(project)


def write(project, source):
    package = testutils.create_package(project, "pkg")
    testutils.create_module(project, "sub", package).write(LIB)
    testutils.create_module(project, "mod").write(LIB)
    testutils.create_module(project, "other").write(LIB)
    use = testutils.create_module(project, "use")
    use.write(dedent(source))
    return use


def rename(project, path, name, new_name="new"):
    """Rename what the first `name` in `path` stands for, or `path` itself."""
    resource = project.get_resource(path)
    offset = None if name is None else resource.read().index(name)
    project.do(Rename(project, resource, offset).get_changes(new_name))


# A variable that also has another value keeps its name when the imported object
# gets a new one, and the other way round.
IMPORTS = {
    "global": (
        """\
        join = None
        def f():
            global join
            from mod import join
            return join(1)
        def g():
            return join(2)
        """,
        "from mod import new as join",
        "from mod import join as new",
    ),
    "nonlocal": (
        """\
        def outer():
            join = None
            def f():
                nonlocal join
                from mod import join
                return join(1)
            return f() + join(2)
        """,
        "from mod import new as join",
        "from mod import join as new",
    ),
    "class body": (
        """\
        join = None
        class C:
            global join
            from mod import join
            value = join(1)
        """,
        "from mod import new as join",
        "from mod import join as new",
    ),
    "same alias": (
        """\
        join = None
        def f():
            global join
            from mod import join as join
            return join(1)
        """,
        "from mod import new as join",
        "from mod import join as new",
    ),
    "parentheses": (
        """\
        join = None
        def f():
            global join
            from mod import (  # comment
                join,
            )
            return join(1)
        """,
        "from mod import (  # comment\n        new as join,\n    )",
        "from mod import (  # comment\n        join as new,\n    )",
    ),
    "module level": (
        """\
        join = None
        try:
            from mod import join
        except ImportError:
            join = None
        print(join)
        """,
        "from mod import new as join",
        "from mod import join as new",
    ),
    "deleted": (
        """\
        join = None
        def f():
            global join
            from mod import join
            join(1)
            del join
        """,
        "from mod import new as join",
        "from mod import join as new",
    ),
}


@pytest.mark.parametrize("case", IMPORTS)
def test_rename_of_the_imported_object(project, case):
    source, imported, _ = IMPORTS[case]
    use = write(project, source)
    before = use.read()
    statement = before[before.index("from mod") :]
    end = statement.index(")") + 1 if "(  #" in statement else statement.index("\n")
    rename(project, "mod.py", "join")
    assert use.read() == before.replace(statement[:end], imported)
    assert project.get_resource("mod.py").read() == LIB.replace("join", "new")


@pytest.mark.parametrize("case", IMPORTS)
def test_rename_of_the_variable(project, case):
    source, _, variable = IMPORTS[case]
    use = write(project, source)
    before = use.read()
    statement = before[before.index("from mod") :]
    end = statement.index(")") + 1 if "(  #" in statement else statement.index("\n")
    rename(project, "use.py", "join")
    kept = before.replace(statement[:end], "@").replace("join", "new")
    assert use.read() == kept.replace("@", variable)
    assert project.get_resource("mod.py").read() == LIB


@pytest.mark.parametrize("path, name", [("mod.py", "join"), ("use.py", "value")])
def test_rename_with_an_alias(project, path, name):
    use = write(
        project,
        """\
        value = None
        def f():
            global value
            from mod import join as value
            return value(1)
        """,
    )
    before = use.read()
    rename(project, path, name)
    assert use.read() == before.replace(name, "new")


def test_the_import_statement_stands_for_the_imported_object(project):
    use = write(project, IMPORTS["global"][0])
    before = use.read()
    offset = before.index("join\n    return")
    location = findit.find_definition(project, before, offset, use)
    assert location.resource == project.get_resource("mod.py")
    project.do(Rename(project, use, offset).get_changes("new"))
    assert use.read() == before.replace("import join", "import new as join")


def test_find_occurrences_of_an_imported_object_and_of_its_variable(project):
    use = write(project, IMPORTS["global"][0])
    mod = project.get_resource("mod.py")
    found = findit.find_occurrences(project, mod, LIB.index("join"))
    assert {(place.resource.path, place.lineno) for place in found} == {
        ("mod.py", 1),
        ("use.py", 4),
    }
    found = findit.find_occurrences(project, use, 0)
    assert [place.lineno for place in found] == [1, 3, 4, 5, 7]


def test_competing_imports_of_one_name(project):
    source = """\
        join = None
        def f():
            global join
            from mod import join
        def g():
            global join
            from other import join
        """
    use = write(project, source)
    before = use.read()
    rename(project, "mod.py", "join")
    renamed = before.replace("mod import join", "mod import new as join")
    assert use.read() == renamed
    rename(project, "other.py", "join", "last")
    assert use.read() == renamed.replace(
        "other import join", "other import last as join"
    )


def test_competing_module_level_imports(project):
    use = write(
        project,
        """\
        try:
            from mod import join
        except ImportError:
            from other import join
        print(join)
        """,
    )
    before = use.read()
    rename(project, "mod.py", "join")
    first = before.replace("mod import join", "mod import new as join")
    assert use.read() == first
    rename(project, "other.py", "join", "last")
    assert use.read() == dedent("""\
        try:
            from mod import new as last
        except ImportError:
            from other import last
        print(last)
        """)


def test_an_import_of_the_only_value_is_renamed_without_an_alias(project):
    use = write(
        project,
        """\
        from mod import join
        def f():
            global join
            from mod import join
            return join(1)
        """,
    )
    before = use.read()
    rename(project, "mod.py", "join")
    assert use.read() == before.replace("join", "new")


@pytest.mark.parametrize(
    "path, name, statement",
    [("mod.py", None, "import new as mod"), ("use.py", "mod", "import mod as new")],
)
def test_rename_with_a_module_import(project, path, name, statement):
    use = write(
        project,
        """\
        mod = None
        def f():
            global mod
            import mod
            return mod.join(1)
        """,
    )
    kept = use.read().replace("import mod", "@")
    rename(project, path, name)
    expected = kept if name is None else kept.replace("mod", "new")
    assert use.read() == expected.replace("@", statement)


@pytest.mark.parametrize(
    "path, name, statement",
    [
        ("pkg", None, "import os, new.sub, new as pkg, sys"),
        ("use.py", "pkg", "import os, pkg.sub, pkg as new, sys"),
    ],
)
def test_rename_with_a_dotted_import(project, path, name, statement):
    use = write(
        project,
        """\
        pkg = None
        def f():
            global pkg
            import os, pkg.sub, sys
            return pkg.sub.join(1)
        """,
    )
    kept = use.read().replace("import os, pkg.sub, sys", "@")
    rename(project, path, name)
    expected = kept if name is None else kept.replace("pkg", "new")
    assert use.read() == expected.replace("@", statement)


def test_rename_of_the_submodule_of_a_dotted_import(project):
    use = write(
        project,
        """\
        pkg = None
        def f():
            global pkg
            import pkg.sub
            return pkg.sub.join(1)
        """,
    )
    before = use.read()
    rename(project, "pkg/sub.py", None)
    assert use.read() == before.replace("sub", "new")


def test_import_names_with_blanks_comments_and_continuations(project):
    use = write(
        project,
        """\
        pkg = join = None
        def f():
            global pkg, join
            import pkg . \\
                sub
            from mod import (join as  # why, join
                join)
            return pkg.sub.join(join(1))
        """,
    )
    before = use.read()
    rename(project, "pkg", None)
    rename(project, "mod.py", "join", "last")
    assert use.read() == before.replace("sub\n    from", "sub, new as pkg\n    from").replace(
        "import pkg", "import new"
    ).replace("(join as", "(last as")


@pytest.mark.parametrize("position", [0, -1])
def test_rename_of_a_variable_that_imports_an_external_name(project, position):
    use = write(
        project,
        """\
        getcwd = None
        def f():
            global getcwd
            from os import getcwd
        """,
    )
    # The last position is the one after the imported name.
    offset = [0, len(use.read()) - 1][position]
    project.do(Rename(project, use, offset).get_changes("new"))
    assert use.read() == dedent("""\
        new = None
        def f():
            global new
            from os import getcwd as new
        """)


@pytest.mark.parametrize("fallback", ["", "np = None\n"])
@pytest.mark.parametrize(
    "statement, name",
    [
        ("import json as np", "json"),
        ("import sys as np", "sys"),
        ("import os.path as np", "path"),
        ("import missing as np", "missing"),
        ("from os import getcwd as np", "getcwd"),
        ("from mod import missing as np", "missing"),
    ],
)
def test_rename_refuses_an_external_object_that_an_alias_imports(
    project, statement, name, fallback
):
    use = write(project, f"{fallback}{statement}\n{fallback}print(np)\n")
    before = use.read()
    with pytest.raises(exceptions.RefactoringError, match="outside the project"):
        Rename(project, use, before.index(name))
    project.do(Rename(project, use, before.rindex("np")).get_changes("new"))
    assert use.read() == before.replace("np", "new")


@pytest.mark.parametrize(
    "source, name",
    [
        ("import json as np\nprint(np.dumps(1))\n", "dumps"),
        ("import json as np\nprint(np.JSONEncoder.default)\n", "default"),
        ("print(''.join([]))\n", "join"),
        ("import os.path\nprint(os.path.sep)\n", "path.sep"),
        ("from json import dumps\n", "json"),
    ],
)
@pytest.mark.parametrize("fallback", ["", "np = None\n"])
def test_rename_refuses_a_name_that_belongs_to_an_external_object(
    project, source, name, fallback
):
    use = write(project, source.replace("print", f"{fallback}print"))
    with pytest.raises(exceptions.RefactoringError, match="outside the project"):
        Rename(project, use, use.read().index(name))


def test_rename_refuses_a_builtin_function_that_an_external_module_imports():
    project = testutils.sample_project(import_dynload_stdmods=True)
    try:
        use = write(project, "import os\nprint(os.getpid())\n")
        with pytest.raises(exceptions.RefactoringError, match="outside the project"):
            Rename(project, use, use.read().index("getpid"))
    finally:
        testutils.remove_project(project)


@pytest.mark.parametrize("statement", ["import json", "import sys"])
def test_rename_of_the_variable_of_an_external_module(project, statement):
    name = statement.split()[1]
    use = write(project, f"{statement}\nprint({name})\n")
    for offset in (use.read().index(name), use.read().rindex(name)):
        changes = Rename(project, use, offset).get_changes("new")
        project.do(changes)
        assert use.read() == f"{statement} as new\nprint(new)\n"
        project.history.undo()


def test_a_variable_that_holds_a_module_is_not_the_module(project):
    use = write(project, "import mod\nvalue = mod\nprint(value.join)\n")
    before = use.read()
    rename(project, "use.py", "value")
    assert use.read() == before.replace("value", "new")
    assert project.get_resource("mod.py").exists()


def test_rename_of_an_external_variable_leaves_the_external_names(project):
    files = {
        "start.py": "import os\nfrom os import getcwd\nprint(os.sep, getcwd())\n",
        "user.py": """\
import os
import os as system
import start
from os import getcwd as g
from start import getcwd
print(os.getcwd(), system.getcwd(), start.getcwd(), start.os, g(), getcwd())
""",
    }
    write_files(project, files)
    rename(project, "start.py", "getcwd", "here")
    rename(project, "start.py", "os", "system_")
    assert project.get_resource("start.py").read() == (
        "import os as system_\nfrom os import getcwd as here\n"
        "print(system_.sep, here())\n"
    )
    assert project.get_resource("user.py").read() == """\
import os as system_
import os as system
import start
from os import getcwd as g
from start import here
print(system_.getcwd(), system.getcwd(), start.here(), start.system_, g(), here())
"""


def test_rename_starts_at_an_attribute_that_a_module_of_the_project_imports(project):
    facade = project.root.create_file("facade.py")
    facade.write("from os import getcwd\n")
    use = write(project, "import facade\nprint(facade.getcwd())\n")
    rename(project, "use.py", "getcwd")
    assert facade.read() == "from os import getcwd as new\n"
    assert use.read() == "import facade\nprint(facade.new())\n"


DEFINITIONS = {
    "def": "def v(a, b=1): return v",
    "async def": "async def v(): return v",
    "class": "class v: pass",
    "import": "import os.path as v",
    "del": "del v; v = 2",
    "for": "for v in (): pass",
}


def renames_every_v(project, source):
    """Start the rename at each `v` of `source`: each stands for one variable."""
    use = write(project, source)
    source = use.read()
    compile(source, "use.py", "exec")
    for match in re.finditer(r"\bv\b", source):
        project.do(Rename(project, use, match.start()).get_changes("new"))
        assert use.read() == re.sub(r"\bv\b", "new", source)
        use.write(source)


@pytest.mark.parametrize("scope", ["def f():", "class C:"])
@pytest.mark.parametrize("definition", DEFINITIONS)
def test_rename_with_a_nonlocal_definition(project, scope, definition):
    renames_every_v(
        project,
        f"""\
        def outer():
            v = 1
            {scope}
                nonlocal v
                {DEFINITIONS[definition]}
                print(v)
            return v
        """,
    )


def test_rename_with_a_decorated_definition_nonlocal_to_a_parameter(project):
    renames_every_v(
        project,
        """\
        def outer(v):
            class C:
                def f(self):
                    nonlocal v
                    @staticmethod
                    def v(): pass
            return v
        """,
    )


@pytest.mark.parametrize("scope", ["def f():", "class C:"])
@pytest.mark.parametrize("definition", DEFINITIONS)
@pytest.mark.parametrize("value", ["v = 1", "pass"])
def test_rename_with_a_global_definition(project, scope, definition, value):
    renames_every_v(
        project,
        f"""\
        {value}
        {scope}
            global v
            {DEFINITIONS[definition]}
        def g():
            global v
            return v
        print(v)
        """,
    )


def test_rename_of_a_name_that_only_a_global_declaration_gives_the_module(project):
    use = write(
        project,
        """\
        def f():
            global v
            v = 1
        """,
    )
    user = testutils.create_module(project, "user")
    user.write("import use\nfrom use import v\nprint(use.v)\n")
    rename(project, "use.py", "v")
    assert use.read() == "def f():\n    global new\n    new = 1\n"
    assert user.read() == "import use\nfrom use import new\nprint(use.new)\n"


PROVIDER = "def v():\n    return 'certain'\n"
WRITER = "def load():\n    global v\n    v = 1\n    return v\n"
READER = "def load():\n    global v\n    return v\n"
# Only `certain.py` gives the name `v` for sure.
STAR_IMPORTS = {
    "writer last": {
        "lazy.py": WRITER,
        "main.py": "from certain import *\nfrom lazy import *\nprint(v())\n",
    },
    "reader last": {
        "lazy.py": READER,
        "main.py": "from certain import *\nfrom lazy import *\nprint(v())\n",
    },
    "writer first": {
        "lazy.py": WRITER,
        "main.py": "from lazy import *\nfrom certain import *\nprint(v())\n",
    },
    "facade": {
        "lazy.py": WRITER,
        "api.py": "from certain import *\nfrom lazy import *\n",
        "main.py": "import api\nprint(api.v())\n",
    },
    "chain": {
        "lazy.py": WRITER,
        "api.py": "from lazy import *\n",
        "main.py": "from certain import *\nfrom api import *\nprint(v())\n",
    },
    "package": {
        "lazy/__init__.py": WRITER,
        "main.py": "from certain import *\nfrom lazy import *\nprint(v())\n",
    },
}


def write_files(project, files):
    for path, source in files.items():
        *folders, name = path.split("/")
        parent = project.root
        for folder in folders:
            parent = parent.create_folder(folder)
        parent.create_file(name).write(source)


@pytest.mark.parametrize("case", STAR_IMPORTS)
@pytest.mark.parametrize("start", ["certain.py", "main.py"])
def test_a_star_import_does_not_shadow_a_name_that_its_module_may_lack(
    project, case, start
):
    files = {"certain.py": PROVIDER, **STAR_IMPORTS[case]}
    write_files(project, files)
    source = files[start]
    offset = [match.start() for match in re.finditer(r"\bv\b", source)][-1]
    project.do(Rename(project, project.get_resource(start), offset).get_changes("new"))
    for path, source in files.items():
        expected = source
        if not path.startswith("lazy"):
            expected = re.sub(r"\bv\b", "new", source)
        assert project.get_resource(path).read() == expected


@pytest.mark.parametrize("path", ["lazy.py", "main.py"])
def test_a_star_import_of_the_only_module_that_declares_a_name(project, path):
    files = {
        "lazy.py": WRITER + "load()\n",
        "api.py": "from lazy import *\n",
        "main.py": "from api import *\nprint(v)\n",
    }
    write_files(project, files)
    offset = re.search(r"\bv\b", files[path]).start()
    project.do(Rename(project, project.get_resource(path), offset).get_changes("new"))
    for changed, source in files.items():
        assert project.get_resource(changed).read() == re.sub(r"\bv\b", "new", source)


def test_a_class_body_gives_a_declared_name_to_a_star_import(project):
    files = {
        "certain.py": PROVIDER,
        "body.py": "if True:\n    class C:\n        global v\n        def v(): pass\n",
        "main.py": "from certain import *\nfrom body import *\nprint(v())\n",
    }
    write_files(project, files)
    rename(project, "main.py", "v()")
    assert project.get_resource("certain.py").read() == PROVIDER
    for path in ("body.py", "main.py"):
        expected = re.sub(r"\bv\b", "new", files[path])
        assert project.get_resource(path).read() == expected


@pytest.mark.parametrize(
    "action, expected",
    [
        ("expand_star_imports", "from certain import v\nprint(v())\n"),
        ("organize_imports", "from certain import *\n\n\nprint(v())\n"),
        ("froms_to_imports", "import certain\nprint(certain.v())\n"),
    ],
)
def test_import_actions_select_the_star_import_that_provides_a_name(
    project, action, expected
):
    write_files(project, {"certain.py": PROVIDER, **STAR_IMPORTS["writer first"]})
    main = project.get_resource("main.py")
    project.do(getattr(ImportOrganizer(project), action)(main))
    assert main.read() == expected


DECLARED = """\
class C:
    def f(self):
        global v
        v = 1
        return v
def g():
    return v
"""


def each_declared_v(project):
    use = write(project, DECLARED)
    for match in re.finditer(r"\bv\b", DECLARED):
        yield use, match.start()


def test_the_definition_of_a_name_that_only_a_declaration_gives_a_module(project):
    for use, offset in each_declared_v(project):
        location = codeassist.get_definition_location(project, DECLARED, offset, use)
        assert location == (use, 3)
        found = findit.find_definition(project, DECLARED, offset, use)
        assert (found.resource, found.lineno) == (use, 3)


def test_refactorings_refuse_a_name_that_only_a_declaration_gives_a_module(project):
    mod = project.root.create_file("destination.py")
    for use, offset in each_declared_v(project):
        with pytest.raises(exceptions.RefactoringError, match="global class, function"):
            move.create_move(project, use, offset).get_changes(mod)
        with pytest.raises(exceptions.RefactoringError, match="global or nonlocal"):
            inline.create_inline(project, use, offset)
        with pytest.raises(exceptions.RefactoringError, match="local variable"):
            localtofield.LocalToField(project, use, offset).get_changes()


@pytest.mark.parametrize(
    "source",
    [
        "v = 1\ndef f():\n    global v\n    print(v)\n",
        "def f():\n    v = 1\n    def g():\n        nonlocal v\n        print(v)\n",
    ],
)
def test_inline_refuses_a_variable_that_another_scope_declares(project, source):
    use = write(project, source)
    with pytest.raises(exceptions.RefactoringError, match="global or nonlocal"):
        inline.create_inline(project, use, source.index("v"))


def test_inline_refuses_an_alias_of_a_variable_that_another_scope_declares(project):
    write_files(project, {"defs.py": "v = 1\ndef f():\n    global v\n    print(v)\n"})
    use = write(project, "from defs import v as w\nprint(w)\n")
    with pytest.raises(exceptions.RefactoringError, match="global or nonlocal"):
        inline.create_inline(project, use, use.read().rindex("w"))


def test_inline_of_a_variable_with_an_unrelated_declaration(project):
    use = write(
        project,
        """\
        v = 1
        def f():
            v = 2
            print(v)
        def g():
            global v
            print(v)
        """,
    )
    offset = use.read().index("v = 2")
    project.do(inline.create_inline(project, use, offset).get_changes())
    assert "print(2)" in use.read()


@pytest.mark.parametrize(
    "source",
    [
        # The reader comes before the writer in the first one.
        """\
        mod = None
        def g():
            return mod.join(2)
        def f():
            global mod
            if mod is None:
                import mod
            return mod.join(1)
        """,
        """\
        def outer():
            np = None
            def f():
                nonlocal np
                import mod as np
                return np.join(1)
            return f() + np.join(2)
        """,
        """\
        import mod
        def outer():
            value = None
            def f():
                nonlocal value
                value = mod
                return value.join(1)
            return f() + value.join(2)
        """,
    ],
)
def test_a_binding_knows_the_values_that_other_scopes_give_it(project, source):
    use = write(project, source)
    before = use.read()
    rename(project, "mod.py", "join")
    assert use.read() == before.replace("join", "new")


# An assignment replaces the binding of the import, not the value it gave.
FALLBACKS = {
    "dotted": ("import pkg.sub", "pkg", "pkg.sub.join(1)"),
    "alias": ("import mod as np", "np", "np.join(1)"),
    "module": ("import mod", "mod", "mod.join(1)"),
    "submodule": ("from pkg import sub", "sub", "sub.join(1)"),
}


@pytest.mark.parametrize("scope", ["", "def f():\n    "])
@pytest.mark.parametrize("case", FALLBACKS)
def test_a_variable_keeps_the_value_of_the_import_it_rebinds(project, case, scope):
    statement, name, call = FALLBACKS[case]
    body = [
        "try:",
        f"    {statement}",
        "except ImportError:",
        f"    {name} = None",
        f"print({call})",
    ]
    use = write(project, scope + ("\n    " if scope else "\n").join(body) + "\n")
    before = use.read()
    path = "pkg/sub.py" if "sub" in statement else "mod.py"
    rename(project, path, "join")
    after = before.replace("join", "new")
    assert use.read() == after
    offset = after.rindex("new")
    project.do(Rename(project, use, offset).get_changes("last"))
    assert use.read() == before.replace("join", "last")
    assert "def last(" in project.get_resource(path).read()


@pytest.mark.parametrize("start", ["import", "use", "module"])
def test_rename_of_the_submodule_of_a_rebound_package(project, start):
    use = write(
        project,
        """\
        try:
            import pkg.sub
        except ImportError:
            pkg = None
        print(pkg.sub.join(1))
        """,
    )
    before = use.read()
    if start == "module":
        rename(project, "pkg/sub.py", None)
    else:
        offset = before.index("sub") if start == "import" else before.rindex("sub")
        project.do(Rename(project, use, offset).get_changes("new"))
    assert use.read() == before.replace("sub", "new")
    assert project.get_resource("pkg/new.py").exists()


def test_rename_refuses_the_submodule_of_a_package_that_the_variable_lost(project):
    use = write(
        project,
        """\
        try:
            import pkg.sub
        except ImportError:
            import mod as pkg
        print(pkg.sub.join(1))
        """,
    )
    with pytest.raises(exceptions.RefactoringError, match="resolvable"):
        Rename(project, use, use.read().index("sub"))


def test_a_variable_keeps_the_class_that_it_rebinds(project):
    write_files(project, {"defs.py": "class K:\n    def method(self): pass\n"})
    use = write(
        project,
        """\
        try:
            from defs import K
        except ImportError:
            K = None
        K().method()
        """,
    )
    before = use.read()
    rename(project, "defs.py", "method")
    assert use.read() == before.replace("method", "new")


def test_the_last_known_value_of_a_variable_wins_over_the_import(project):
    use = write(
        project,
        """\
        from mod import join as value
        class K:
            member = 1
        value = K
        value.member
        """,
    )
    before = use.read()
    rename(project, "use.py", "member")
    assert use.read() == before.replace("member", "new")


def test_a_binding_knows_the_class_that_another_scope_defines(project):
    use = write(
        project,
        """\
        v = None
        def f():
            global v
            class v:
                member = 1
            return v.member
        def g():
            return v.member
        """,
    )
    before = use.read()
    rename(project, "use.py", "member")
    assert use.read() == before.replace("member", "new")


def test_a_class_can_extend_the_earlier_value_of_its_own_external_name(project):
    use = write(
        project,
        """\
        class Base:
            def inherited(self): pass
        Value = Base
        def f():
            global Value
            class Value(Value):
                def own(self): pass
        def g():
            Value().inherited()
            Value().own()
        """,
    )
    before = use.read()
    rename(project, "use.py", "inherited")
    rename(project, "use.py", "own")
    assert use.read() == before.replace("inherited", "new").replace("own", "new")


def test_change_signature_follows_a_function_held_by_a_variable(project):
    use = write(project, IMPORTS["global"][0])
    before = use.read()
    mod = project.get_resource("mod.py")
    signature = change_signature.ChangeSignature(project, mod, LIB.index("join"))
    reorder = change_signature.ArgumentReorderer([1, 0], autodef="None")
    project.do(signature.get_changes([reorder]))
    assert mod.read() == "def join(b=0, a=None):\n    return a\n"
    assert use.read() == before.replace("join(1)", "join(a=1)").replace(
        "join(2)", "join(a=2)"
    )


def test_change_signature_follows_a_class_held_by_a_declared_variable(project):
    use = write(
        project,
        """\
        Value: type
        def f():
            global Value
            from defs import Value
        Value(1)
        """,
    )
    defs = testutils.create_module(project, "defs")
    defs.write("class Value:\n    def __init__(self, a, b=0): pass\n")
    before = use.read()
    signature = change_signature.ChangeSignature(
        project, defs, defs.read().index("__init__")
    )
    reorder = change_signature.ArgumentReorderer([0, 2, 1], autodef="None")
    project.do(signature.get_changes([reorder]))
    assert use.read() == before.replace("Value(1)", "Value(a=1)")


def test_change_signature_follows_a_function_that_a_fallback_rebinds(project):
    use = write(project, IMPORTS["module level"][0].replace("print(join)", "join(1)"))
    before = use.read()
    mod = project.get_resource("mod.py")
    signature = change_signature.ChangeSignature(project, mod, LIB.index("join"))
    reorder = change_signature.ArgumentReorderer([1, 0], autodef="None")
    project.do(signature.get_changes([reorder]))
    assert use.read() == before.replace("join(1)", "join(a=1)")


def test_change_signature_leaves_a_variable_with_another_function(project):
    use = write(
        project,
        """\
        def join(a): pass
        def f():
            global join
            from mod import join
        join(1)
        """,
    )
    before = use.read()
    mod = project.get_resource("mod.py")
    signature = change_signature.ChangeSignature(project, mod, LIB.index("join"))
    reorder = change_signature.ArgumentReorderer([1, 0], autodef="None")
    project.do(signature.get_changes([reorder]))
    assert use.read() == before


def test_inline_refuses_a_function_held_by_a_variable(project):
    write(project, IMPORTS["global"][0])
    mod = project.get_resource("mod.py")
    with pytest.raises(exceptions.RefactoringError, match="variable with other values"):
        inline.create_inline(project, mod, LIB.index("join")).get_changes()


@pytest.mark.parametrize(
    "write_, message",
    [("x = 2", "assigned once"), ("import os as x", "import or a definition")],
)
def test_inline_refuses_a_variable_that_another_scope_writes(project, write_, message):
    use = write(project, f"x = 1\ndef f():\n    global x\n    {write_}\nprint(x)\n")
    with pytest.raises(exceptions.RefactoringError, match=message):
        inline.create_inline(project, use, 0)


def test_move_of_a_module_held_by_a_variable(project):
    use = write(
        project,
        """\
        mod = None
        def f():
            global mod
            import mod
            return mod.join(1)
        """,
    )
    before = use.read()
    mover = move.create_move(project, project.get_resource("mod.py"))
    project.do(mover.get_changes(project.get_resource("pkg")))
    assert use.read() == before.replace("import mod", "import pkg.mod as mod")
