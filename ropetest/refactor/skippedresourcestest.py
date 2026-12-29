import pytest

from rope.refactor import (
    encapsulate_field,
    inline,
    introduce_factory,
    move,
    restructure,
    usefunction,
)
from rope.refactor.rename import Rename
from ropetest import testutils


@pytest.fixture
def project():
    project = testutils.sample_project(ignore_syntax_errors=True)
    try:
        yield project
    finally:
        testutils.remove_project(project)


@pytest.mark.parametrize(
    "action", ["rename", "inline method", "inline variable", "inline parameter"]
)
def test_reports_unparsed_resources_that_mention_the_name(project, action):
    definition = testutils.create_module(project, "definition")
    if action == "inline variable":
        source = "helper = 1\n"
        expression = "helper"
    elif action == "inline parameter":
        source = "def helper(arg=1):\n    return arg\n"
        expression = "helper()"
    else:
        source = "def helper():\n    return 1\n"
        expression = "helper()"
    definition.write(source)
    valid = testutils.create_module(project, "valid")
    valid.write(f"from definition import helper\nprint({expression})\n")
    skipped = testutils.create_module(project, "skipped")
    skipped.write(f"from definition import helper\nprint({expression})\nvalue = (\n")
    unrelated = testutils.create_module(project, "unrelated")
    unrelated.write("helper_backup = (\n")

    offset = source.index("arg" if action == "inline parameter" else "helper")
    if action == "rename":
        changes = Rename(project, definition, offset).get_changes("replacement")
    else:
        changes = inline.create_inline(project, definition, offset).get_changes()

    assert changes.skipped_resources == {skipped}
    expected = {valid} if action == "inline parameter" else {definition, valid}
    assert changes.get_changed_resources() == expected


def test_move_global_reports_skipped_resources(project):
    definition = testutils.create_module(project, "definition")
    source = "def helper():\n    return 1\n"
    definition.write(source)
    dest = testutils.create_module(project, "dest")
    valid = testutils.create_module(project, "valid")
    valid.write("from definition import helper\nprint(helper())\n")
    skipped = testutils.create_module(project, "skipped")
    skipped.write("from definition import helper\nprint(helper())\nvalue = (\n")
    unrelated = testutils.create_module(project, "unrelated")
    unrelated.write("helper_backup = (\n")

    changes = move.create_move(project, definition, source.index("helper")).get_changes(
        dest
    )

    assert changes.skipped_resources == {skipped}
    assert changes.get_changed_resources() == {definition, dest, valid}


def test_move_global_reports_unparsed_destination(project):
    definition = testutils.create_module(project, "definition")
    source = "def helper():\n    return 1\n"
    definition.write(source)
    dest = testutils.create_module(project, "dest")
    dest.write("from definition import helper\nprint(helper())\nvalue = (\n")
    valid = testutils.create_module(project, "valid")
    valid.write("from definition import helper\nprint(helper())\n")

    changes = move.create_move(project, definition, source.index("helper")).get_changes(
        dest
    )

    assert changes.skipped_resources == {dest}
    assert valid in changes.get_changed_resources()


def test_move_module_reports_skipped_resources(project):
    definition = testutils.create_module(project, "definition")
    definition.write("def helper():\n    return 1\n")
    pkg = testutils.create_package(project, "pkg")
    valid = testutils.create_module(project, "valid")
    valid.write("import definition\nprint(definition.helper())\n")
    skipped = testutils.create_module(project, "skipped")
    skipped.write("import definition\nprint(definition.helper())\nvalue = (\n")
    unrelated = testutils.create_module(project, "unrelated")
    unrelated.write("definition_backup = (\n")

    changes = move.create_move(project, definition).get_changes(pkg)

    assert changes.skipped_resources == {skipped}
    assert changes.get_changed_resources() == {
        definition,
        project.get_file("pkg/definition.py"),
        valid,
    }


def test_encapsulate_field_reports_skipped_resources(project):
    definition = testutils.create_module(project, "definition")
    source = "class Holder:\n    def __init__(self):\n        self.field = 1\n"
    definition.write(source)
    valid = testutils.create_module(project, "valid")
    valid.write("from definition import Holder\nprint(Holder().field)\n")
    skipped = testutils.create_module(project, "skipped")
    skipped.write("from definition import Holder\nprint(Holder().field)\nvalue = (\n")
    unrelated = testutils.create_module(project, "unrelated")
    unrelated.write("field_backup = (\n")

    changes = encapsulate_field.EncapsulateField(
        project, definition, source.index("field")
    ).get_changes()

    assert changes.skipped_resources == {skipped}
    assert changes.get_changed_resources() == {definition, valid}


@pytest.mark.parametrize("global_factory", [False, True])
def test_introduce_factory_reports_skipped_resources(project, global_factory):
    definition = testutils.create_module(project, "definition")
    source = "class Helper:\n    pass\n"
    definition.write(source)
    valid = testutils.create_module(project, "valid")
    valid.write("from definition import Helper\nHelper()\n")
    skipped = testutils.create_module(project, "skipped")
    skipped.write("from definition import Helper\nHelper()\nvalue = (\n")
    unrelated = testutils.create_module(project, "unrelated")
    unrelated.write("Helper_backup = (\n")

    changes = introduce_factory.IntroduceFactory(
        project, definition, source.index("Helper")
    ).get_changes("create", global_factory=global_factory)

    assert changes.skipped_resources == {skipped}
    assert changes.get_changed_resources() == {definition, valid}


def test_restructure_reports_all_unparsed_resources(project):
    valid = testutils.create_module(project, "valid")
    valid.write("result = 1 + 2\n")
    skipped = testutils.create_module(project, "skipped")
    skipped.write("result = 1 + 2\nvalue = (\n")
    unrelated = testutils.create_module(project, "unrelated")
    unrelated.write("other = (\n")

    changes = restructure.Restructure(
        project, "${a} + ${b}", "add(${a}, ${b})"
    ).get_changes()

    assert changes.skipped_resources == {skipped, unrelated}
    assert changes.get_changed_resources() == {valid}


def test_use_function_reports_all_unparsed_resources(project):
    definition = testutils.create_module(project, "definition")
    source = "def add(a, b):\n    return a + b\n"
    definition.write(source)
    valid = testutils.create_module(project, "valid")
    valid.write("result = 1 + 2\n")
    skipped = testutils.create_module(project, "skipped")
    skipped.write("result = 1 + 2\nvalue = (\n")
    unrelated = testutils.create_module(project, "unrelated")
    unrelated.write("other = (\n")

    changes = usefunction.UseFunction(
        project, definition, source.index("add")
    ).get_changes()

    assert changes.skipped_resources == {skipped, unrelated}
    assert changes.get_changed_resources() == {valid}


def test_use_function_without_defining_resource_in_resources(project):
    definition = testutils.create_module(project, "definition")
    source = "def add(a, b):\n    return a + b\n"
    definition.write(source)
    valid = testutils.create_module(project, "valid")
    valid.write("result = 1 + 2\n")
    skipped = testutils.create_module(project, "skipped")
    skipped.write("result = 1 + 2\nvalue = (\n")

    changes = usefunction.UseFunction(
        project, definition, source.index("add")
    ).get_changes(resources=[valid, skipped])

    assert changes.skipped_resources == {skipped}
    assert changes.get_changed_resources() == {valid}
