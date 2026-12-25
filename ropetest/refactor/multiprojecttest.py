import unittest
from textwrap import dedent

from rope.refactor import move, multiproject, rename
from ropetest import testutils


class MultiProjectRefactoringTest(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.project1 = testutils.sample_project(foldername="testproject1")
        self.project2 = testutils.sample_project(foldername="testproject2")
        self.mod1 = self.project1.root.create_file("mod1.py")
        self.other = self.project1.root.create_file("other.py")
        self.mod2 = self.project2.root.create_file("mod2.py")

    def tearDown(self):
        testutils.remove_project(self.project1)
        testutils.remove_project(self.project2)
        super().tearDown()

    def test_trivial_rename(self):
        self.mod1.write("var = 1\n")
        refactoring = multiproject.MultiProjectRefactoring(rename.Rename, [])
        renamer = refactoring(self.project1, self.mod1, 1)
        multiproject.perform(renamer.get_all_changes("newvar"))
        self.assertEqual("newvar = 1\n", self.mod1.read())

    def test_rename(self):
        self.mod1.write("var = 1\n")
        self.mod2.write(dedent("""\
            import mod1
            myvar = mod1.var
        """))
        refactoring = multiproject.MultiProjectRefactoring(
            rename.Rename, [self.project2]
        )
        renamer = refactoring(self.project1, self.mod1, 1)
        multiproject.perform(renamer.get_all_changes("newvar"))
        self.assertEqual("newvar = 1\n", self.mod1.read())
        self.assertEqual(
            dedent("""\
                import mod1
                myvar = mod1.newvar
            """),
            self.mod2.read(),
        )

    def test_renaming_a_module_keeps_sibling_imports_valid(self):
        for resource_name in ("owner.py", "owner"):
            with self.subTest(resource_name=resource_name):
                name = f"pkg_{resource_name.partition('.')[2] or 'folder'}"
                package = testutils.create_package(self.project1, name)
                if resource_name.endswith(".py"):
                    resource = testutils.create_module(self.project1, "owner", package)
                else:
                    resource = testutils.create_package(
                        self.project1, "owner", package
                    ).get_child("__init__.py")
                self.project2.prefs.add("python_path", self.project1.address)
                self.mod2.write(f"from {name} import owner\nvalue = owner\n")
                renamer = multiproject.MultiProjectRefactoring(
                    rename.Rename, [self.project2]
                )(self.project1, resource)
                multiproject.perform(renamer.get_all_changes("meaningful"))
                self.assertFalse(package.has_child(resource_name))
                self.assertTrue(
                    package.has_child(resource_name.replace("owner", "meaningful"))
                )
                self.assertEqual(
                    f"from {name} import meaningful\nvalue = meaningful\n",
                    self.mod2.read(),
                )

    def test_move(self):
        self.mod1.write(dedent("""\
            def a_func():
                pass
        """))
        self.mod2.write(dedent("""\
            import mod1
            myvar = mod1.a_func()
        """))
        refactoring = multiproject.MultiProjectRefactoring(
            move.create_move, [self.project2]
        )
        renamer = refactoring(self.project1, self.mod1, self.mod1.read().index("_func"))
        multiproject.perform(renamer.get_all_changes(self.other))
        self.assertEqual("", self.mod1.read())
        self.assertEqual(
            dedent("""\
                def a_func():
                    pass
            """),
            self.other.read(),
        )
        self.assertEqual(
            dedent("""\
                import other
                myvar = other.a_func()
            """),
            self.mod2.read(),
        )

    def _rename_mod1_from_its_import_in_mod2(self, source):
        self.project2.get_prefs().add("python_path", self.project1.address)
        self.mod2.write(source)
        refactoring = multiproject.MultiProjectRefactoring(
            rename.Rename, [self.project1]
        )
        renamer = refactoring(self.project2, self.mod2, source.index("mod1"))
        multiproject.perform(renamer.get_all_changes("newmod"))
        self.assertEqual(source.replace("mod1", "newmod"), self.mod2.read())
        self.assertTrue(self.project1.root.has_child("newmod.py"))
        self.assertFalse(self.project1.root.has_child("mod1.py"))

    def test_rename_of_a_module_from_its_import_in_another_project(self):
        self._rename_mod1_from_its_import_in_mod2(
            "import mod1\nfrom mod1 import var\nprint(mod1.var)\n"
        )

    def test_rename_of_a_module_from_its_alias_in_another_project(self):
        self._rename_mod1_from_its_import_in_mod2(
            "try:\n    import mod1 as m\nexcept ImportError:\n    m = None\n"
        )

    def test_rename_from_the_project_not_containing_the_change(self):
        self.project2.get_prefs().add("python_path", self.project1.address)
        self.mod1.write("var = 1\n")
        self.mod2.write(dedent("""\
            import mod1
            myvar = mod1.var
        """))
        refactoring = multiproject.MultiProjectRefactoring(
            rename.Rename, [self.project1]
        )
        renamer = refactoring(self.project2, self.mod2, self.mod2.read().rindex("var"))
        multiproject.perform(renamer.get_all_changes("newvar"))
        self.assertEqual(
            dedent("""\
                newvar = 1
            """),
            self.mod1.read(),
        )
        self.assertEqual(
            dedent("""\
                import mod1
                myvar = mod1.newvar
            """),
            self.mod2.read(),
        )
