"""Refactorings must not erase files with ignored syntax errors"""

import pytest

from rope.base import exceptions
from rope.contrib.generate import create_generate
from rope.refactor.importutils import ImportOrganizer
from rope.refactor.move import create_move
from rope.refactor.topackage import ModuleToPackage
from ropetest import testutils

BROKEN = "import os\nkeep = 1\nvalue = (\n"


@pytest.fixture
def project():
    project = testutils.sample_project(ignore_syntax_errors=True)
    try:
        yield project
    finally:
        testutils.remove_project(project)


@pytest.fixture
def broken(project):
    resource = testutils.create_module(project, "broken")
    resource.write(BROKEN)
    return resource


def test_move_global_into_broken_module(project, broken):
    source = testutils.create_module(project, "source")
    source.write("def helper():\n    return 1\n")
    mover = create_move(project, source, source.read().index("helper"))

    with pytest.raises(exceptions.ModuleSyntaxError):
        mover.get_changes(broken)


def test_move_global_with_unrelated_broken_module(project, broken):
    source = testutils.create_module(project, "source")
    source.write("def helper():\n    return 1\n")
    dest = testutils.create_module(project, "dest")
    mover = create_move(project, source, source.read().index("helper"))

    project.do(mover.get_changes(dest))

    assert dest.read() == "def helper():\n    return 1\n"
    assert broken.read() == BROKEN


def test_move_broken_module(project, broken):
    pkg = testutils.create_package(project, "pkg")
    mover = create_move(project, broken)

    with pytest.raises(exceptions.ModuleSyntaxError):
        mover.get_changes(pkg)


def test_move_package_keeps_broken_submodule(project):
    pkg = testutils.create_package(project, "pkg")
    dest = testutils.create_package(project, "dest")
    testutils.create_module(project, "broken", pkg).write(BROKEN)

    project.do(create_move(project, pkg).get_changes(dest))

    assert project.get_resource("dest/pkg/broken.py").read() == BROKEN


@pytest.mark.parametrize("offset", [None, 0])
@pytest.mark.parametrize(
    "command",
    [
        "organize_imports",
        "expand_star_imports",
        "froms_to_imports",
        "relatives_to_absolutes",
        "handle_long_imports",
    ],
)
def test_import_commands_on_broken_module(project, broken, command, offset):
    with pytest.raises(exceptions.ModuleSyntaxError):
        getattr(ImportOrganizer(project), command)(broken, offset)


def test_broken_module_to_package(project, broken):
    with pytest.raises(exceptions.ModuleSyntaxError):
        ModuleToPackage(project, broken).get_changes()


@pytest.mark.parametrize("kind", ["function", "class", "variable", "module", "package"])
def test_generate_from_broken_module(project, broken, kind):
    goal = testutils.create_module(project, "goal")
    generator = create_generate(kind, project, broken, 0, goal)

    with pytest.raises(exceptions.ModuleSyntaxError):
        generator.get_changes()
