import unittest
from textwrap import dedent

from rope.base.exceptions import RefactoringError
from rope.refactor.encapsulate_field import EncapsulateField
from ropetest import testutils


class EncapsulateFieldTest(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.project = testutils.sample_project()
        self.pycore = self.project.pycore
        self.mod = testutils.create_module(self.project, "mod")
        self.mod1 = testutils.create_module(self.project, "mod1")
        self.a_class = dedent("""\
            class A(object):
                def __init__(self):
                    self.attr = 1
        """)
        self.added_methods = (
            "\n"
            "    def get_attr(self):\n"
            "        return self.attr\n\n"
            "    def set_attr(self, value):\n"
            "        self.attr = value\n"
        )
        self.encapsulated = self.a_class + self.added_methods

    def tearDown(self):
        testutils.remove_project(self.project)
        super().tearDown()

    def _encapsulate(self, resource, offset, **args):
        changes = EncapsulateField(self.project, resource, offset).get_changes(**args)
        self.project.do(changes)

    def test_adding_getters_and_setters(self):
        code = self.a_class
        self.mod.write(code)
        self._encapsulate(self.mod, code.index("attr") + 1)
        self.assertEqual(self.encapsulated, self.mod.read())

    def test_changing_getters_in_other_modules(self):
        code = dedent("""\
            import mod
            a_var = mod.A()
            range(a_var.attr)
        """)
        self.mod1.write(code)
        self.mod.write(self.a_class)
        self._encapsulate(self.mod, self.mod.read().index("attr") + 1)
        expected = dedent("""\
            import mod
            a_var = mod.A()
            range(a_var.get_attr())
        """)
        self.assertEqual(expected, self.mod1.read())

    def test_changing_setters_in_other_modules(self):
        code = dedent("""\
            import mod
            a_var = mod.A()
            a_var.attr = 1
        """)
        self.mod1.write(code)
        self.mod.write(self.a_class)
        self._encapsulate(self.mod, self.mod.read().index("attr") + 1)
        expected = dedent("""\
            import mod
            a_var = mod.A()
            a_var.set_attr(1)
        """)
        self.assertEqual(expected, self.mod1.read())

    def test_changing_getters_in_setters(self):
        code = dedent("""\
            import mod
            a_var = mod.A()
            a_var.attr = 1 + a_var.attr
        """)
        self.mod1.write(code)
        self.mod.write(self.a_class)
        self._encapsulate(self.mod, self.mod.read().index("attr") + 1)
        expected = dedent("""\
            import mod
            a_var = mod.A()
            a_var.set_attr(1 + a_var.get_attr())
        """)
        self.assertEqual(expected, self.mod1.read())

    def test_appending_to_class_end(self):
        self.mod1.write(self.a_class + "a_var = A()\n")
        self._encapsulate(self.mod1, self.mod1.read().index("attr") + 1)
        self.assertEqual(self.encapsulated + "a_var = A()\n", self.mod1.read())

    def test_performing_in_other_modules(self):
        code = dedent("""\
            import mod
            a_var = mod.A()
            range(a_var.attr)
        """)
        self.mod1.write(code)
        self.mod.write(self.a_class)
        self._encapsulate(self.mod1, self.mod1.read().index("attr") + 1)
        self.assertEqual(self.encapsulated, self.mod.read())
        expected = dedent("""\
            import mod
            a_var = mod.A()
            range(a_var.get_attr())
        """)
        self.assertEqual(expected, self.mod1.read())

    def test_changing_main_module_occurrences(self):
        code = self.a_class + "a_var = A()\n" "a_var.attr = a_var.attr * 2\n"
        self.mod1.write(code)
        self._encapsulate(self.mod1, self.mod1.read().index("attr") + 1)
        expected = (
            self.encapsulated + "a_var = A()\n" "a_var.set_attr(a_var.get_attr() * 2)\n"
        )
        self.assertEqual(expected, self.mod1.read())

    def test_raising_exception_when_performed_on_non_attributes(self):
        self.mod1.write("attr = 10")
        with self.assertRaises(RefactoringError):
            self._encapsulate(self.mod1, self.mod1.read().index("attr") + 1)

    def test_raising_exception_on_tuple_assignments(self):
        cases = [
            (
                "first",
                dedent("""\
                    import mod
                    a_var = mod.A()
                    a_var.attr = 1
                    a_var.attr, b = 1, 2
                """),
            ),
            (
                "second",
                dedent("""\
                    import mod
                    a_var = mod.A()
                    a_var.attr = 1
                    b, a_var.attr = 1, 2
                """),
            ),
        ]
        for target_position, code in cases:
            with self.subTest(target_position=target_position):
                self.mod.write(self.a_class)
                self.mod1.write(code)
                with self.assertRaises(RefactoringError):
                    self._encapsulate(self.mod1, self.mod1.read().index("attr") + 1)

    def test_tuple_assignments_and_function_calls(self):
        code = dedent("""\
            import mod
            def func(a1=0, a2=0):
                pass
            a_var = mod.A()
            func(a_var.attr, a2=2)
        """)
        self.mod1.write(code)
        self.mod.write(self.a_class)
        self._encapsulate(self.mod, self.mod.read().index("attr") + 1)
        expected = dedent("""\
            import mod
            def func(a1=0, a2=0):
                pass
            a_var = mod.A()
            func(a_var.get_attr(), a2=2)
        """)
        self.assertEqual(expected, self.mod1.read())

    def test_tuple_assignments(self):
        code = dedent("""\
            import mod
            a_var = mod.A()
            a, b = a_var.attr, 1
        """)
        self.mod1.write(code)
        self.mod.write(self.a_class)
        self._encapsulate(self.mod, self.mod.read().index("attr") + 1)
        expected = dedent("""\
            import mod
            a_var = mod.A()
            a, b = a_var.get_attr(), 1
        """)
        self.assertEqual(expected, self.mod1.read())

    def test_changing_augmented_assignments(self):
        cases = [
            (
                "+=",
                "import mod\n" "a_var = mod.A()\n" "a_var.attr += 1\n",
                dedent("""\
                    import mod
                    a_var = mod.A()
                    a_var.set_attr(a_var.get_attr() + 1)
                """),
            ),
            (
                "<<=",
                dedent("""\
                    import mod
                    a_var = mod.A()
                    a_var.attr <<= 1
                """),
                dedent("""\
                    import mod
                    a_var = mod.A()
                    a_var.set_attr(a_var.get_attr() << 1)
                """),
            ),
        ]
        for operator, code, expected in cases:
            with self.subTest(operator=operator):
                self.mod1.write(code)
                self.mod.write(self.a_class)
                self._encapsulate(self.mod, self.mod.read().index("attr") + 1)
                self.assertEqual(expected, self.mod1.read())

    def _assert_usage_changed(self, code, expected):
        self.mod1.write(code)
        self.mod.write(self.a_class)
        self._encapsulate(self.mod, self.mod.read().index("attr") + 1)
        self.assertEqual(expected, self.mod1.read())

    def test_augmented_assignment_groups_value_only_if_needed(self):
        code = dedent("""\
            import mod
            a_var = mod.A()
            a_var.attr *= 1 + 2
            a_var.attr -= 1 - 2
            a_var.attr += 2 * 3
            a_var.attr *= (1 + 2)
            a_var.attr *= a_var.attr + 1
            a_var.attr += 1 if a_var.attr else 2
            a_var.attr = 1 if a_var.attr else 2
        """)
        expected = dedent("""\
            import mod
            a_var = mod.A()
            a_var.set_attr(a_var.get_attr() * (1 + 2))
            a_var.set_attr(a_var.get_attr() - (1 - 2))
            a_var.set_attr(a_var.get_attr() + 2 * 3)
            a_var.set_attr(a_var.get_attr() * (1 + 2))
            a_var.set_attr(a_var.get_attr() * (a_var.get_attr() + 1))
            a_var.set_attr(a_var.get_attr() + (1 if a_var.get_attr() else 2))
            a_var.set_attr(1 if a_var.get_attr() else 2)
        """)
        self._assert_usage_changed(code, expected)

    def test_augmented_assignment_keeps_trailing_comment(self):
        code = dedent("""\
            import mod
            a_var = mod.A()
            a_var.attr += 1  # one
            a_var.attr *= 1 + 2  # two # three
            a_var.attr += "# literal"
            a_var.attr += "# literal"  # comment
            a_var.attr *= (  # inner
                1 + 2
            ) + 3  # outer
        """)
        expected = dedent("""\
            import mod
            a_var = mod.A()
            a_var.set_attr(a_var.get_attr() + 1)  # one
            a_var.set_attr(a_var.get_attr() * (1 + 2))  # two # three
            a_var.set_attr(a_var.get_attr() + "# literal")
            a_var.set_attr(a_var.get_attr() + "# literal")  # comment
            a_var.set_attr(a_var.get_attr() * ((  # inner
                1 + 2
            ) + 3))  # outer
        """)
        self._assert_usage_changed(code, expected)

    def test_changing_occurrences_inside_the_class(self):
        new_class = (
            self.a_class + "\n" "    def a_func(self):\n" "        self.attr = 1\n"
        )
        self.mod.write(new_class)
        self._encapsulate(self.mod, self.mod.read().index("attr") + 1)
        expected = (
            self.a_class + "\n"
            "    def a_func(self):\n"
            "        self.set_attr(1)\n" + self.added_methods
        )
        self.assertEqual(expected, self.mod.read())

    def test_getter_and_setter_parameters(self):
        self.mod.write(self.a_class)
        self._encapsulate(
            self.mod,
            self.mod.read().index("attr") + 1,
            getter="getAttr",
            setter="setAttr",
        )
        new_methods = self.added_methods.replace("get_attr", "getAttr").replace(
            "set_attr", "setAttr"
        )
        expected = self.a_class + new_methods
        self.assertEqual(expected, self.mod.read())

    def test_using_resources_parameter(self):
        self.mod1.write("import mod\na = mod.A()\nvar = a.attr\n")
        self.mod.write(self.a_class)
        self._encapsulate(
            self.mod, self.mod.read().index("attr") + 1, resources=[self.mod]
        )
        self.assertEqual("import mod\na = mod.A()\nvar = a.attr\n", self.mod1.read())
        expected = self.a_class + self.added_methods
        self.assertEqual(expected, self.mod.read())
