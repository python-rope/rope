import pytest

from rope.refactor import inline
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
