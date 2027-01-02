"""Refactorings must not erase files with ignored syntax errors"""

import unittest

from rope.base import exceptions
from rope.contrib.generate import create_generate
from rope.refactor.importutils import ImportOrganizer
from rope.refactor.move import create_move
from rope.refactor.topackage import ModuleToPackage
from ropetest import testutils

BROKEN = "import os\nkeep = 1\nvalue = (\n"
HELPER = "def helper():\n    return 1\n"


class BrokenFilesTest(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.project = testutils.sample_project(ignore_syntax_errors=True)
        self.addCleanup(testutils.remove_project, self.project)
        self.broken = testutils.create_module(self.project, "broken")
        self.broken.write(BROKEN)

    def test_move_global_into_broken_module(self):
        source = testutils.create_module(self.project, "source")
        source.write(HELPER)
        mover = create_move(self.project, source, HELPER.index("helper"))

        with self.assertRaises(exceptions.ModuleSyntaxError):
            mover.get_changes(self.broken)

    def test_move_global_with_unrelated_broken_module(self):
        source = testutils.create_module(self.project, "source")
        source.write(HELPER)
        dest = testutils.create_module(self.project, "dest")
        mover = create_move(self.project, source, HELPER.index("helper"))

        self.project.do(mover.get_changes(dest))

        self.assertEqual(HELPER, dest.read())
        self.assertEqual(BROKEN, self.broken.read())

    def test_move_indented_global(self):
        only = "import sys\nif sys:\n    def helper():\n        return 1\n"
        dest = testutils.create_module(self.project, "dest")
        source = testutils.create_module(self.project, "source")
        for code in [only, only.replace("    def", "    y = 1\n    def")]:
            with self.subTest(code=code):
                source.write(code)
                mover = create_move(self.project, source, code.index("helper"))
                with self.assertRaises(exceptions.ModuleSyntaxError):
                    mover.get_changes(dest)

    def test_move_broken_module(self):
        pkg = testutils.create_package(self.project, "pkg")
        mover = create_move(self.project, self.broken)

        with self.assertRaises(exceptions.ModuleSyntaxError):
            mover.get_changes(pkg)

    def test_move_package_keeps_broken_submodule(self):
        pkg = testutils.create_package(self.project, "pkg")
        dest = testutils.create_package(self.project, "dest")
        testutils.create_module(self.project, "submodule", pkg).write(BROKEN)

        self.project.do(create_move(self.project, pkg).get_changes(dest))

        moved = self.project.get_resource("dest/pkg/submodule.py")
        self.assertEqual(BROKEN, moved.read())

    def test_import_commands_on_broken_module(self):
        organizer = ImportOrganizer(self.project)
        for command in [
            organizer.organize_imports,
            organizer.expand_star_imports,
            organizer.froms_to_imports,
            organizer.relatives_to_absolutes,
            organizer.handle_long_imports,
        ]:
            for offset in [None, 0]:
                with self.subTest(command=command.__name__, offset=offset):
                    with self.assertRaises(exceptions.ModuleSyntaxError):
                        command(self.broken, offset)

    def test_broken_module_to_package(self):
        with self.assertRaises(exceptions.ModuleSyntaxError):
            ModuleToPackage(self.project, self.broken).get_changes()

    def test_generate_from_broken_module(self):
        goal = testutils.create_module(self.project, "goal")
        for kind in ["function", "class", "variable", "module", "package"]:
            for goal_resource in [None, goal]:
                for offset in [0, BROKEN.index("keep")]:
                    with self.subTest(kind=kind, goal=goal_resource, offset=offset):
                        with self.assertRaises(exceptions.ModuleSyntaxError):
                            create_generate(
                                kind, self.project, self.broken, offset, goal_resource
                            ).get_changes()

    def test_generate_into_broken_goal_module(self):
        code = "new()\n"
        source = testutils.create_module(self.project, "source")
        source.write(code)
        for kind in ["class", "variable"]:
            with self.subTest(kind=kind):
                generator = create_generate(
                    kind, self.project, source, code.index("new"), self.broken
                )
                with self.assertRaises(exceptions.ModuleSyntaxError):
                    generator.get_changes()

    def test_generate_attribute_of_broken_module(self):
        code = "import broken\nbroken.new()\n"
        source = testutils.create_module(self.project, "source")
        source.write(code)
        for kind in ["function", "class", "variable"]:
            with self.subTest(kind=kind):
                generator = create_generate(
                    kind, self.project, source, code.index("new")
                )
                with self.assertRaises(exceptions.ModuleSyntaxError):
                    generator.get_changes()

    def test_generate_module_in_package_with_broken_init(self):
        code = "import pkg\npkg.new\n"
        pkg = testutils.create_package(self.project, "pkg")
        init = pkg.get_child("__init__.py")
        init.write(BROKEN)
        source = testutils.create_module(self.project, "source")
        source.write(code)
        generator = create_generate("module", self.project, source, code.index("new"))

        self.project.do(generator.get_changes())

        self.assertTrue(pkg.has_child("new.py"))
        self.assertEqual(BROKEN, init.read())
