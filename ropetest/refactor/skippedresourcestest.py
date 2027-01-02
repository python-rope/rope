import unittest

from rope.refactor import inline
from rope.refactor.change_signature import ArgumentRemover, ChangeSignature
from rope.refactor.rename import Rename
from ropetest import testutils


class SkippedResourcesTest(unittest.TestCase):
    def _create_project(self):
        project = testutils.sample_project(ignore_syntax_errors=True)
        self.addCleanup(testutils.remove_project, project)
        return project

    def test_reports_unparsed_resources_that_mention_the_name(self):
        function = "def helper():\n    return 1\n"
        for action, source, target, expression in [
            ("rename", function, "helper", "helper()"),
            ("inline method", function, "helper", "helper()"),
            ("inline variable", "helper = 1\n", "helper", "helper"),
            (
                "inline parameter",
                "def helper(arg=1):\n    return arg\n",
                "arg",
                "helper()",
            ),
        ]:
            with self.subTest(action=action):
                project = self._create_project()
                definition = testutils.create_module(project, "definition")
                definition.write(source)
                usage = f"from definition import helper\nprint({expression})\n"
                valid = testutils.create_module(project, "valid")
                valid.write(usage)
                skipped = testutils.create_module(project, "skipped")
                skipped.write(usage + "value = (\n")
                unrelated = testutils.create_module(project, "unrelated")
                unrelated.write("helper_backup = (\n")

                offset = source.index(target)
                if action == "rename":
                    refactoring = Rename(project, definition, offset)
                    changes = refactoring.get_changes("replacement")
                else:
                    refactoring = inline.create_inline(project, definition, offset)
                    changes = refactoring.get_changes()

                self.assertEqual({skipped}, changes.skipped_resources)
                expected = {valid}
                if action != "inline parameter":
                    expected.add(definition)
                self.assertEqual(expected, changes.get_changed_resources())

    def test_reports_unparsed_resources_that_call_a_changed_constructor(self):
        project = self._create_project()
        source = "class A:\n    def __init__(self, arg):\n        pass\n"
        definition = testutils.create_module(project, "definition")
        definition.write(source)
        # These files mention only the class, not `__init__`.
        usage = "from definition import A\nA(1)\n"
        valid = testutils.create_module(project, "valid")
        valid.write(usage)
        skipped = testutils.create_module(project, "skipped")
        skipped.write(usage + "value = (\n")

        signature = ChangeSignature(project, definition, source.index("__init__"))
        changes = signature.get_changes([ArgumentRemover(1)])

        self.assertEqual({skipped}, changes.skipped_resources)
        self.assertEqual({definition, valid}, changes.get_changed_resources())
