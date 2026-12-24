"""Refactorings of names that a scope writes on behalf of another scope."""

import re
from textwrap import dedent

import pytest

from rope.base import exceptions
from rope.contrib import findit
from rope.refactor import change_signature, inline, move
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


def test_a_variable_that_holds_a_module_is_not_the_module(project):
    use = write(project, "import mod\nvalue = mod\nprint(value.join)\n")
    before = use.read()
    rename(project, "use.py", "value")
    assert use.read() == before.replace("value", "new")
    assert project.get_resource("mod.py").exists()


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
