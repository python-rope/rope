import ast
import unittest
from textwrap import dedent
from unittest.mock import patch

import rope.base.exceptions
from rope.refactor import inline
from ropetest import testutils


class AssignmentAnalysisTest(unittest.TestCase):
    def test_outer_scope_includes_defaults_decorators_and_class_bases(self):
        code = dedent("""\
            @(decorator := decorate)
            def inner(arg=(default := 1), *, other):
                not_local = 1
            fn = lambda a=(initial := 2): (hidden := a)
            class Child((base := Parent), metaclass=(meta := Meta)):
                member = 3
        """)
        names, walruses = inline._assigned_names_in_body(ast.parse(code))
        self.assertEqual({"inner", "fn", "Child"}, names)
        self.assertEqual({"decorator", "default", "initial", "base", "meta"}, walruses)

    def test_incomplete_argument_does_not_abort_name_collection(self):
        self.assertEqual(set(), inline._referenced_names("call("))

    def test_local_bindings_and_comprehension_scope(self):
        code = dedent("""\
            import os.path
            from sys import path as paths
            try:
                [last := i for i in values]
                [(lambda: (hidden := i))() for i in values]
            except ValueError as error:
                del old
            match data:
                case {"key": item, **rest}:
                    count += 1
        """)
        names, walruses = inline._assigned_names_in_body(ast.parse(code))
        self.assertEqual(
            {"os", "paths", "error", "old", "item", "rest", "count"}, names
        )
        self.assertEqual({"last"}, walruses)


class InlineTest(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.project = testutils.sample_project()
        self.pycore = self.project.pycore
        self.mod = testutils.create_module(self.project, "mod")
        self.mod2 = testutils.create_module(self.project, "mod2")

    def tearDown(self):
        testutils.remove_project(self.project)
        super().tearDown()

    def _inline(self, code, offset, **kwds):
        self.mod.write(code)
        self._inline2(self.mod, offset, **kwds)
        return self.mod.read()

    def _inline2(self, resource, offset, **kwds):
        inliner = inline.create_inline(self.project, resource, offset)
        changes = inliner.get_changes(**kwds)
        self.project.do(changes)
        return self.mod.read()

    def test_simple_case(self):
        code = dedent("""\
            a_var = 10
            another_var = a_var
        """)
        refactored = self._inline(code, code.index("a_var") + 1)
        self.assertEqual("another_var = 10\n", refactored)

    def test_refuses_abstract_method_inlining(self):
        for import_line, decorator in [
            ("from abc import abstractmethod", "abstractmethod"),
            ("import abc", "abc.abstractmethod"),
            ("from abc import abstractmethod as abstract", "abstract"),
        ]:
            with self.subTest(decorator=decorator):
                code = (
                    import_line + "\nclass Base:\n"
                    "    @" + decorator + "\n"
                    "    def method(self):\n        return 1\n"
                    "Base().method()\n"
                )
                for offset in [code.index("def method") + 5, code.rindex("method")]:
                    self.mod.write(code)
                    with self.assertRaisesRegex(
                        rope.base.exceptions.RefactoringError, "abstract method"
                    ):
                        inline.create_inline(self.project, self.mod, offset)
                    self.assertEqual(self.mod.read(), code)

    def test_same_named_custom_decorator_is_not_abstract(self):
        code = dedent("""\
            def abstractmethod(func):
                return func
            class Base:
                @abstractmethod
                def method(self):
                    return 1
            result = Base().method()
        """)
        refactored = self._inline(code, code.index("def method") + 5)
        self.assertIn("result = 1", refactored)

    def test_empty_case(self):
        code = "a_var = 10\n"
        refactored = self._inline(code, code.index("a_var") + 1)
        self.assertEqual("", refactored)

    @testutils.only_for_versions_higher("3.12")
    def test_inlining_type_alias_is_refused(self):
        code = dedent("""\
            type an_alias = int
            value = an_alias.__value__
        """)
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self._inline(code, code.index("an_alias") + 1)

    @testutils.only_for_versions_higher("3.12")
    def test_inlining_lazily_evaluated_type_alias_is_refused(self):
        code = dedent("""\
            type an_alias = Later
            def a_func(param: an_alias):
                pass
            class Later:
                pass
        """)
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self._inline(code, code.index("an_alias") + 1)

    @testutils.only_for_versions_higher("3.12")
    def test_inlining_generic_type_alias(self):
        code = dedent("""\
            type an_alias[T] = list[T]
            def a_func(param: an_alias[int]):
                pass
        """)
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self._inline(code, code.index("an_alias") + 1)

    def test_long_definition(self):
        code = dedent("""\
            a_var = 10 + (10 + 10)
            another_var = a_var
        """)
        refactored = self._inline(code, code.index("a_var") + 1)
        self.assertEqual("another_var = 10 + (10 + 10)\n", refactored)

    def test_explicit_continuation(self):
        code = dedent("""\
            a_var = (10 +
             10)
            another_var = a_var
        """)
        refactored = self._inline(code, code.index("a_var") + 1)
        self.assertEqual(
            dedent("""\
                another_var = (10 +
                 10)
            """),
            refactored,
        )

    def test_implicit_continuation(self):
        code = dedent("""\
            a_var = 10 +\\
                   10
            another_var = a_var
        """)
        refactored = self._inline(code, code.index("a_var") + 1)
        self.assertEqual(
            dedent("""\
                another_var = 10 +\\
                       10
            """),
            refactored,
        )

    def test_inlining_at_the_end_of_input(self):
        code = dedent("""\
            a = 1
            b = a""")
        refactored = self._inline(code, code.index("a") + 1)
        self.assertEqual("b = 1", refactored)

    def test_on_classes(self):
        code = dedent("""\
            class AClass(object):
                pass
        """)
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self._inline(code, code.index("AClass") + 1)

    def test_multiple_assignments(self):
        code = dedent("""\
            a_var = 10
            a_var = 20
        """)
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self._inline(code, code.index("a_var") + 1)

    def test_tuple_assignments(self):
        code = "a_var, another_var = (20, 30)\n"
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self._inline(code, code.index("a_var") + 1)

    def test_on_unknown_vars(self):
        code = "a_var = another_var\n"
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self._inline(code, code.index("another_var") + 1)

    def test_attribute_inlining(self):
        code = dedent("""\
            class A(object):
                def __init__(self):
                    self.an_attr = 3
                    range(self.an_attr)
        """)
        refactored = self._inline(code, code.index("an_attr") + 1)
        expected = dedent("""\
            class A(object):
                def __init__(self):
                    range(3)
        """)
        self.assertEqual(expected, refactored)

    def test_attribute_inlining2(self):
        code = dedent("""\
            class A(object):
                def __init__(self):
                    self.an_attr = 3
                    range(self.an_attr)
            a = A()
            range(a.an_attr)""")
        refactored = self._inline(code, code.index("an_attr") + 1)
        expected = dedent("""\
            class A(object):
                def __init__(self):
                    range(3)
            a = A()
            range(3)""")
        self.assertEqual(expected, refactored)

    def test_a_function_with_no_occurrence(self):
        self.mod.write(dedent("""\
            def a_func():
                pass
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual("", self.mod.read())

    def test_a_function_with_no_occurrence2(self):
        self.mod.write(dedent("""\
            a_var = 10
            def a_func():
                pass
            print(a_var)
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                a_var = 10
                print(a_var)
            """),
            self.mod.read(),
        )

    def test_replacing_calls_with_function_definition_in_other_modules(self):
        self.mod.write(dedent("""\
            def a_func():
                print(1)
        """))
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(dedent("""\
            import mod
            mod.a_func()
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                import mod
                print(1)
            """),
            mod1.read(),
        )

    def test_replacing_calls_with_function_definition_in_other_modules2(self):
        self.mod.write(dedent("""\
            def a_func():
                print(1)
        """))
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(dedent("""\
            import mod
            if True:
                mod.a_func()
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                import mod
                if True:
                    print(1)
            """),
            mod1.read(),
        )

    def test_replacing_calls_with_method_definition_in_other_modules(self):
        self.mod.write(dedent("""\
            class A(object):
                var = 10
                def a_func(self):
                    print(1)
        """))
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(dedent("""\
            import mod
            mod.A().a_func()
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                import mod
                print(1)
            """),
            mod1.read(),
        )
        self.assertEqual(
            dedent("""\
                class A(object):
                    var = 10
            """),
            self.mod.read(),
        )

    def test_replacing_calls_with_function_definition_in_defining_module(self):
        self.mod.write(dedent("""\
            def a_func():
                print(1)
            a_func()
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual("print(1)\n", self.mod.read())

    def test_replac_calls_with_function_definition_in_defining_module2(self):
        self.mod.write(dedent("""\
            def a_func():
                for i in range(10):
                    print(1)
            a_func()
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                for i in range(10):
                    print(1)
            """),
            self.mod.read(),
        )

    def test_replacing_calls_with_method_definition_in_defining_modules(self):
        self.mod.write(dedent("""\
            class A(object):
                var = 10
                def a_func(self):
                    print(1)
            A().a_func()"""))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                class A(object):
                    var = 10
                print(1)
            """),
            self.mod.read(),
        )

    def test_inline_method_preserves_caller_self_in_argument(self):
        code = dedent("""\
            class Parser:
                def parse(self, text):
                    return text.upper()

            class Request:
                def __init__(self):
                    self.parser = Parser()
                    self.text = "caller text"

                def run(self):
                    return self.parser.parse(self.text)
        """)
        refactored = self._inline(code, code.index("def parse") + 4)

        self.assertIn("return self.text.upper()", refactored)

    def test_inline_preserves_swapped_caller_arguments(self):
        code = dedent("""\
            def subtract(left, right):
                return left - right

            def caller(left, right):
                return subtract(right, left)
        """)
        refactored = self._inline(code, code.index("def subtract") + 4)

        self.assertIn("return right - left", refactored)

    def test_parameters_with_the_same_name_as_passed(self):
        self.mod.write(dedent("""\
            def a_func(var):
                print(var)
            var = 1
            a_func(var)
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                var = 1
                print(var)
            """),
            self.mod.read(),
        )

    def test_parameters_with_the_same_name_as_passed2(self):
        self.mod.write(dedent("""\
            def a_func(var):
                print(var)
            var = 1
            a_func(var=var)
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                var = 1
                print(var)
            """),
            self.mod.read(),
        )

    def test_simple_parameters_renaming(self):
        self.mod.write(dedent("""\
            def a_func(param):
                print(param)
            var = 1
            a_func(var)
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                var = 1
                print(var)
            """),
            self.mod.read(),
        )

    def test_simple_parameters_renaming_for_multiple_params(self):
        self.mod.write(dedent("""\
            def a_func(param1, param2):
                p = param1 + param2
            var1 = 1
            var2 = 1
            a_func(var1, var2)
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                var1 = 1
                var2 = 1
                p = var1 + var2
            """),
            self.mod.read(),
        )

    def test_parameters_renaming_for_passed_constants(self):
        self.mod.write(dedent("""\
            def a_func(param):
                print(param)
            a_func(1)
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual("print(1)\n", self.mod.read())

    def test_parameters_used_as_subscript_assignment_indices(self):
        code = dedent("""\
            registry = {}
            def get_registry():
                return registry
            def register(name, value):
                get_registry()[name] = value
            register("cache", 42)
        """)
        refactored = self._inline(code, code.index("register") + 1)
        self.assertEqual(
            dedent("""\
                registry = {}
                def get_registry():
                    return registry
                get_registry()["cache"] = 42
            """),
            refactored,
        )

    def test_parameters_renaming_for_passed_statements(self):
        self.mod.write(dedent("""\
            def a_func(param):
                print(param)
            a_func((1 + 2) / 3)
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                print((1 + 2) / 3)
            """),
            self.mod.read(),
        )

    def test_simple_parameters_renam_for_multiple_params_using_keywords(self):
        self.mod.write(dedent("""\
            def a_func(param1, param2):
                p = param1 + param2
            var1 = 1
            var2 = 1
            a_func(param2=var1, param1=var2)
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                var1 = 1
                var2 = 1
                p = var2 + var1
            """),
            self.mod.read(),
        )

    def test_simple_params_renam_for_multi_params_using_mixed_keywords(self):
        self.mod.write(dedent("""\
            def a_func(param1, param2):
                p = param1 + param2
            var1 = 1
            var2 = 1
            a_func(var2, param2=var1)
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                var1 = 1
                var2 = 1
                p = var2 + var1
            """),
            self.mod.read(),
        )

    def test_simple_putting_in_default_arguments(self):
        self.mod.write(dedent("""\
            def a_func(param=None):
                print(param)
            a_func()
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual("print(None)\n", self.mod.read())

    def test_overriding_default_arguments(self):
        self.mod.write(dedent("""\
            def a_func(param1=1, param2=2):
                print(param1, param2)
            a_func(param2=3)
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual("print(1, 3)\n", self.mod.read())

    def test_arguments_containing_comparisons(self):
        self.mod.write(dedent("""\
            def a_func(param1, param2, param3):
                param2.name
            a_func(2 <= 1, item, True)
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual("item.name\n", self.mod.read())

    def test_badly_formatted_text(self):
        self.mod.write(dedent("""\
            def a_func  (  param1 =  1 ,param2 = 2 )  :
                print(param1, param2)
            a_func  ( param2
                = 3 )
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual("print(1, 3)\n", self.mod.read())

    def test_passing_first_arguments_for_methods(self):
        a_class = dedent("""\
            class A(object):
                def __init__(self):
                    self.var = 1
                    self.a_func(self.var)
                def a_func(self, param):
                    print(param)
        """)
        self.mod.write(a_class)
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        expected = dedent("""\
            class A(object):
                def __init__(self):
                    self.var = 1
                    print(self.var)
        """)
        self.assertEqual(expected, self.mod.read())

    def test_passing_first_arguments_for_methods2(self):
        a_class = dedent("""\
            class A(object):
                def __init__(self):
                    self.var = 1
                def a_func(self, param):
                    print(param, self.var)
            an_a = A()
            an_a.a_func(1)
        """)
        self.mod.write(a_class)
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        expected = dedent("""\
            class A(object):
                def __init__(self):
                    self.var = 1
            an_a = A()
            print(1, an_a.var)
        """)
        self.assertEqual(expected, self.mod.read())

    def test_passing_first_arguments_for_methods3(self):
        a_class = dedent("""\
            class A(object):
                def __init__(self):
                    self.var = 1
                def a_func(self, param):
                    print(param, self.var)
            an_a = A()
            A.a_func(an_a, 1)
        """)
        self.mod.write(a_class)
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        expected = dedent("""\
            class A(object):
                def __init__(self):
                    self.var = 1
            an_a = A()
            print(1, an_a.var)
        """)
        self.assertEqual(expected, self.mod.read())

    def test_inlining_staticmethods(self):
        a_class = dedent("""\
            class A(object):
                @staticmethod
                def a_func(param):
                    print(param)
            A.a_func(1)
        """)
        self.mod.write(a_class)
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        expected = dedent("""\
            class A(object):
                pass
            print(1)
        """)
        self.assertEqual(expected, self.mod.read())

    def test_static_methods2(self):
        a_class = dedent("""\
            class A(object):
                var = 10
                @staticmethod
                def a_func(param):
                    print(param)
            an_a = A()
            an_a.a_func(1)
            A.a_func(2)
        """)
        self.mod.write(a_class)
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        expected = dedent("""\
            class A(object):
                var = 10
            an_a = A()
            print(1)
            print(2)
        """)
        self.assertEqual(expected, self.mod.read())

    def test_inlining_classmethods(self):
        a_class = dedent("""\
            class A(object):
                @classmethod
                def a_func(cls, param):
                    print(param)
            A.a_func(1)
        """)
        self.mod.write(a_class)
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        expected = dedent("""\
            class A(object):
                pass
            print(1)
        """)
        self.assertEqual(expected, self.mod.read())

    def test_inlining_classmethods2(self):
        a_class = dedent("""\
            class A(object):
                @classmethod
                def a_func(cls, param):
                    return cls
            print(A.a_func(1))
        """)
        self.mod.write(a_class)
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        expected = dedent("""\
            class A(object):
                pass
            print(A)
        """)
        self.assertEqual(expected, self.mod.read())

    def test_simple_return_values_and_inlining_functions(self):
        self.mod.write(dedent("""\
            def a_func():
                return 1
            a = a_func()
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual("a = 1\n", self.mod.read())

    def test_simple_return_values_and_inlining_lonely_functions(self):
        self.mod.write(dedent("""\
            def a_func():
                return 1
            a_func()
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual("1\n", self.mod.read())

    def test_inlining_bare_return_in_generator_expression(self):
        code = dedent("""\
            class Tokenizer:
                def tokens(self):
                    return

                def items(self):
                    return (item for item in self.tokens())
        """)
        refactored = self._inline(code, code.index("tokens"))
        self.assertEqual(
            dedent("""\
                class Tokenizer:
                    def items(self):
                        return (item for item in None)
            """),
            refactored,
        )

    def test_inlining_bare_return_preserves_list_element(self):
        expected = dedent("""\
            print("called")
            results = [None]
        """)
        with_comment = dedent("""\
            print("called")
            # no match
            results = [None]
        """)
        for ending, result in (
            ("", expected),
            (";", expected),
            ("  # no match", with_comment),
            (";  # no match", with_comment),
        ):
            with self.subTest(ending=ending):
                code = dedent(f"""\
                    def lookup():
                        print("called")
                        return{ending}
                    results = [lookup()]
                """)
                refactored = self._inline(code, code.index("lookup"))
                self.assertEqual(result, refactored)

    def test_empty_returns_and_inlining_lonely_functions(self):
        self.mod.write(dedent("""\
            def a_func():
                if True:
                    return
            a_func()
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                if True:
                    pass
            """),
            self.mod.read(),
        )

    def test_multiple_returns(self):
        self.mod.write(dedent("""\
            def less_than_five(var):
                if var < 5:
                    return True
                return False
            a = less_than_five(2)
        """))
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self._inline2(self.mod, self.mod.read().index("less") + 1)

    def test_multiple_returns_and_not_using_the_value(self):
        self.mod.write(dedent("""\
            def less_than_five(var):
                if var < 5:
                    return True
                return False
            less_than_five(2)
        """))
        self._inline2(self.mod, self.mod.read().index("less") + 1)
        self.assertEqual(
            dedent("""\
                if 2 < 5:
                    True
                False
            """),
            self.mod.read(),
        )

    def test_raising_exception_for_list_arguments(self):
        self.mod.write(dedent("""\
            def a_func(*args):
                print(args)
            a_func(1)
        """))
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self._inline2(self.mod, self.mod.read().index("a_func") + 1)

    def test_raising_exception_for_list_arguments_after_defaults(self):
        self.mod.write(dedent("""\
            def a_func(param=1, *args):
                print(param, args)
            a_func()
        """))
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self._inline2(self.mod, self.mod.read().index("a_func") + 1)

    def test_raising_exception_for_list_keywods(self):
        self.mod.write(dedent("""\
            def a_func(**kwds):
                print(kwds)
            a_func(n=1)
        """))
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self._inline2(self.mod, self.mod.read().index("a_func") + 1)

    def test_inline_call_with_keyword_unpacking(self):
        code = dedent("""\
            def target(first, second):
                return first + second

            def caller(arguments):
                return target(1, **arguments[0])
        """)
        with self.assertRaisesRegex(
            rope.base.exceptions.RefactoringError, "keyword unpacking"
        ):
            self._inline(code, code.index("target"))
        self.assertEqual(self.mod.read(), code)

    def test_inline_keyword_argument_with_nested_unpacking(self):
        code = dedent("""\
            def target(value):
                return value
            result = target(value={**options})
        """)
        refactored = self._inline(code, code.index("target"))
        self.assertEqual("result = {**options}\n", refactored)

    def test_function_parameters_and_returns_in_other_functions(self):
        code = dedent("""\
            def a_func(param1, param2):
                return param1 + param2
            range(a_func(20, param2=abs(10)))
        """)
        self.mod.write(code)
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual("range(20 + abs(10))\n", self.mod.read())

    def test_inline_call_with_positional_unpacking(self):
        for args in ["*args", "1, *args", "*args, 2", "*args, second=2"]:
            with self.subTest(args=args):
                code = dedent(f"""\
                    def target(first, second):
                        return first + second

                    def caller(args):
                        return target({args})
                """)
                with self.assertRaisesRegex(
                    rope.base.exceptions.RefactoringError, "argument unpacking"
                ):
                    self._inline(code, code.index("target"))
                self.assertEqual(self.mod.read(), code)

    def test_inline_argument_with_nested_unpacking(self):
        code = dedent("""\
            def target(value):
                return value
            result = target([*options])
        """)
        refactored = self._inline(code, code.index("target"))
        self.assertEqual("result = [*options]\n", refactored)

    def test_function_references_other_than_call(self):
        self.mod.write(dedent("""\
            def a_func(param):
                print(param)
            f = a_func
        """))
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self._inline2(self.mod, self.mod.read().index("a_func") + 1)

    def test_function_referencing_itself(self):
        self.mod.write(dedent("""\
            def a_func(var):
                func = a_func
        """))
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self._inline2(self.mod, self.mod.read().index("a_func") + 1)

    def test_recursive_functions(self):
        self.mod.write(dedent("""\
            def a_func(var):
                a_func(var)
        """))
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self._inline2(self.mod, self.mod.read().index("a_func") + 1)

    # TODO: inlining on function parameters
    def xxx_test_inlining_function_default_parameters(self):
        self.mod.write(dedent("""\
            def a_func(p1=1):
                pass
            a_func()
        """))
        self._inline2(self.mod, self.mod.read().index("p1") + 1)
        self.assertEqual(
            dedent("""\
                def a_func(p1=1):
                    pass
                a_func()
            """),
            self.mod.read(),
        )

    def test_simple_inlining_after_extra_indented_lines(self):
        self.mod.write(dedent("""\
            def a_func():
                for i in range(10):
                    pass
            if True:
                pass
            a_func()
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                if True:
                    pass
                for i in range(10):
                    pass
            """),
            self.mod.read(),
        )

    def test_inlining_a_function_with_pydoc(self):
        self.mod.write(dedent('''\
            def a_func():
                """docs"""
                a = 1
            a_func()'''))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual("a = 1\n", self.mod.read())

    def test_inlining_methods(self):
        self.mod.write(dedent("""\
            class A(object):
                name = 'hey'
                def get_name(self):
                    return self.name
            a = A()
            name = a.get_name()
        """))
        self._inline2(self.mod, self.mod.read().rindex("get_name") + 1)
        self.assertEqual(
            dedent("""\
                class A(object):
                    name = 'hey'
                a = A()
                name = a.name
            """),
            self.mod.read(),
        )

    def test_inlining_method_keeps_keyword_names_on_name_conflict(self):
        # Issue #757: when the host scope has a name that is also used
        # in the inlined body (here ``self``), all names in the body get
        # a unique prefix; keyword argument names must not be renamed.
        self.mod.write(dedent("""\
            class Word(str):
                def translate_to(self, source, from_lang='auto', to_lang='en'):
                    pass
                def translate(self, from_lang='auto', to='en'):
                    return self.translate_to('string', from_lang=from_lang, to_lang=to)
        """))
        self.mod2.write(dedent("""\
            import mod
            class WordTest(object):
                def test_translate(self):
                    return mod.Word('cat').translate(to='es')
        """))
        self._inline2(self.mod, self.mod.read().index("translate(") + 1)
        self.assertEqual(
            dedent("""\
                import mod
                class WordTest(object):
                    def test_translate(self):
                        return mod.Word('cat').translate_to('string', from_lang='auto', to_lang='es')
            """),
            self.mod2.read(),
        )

    def test_inlining_function_keeps_keyword_names_on_name_conflict(self):
        self.mod.write(dedent("""\
            def target(lang=None):
                return lang
            def a_func(lang):
                return target(lang=lang)
            def host(lang):
                return a_func('en')
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                def target(lang=None):
                    return lang
                def host(lang):
                    return target(lang='en')
            """),
            self.mod.read(),
        )

    def test_inlining_overridden_builtin_method(self):
        for init_args in ("", '["seed"]'):
            code = dedent(f"""\
                class Word(str):
                    pass
                class WordList(list):
                    def append(self, obj):
                        super().append(Word(obj))
                    def extend(self, iterable):
                        for e in iterable:
                            self.append(e)
                words = WordList({init_args})
                words.extend(["hello", "world"])
                result = [(str(word), type(word).__name__) for word in words]
            """)
            expected = [("hello", "Word"), ("world", "Word")]
            if init_args:
                expected = [("seed", "str")] + expected
            for offset in (code.index("extend"), code.rindex("extend")):
                with self.subTest(init_args=init_args, offset=offset):
                    refactored = self._inline(code, offset)
                    self.assertNotIn("def extend", refactored)
                    self.assertNotIn("words.extend", refactored)
                    self.assertIn("words.append(e)", refactored)
                    namespace = {}
                    exec(refactored, namespace)
                    self.assertEqual(expected, namespace["result"])

    def test_inlining_method_on_element_in_builtin_subclass(self):
        cases = [
            (
                "list",
                dedent("""\
                    class C:
                        def meth(self):
                            print('hi')

                    class L(list):
                        pass

                    l = L([C()])
                    l[0].meth()
                    for x in l:
                        x.meth()
                """),
            ),
            (
                "tuple",
                dedent("""\
                    class C:
                        def meth(self):
                            print('hi')

                    class T(tuple):
                        pass

                    t = T([C()])
                    t[0].meth()
                    for x in t:
                        x.meth()
                """),
            ),
            (
                "set",
                dedent("""\
                    class C:
                        def meth(self):
                            print('hi')

                    class S(set):
                        pass

                    s = S([C()])
                    s.pop().meth()
                    for x in s:
                        x.meth()
                """),
            ),
            (
                "dict_pairs",
                dedent("""\
                    class C:
                        def meth(self):
                            print('hi')

                    class D(dict):
                        pass

                    d = D([('a', C())])
                    d['a'].meth()
                    for v in d.values():
                        v.meth()
                """),
            ),
            (
                "dict_mapping",
                dedent("""\
                    class C:
                        def meth(self):
                            print('hi')

                    class D(dict):
                        pass

                    d = D({'a': C()})
                    d['a'].meth()
                    for v in d.values():
                        v.meth()
                """),
            ),
        ]
        for kind, code in cases:
            with self.subTest(kind=kind):
                refactored = self._inline(code, code.index("meth"))
                self.assertNotIn("def meth", refactored)
                self.assertNotIn(".meth()", refactored)
                self.assertEqual(2, refactored.count("print('hi')"))

    def test_simple_returns_with_backslashes(self):
        self.mod.write(dedent("""\
            def a_func():
                return 1\\
                    + 2
            a = a_func()
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            "a = 1\\\n    + 2\n",
            dedent("""\
                a = 1\\
                    + 2
            """),
            self.mod.read(),
        )

    def test_a_function_with_pass_body(self):
        self.mod.write(dedent("""\
            def a_func():
                print(1)
            a = a_func()
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                print(1)
                a = None
            """),
            self.mod.read(),
        )

    def test_inlining_the_last_method_of_a_class(self):
        self.mod.write(dedent("""\
            class A(object):
                def a_func(self):
                    pass
        """))
        self._inline2(self.mod, self.mod.read().rindex("a_func") + 1)
        self.assertEqual(
            dedent("""\
                class A(object):
                    pass
            """),
            self.mod.read(),
        )

    def test_adding_needed_imports_in_the_dest_module(self):
        self.mod.write(dedent("""\
            import sys

            def ver():
                print(sys.version)
        """))
        self.mod2.write(dedent("""\
            import mod

            mod.ver()"""))
        self._inline2(self.mod, self.mod.read().index("ver") + 1)
        self.assertEqual(
            dedent("""\
                import mod
                import sys

                print(sys.version)
            """),
            self.mod2.read(),
        )

    def test_inlining_method_keeps_star_imports_in_the_dest_module(self):
        self.mod.write(dedent("""\
            class A:
                def f(self):
                    return 1
        """))
        self.mod2.write(dedent("""\
            from os import *
            from mod import A

            print(A().f(), getcwd())
        """))
        self._inline2(self.mod, self.mod.read().index("f(self)"))
        self.assertEqual(
            dedent("""\
                from os import *
                from mod import A

                print(1, getcwd())
            """),
            self.mod2.read(),
        )

    def test_adding_needed_imports_in_the_dest_module_removing_selfs(self):
        self.mod.write(dedent("""\
            import mod2

            def f():
                print(mod2.var)
        """))
        self.mod2.write(dedent("""\
            import mod

            var = 1
            mod.f()
        """))
        self._inline2(self.mod, self.mod.read().index("f(") + 1)
        self.assertEqual(
            dedent("""\
                import mod

                var = 1
                print(var)
            """),
            self.mod2.read(),
        )

    def test_handling_relative_imports_when_inlining(self):
        pkg = testutils.create_package(self.project, "pkg")
        mod3 = testutils.create_module(self.project, "mod3", pkg)
        mod4 = testutils.create_module(self.project, "mod4", pkg)
        mod4.write("var = 1\n")
        mod3.write(dedent("""\
            from . import mod4

            def f():
                print(mod4.var)
        """))
        self.mod.write(dedent("""\
            import pkg.mod3

            pkg.mod3.f()
        """))
        self._inline2(self.mod, self.mod.read().index("f(") + 1)
        # Cannot determine the exact import
        self.assertTrue("\n\nprint(mod4.var)\n" in self.mod.read())

    def test_adding_needed_imports_for_elements_in_source(self):
        self.mod.write(dedent("""\
            def f1():
                return f2()
            def f2():
                return 1
        """))
        self.mod2.write(dedent("""\
            import mod

            print(mod.f1())
        """))
        self._inline2(self.mod, self.mod.read().index("f1") + 1)
        self.assertEqual(
            dedent("""\
                import mod
                from mod import f2

                print(f2())
            """),
            self.mod2.read(),
        )

    def test_relative_imports_and_changing_inlining_body(self):
        pkg = testutils.create_package(self.project, "pkg")
        mod3 = testutils.create_module(self.project, "mod3", pkg)
        mod4 = testutils.create_module(self.project, "mod4", pkg)
        mod4.write("var = 1\n")
        mod3.write(dedent("""\
            import mod4

            def f():
                print(mod4.var)
        """))
        self.mod.write(dedent("""\
            import pkg.mod3

            pkg.mod3.f()
        """))
        self._inline2(self.mod, self.mod.read().index("f(") + 1)
        self.assertEqual(
            dedent("""\
                import pkg.mod3
                import pkg.mod4

                print(pkg.mod4.var)
            """),
            self.mod.read(),
        )

    def test_inlining_with_different_returns(self):
        self.mod.write(dedent("""\
            def f(p):
                return p
            print(f(1))
            print(f(2))
            print(f(1))
        """))
        self._inline2(self.mod, self.mod.read().index("f(") + 1)
        self.assertEqual(
            dedent("""\
                print(1)
                print(2)
                print(1)
            """),
            self.mod.read(),
        )

    def test_not_removing_definition_for_variables(self):
        code = dedent("""\
            a_var = 10
            another_var = a_var
        """)
        refactored = self._inline(code, code.index("a_var") + 1, remove=False)
        self.assertEqual(
            dedent("""\
                a_var = 10
                another_var = 10
            """),
            refactored,
        )

    def test_not_removing_definition_for_methods(self):
        code = dedent("""\
            def func():
                print(1)

            func()
        """)
        refactored = self._inline(code, code.index("func") + 1, remove=False)
        self.assertEqual(
            dedent("""\
                def func():
                    print(1)

                print(1)
            """),
            refactored,
        )

    def test_only_current_for_methods(self):
        code = dedent("""\
            def func():
                print(1)

            func()
            func()
        """)
        refactored = self._inline(
            code, code.rindex("func") + 1, remove=False, only_current=True
        )
        self.assertEqual(
            dedent("""\
                def func():
                    print(1)

                func()
                print(1)
            """),
            refactored,
        )

    def test_only_current_for_variables(self):
        code = dedent("""\
            one = 1

            a = one
            b = one
        """)
        refactored = self._inline(
            code, code.rindex("one") + 1, remove=False, only_current=True
        )
        self.assertEqual(
            dedent("""\
                one = 1

                a = one
                b = 1
            """),
            refactored,
        )

    def test_inlining_one_line_functions(self):
        code = dedent("""\
            def f(): return 1
            var = f()
        """)
        refactored = self._inline(code, code.rindex("f"))
        self.assertEqual("var = 1\n", refactored)

    def test_inlining_one_line_functions_with_breaks(self):
        code = dedent("""\
            def f(
            p): return p
            var = f(1)
        """)
        refactored = self._inline(code, code.rindex("f"))
        self.assertEqual("var = 1\n", refactored)

    def test_inlining_one_line_functions_with_breaks2(self):
        code = dedent("""\
            def f(
            ): return 1
            var = f()
        """)
        refactored = self._inline(code, code.rindex("f"))
        self.assertEqual("var = 1\n", refactored)

    def test_resources_parameter(self):
        self.mod.write(dedent("""\
            def a_func():
                print(1)
        """))
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(dedent("""\
            import mod
            mod.a_func()
        """))
        self._inline2(self.mod, self.mod.read().index("a_func"), resources=[self.mod])
        self.assertEqual("", self.mod.read())
        self.assertEqual(
            dedent("""\
                import mod
                mod.a_func()
            """),
            mod1.read(),
        )

    def test_inlining_parameters(self):
        code = dedent("""\
            def f(p=1):
                pass
            f()
        """)
        result = self._inline(code, code.index("p"))
        self.assertEqual(
            dedent("""\
                def f(p=1):
                    pass
                f(1)
            """),
            result,
        )

    def test_inlining_function_with_line_breaks_in_args(self):
        code = dedent("""\
            def f(p): return p
            var = f(1 +
            1)
        """)
        refactored = self._inline(code, code.rindex("f"))
        self.assertEqual("var = 1 + 1\n", refactored)

    def test_inlining_variables_before_comparison(self):
        code = "start = 1\nprint(start <= 2)\n"
        refactored = self._inline(code, code.index("start"))
        self.assertEqual("print(1 <= 2)\n", refactored)

    def test_inlining_variables_in_other_modules(self):
        self.mod.write("myvar = 1\n")
        self.mod2.write(dedent("""\
            import mod
            print(mod.myvar)
        """))
        self._inline2(self.mod, 2)
        self.assertEqual(
            dedent("""\
                import mod
                print(1)
            """),
            self.mod2.read(),
        )

    def test_inlining_variables_and_back_importing(self):
        self.mod.write(dedent("""\
            mainvar = 1
            myvar = mainvar
        """))
        self.mod2.write(dedent("""\
            import mod
            print(mod.myvar)
        """))
        self._inline2(self.mod, self.mod.read().index("myvar"))
        expected = dedent("""\
            import mod
            from mod import mainvar
            print(mainvar)
        """)
        self.assertEqual(expected, self.mod2.read())

    def test_inlining_variables_and_importing_used_imports(self):
        self.mod.write(dedent("""\
            import sys
            myvar = sys.argv
        """))
        self.mod2.write(dedent("""\
            import mod
            print(mod.myvar)
        """))
        self._inline2(self.mod, self.mod.read().index("myvar"))
        expected = dedent("""\
            import mod
            import sys
            print(sys.argv)
        """)
        self.assertEqual(expected, self.mod2.read())

    def test_inlining_variables_and_removing_old_froms(self):
        self.mod.write("var = 1\n")
        self.mod2.write(dedent("""\
            from mod import var
            print(var)
        """))
        self._inline2(self.mod2, self.mod2.read().rindex("var"))
        self.assertEqual("print(1)\n", self.mod2.read())

    def test_inlining_method_and_removing_old_froms(self):
        self.mod.write(dedent("""\
            def f():    return 1
        """))
        self.mod2.write(dedent("""\
            from mod import f
            print(f())
        """))
        self._inline2(self.mod2, self.mod2.read().rindex("f"))
        self.assertEqual("print(1)\n", self.mod2.read())

    def test_inlining_functions_in_other_modules_and_only_current(self):
        code1 = dedent("""\
            def f():
                return 1
            print(f())
        """)
        code2 = dedent("""\
            import mod
            print(mod.f())
            print(mod.f())
        """)
        self.mod.write(code1)
        self.mod2.write(code2)
        self._inline2(
            self.mod2, self.mod2.read().rindex("f"), remove=False, only_current=True
        )
        expected2 = dedent("""\
            import mod
            print(mod.f())
            print(1)
        """)
        self.assertEqual(code1, self.mod.read())
        self.assertEqual(expected2, self.mod2.read())

    def test_inlining_variables_in_other_modules_and_only_current(self):
        code1 = dedent("""\
            var = 1
            print(var)
        """)
        code2 = dedent("""\
            import mod
            print(mod.var)
            print(mod.var)
        """)
        self.mod.write(code1)
        self.mod2.write(code2)
        self._inline2(
            self.mod2, self.mod2.read().rindex("var"), remove=False, only_current=True
        )
        expected2 = "import mod\n" "print(mod.var)\n" "print(1)\n"
        self.assertEqual(code1, self.mod.read())
        self.assertEqual(expected2, self.mod2.read())

    def test_inlining_does_not_change_string_constants(self):
        code = dedent("""\
            var = 1
            print("var\\
            ")
        """)
        expected = dedent("""\
            var = 1
            print("var\\
            ")
        """)
        refactored = self._inline(
            code, code.rindex("var"), remove=False, only_current=True, docs=False
        )
        self.assertEqual(expected, refactored)

    def test_inlining_does_change_string_constants_if_docs_is_set(self):
        code = dedent("""\
            var = 1
            print("var\\
            ")
        """)
        expected = dedent("""\
            var = 1
            print("1\\
            ")
        """)
        refactored = self._inline(
            code, code.rindex("var"), remove=False, only_current=True, docs=True
        )
        self.assertEqual(expected, refactored)

    def test_inlining_into_format_string(self):
        code = dedent("""\
            var = 123
            print(f"{var}")
        """)
        expected = dedent("""\
            print(f"{123}")
        """)

        refactored = self._inline(code, code.rindex("var"))

        self.assertEqual(expected, refactored)

    def test_inlining_into_format_string_containing_quotes(self):
        code = dedent('''\
            var = 123
            print(f" '{var}' ")
            print(f""" "{var}" """)
            print(f' "{var}" ')
        ''')
        expected = dedent('''\
            print(f" '{123}' ")
            print(f""" "{123}" """)
            print(f' "{123}" ')
        ''')

        refactored = self._inline(code, code.rindex("var"))

        self.assertEqual(expected, refactored)

    def test_parameters_with_the_same_name_as_passed_with_type_hints(self):
        self.mod.write(dedent("""\
            def a_func(var: int):
                print(var)
            var = 1
            a_func(var)
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                var = 1
                print(var)
            """),
            self.mod.read(),
        )

    def test_parameters_with_the_same_name_as_passed_as_kwargs_with_type_hints(self):
        self.mod.write(dedent("""\
            def a_func(var: int):
                print(var)
            var = 1
            a_func(var=var)
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                var = 1
                print(var)
            """),
            self.mod.read(),
        )

    def test_simple_parameters_renaming_with_type_hints(self):
        self.mod.write(dedent("""\
            def a_func(param: int):
                print(param)
            var = 1
            a_func(var)
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                var = 1
                print(var)
            """),
            self.mod.read(),
        )

    def test_simple_parameters_renaming_for_multiple_params_with_type_hints(self):
        self.mod.write(dedent("""\
            def a_func(param1, param2: int):
                p = param1 + param2
            var1 = 1
            var2 = 1
            a_func(var1, var2)
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                var1 = 1
                var2 = 1
                p = var1 + var2
            """),
            self.mod.read(),
        )

    def test_parameters_renaming_for_passed_constants_with_type_hints(self):
        self.mod.write(dedent("""\
            def a_func(param: int):
                print(param)
            a_func(1)
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual("print(1)\n", self.mod.read())

    def test_parameters_renaming_for_passed_statements_with_type_hints(self):
        self.mod.write(dedent("""\
            def a_func(param: int):
                print(param)
            a_func((1 + 2) / 3)
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                print((1 + 2) / 3)
            """),
            self.mod.read(),
        )

    def test_simple_parameters_renaming_for_multiple_params_using_keywords_with_type_hints(
        self,
    ):
        self.mod.write(dedent("""\
            def a_func(param1, param2: int):
                p = param1 + param2
            var1 = 1
            var2 = 1
            a_func(param2=var1, param1=var2)
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                var1 = 1
                var2 = 1
                p = var2 + var1
            """),
            self.mod.read(),
        )

    def test_simple_params_renaming_for_multi_params_using_mixed_keywords_with_type_hints(
        self,
    ):
        self.mod.write(dedent("""\
            def a_func(param1, param2: int):
                p = param1 + param2
            var1 = 1
            var2 = 1
            a_func(var2, param2=var1)
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual(
            dedent("""\
                var1 = 1
                var2 = 1
                p = var2 + var1
            """),
            self.mod.read(),
        )

    def test_simple_putting_in_default_arguments_with_type_hints(self):
        self.mod.write(dedent("""\
            def a_func(param: Optional[int] = None):
                print(param)
            a_func()
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual("print(None)\n", self.mod.read())

    def test_overriding_default_arguments_with_type_hints(self):
        self.mod.write(dedent("""\
            def a_func(param1=1, param2: int = 2):
                print(param1, param2)
            a_func(param2=3)
        """))
        self._inline2(self.mod, self.mod.read().index("a_func") + 1)
        self.assertEqual("print(1, 3)\n", self.mod.read())

    def test_dictionary_with_inline_comment(self):
        code = dedent("""\
            myvar = {
                "key": "value",  # noqa
            }
            print(myvar)
        """)
        refactored = self._inline(code, code.index("myvar") + 1)
        expected = dedent("""\
            print({
                "key": "value",  # noqa
            })
        """)
        self.assertEqual(expected, refactored)

    def test_function_call_with_callsite_inline_comment(self):
        code = dedent("""\
            def a_func(arg1, arg2):
                return arg1 + arg2 + 1
            myvar = a_func(
                1,  # some comment
                2,  # another comment
            )
        """)
        refactored = self._inline(code, code.index("a_func") + 1)
        expected = dedent("""\
            myvar = 1 + 2 + 1
        """)
        self.assertEqual(expected, refactored)

    def test_function_call_with_callsite_interline_comment(self):
        code = dedent("""\
            def a_func(arg1, arg2):
                return arg1 + arg2 + 1
            myvar = a_func(
                # some comment
                1,
                # another comment
                2,
                # another comment
            )
        """)
        refactored = self._inline(code, code.index("a_func") + 1)
        expected = dedent("""\
            myvar = 1 + 2 + 1
        """)
        self.assertEqual(expected, refactored)

    def test_function_call_with_defsite_inline_comment(self):
        code = dedent("""\
            def a_func(
                arg1,   # noqa
                arg2,
            ):
                return arg1 + arg2 + 1
            myvar = a_func(1, 2)
        """)
        refactored = self._inline(code, code.index("a_func") + 1)
        expected = dedent("""\
            myvar = 1 + 2 + 1
        """)
        self.assertEqual(expected, refactored)

    def test_function_call_with_defsite_interline_comment(self):
        code = dedent("""\
            def a_func(
                # blah
                arg1,
                # blah blah
                arg2,
                # blah blah
            ):
                return arg1 + arg2 + 1
            myvar = a_func(1, 2)
        """)
        refactored = self._inline(code, code.index("a_func") + 1)
        expected = dedent("""\
            myvar = 1 + 2 + 1
        """)
        self.assertEqual(expected, refactored)

    def test_function_call_with_posonlyargs(self):
        code = dedent("""\
            def a_func(arg1, /, arg2):
                return arg1 + arg2 + 1
            myvar = a_func(1, 2)
        """)
        refactored = self._inline(code, code.index("a_func") + 1)
        expected = dedent("""\
            myvar = 1 + 2 + 1
        """)
        self.assertEqual(expected, refactored)

    def test_function_call_with_kwonlyargs(self):
        code = dedent("""\
            def a_func(arg1, *, arg2):
                return arg1 + arg2 + 1
            myvar = a_func(1, arg2=2)
        """)
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            refactored = self._inline(code, code.index("a_func") + 1)

    def test_function_call_with_kwonlyargs2(self):
        code = dedent("""\
            def a_func(arg1, *, arg2=2):
                return arg1 + arg2 + 1
            myvar = a_func(1)
        """)
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            refactored = self._inline(code, code.index("a_func") + 1)

    @testutils.only_for_versions_higher("3.12")
    def test_inlining_with_fstring_nested_quotes(self):
        code = dedent('''\
            s = "hello"
            print(f'Value: {s}')
            another_var = s
            f'{''}'
        ''')
        expected = dedent('''\
            print(f'Value: {"hello"}')
            another_var = "hello"
            f'{''}'
        ''')
        refactored = self._inline(code, code.index("s") + 1)
        self.assertEqual(expected, refactored)

    def test_inlining_with_reassigned_parameter_and_name_conflict(self):
        code = dedent("""\
            def _calculate_tk(source):
                def RL(a, b):
                    for c in range(0, len(b) - 2, 3):
                        xa = a & ((1 << 32) - 1)
                        d = ord(b[c + 2]) - 87 if b[c + 2] >= 'a' else int(b[c + 2])
                        d = xa >> d if b[c + 1] == '+' else xa << d
                        a = a + d & 4294967295 if b[c] == '+' else a ^ d
                    return (a & ((1 << (32 - 1)) - 1)) - (a & (1 << (32 - 1)))

                b = 406398
                d = source.encode('utf-8')
                a = b

                for di in d:
                    a = RL(a + di, "+-a^+6")

                a = RL(a, "+-3^+b+-f")

                return '{0:d}.{1:d}'.format(a, a ^ b)
        """)
        expected = dedent("""\
            def _calculate_tk(source):
                b = 406398
                d = source.encode('utf-8')
                a = b

                for di in d:
                    __0__a = a + di
                    for __0__c in range(0, len("+-a^+6") - 2, 3):
                        __0__xa = __0__a & ((1 << 32) - 1)
                        __0__d = ord("+-a^+6"[__0__c + 2]) - 87 if "+-a^+6"[__0__c + 2] >= 'a' else int("+-a^+6"[__0__c + 2])
                        __0__d = __0__xa >> __0__d if "+-a^+6"[__0__c + 1] == '+' else __0__xa << __0__d
                        __0__a = __0__a + __0__d & 4294967295 if "+-a^+6"[__0__c] == '+' else __0__a ^ __0__d
                    a = (__0__a & ((1 << (32 - 1)) - 1)) - (__0__a & (1 << (32 - 1)))

                __1__a = a
                for __1__c in range(0, len("+-3^+b+-f") - 2, 3):
                    __1__xa = __1__a & ((1 << 32) - 1)
                    __1__d = ord("+-3^+b+-f"[__1__c + 2]) - 87 if "+-3^+b+-f"[__1__c + 2] >= 'a' else int("+-3^+b+-f"[__1__c + 2])
                    __1__d = __1__xa >> __1__d if "+-3^+b+-f"[__1__c + 1] == '+' else __1__xa << __1__d
                    __1__a = __1__a + __1__d & 4294967295 if "+-3^+b+-f"[__1__c] == '+' else __1__a ^ __1__d
                a = (__1__a & ((1 << (32 - 1)) - 1)) - (__1__a & (1 << (32 - 1)))

                return '{0:d}.{1:d}'.format(a, a ^ b)
        """)
        with patch.object(
            inline._DefinitionGenerator, "unique_prefix", inline.unique_prefix()
        ):
            refactored = self._inline(code, code.index("def RL") + 4)
        self.assertEqual(expected, refactored)
        orig_ns, new_ns = {}, {}
        exec(code, orig_ns)
        exec(refactored, new_ns)
        self.assertEqual(
            orig_ns["_calculate_tk"]("hello"), new_ns["_calculate_tk"]("hello")
        )

    def test_inlining_with_reassigned_parameter(self):
        code = dedent("""\
            def inc(a):
                a += 1
                return a
            x = inc(5)
        """)
        expected = dedent("""\
            a = 5
            a += 1
            x = a
        """)
        refactored = self._inline(code, code.index("inc") + 1)
        self.assertEqual(expected, refactored)

    def test_inlining_walrus_in_comprehension_preserves_caller(self):
        code = dedent("""\
            def f(x):
                [x := i for i in range(3)]
                return x

            def g(x, y):
                return f(y) + x
        """)
        expected = dedent("""\
            def g(x, y):
                __0__x = y
                [__0__x := i for i in range(3)]
                return __0__x + x
        """)
        with patch.object(
            inline._DefinitionGenerator, "unique_prefix", inline.unique_prefix()
        ):
            refactored = self._inline(code, code.index("f("))
        self.assertEqual(expected, refactored)

    def test_inlining_walrus_does_not_rename_comprehension_loop_variables(self):
        code = dedent("""\
            def f(x):
                [x := x + i for i in range(3)]
                [x for x in range(3)]
                return x

            def g(x, y):
                return f(y) + x
        """)
        expected = dedent("""\
            def g(x, y):
                __0__x = y
                [__0__x := __0__x + i for i in range(3)]
                [x for x in range(3)]
                return __0__x + x
        """)
        with patch.object(
            inline._DefinitionGenerator, "unique_prefix", inline.unique_prefix()
        ):
            refactored = self._inline(code, code.index("f("))
        self.assertEqual(expected, refactored)

    def test_inlining_comprehension_assigning_a_local(self):
        code = dedent("""\
            def f():
                [x := i for i in range(3)]
                return x

            def g(x):
                return f() + x
        """)
        expected = dedent("""\
            def g(x):
                [__0__x := i for i in range(3)]
                return __0__x + x
        """)
        with patch.object(
            inline._DefinitionGenerator, "unique_prefix", inline.unique_prefix()
        ):
            refactored = self._inline(code, code.index("f("))
        self.assertEqual(expected, refactored)

    def test_inlining_rejects_unrenamed_walrus_in_class_base(self):
        code = dedent("""\
            def f(x):
                class Child((x := object)):
                    pass
                return int(x is object)

            def g(x, y):
                return f(y) + x
        """)
        with self.assertRaisesRegex(
            rope.base.exceptions.RefactoringError, "assignment expression"
        ):
            self._inline(code, code.index("f("))
        self.assertEqual(code, self.mod.read())

    def test_inlining_preserves_argument_names_on_body_conflict(self):
        code = dedent("""\
            def add(x):
                d = 10
                return x + d
            d = 5
            res = add(d + 1)
        """)
        expected = dedent("""\
            d = 5
            __0__d = 10
            res = d + 1 + __0__d
        """)
        with patch.object(
            inline._DefinitionGenerator, "unique_prefix", inline.unique_prefix()
        ):
            refactored = self._inline(code, code.index("add") + 1)
        self.assertEqual(expected, refactored)

    def test_inlining_with_swapped_argument_names(self):
        code = dedent("""\
            def swap(x, y):
                return y, x
            x = 1
            y = 2
            a, b = swap(y, x)
        """)
        expected = dedent("""\
            x = 1
            y = 2
            a, b = x, y
        """)
        with patch.object(
            inline._DefinitionGenerator, "unique_prefix", inline.unique_prefix()
        ):
            refactored = self._inline(code, code.index("swap") + 1)
        self.assertEqual(expected, refactored)

    def test_inlining_variables_keeps_the_grouping_of_operators(self):
        for value, usage, expected in [
            ("1 + 2", "var * 3", "(1 + 2) * 3"),
            ("1 + 2", "-var", "-(1 + 2)"),
            ("a - b", "c - var", "c - (a - b)"),
            ("-1", "var ** 2", "(-1) ** 2"),
            ("a or b", "var and c", "(a or b) and c"),
            ("a < b", "var == c", "(a < b) == c"),
            ("a if b else c", "var + 1", "(a if b else c) + 1"),
            ("lambda: 1", "var()", "(lambda: 1)()"),
            ("a + b", "var.real", "(a + b).real"),
            ("1", "var.real", "(1).real"),
            ("1, 2", "f(var)", "f((1, 2))"),
            ("{1: 2}", 'f"{var}"', 'f"{({1: 2})}"'),
            ("{1: 2}[1]", 'f"{var}"', 'f"{({1: 2}[1])}"'),
            ("yield 1", "var + 1", "(yield 1) + 1"),
        ]:
            with self.subTest(value=value, usage=usage):
                code = f"var = {value}\nresult = {usage}\n"
                refactored = self._inline(code, code.index("var") + 1)
                self.assertEqual(f"result = {expected}\n", refactored)

    def test_inlining_variables_adds_no_needless_parentheses(self):
        for value, usage, expected in [
            ("1 + 2", "var", "1 + 2"),
            ("a * b", "var + 1", "a * b + 1"),
            ("a + b", "var + 1", "a + b + 1"),
            ("a + b", "f(var, key=var)", "f(a + b, key=a + b)"),
            ("a + b", "c[var]", "c[a + b]"),
            ("a + b", 'f"{var}"', 'f"{a + b}"'),
            ("(a + b)", "var * 2", "(a + b) * 2"),
            ("a.b(1)[2]", "-var.c", "-a.b(1)[2].c"),
            ("1, 2", "var", "1, 2"),
        ]:
            with self.subTest(value=value, usage=usage):
                code = f"var = {value}\nresult = {usage}\n"
                refactored = self._inline(code, code.index("var") + 1)
                self.assertEqual(f"result = {expected}\n", refactored)

    def test_inlining_adds_no_parentheses_in_strings_and_comments(self):
        code = 'var = 1 + 2\nresult = "var"  # var\n'
        refactored = self._inline(code, code.index("var") + 1, docs=True)
        self.assertEqual('result = "1 + 2"  # 1 + 2\n', refactored)

    def test_inlining_variables_drops_a_comment_that_code_would_follow(self):
        for value, usage, expected in [
            ("1 + 2  # three", "var * 3", "(1 + 2) * 3"),
            ("1  # one", "var * 3", "1 * 3"),
            ("'#' + a  # hash", "var * 3", "('#' + a) * 3"),
            ("1 + 2  # three", "var", "1 + 2  # three"),
        ]:
            with self.subTest(value=value, usage=usage):
                code = f"var = {value}\nresult = {usage}\n"
                refactored = self._inline(code, code.index("var") + 1)
                self.assertEqual(f"result = {expected}\n", refactored)

    def test_inlining_variables_keeps_the_grouping_in_compound_statements(self):
        code = dedent("""\
            var = 1 + 2
            if a:
                pass
            elif var * 3:
                @decorator(var * 4)
                def f():
                    return -var
            else: b = [var, var * 5]
        """)
        expected = dedent("""\
            if a:
                pass
            elif (1 + 2) * 3:
                @decorator((1 + 2) * 4)
                def f():
                    return -(1 + 2)
            else: b = [1 + 2, (1 + 2) * 5]
        """)
        refactored = self._inline(code, code.index("var") + 1)
        self.assertEqual(expected, refactored)

    def test_inlining_variables_keeps_the_grouping_after_a_byte_order_mark(self):
        code = "\ufeffvar = 1 + 2\nresult = var * 3\n"
        refactored = self._inline(code, code.index("var") + 1, remove=False)
        self.assertEqual("\ufeffvar = 1 + 2\nresult = (1 + 2) * 3\n", refactored)

    def test_inlining_variables_keeps_the_grouping_in_other_modules(self):
        self.mod.write("var = 1 + 2\n")
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write("import mod\nprint(mod.var * 3)\n")
        self._inline2(self.mod, self.mod.read().index("var") + 1)
        self.assertIn("print((1 + 2) * 3)\n", mod1.read())

    def test_inlining_functions_keeps_the_grouping_of_operators(self):
        code = dedent("""\
            def add(x, y):
                return x + y
            print(add(1, 2) * 3)
        """)
        refactored = self._inline(code, code.index("add") + 1)
        self.assertEqual("print((1 + 2) * 3)\n", refactored)

    def test_inlining_parameters_keeps_the_grouping_of_operators(self):
        code = dedent("""\
            def square(x):
                return x * x
            print(square(1 + 2))
        """)
        refactored = self._inline(code, code.index("square") + 1)
        self.assertEqual("print((1 + 2) * (1 + 2))\n", refactored)

    def test_inlining_variables_after_a_form_feed(self):
        code = 'import os\n\x0c\nvar = "hello"\nprint(var)\n'
        refactored = self._inline(code, code.index("var"))
        self.assertEqual('import os\n\x0c\nprint("hello")\n', refactored)

    def test_inlining_functions_after_a_form_feed(self):
        code = "\x0c\ndef func(x):\n    return x\ny = 1\n\x0c\nprint(func(y))\n"
        refactored = self._inline(code, code.index("func"))
        self.assertEqual("\x0c\ny = 1\n\x0c\nprint(y)\n", refactored)

    def test_inlining_methods_after_a_form_feed(self):
        code = (
            "\x0c\nclass C:\n    attr = 1\n\x0c\n"
            "    def meth(self, x):\n        return x\n\n\nprint(C().meth(1))\n"
        )
        refactored = self._inline(code, code.index("meth"))
        self.assertEqual("\x0c\nclass C:\n    attr = 1\n\x0c\nprint(1)\n", refactored)

    def test_inlining_functions_keeps_line_separators_in_strings(self):
        for char in "\x0c\x1c\x85\u2028":
            with self.subTest(char=char):
                string = f"'a{char}  b'"
                code = f"def func():\n    x = {string}\n    return {string}\n"
                code += "y = func()\n"
                refactored = self._inline(code, code.index("func"))
                self.assertEqual(f"x = {string}\ny = {string}\n", refactored)
