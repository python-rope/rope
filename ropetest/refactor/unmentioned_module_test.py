"""A module that cannot hold the name is never analyzed by a refactoring.

A module with a syntax error makes the analysis visible: Rope raises
`ModuleSyntaxError` as soon as it builds the module.
"""

import unittest
from textwrap import dedent

from rope.base import exceptions
from rope.refactor.move import create_move
from rope.refactor.rename import Rename
from ropetest import testutils


class UnmentionedModuleTest(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.project = testutils.sample_project()
        self.pkg = testutils.create_package(self.project, "pkg")
        self.origin = testutils.create_module(self.project, "origin", self.pkg)
        self.origin.write("class Target:\n    pass\n")
        self.user = testutils.create_module(self.project, "user")

    def tearDown(self):
        testutils.remove_project(self.project)
        super().tearDown()

    def _broken(self, text):
        testutils.create_module(self.project, "broken").write(text)

    def _rename_target(self):
        changes = Rename(
            self.project, self.origin, self.origin.read().index("Target")
        ).get_changes("Renamed")
        self.project.do(changes)

    def test_rename_skips_a_module_without_the_name(self):
        self.user.write("from pkg.origin import Target\n")
        self._broken('pattern = "\\n"\ndef (:\n')
        self._rename_target()
        self.assertEqual("from pkg.origin import Renamed\n", self.user.read())

    def test_rename_still_analyzes_a_module_with_the_name(self):
        self._broken("def (:  # Target\n")
        with self.assertRaises(exceptions.ModuleSyntaxError):
            self._rename_target()

    def test_module_move_skips_a_module_without_the_name(self):
        testutils.create_package(self.project, "dest")
        self.user.write("import pkg.origin\nprint(pkg.origin.Target)\n")
        self._broken('pattern = "\\n"\ndef (:\n')
        mover = create_move(self.project, self.origin)
        self.project.do(mover.get_changes(self.project.get_resource("dest")))
        self.assertEqual("import dest.origin\nprint(dest.origin.Target)\n", self.user.read())

    def test_a_call_with_unrelated_text_is_not_resolved(self):
        self.user.write(
            dedent("""\
                import broken
                from pkg.origin import Target
                broken.run("unrelated text")
            """)
        )
        self._broken("def (:\n")
        self._rename_target()
        self.assertIn("import Renamed", self.user.read())

    def test_escaped_names_in_annotations_are_renamed(self):
        for spelling in (r"\x54arget", r"\u0054arget", r"\124arget", "Tar\\\nget"):
            with self.subTest(spelling=spelling):
                self.origin.write("class Target:\n    pass\n")
                self.user.write(
                    f'import pkg.origin as o\nvalue: "o.{spelling}" = None\n'
                )
                self._rename_target()
                self.assertIn("o.Renamed", self.user.read())

    def test_names_joined_from_adjacent_literals_are_renamed(self):
        for literals in (
            '"o.Tar" "get"',
            '"o.Ta" "r" "get"',
            '"o.Tar" r"get"',
            '"o.Tar" \\\n    "get"',
            r'"o.\x54ar" "get"',
        ):
            with self.subTest(literals=literals):
                self.origin.write("class Target:\n    pass\n")
                self.user.write(f"import pkg.origin as o\nvalue: {literals} = None\n")
                self._rename_target()
                self.assertIn("o.Renamed", self.user.read())

    def test_a_joined_name_without_an_exact_place_is_refused(self):
        for literals in (
            '"o.Tar"\'get\'',
            '(\n    "o.Tar"  # it\'s the first half\n    "get"\n)',
        ):
            with self.subTest(literals=literals):
                self.user.write(f"import pkg.origin as o\nvalue: {literals} = None\n")
                with self.assertRaises(exceptions.RefactoringError):
                    self._rename_target()
