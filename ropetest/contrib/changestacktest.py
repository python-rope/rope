import unittest

import rope.base.change
import rope.base.history
import rope.contrib.changestack
from rope.base import exceptions
from rope.refactor.rename import Rename
from ropetest import testutils


class ChangeStackTest(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.project = testutils.sample_project()

    def tearDown(self):
        testutils.remove_project(self.project)
        super().tearDown()

    def test_failed_push_preserves_earlier_history(self):
        myfile = self.project.root.create_file("myfile.txt")
        myfile.write("original")
        previous = self.project.history.tobe_undone
        stack = rope.contrib.changestack.ChangeStack(self.project)
        edit = rope.base.change.ChangeContents(myfile, "preview")
        stack.push(edit)
        with self.assertRaises(exceptions.RopeError):
            stack.push(rope.base.change.CreateResource(myfile))

        stack.pop_all()
        self.assertEqual("original", myfile.read())
        self.assertIs(previous, self.project.history.tobe_undone)
        self.assertEqual([edit], stack.merged().changes)

    def test_empty_change_set_preserves_earlier_history(self):
        myfile = self.project.root.create_file("myfile.txt")
        myfile.write("original")
        previous = self.project.history.tobe_undone
        stack = rope.contrib.changestack.ChangeStack(self.project)
        stack.push(rope.base.change.ChangeContents(myfile, "preview"))
        stack.push(rope.base.change.ChangeSet("no edits"))

        stack.pop_all()
        self.assertEqual("original", myfile.read())
        self.assertIs(previous, self.project.history.tobe_undone)

    def test_ignored_file_is_restored_and_included_in_merged_changes(self):
        self.project.set("ignored_resources", ["ignored.txt"])
        myfile = self.project.root.create_file("ignored.txt")
        myfile.write("original")
        stack = rope.contrib.changestack.ChangeStack(self.project)
        stack.push(rope.base.change.ChangeContents(myfile, "preview"))

        stack.pop_all()
        self.assertEqual("original", myfile.read())
        self.project.do(stack.merged())
        self.assertEqual("preview", myfile.read())

    def test_preview_longer_than_history_preserves_the_previous_edit(self):
        self.project.set("max_history_items", 1)
        myfile = self.project.root.create_file("myfile.txt")
        myfile.write("original")
        previous = self.project.history.tobe_undone
        stack = rope.contrib.changestack.ChangeStack(self.project)
        stack.push(rope.base.change.ChangeContents(myfile, "first"))
        stack.push(rope.base.change.ChangeContents(myfile, "second"))

        stack.pop_all()
        self.assertEqual("original", myfile.read())
        self.assertIs(previous, self.project.history.tobe_undone)

    def test_popping_again_does_not_revert_a_redone_edit(self):
        myfile = self.project.root.create_file("myfile.txt")
        myfile.write("original")
        myfile.write("later")
        self.project.history.undo()
        stack = rope.contrib.changestack.ChangeStack(self.project)
        stack.push(rope.base.change.ChangeContents(myfile, "preview"))
        stack.pop_all()

        self.project.history.redo()
        stack.pop_all()
        self.assertEqual("later", myfile.read())

    def test_merged_changes_keep_skipped_resources(self):
        self.project.set("ignore_syntax_errors", True)
        definition = testutils.create_module(self.project, "definition")
        definition.write("first = 1\nsecond = 2\n")
        skipped1 = testutils.create_module(self.project, "skipped1")
        skipped1.write("from definition import first\nvalue = (\n")
        skipped2 = testutils.create_module(self.project, "skipped2")
        skipped2.write("from definition import second\nvalue = (\n")
        stack = rope.contrib.changestack.ChangeStack(self.project)
        for name in ("first", "second"):
            offset = definition.read().index(name)
            stack.push(
                Rename(self.project, definition, offset).get_changes(f"new_{name}")
            )
        # A change that is not a `ChangeSet` has no skipped resources.
        stack.push(rope.base.change.ChangeContents(definition, "last = 3\n"))

        stack.pop_all()
        self.assertEqual({skipped1, skipped2}, stack.merged().skipped_resources)

    def test_change_stack(self):
        myfile = self.project.root.create_file("myfile.txt")
        myfile.write("1")
        stack = rope.contrib.changestack.ChangeStack(self.project)
        stack.push(rope.base.change.ChangeContents(myfile, "2"))
        self.assertEqual("2", myfile.read())
        stack.push(rope.base.change.ChangeContents(myfile, "3"))
        self.assertEqual("3", myfile.read())
        stack.pop_all()
        self.assertEqual("1", myfile.read())
        changes = stack.merged()
        self.project.do(changes)
        self.assertEqual("3", myfile.read())
