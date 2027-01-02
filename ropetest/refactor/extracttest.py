import unittest
from pathlib import Path
from textwrap import dedent

import rope.base.codeanalyze
import rope.base.exceptions
from rope.base.libutils import path_to_resource
from rope.refactor import extract
from ropetest import testutils


class ExtractMethodTest(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.project = testutils.sample_project()
        self.pycore = self.project.pycore

    def tearDown(self):
        testutils.remove_project(self.project)
        super().tearDown()

    def do_extract_method(self, source_code, start, end, extracted, **kwds):
        testmod = testutils.create_module(self.project, "testmod")
        testmod.write(source_code)
        extractor = extract.ExtractMethod(self.project, testmod, start, end)
        self.project.do(extractor.get_changes(extracted, **kwds))
        return testmod.read()

    def do_extract_variable(self, source_code, start, end, extracted, **kwds):
        testmod = testutils.create_module(self.project, "testmod")
        testmod.write(source_code)
        extractor = extract.ExtractVariable(self.project, testmod, start, end)
        self.project.do(extractor.get_changes(extracted, **kwds))
        return testmod.read()

    def _convert_line_range_to_offset(self, code, start, end):
        lines = rope.base.codeanalyze.SourceLinesAdapter(code)
        return lines.get_line_start(start), lines.get_line_end(end)

    def test_simple_extract_function(self):
        code = dedent("""\
            def a_func():
                print('one')
                print('two')
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 2)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def a_func():
                extracted()
                print('two')

            def extracted():
                print('one')
        """)
        self.assertEqual(expected, refactored)

    def test_simple_extract_function_one_line(self):
        code = dedent("""\
            def a_func():
                resp = 'one'
                print(resp)
        """)
        selected = "'one'"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def a_func():
                resp = extracted()
                print(resp)

            def extracted():
                return 'one'
        """)
        self.assertEqual(expected, refactored)

    def test_extract_function_at_the_end_of_file(self):
        code = dedent("""\
            def a_func():
                print('one')""")
        start, end = self._convert_line_range_to_offset(code, 2, 2)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def a_func():
                extracted()
            def extracted():
                print('one')
        """)
        self.assertEqual(expected, refactored)

    def test_extract_function_after_scope(self):
        code = dedent("""\
            def a_func():
                print('one')
                print('two')

            print('hey')
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 2)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def a_func():
                extracted()
                print('two')

            def extracted():
                print('one')

            print('hey')
        """)
        self.assertEqual(expected, refactored)

    def test_extract_function_containing_dict_generalized_unpacking(self):
        code = dedent("""\
            def a_func(dict1):
                dict2 = {}
                a_var = {a: b, **dict1, **dict2}
        """)
        start = code.index("{a")
        end = code.index("2}") + len("2}")
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def a_func(dict1):
                dict2 = {}
                a_var = extracted(dict1, dict2)

            def extracted(dict1, dict2):
                return {a: b, **dict1, **dict2}
        """)
        self.assertEqual(expected, refactored)

    def test_simple_extract_function_with_parameter(self):
        code = dedent("""\
            def a_func():
                a_var = 10
                print(a_var)
        """)
        start, end = self._convert_line_range_to_offset(code, 3, 3)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def a_func():
                a_var = 10
                new_func(a_var)

            def new_func(a_var):
                print(a_var)
        """)
        self.assertEqual(expected, refactored)

    def test_not_unread_variables_as_parameter(self):
        code = dedent("""\
            def a_func():
                a_var = 10
                print('hey')
        """)
        start, end = self._convert_line_range_to_offset(code, 3, 3)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def a_func():
                a_var = 10
                new_func()

            def new_func():
                print('hey')
        """)
        self.assertEqual(expected, refactored)

    def test_simple_extract_function_with_two_parameter(self):
        code = dedent("""\
            def a_func():
                a_var = 10
                another_var = 20
                third_var = a_var + another_var
        """)
        start, end = self._convert_line_range_to_offset(code, 4, 4)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def a_func():
                a_var = 10
                another_var = 20
                new_func(a_var, another_var)

            def new_func(a_var, another_var):
                third_var = a_var + another_var
        """)
        self.assertEqual(expected, refactored)

    def test_simple_extract_function_with_return_value(self):
        code = dedent("""\
            def a_func():
                a_var = 10
                print(a_var)
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 2)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def a_func():
                a_var = new_func()
                print(a_var)

            def new_func():
                a_var = 10
                return a_var
        """)
        self.assertEqual(expected, refactored)

    def test_extract_function_with_kwonlyargs(self):
        code = dedent("""\
            def a_func(b, *, a_var):
                another_var = 20
                third_var = a_var + another_var
        """)
        start, end = self._convert_line_range_to_offset(code, 3, 3)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def a_func(b, *, a_var):
                another_var = 20
                new_func(a_var, another_var)

            def new_func(a_var, another_var):
                third_var = a_var + another_var
        """)
        self.assertEqual(expected, refactored)

    def test_extract_function_with_posonlyargs(self):
        code = dedent("""\
            def a_func(a_var, /, b):
                another_var = 20
                third_var = a_var + another_var
        """)
        start, end = self._convert_line_range_to_offset(code, 3, 3)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def a_func(a_var, /, b):
                another_var = 20
                new_func(a_var, another_var)

            def new_func(a_var, another_var):
                third_var = a_var + another_var
        """)
        self.assertEqual(expected, refactored)

    def test_extract_function_with_multiple_return_values(self):
        code = dedent("""\
            def a_func():
                a_var = 10
                another_var = 20
                third_var = a_var + another_var
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 3)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def a_func():
                a_var, another_var = new_func()
                third_var = a_var + another_var

            def new_func():
                a_var = 10
                another_var = 20
                return a_var, another_var
        """)
        self.assertEqual(expected, refactored)

    def test_simple_extract_method(self):
        code = dedent("""\
            class AClass(object):

                def a_func(self):
                    print(1)
                    print(2)
        """)
        start, end = self._convert_line_range_to_offset(code, 4, 4)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            class AClass(object):

                def a_func(self):
                    self.new_func()
                    print(2)

                def new_func(self):
                    print(1)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_with_self_outside_project(self):
        code = dedent("""\
            class Example:
                def run(self):
                    self.value = 1
        """)
        path = Path(self.project.address).parent / "outside.py"
        path.write_text(code)
        self.addCleanup(path.unlink)
        resource = path_to_resource(self.project, str(path))
        start, end = self._convert_line_range_to_offset(code, 3, 3)
        extractor = extract.ExtractMethod(self.project, resource, start, end)
        self.project.do(extractor.get_changes("set_value"))
        expected = dedent("""\
            class Example:
                def run(self):
                    self.set_value()

                def set_value(self):
                    self.value = 1
        """)
        self.assertEqual(expected, resource.read())

    def test_extract_method_with_args_and_returns(self):
        code = dedent("""\
            class AClass(object):
                def a_func(self):
                    a_var = 10
                    another_var = a_var * 3
                    third_var = a_var + another_var
        """)
        start, end = self._convert_line_range_to_offset(code, 4, 4)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            class AClass(object):
                def a_func(self):
                    a_var = 10
                    another_var = self.new_func(a_var)
                    third_var = a_var + another_var

                def new_func(self, a_var):
                    another_var = a_var * 3
                    return another_var
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_args_and_kwargs(self):
        code = dedent("""\
            def a_func(a, *args, **kwargs):
                print(a, args, kwargs)
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 2)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def a_func(a, *args, **kwargs):
                new_func(a, args, kwargs)

            def new_func(a, args, kwargs):
                print(a, args, kwargs)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_with_self_as_argument(self):
        code = dedent("""\
            class AClass(object):
                def a_func(self):
                    print(self)
        """)
        start, end = self._convert_line_range_to_offset(code, 3, 3)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            class AClass(object):
                def a_func(self):
                    self.new_func()

                def new_func(self):
                    print(self)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_with_no_self_as_argument(self):
        code = dedent("""\
            class AClass(object):
                def a_func():
                    print(1)
        """)
        start, end = self._convert_line_range_to_offset(code, 3, 3)
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "new_func")

    def test_extract_method_with_multiple_methods(self):
        code = dedent("""\
            class AClass(object):
                def a_func(self):
                    print(self)

                def another_func(self):
                    pass
        """)
        start, end = self._convert_line_range_to_offset(code, 3, 3)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            class AClass(object):
                def a_func(self):
                    self.new_func()

                def new_func(self):
                    print(self)

                def another_func(self):
                    pass
        """)
        self.assertEqual(expected, refactored)

    def test_extract_function_with_function_returns(self):
        code = dedent("""\
            def a_func():
                def inner_func():
                    pass
                inner_func()
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 3)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def a_func():
                inner_func = new_func()
                inner_func()

            def new_func():
                def inner_func():
                    pass
                return inner_func
        """)
        self.assertEqual(expected, refactored)

    def test_simple_extract_global_function(self):
        code = dedent("""\
            print('one')
            print('two')
            print('three')
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 2)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            print('one')

            def new_func():
                print('two')

            new_func()
            print('three')
        """)
        self.assertEqual(expected, refactored)

    def test_extract_global_function_inside_ifs(self):
        code = dedent("""\
            if True:
                a = 10
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 2)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\

            def new_func():
                a = 10

            if True:
                new_func()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_function_while_inner_function_reads(self):
        code = dedent("""\
            def a_func():
                a_var = 10
                def inner_func():
                    print(a_var)
                return inner_func
        """)
        start, end = self._convert_line_range_to_offset(code, 3, 4)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def a_func():
                a_var = 10
                inner_func = new_func(a_var)
                return inner_func

            def new_func(a_var):
                def inner_func():
                    print(a_var)
                return inner_func
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_bad_range(self):
        code = dedent("""\
            def a_func():
                pass
            a_var = 10
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 3)
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "new_func")

    def test_extract_method_bad_range2(self):
        code = dedent("""\
            class AClass(object):
                pass
        """)
        start, end = self._convert_line_range_to_offset(code, 1, 1)
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "new_func")

    def test_extract_method_empty_region(self):
        code = dedent("""\
            def a_func(arg):
                var = arg + 1
                return var
        """)
        start = code.index("arg + 1")
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, start, "new_func")

    def test_extract_method_whitespace_only_region(self):
        code = dedent("""\
            def a_func(arg):
                var = arg + 1
                return var
        """)
        start = code.index("    var")
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, start + 4, "new_func")

    def test_extract_variable_empty_region(self):
        code = dedent("""\
            def a_func(arg):
                var = arg + 1
                return var
        """)
        start = code.index("arg + 1")
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_variable(code, start, start, "new_var")

    def test_extract_method_containing_return(self):
        code = dedent("""\
            def a_func(arg):
                if arg:
                    return arg * 2
                return 1""")
        start, end = self._convert_line_range_to_offset(code, 2, 4)
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "new_func")

    def test_extract_method_containing_yield(self):
        code = dedent("""\
            def a_func(arg):
                yield arg * 2
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 2)
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "new_func")

    def test_extract_method_containing_incomplete_lines(self):
        code = dedent("""\
            a_var = 20
            another_var = 30
        """)
        start = code.index("20")
        end = code.index("30") + 2
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "new_func")

    def test_extract_method_containing_incomplete_lines2(self):
        code = dedent("""\
            a_var = 20
            another_var = 30
        """)
        start = code.index("20")
        end = code.index("another") + 5
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "new_func")

    def test_extract_method_to_an_existing_function_name(self):
        code = dedent("""\
            def helper():
                return 42

            def a_func(a):
                return a + 1
        """)
        start = code.index("a + 1")
        end = start + len("a + 1")
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "helper")

    def test_extract_method_shadowing_a_used_builtin(self):
        code = dedent("""\
            def a_func(a):
                return a + 1

            print(len([1]))
        """)
        start = code.index("a + 1")
        end = start + len("a + 1")
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "len")

    def test_extract_method_with_the_name_of_a_global_function(self):
        code = dedent("""\
            def helper():
                return 1

            class AClass(object):
                def a_func(self, a):
                    return a + helper()
        """)
        start = code.index("a + helper()")
        end = start + len("a + helper()")
        refactored = self.do_extract_method(code, start, end, "helper")
        expected = dedent("""\
            def helper():
                return 1

            class AClass(object):
                def a_func(self, a):
                    return self.helper(a)

                def helper(self, a):
                    return a + helper()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_in_nested_class_body_to_an_existing_function_name(self):
        code = dedent("""\
            def helper():
                return 42

            class A:
                class B:
                    a = 1 + 2
        """)
        start = code.index("1 + 2")
        end = start + len("1 + 2")
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "helper")

    def test_extract_method_in_nested_class_body_to_an_outer_attribute_name(self):
        code = dedent("""\
            class A:
                helper = 5
                class B:
                    a = 1 + 2
        """)
        start = code.index("1 + 2")
        end = start + len("1 + 2")
        refactored = self.do_extract_method(code, start, end, "helper")
        expected = dedent("""\

            def helper():
                return 1 + 2

            class A:
                helper = 5
                class B:
                    a = helper()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_to_the_name_of_a_local_variable(self):
        code = dedent("""\
            def a_func(a):
                helper = a + 1
                return helper
        """)
        start = code.index("a + 1")
        end = start + len("a + 1")
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "helper")

    def test_extract_method_to_the_name_of_a_parameter(self):
        code = dedent("""\
            def a_func(a, helper):
                return a + 1
        """)
        start = code.index("a + 1")
        end = start + len("a + 1")
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "helper")

    def test_extract_method_to_a_name_in_the_nested_function(self):
        code = dedent("""\
            def a_func():
                def inner(a, helper):
                    return a + 1
                return inner
        """)
        start = code.index("a + 1")
        end = start + len("a + 1")
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "helper")

    def test_global_extract_method_to_a_name_in_an_enclosing_function(self):
        code = dedent("""\
            def a_func(helper):
                def inner(a):
                    return a + 1
                return inner
        """)
        start = code.index("a + 1")
        end = start + len("a + 1")
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "helper", global_=True)

    def test_global_extract_method_to_the_name_of_a_parameter(self):
        code = dedent("""\
            class AClass(object):
                def a_func(self, a, helper):
                    return a + 1
        """)
        start = code.index("a + 1")
        end = start + len("a + 1")
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "helper", global_=True)

    def test_global_extract_variable_to_the_name_of_a_parameter(self):
        code = dedent("""\
            def a_func(helper):
                return 1 + 2
        """)
        start = code.index("1 + 2")
        end = start + len("1 + 2")
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_variable(code, start, end, "helper", global_=True)

    def _extract_global_variable(self, code, selected):
        testmod = self.project.get_file("testmod.py")
        if not testmod.exists():
            # A test can call this for several sources.
            testmod.create()
        testmod.write(code)
        # The last occurrence is extracted.
        start = code.rindex(selected)
        extractor = extract.ExtractVariable(
            self.project, testmod, start, start + len(selected)
        )
        self.project.do(extractor.get_changes("extracted", global_=True))
        return testmod.read()

    def _assert_global_variable_refused(self, code, selected, names):
        with self.assertRaisesRegex(
            rope.base.exceptions.RefactoringError, f"using local names: {names}\\.$"
        ):
            self._extract_global_variable(code, selected)

    def test_global_extract_variable_using_a_class_attribute(self):
        code = dedent("""\
            class A:
                q = 1
                a = q + 2
        """)
        self._assert_global_variable_refused(code, "q + 2", "q")

    def test_global_extract_variable_using_a_name_bound_in_the_class_body(self):
        for statement in [
            "import q",
            "import q.r",
            "from r import s as q",
            "def q(): pass",
            "class q: pass",
            "q: int = 1",
            "q += 1",
            "s = (q := 1)",
            "for q in r: pass",
            "with r as q: pass",
            "while r: q = 1",
            "if r: q = 1",
        ]:
            with self.subTest(statement):
                code = dedent(f"""\
                    q = r = 5
                    class A:
                        {statement}
                        a = q + 2
                """)
                self._assert_global_variable_refused(code, "q + 2", "q")

    def test_global_extract_variable_in_an_except_block_in_the_class_body(self):
        code = dedent("""\
            class A:
                try:
                    import r
                except ImportError as q:
                    a = str(q)
        """)
        self._assert_global_variable_refused(code, "str(q)", "q")

    def test_global_extract_variable_in_a_loop_in_the_class_body(self):
        for loop in ["for i in range(2):", "while i := next(r):"]:
            with self.subTest(loop):
                code = dedent(f"""\
                    q = 5
                    class A:
                        {loop}
                            a = q + i
                            q = 1
                """)
                self._assert_global_variable_refused(code, "q + i", "i, q")

    def test_global_extract_variable_after_a_loop_in_the_class_body(self):
        for loop in ["for i in r:", "while r:"]:
            with self.subTest(loop):
                code = dedent(f"""\
                    q = 5
                    class A:
                        {loop}
                            q = 1
                        else:
                            a = q + 2
                """)
                self._assert_global_variable_refused(code, "q + 2", "q")

    def test_global_extract_variable_using_the_qualified_name_of_the_class(self):
        code = dedent("""\
            class A:
                a = __module__ + __qualname__
        """)
        self._assert_global_variable_refused(
            code, "__module__ + __qualname__", "__module__, __qualname__"
        )

    def test_global_extract_variable_from_an_annotation(self):
        for future in ["", "from __future__ import annotations"]:
            for statement in ["r: list[q] = []", "def r() -> list[q]: pass"]:
                with self.subTest(statement, future=future):
                    code = dedent(f"""\
                        {future}
                        def f():
                            class q: pass
                            {statement}
                    """)
                    self._assert_global_variable_refused(code, "list[q]", "q")

    def test_global_extract_variable_from_the_annotation_of_the_same_name(self):
        code = dedent("""\
            class A:
                q: list[q] = []
        """)
        self._assert_global_variable_refused(code, "list[q]", "q")

    def test_global_extract_variable_in_a_module_with_a_byte_order_mark(self):
        code = "\ufeff" + dedent("""\
            def f(p):
                return p + (1 + 2)
        """)
        self._assert_global_variable_refused(code, "p + (1 + 2)", "p")
        expected = "\ufeff" + dedent("""\
            def f(p):
                return p + (extracted)
            extracted = 1 + 2
        """)
        self.assertEqual(expected, self._extract_global_variable(code, "1 + 2"))

    def test_global_extract_variable_next_to_code_the_compiler_refuses(self):
        code = dedent("""\
            q = 5
            def f():
                return q + 2
            def g():
                q = 1
                global q
        """)
        expected = dedent("""\
            q = 5
            def f():
                return extracted
            extracted = q + 2
            def g():
                q = 1
                global q
        """)
        self.assertEqual(expected, self._extract_global_variable(code, "q + 2"))

    def test_global_extract_variable_from_code_the_compiler_refuses(self):
        code = dedent("""\
            def f():
                q = 1
                global q
                return q + 2
        """)
        with self.assertRaisesRegex(
            rope.base.exceptions.RefactoringError, "Cannot find out if"
        ):
            self._extract_global_variable(code, "q + 2")

    def test_global_extract_variable_in_a_decorator(self):
        code = dedent("""\
            @(lambda r: 5)
            @(lambda q: q or 2)
            def f(): pass
        """)
        self._assert_global_variable_refused(code, "q or 2", "q")
        expected = dedent("""\
            extracted = 5
            @(lambda r: extracted)
            @(lambda q: q or 2)
            def f(): pass
        """)
        self.assertEqual(expected, self._extract_global_variable(code, "5"))

    def test_global_extract_variable_from_a_whole_line(self):
        code = dedent("""\
            q = 5
            def f():
                q + 2
        """)
        expected = dedent("""\
            q = 5
            def f():
                extracted
            extracted = q + 2
        """)
        self.assertEqual(expected, self._extract_global_variable(code, "    q + 2\n"))

    def test_global_extract_variable_on_a_line_with_other_statements(self):
        code = dedent("""\
            q = 5
            a = [
                1
            ]; b = q + 2
        """)
        refactored = self._extract_global_variable(code, "q + 2")
        self.assertIn("extracted = q + 2\n", refactored)
        self.assertIn("]; b = extracted\n", refactored)

    def test_global_extract_variable_using_names_of_a_function(self):
        code = dedent("""\
            def f(p):
                q = 1
                return p + q
        """)
        self._assert_global_variable_refused(code, "p + q", "p, q")

    def test_global_extract_variable_using_the_parameter_of_a_one_line_function(self):
        code = dedent("""\
            q = 5
            def f(q): return q + 2
        """)
        self._assert_global_variable_refused(code, "q + 2", "q")

    def test_global_extract_variable_using_names_of_an_enclosing_function(self):
        code = dedent("""\
            def f(p):
                class A:
                    q = 1
                    def g(self):
                        return self.q + p
        """)
        self._assert_global_variable_refused(code, "self.q + p", "p, self")

    def test_global_extract_variable_using_names_of_a_lambda_or_comprehension(self):
        for expression in [
            "lambda q: q + 2",
            "[q + 2 for q in r]",
            "{1: q + 2 for q in r}",
            "[s for q in r for s in q + 2]",
        ]:
            with self.subTest(expression):
                code = dedent(f"""\
                    q = r = 5
                    a = {expression}
                """)
                self._assert_global_variable_refused(code, "q + 2", "q")

    def test_global_extract_variable_using_a_local_name_in_a_nested_lambda(self):
        code = dedent("""\
            q = 5
            def f(q):
                return lambda: q
        """)
        self._assert_global_variable_refused(code, "lambda: q", "q")

    def test_global_extract_variable_using_super_without_arguments(self):
        code = dedent("""\
            class A:
                def f(self):
                    return super().f()
        """)
        self._assert_global_variable_refused(code, "super().f()", "__class__")

    def test_global_extract_variable_assigning_a_local_name(self):
        code = dedent("""\
            class A:
                a = (q := 1)
        """)
        self._assert_global_variable_refused(code, "q := 1", "q")

    def test_global_extract_variable_assigning_a_global_name(self):
        code = "a = (q := 1)\n"
        expected = dedent("""\
            extracted = (q := 1)
            a = (extracted)
        """)
        self.assertEqual(expected, self._extract_global_variable(code, "q := 1"))

    def test_global_extract_variable_with_await_or_yield(self):
        for function, expression in [
            ("async def f():", "await q"),
            ("async def f():", "[s async for s in q]"),
            ("def f():", "(yield q)"),
            ("def f():", "(yield from q)"),
        ]:
            with self.subTest(expression):
                code = dedent(f"""\
                    q = 5
                    {function}
                        a = {expression}
                """)
                with self.assertRaisesRegex(
                    rope.base.exceptions.RefactoringError, "with await or yield"
                ):
                    self._extract_global_variable(code, expression)

    def test_global_extract_variable_not_from_an_expression(self):
        for statement, selected in [
            ("a = q + 2", "a = q + 2"),
            ("a = q.r.s", "r.s"),
            ("a = 'the q'", "q"),
        ]:
            with self.subTest(statement):
                code = dedent(f"""\
                    q = 5
                    def f():
                        {statement}
                """)
                with self.assertRaisesRegex(
                    rope.base.exceptions.RefactoringError, "a complete expression"
                ):
                    self._extract_global_variable(code, selected)

    def test_global_extract_variable_not_using_the_class_attribute(self):
        for expression in ["lambda: q", "[q for q in r]", "dict(q=r)", "r.q"]:
            with self.subTest(expression):
                code = dedent(f"""\
                    q = r = 5
                    class A:
                        q: int
                        s = q = 1
                        a = {expression}
                """)
                expected = dedent(f"""\
                    q = r = 5
                    extracted = {expression}
                    class A:
                        q: int
                        s = q = 1
                        a = extracted
                """)
                refactored = self._extract_global_variable(code, expression)
                self.assertEqual(expected, refactored)

    def test_global_extract_variable_inside_a_nested_scope_in_the_class_body(self):
        for statement in [
            "a = [q + 2 for _ in range(3)]",
            "a = lambda: q + 2",
            "def a(self): return q + 2",
            "class B: a = q + 2",
        ]:
            with self.subTest(statement):
                code = dedent(f"""\
                    q = 5
                    class A:
                        q = 1
                        {statement}
                """)
                refactored = self._extract_global_variable(code, "q + 2")
                self.assertIn("\nextracted = q + 2\n", refactored)
                self.assertIn(statement.replace("q + 2", "extracted"), refactored)

    def test_global_extract_variable_before_the_class_attribute_is_bound(self):
        for statement in [
            "q = q + 2",
            "q += q + 2",
            "q: int = q + 2",
            "for q in q + 2: pass",
            "class q(q + 2): pass",
            "def q(self, r=q + 2): pass",
        ]:
            with self.subTest(statement):
                code = dedent(f"""\
                    q = 5
                    class A:
                        q: int
                        {statement}
                """)
                expected = dedent(f"""\
                    q = 5
                    extracted = q + 2
                    class A:
                        q: int
                        {statement.replace("q + 2", "extracted")}
                """)
                self.assertEqual(expected, self._extract_global_variable(code, "q + 2"))

    def test_global_extract_variable_in_the_branch_not_binding_the_name(self):
        code = dedent("""\
            q = 5
            class A:
                if q == 1:
                    q = 1
                else:
                    a = q + 2
        """)
        expected = dedent("""\
            q = 5
            extracted = q + 2
            class A:
                if q == 1:
                    q = 1
                else:
                    a = extracted
        """)
        self.assertEqual(expected, self._extract_global_variable(code, "q + 2"))

    def test_global_extract_variable_using_a_declared_global(self):
        code = dedent("""\
            q = 5
            def f():
                global q
                return q + 2
        """)
        expected = dedent("""\
            q = 5
            def f():
                global q
                return extracted
            extracted = q + 2
        """)
        self.assertEqual(expected, self._extract_global_variable(code, "q + 2"))

    def test_extract_method_in_class_body_to_the_name_of_an_attribute(self):
        code = dedent("""\
            class AClass(object):
                helper = 5
                a = 1 + 2
        """)
        start = code.index("1 + 2")
        end = start + len("1 + 2")
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "helper")

    def test_global_extract_method_with_the_name_of_another_method(self):
        code = dedent("""\
            class AClass(object):
                def helper(self):
                    pass
                def a_func(self, a):
                    return a + 1
        """)
        start = code.index("a + 1")
        end = start + len("a + 1")
        refactored = self.do_extract_method(code, start, end, "helper", global_=True)
        expected = dedent("""\
            class AClass(object):
                def helper(self):
                    pass
                def a_func(self, a):
                    return helper(a)

            def helper(a):
                return a + 1
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_with_the_name_of_a_local_variable(self):
        code = dedent("""\
            class AClass(object):
                def a_func(self, a):
                    helper = a + 1
                    return helper
        """)
        start = code.index("a + 1")
        end = start + len("a + 1")
        refactored = self.do_extract_method(code, start, end, "helper")
        expected = dedent("""\
            class AClass(object):
                def a_func(self, a):
                    helper = self.helper(a)
                    return helper

                def helper(self, a):
                    return a + 1
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_overriding_an_inherited_method(self):
        code = dedent("""\
            class Base(object):
                def helper(self):
                    pass

            class AClass(Base):
                def a_func(self):
                    return 1 + 2
        """)
        start = code.index("1 + 2")
        end = start + len("1 + 2")
        refactored = self.do_extract_method(code, start, end, "helper")
        expected = dedent("""\
            class Base(object):
                def helper(self):
                    pass

            class AClass(Base):
                def a_func(self):
                    return self.helper()

                def helper(self):
                    return 1 + 2
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_to_an_existing_method_name(self):
        code = dedent("""\
            class AClass(object):
                def helper(self):
                    pass
                def a_func(self):
                    return 1 + 2
        """)
        start = code.index("1 + 2")
        end = start + len("1 + 2")
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "helper")

    def test_extract_similar_to_the_name_of_a_parameter_of_another_function(self):
        code = dedent("""\
            def f(a):
                return a + 1
            def g(a, helper):
                return a + 1
        """)
        start = code.index("a + 1")
        end = start + len("a + 1")
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "helper", similar=True)

    def test_extract_similar_variable_to_the_name_of_a_nested_parameter(self):
        code = dedent("""\
            def f():
                a = 1 + 2
                def g(helper):
                    return 1 + 2
        """)
        start = code.index("1 + 2")
        end = start + len("1 + 2")
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_variable(code, start, end, "helper", similar=True)

    def test_extract_similar_with_a_name_in_an_unrelated_function(self):
        code = dedent("""\
            def f(a):
                return a + 1
            def g(helper):
                return helper
        """)
        start = code.index("a + 1")
        end = start + len("a + 1")
        refactored = self.do_extract_method(code, start, end, "helper", similar=True)
        expected = dedent("""\
            def f(a):
                return helper(a)

            def helper(a):
                return a + 1
            def g(helper):
                return helper
        """)
        self.assertEqual(expected, refactored)

    def test_extract_similar_method_with_the_name_of_a_parameter(self):
        code = dedent("""\
            class AClass(object):
                def f(self, a):
                    return a + 1
                def g(self, a, helper):
                    return a + 1
        """)
        start = code.index("a + 1")
        end = start + len("a + 1")
        refactored = self.do_extract_method(code, start, end, "helper", similar=True)
        expected = dedent("""\
            class AClass(object):
                def f(self, a):
                    return self.helper(a)

                def helper(self, a):
                    return a + 1
                def g(self, a, helper):
                    return self.helper(a)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_variable_to_an_existing_parameter_name(self):
        code = dedent("""\
            def a_func(a, b):
                c = a * 2
                return c + b
        """)
        start = code.index("a * 2")
        end = start + len("a * 2")
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_variable(code, start, end, "b")

    def test_extract_variable_shadowing_a_used_global(self):
        code = dedent("""\
            LIMIT = 3
            def a_func(a):
                c = a * 2
                return c + LIMIT
        """)
        start = code.index("a * 2")
        end = start + len("a * 2")
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_variable(code, start, end, "LIMIT")

    def test_extract_variable_to_a_name_used_in_another_function(self):
        code = dedent("""\
            def another_func():
                b = 1
                return b

            def a_func(a):
                return a * 2
        """)
        start = code.index("a * 2")
        end = start + len("a * 2")
        refactored = self.do_extract_variable(code, start, end, "b")
        expected = dedent("""\
            def another_func():
                b = 1
                return b

            def a_func(a):
                b = a * 2
                return b
        """)
        self.assertEqual(expected, refactored)

    def test_extract_function_and_argument_as_parameter(self):
        code = dedent("""\
            def a_func(arg):
                print(arg)
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 2)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def a_func(arg):
                new_func(arg)

            def new_func(arg):
                print(arg)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_function_and_end_as_the_start_of_a_line(self):
        code = dedent("""\
            print("hey")
            if True:
                pass
        """)
        start = 0
        end = code.index("\n") + 1
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\

            def new_func():
                print("hey")

            new_func()
            if True:
                pass
        """)
        self.assertEqual(expected, refactored)

    def test_extract_function_and_indented_blocks(self):
        code = dedent("""\
            def a_func(arg):
                if True:
                    if True:
                        print(arg)
        """)
        start, end = self._convert_line_range_to_offset(code, 3, 4)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def a_func(arg):
                if True:
                    new_func(arg)

            def new_func(arg):
                if True:
                    print(arg)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_and_multi_line_headers(self):
        code = dedent("""\
            def a_func(
                       arg):
                print(arg)
        """)
        start, end = self._convert_line_range_to_offset(code, 3, 3)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def a_func(
                       arg):
                new_func(arg)

            def new_func(arg):
                print(arg)
        """)
        self.assertEqual(expected, refactored)

    def test_single_line_extract_function(self):
        code = dedent("""\
            a_var = 10 + 20
        """)
        start = code.index("10")
        end = code.index("20") + 2
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\

            def new_func():
                return 10 + 20

            a_var = new_func()
        """)
        self.assertEqual(expected, refactored)

    def test_single_line_extract_function2(self):
        code = dedent("""\
            def a_func():
                a = 10
                b = a * 20
        """)
        start = code.rindex("a")
        end = code.index("20") + 2
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def a_func():
                a = 10
                b = new_func(a)

            def new_func(a):
                return a * 20
        """)
        self.assertEqual(expected, refactored)

    def test_single_line_extract_method_and_logical_lines(self):
        code = dedent("""\
            a_var = 10 +\\
                20
        """)
        start = code.index("10")
        end = code.index("20") + 2
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\

            def new_func():
                return 10 + 20

            a_var = new_func()
        """)
        self.assertEqual(expected, refactored)

    def test_single_line_extract_method_and_logical_lines2(self):
        code = dedent("""\
            a_var = (10,\\
                20)
        """)
        start = code.index("10") - 1
        end = code.index("20") + 3
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\

            def new_func():
                return (10, 20)

            a_var = new_func()
        """)
        self.assertEqual(expected, refactored)

    def test_single_line_extract_method_with_large_multiline_expression(self):
        code = dedent("""\
            a_var = func(
                {
                    "hello": 1,
                    "world": 2,
                },
                blah=foo,
            )
        """)
        start = code.index("{") - 1
        end = code.index("}") + 1
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\

            def new_func():
                return {
                    "hello": 1,
                    "world": 2,
                }

            a_var = func(
                new_func(),
                blah=foo,
            )
        """)
        self.assertEqual(expected, refactored)

    def test_single_line_extract_method(self):
        code = dedent("""\
            class AClass(object):

                def a_func(self):
                    a = 10
                    b = a * a
        """)
        start = code.rindex("=") + 2
        end = code.rindex("a") + 1
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            class AClass(object):

                def a_func(self):
                    a = 10
                    b = self.new_func(a)

                def new_func(self, a):
                    return a * a
        """)
        self.assertEqual(expected, refactored)

    def test_single_line_extract_function_if_condition(self):
        code = dedent("""\
            if True:
                pass
        """)
        start = code.index("True")
        end = code.index("True") + 4
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\

            def new_func():
                return True

            if new_func():
                pass
        """)
        self.assertEqual(expected, refactored)

    def test_unneeded_params(self):
        code = dedent("""\
            class A(object):
                def a_func(self):
                    a_var = 10
                    a_var += 2
        """)
        start = code.rindex("2")
        end = code.rindex("2") + 1
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            class A(object):
                def a_func(self):
                    a_var = 10
                    a_var += self.new_func()

                def new_func(self):
                    return 2
        """)
        self.assertEqual(expected, refactored)

    def test_breaks_and_continues_inside_loops(self):
        code = dedent("""\
            def a_func():
                for i in range(10):
                    continue
        """)
        start = code.index("for")
        end = len(code) - 1
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def a_func():
                new_func()

            def new_func():
                for i in range(10):
                    continue
        """)
        self.assertEqual(expected, refactored)

    def test_breaks_and_continues_outside_loops(self):
        code = dedent("""\
            def a_func():
                for i in range(10):
                    a = i
                    continue
        """)
        start = code.index("a = i")
        end = len(code) - 1
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "new_func")

    def test_for_loop_variable_scope(self):
        code = dedent("""\
            def my_func():
                i = 0
                for dummy in range(10):
                    i += 1
                    print(i)
        """)
        start, end = self._convert_line_range_to_offset(code, 4, 5)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def my_func():
                i = 0
                for dummy in range(10):
                    i = new_func(i)

            def new_func(i):
                i += 1
                print(i)
                return i
        """)
        self.assertEqual(expected, refactored)

    def test_for_loop_variable_scope_read_then_write(self):
        code = dedent("""\
            def my_func():
                i = 0
                for dummy in range(10):
                    a = i + 1
                    i = a + 1
        """)
        start, end = self._convert_line_range_to_offset(code, 4, 5)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def my_func():
                i = 0
                for dummy in range(10):
                    i = new_func(i)

            def new_func(i):
                a = i + 1
                i = a + 1
                return i
        """)
        self.assertEqual(expected, refactored)

    def test_for_loop_variable_scope_write_then_read(self):
        code = dedent("""\
            def my_func():
                i = 0
                for dummy in range(10):
                    i = 'hello'
                    print(i)
        """)
        start, end = self._convert_line_range_to_offset(code, 4, 5)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def my_func():
                i = 0
                for dummy in range(10):
                    new_func()

            def new_func():
                i = 'hello'
                print(i)
        """)
        self.assertEqual(expected, refactored)

    def test_for_loop_variable_scope_write_only(self):
        code = dedent("""\
            def my_func():
                i = 0
                for num in range(10):
                    i = 'hello' + num
                    print(i)
        """)
        start, end = self._convert_line_range_to_offset(code, 4, 4)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def my_func():
                i = 0
                for num in range(10):
                    i = new_func(num)
                    print(i)

            def new_func(num):
                i = 'hello' + num
                return i
        """)
        self.assertEqual(expected, refactored)

    def test_variable_writes_followed_by_variable_reads_after_extraction(self):
        code = dedent("""\
            def a_func():
                a = 1
                a = 2
                b = a
        """)
        start = code.index("a = 1")
        end = code.index("a = 2") - 1
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def a_func():
                new_func()
                a = 2
                b = a

            def new_func():
                a = 1
        """)
        self.assertEqual(expected, refactored)

    def test_var_writes_followed_by_var_reads_inside_extraction(self):
        code = dedent("""\
            def a_func():
                a = 1
                a = 2
                b = a
        """)
        start = code.index("a = 2")
        end = len(code) - 1
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def a_func():
                a = 1
                new_func()

            def new_func():
                a = 2
                b = a
        """)
        self.assertEqual(expected, refactored)

    def test_extract_variable(self):
        code = dedent("""\
            a_var = 10 + 20
        """)
        start = code.index("10")
        end = code.index("20") + 2
        refactored = self.do_extract_variable(code, start, end, "new_var")
        expected = dedent("""\
            new_var = 10 + 20
            a_var = new_var
        """)
        self.assertEqual(expected, refactored)

    def test_extract_variable_f_string(self):
        code = dedent("""\
            foo(f"abc {a_var} def", 10)
        """)
        start = code.index('f"')
        end = code.index('def"') + 4
        refactored = self.do_extract_variable(code, start, end, "new_var")
        expected = dedent("""\
            new_var = f"abc {a_var} def"
            foo(new_var, 10)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_variable_multiple_lines(self):
        code = dedent("""\
            a = 1
            b = 2
        """)
        start = code.index("1")
        end = code.index("1") + 1
        refactored = self.do_extract_variable(code, start, end, "c")
        expected = dedent("""\
            c = 1
            a = c
            b = 2
        """)
        self.assertEqual(expected, refactored)

    def test_extract_variable_in_the_middle_of_statements(self):
        code = dedent("""\
            a = 1 + 2
        """)
        start = code.index("1")
        end = code.index("1") + 1
        refactored = self.do_extract_variable(code, start, end, "c")
        expected = dedent("""\
            c = 1
            a = c + 2
        """)
        self.assertEqual(expected, refactored)

    def test_extract_variable_for_a_tuple(self):
        code = dedent("""\
            a = 1, 2
        """)
        start = code.index("1")
        end = code.index("2") + 1
        refactored = self.do_extract_variable(code, start, end, "c")
        expected = dedent("""\
            c = 1, 2
            a = c
        """)
        self.assertEqual(expected, refactored)

    def test_extract_variable_for_a_string(self):
        code = dedent("""\
            def a_func():
                a = "hey!"
        """)
        start = code.index('"')
        end = code.rindex('"') + 1
        refactored = self.do_extract_variable(code, start, end, "c")
        expected = dedent("""\
            def a_func():
                c = "hey!"
                a = c
        """)
        self.assertEqual(expected, refactored)

    def test_extract_variable_inside_ifs(self):
        code = dedent("""\
            if True:
                a = 1 + 2
        """)
        start = code.index("1")
        end = code.rindex("2") + 1
        refactored = self.do_extract_variable(code, start, end, "b")
        expected = dedent("""\
            if True:
                b = 1 + 2
                a = b
        """)
        self.assertEqual(expected, refactored)

    def test_extract_variable_inside_ifs_and_logical_lines(self):
        code = dedent("""\
            if True:
                a = (3 +
            (1 + 2))
        """)
        start = code.index("1")
        end = code.index("2") + 1
        refactored = self.do_extract_variable(code, start, end, "b")
        expected = dedent("""\
            if True:
                b = 1 + 2
                a = (3 +
            (b))
        """)
        self.assertEqual(expected, refactored)

    # TODO: Handle when extracting a subexpression
    def xxx_test_extract_variable_for_a_subexpression(self):
        code = dedent("""\
            a = 3 + 1 + 2
        """)
        start = code.index("1")
        end = code.index("2") + 1
        refactored = self.do_extract_variable(code, start, end, "b")
        expected = dedent("""\
            b = 1 + 2
            a = 3 + b
        """)
        self.assertEqual(expected, refactored)

    def test_extract_variable_starting_from_the_start_of_the_line(self):
        code = dedent("""\
            a_dict = {1: 1}
            a_dict.values().count(1)
        """)
        start = code.rindex("a_dict")
        end = code.index("count") - 1
        refactored = self.do_extract_variable(code, start, end, "values")
        expected = dedent("""\
            a_dict = {1: 1}
            values = a_dict.values()
            values.count(1)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_variable_on_the_last_line_of_a_function(self):
        code = dedent("""\
            def f():
                a_var = {}
                a_var.keys()
        """)
        start = code.rindex("a_var")
        end = code.index(".keys")
        refactored = self.do_extract_variable(code, start, end, "new_var")
        expected = dedent("""\
            def f():
                a_var = {}
                new_var = a_var
                new_var.keys()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_variable_on_the_indented_function_statement(self):
        code = dedent("""\
            def f():
                if True:
                    a_var = 1 + 2
        """)
        start = code.index("1")
        end = code.index("2") + 1
        refactored = self.do_extract_variable(code, start, end, "new_var")
        expected = dedent("""\
            def f():
                if True:
                    new_var = 1 + 2
                    a_var = new_var
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_on_the_last_line_of_a_function(self):
        code = dedent("""\
            def f():
                a_var = {}
                a_var.keys()
        """)
        start = code.rindex("a_var")
        end = code.index(".keys")
        refactored = self.do_extract_method(code, start, end, "new_f")
        expected = dedent("""\
            def f():
                a_var = {}
                new_f(a_var).keys()

            def new_f(a_var):
                return a_var
        """)
        self.assertEqual(expected, refactored)

    def test_raising_exception_when_on_incomplete_variables(self):
        code = dedent("""\
            a_var = 10 + 20
        """)
        start = code.index("10") + 1
        end = code.index("20") + 2
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "new_func")

    def test_raising_exception_when_on_incomplete_variables_on_end(self):
        code = dedent("""\
            a_var = 10 + 20
        """)
        start = code.index("10")
        end = code.index("20") + 1
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "new_func")

    def test_raising_exception_on_bad_parens(self):
        code = dedent("""\
            a_var = (10 + 20) + 30
        """)
        start = code.index("20")
        end = code.index("30") + 2
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "new_func")

    def test_raising_exception_on_bad_operators(self):
        code = dedent("""\
            a_var = 10 + 20 + 30
        """)
        start = code.index("10")
        end = code.rindex("+") + 1
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "new_func")

    # FIXME: Extract method should be more intelligent about bad ranges
    def xxx_test_raising_exception_on_function_parens(self):
        code = dedent("""\
            a = range(10)""")
        start = code.index("(")
        end = code.rindex(")") + 1
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "new_func")

    def test_raising_exception_on_incomplete_block(self):
        code = dedent("""\
            if True:
                a = 1
                b = 2
        """)
        start = code.index("if")
        end = code.index("1") + 1
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "new_func")

    def test_raising_exception_on_incomplete_block_2(self):
        code = dedent("""\
            if True:
                a = 1
            #
                b = 2
        """)
        start = code.index("if")
        end = code.index("1") + 1
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "new_func")

    def test_raising_exception_on_incomplete_block_3(self):
        code = dedent("""\
            if True:
                a = 1

                b = 2
        """)
        start = code.index("if")
        end = code.index("1") + 1
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "new_func")

    def test_raising_exception_on_incomplete_block_4(self):
        code = dedent("""\
                #
            if True:
                a = 1
                b = 2
        """)
        start = code.index("#")
        end = code.index("1") + 1
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "new_func")

    def test_raising_exception_on_incomplete_block_5(self):
        code = dedent("""\
            if True:
                if 0:
                    a = 1
        """)
        start = code.index("if")
        end = code.index("0:") + 2
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "new_func")

    def test_extract_method_and_extra_blank_lines(self):
        code = dedent("""\

            print(1)
        """)
        refactored = self.do_extract_method(code, 0, len(code), "new_f")
        expected = dedent("""\


            def new_f():
                print(1)

            new_f()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_f_string_extract_method(self):
        code = dedent("""\
            def func(a_var):
                foo(f"abc {a_var}", 10)
        """)
        start = code.index('f"')
        end = code.index('}"') + 2
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def func(a_var):
                foo(new_func(a_var), 10)

            def new_func(a_var):
                return f"abc {a_var}"
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_f_string_extract_method_complex_expression(self):
        code = dedent("""\
            def func(a_var):
                b_var = int
                c_var = 10
                fill = 10
                foo(f"abc {a_var + f'{b_var(a_var)}':{fill}16}" f"{c_var}", 10)
        """)
        start = code.index('f"')
        end = code.index('c_var}"') + 7
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def func(a_var):
                b_var = int
                c_var = 10
                fill = 10
                foo(new_func(a_var, b_var, c_var, fill), 10)

            def new_func(a_var, b_var, c_var, fill):
                return f"abc {a_var + f'{b_var(a_var)}':{fill}16}" f"{c_var}"
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_f_string_false_comment(self):
        code = dedent("""\
            def func(a_var):
                foo(f"abc {a_var} # ", 10)
        """)
        start = code.index('f"')
        end = code.index('# "') + 3
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def func(a_var):
                foo(new_func(a_var), 10)

            def new_func(a_var):
                return f"abc {a_var} # "
        """)
        self.assertEqual(expected, refactored)

    @unittest.expectedFailure
    def test_extract_method_f_string_false_format_value_in_regular_string(self):
        code = dedent("""\
            def func(a_var):
                b_var = 1
                foo(f"abc {a_var} " "{b_var}" f"{b_var} def", 10)
        """)
        start = code.index('f"')
        end = code.index('def"') + 4
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def func(a_var):
                b_var = 1
                foo(new_func(a_var, b_var), 10)

            def new_func(a_var, b_var):
                return f"abc {a_var} " "{b_var}" f"{b_var} def"
        """)
        self.assertEqual(expected, refactored)

    def test_variable_writes_in_the_same_line_as_variable_read(self):
        code = dedent("""\
            a = 1
            a = 1 + a
        """)
        start = code.index("\n") + 1
        end = len(code)
        refactored = self.do_extract_method(code, start, end, "new_f", global_=True)
        expected = dedent("""\
            a = 1

            def new_f(a):
                a = 1 + a

            new_f(a)
        """)
        self.assertEqual(expected, refactored)

    def test_variable_writes_in_the_same_line_as_variable_read2(self):
        code = dedent("""\
            a = 1
            a += 1
        """)
        start = code.index("\n") + 1
        end = len(code)
        refactored = self.do_extract_method(code, start, end, "new_f", global_=True)
        expected = dedent("""\
            a = 1

            def new_f(a):
                a += 1

            new_f(a)
        """)
        self.assertEqual(expected, refactored)

    def test_variable_writes_in_the_same_line_as_variable_read3(self):
        code = dedent("""\
            a = 1
            a += 1
            print(a)
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 2)
        refactored = self.do_extract_method(code, start, end, "new_f")
        expected = dedent("""\
            a = 1

            def new_f(a):
                a += 1
                return a

            a = new_f(a)
            print(a)
        """)
        self.assertEqual(expected, refactored)

    def test_variable_writes_only(self):
        code = dedent("""\
            i = 1
            print(i)
        """)
        start, end = self._convert_line_range_to_offset(code, 1, 1)
        refactored = self.do_extract_method(code, start, end, "new_f")
        expected = dedent("""\

            def new_f():
                i = 1
                return i

            i = new_f()
            print(i)
        """)
        self.assertEqual(expected, refactored)

    def test_variable_and_similar_expressions(self):
        code = dedent("""\
            a = 1
            b = 1
        """)
        start = code.index("1")
        end = start + 1
        refactored = self.do_extract_variable(code, start, end, "one", similar=True)
        expected = dedent("""\
            one = 1
            a = one
            b = one
        """)
        self.assertEqual(expected, refactored)

    def test_definition_should_appear_before_the_first_use(self):
        code = dedent("""\
            a = 1
            b = 1
        """)
        start = code.rindex("1")
        end = start + 1
        refactored = self.do_extract_variable(code, start, end, "one", similar=True)
        expected = dedent("""\
            one = 1
            a = one
            b = one
        """)
        self.assertEqual(expected, refactored)

    def test_get_similar_occurrences_for_variable(self):
        code = dedent("""\
            a = 1
            b = 1
        """)
        testmod = testutils.create_module(self.project, "testmod")
        testmod.write(code)
        start = code.index("1")
        extractor = extract.ExtractVariable(self.project, testmod, start, start + 1)

        self.assertEqual(2, extractor._get_similar_occurrences())

    def test_get_similar_occurrences_for_method(self):
        code = dedent("""\
            a = 1
            b = 1
        """)
        testmod = testutils.create_module(self.project, "testmod")
        testmod.write(code)
        start = code.index("1")
        extractor = extract.ExtractMethod(self.project, testmod, start, start + 1)

        self.assertEqual(2, extractor._get_similar_occurrences())

    def test_get_similar_occurrences_in_instance_method(self):
        code = dedent("""\
            class C:
                def f(self):
                    return 1 + 2

                def g(self):
                    return 1 + 2
        """)
        testmod = testutils.create_module(self.project, "testmod")
        testmod.write(code)
        start = code.index("1 + 2")
        extractor = extract.ExtractMethod(
            self.project, testmod, start, start + len("1 + 2")
        )

        self.assertEqual(2, extractor._get_similar_occurrences())

    def test_get_similar_occurrences_in_static_method(self):
        code = dedent("""\
            class C:
                @staticmethod
                def f():
                    return 1 + 2

                @staticmethod
                def g():
                    return 1 + 2
        """)
        testmod = testutils.create_module(self.project, "testmod")
        testmod.write(code)
        start = code.index("1 + 2")
        extractor = extract.ExtractMethod(
            self.project, testmod, start, start + len("1 + 2")
        )

        self.assertEqual(2, extractor._get_similar_occurrences())

    def test_get_similar_occurrences_in_class_method(self):
        code = dedent("""\
            class C:
                @classmethod
                def f(cls):
                    return 1 + 2

                @classmethod
                def g(cls):
                    return 1 + 2
        """)
        testmod = testutils.create_module(self.project, "testmod")
        testmod.write(code)
        start = code.index("1 + 2")
        extractor = extract.ExtractMethod(
            self.project, testmod, start, start + len("1 + 2")
        )

        self.assertEqual(2, extractor._get_similar_occurrences())

    def test_get_similar_occurrences_with_no_other_matches(self):
        code = dedent("""\
            a = 1
        """)
        testmod = testutils.create_module(self.project, "testmod")
        testmod.write(code)
        start = code.index("1")
        extractor = extract.ExtractMethod(self.project, testmod, start, start + 1)

        self.assertEqual(1, extractor._get_similar_occurrences())

    def test_extract_method_and_similar_expressions(self):
        code = dedent("""\
            a = 1
            b = 1
        """)
        start = code.index("1")
        end = start + 1
        refactored = self.do_extract_method(code, start, end, "one", similar=True)
        expected = dedent("""\

            def one():
                return 1

            a = one()
            b = one()
        """)
        self.assertEqual(expected, refactored)

    def test_simple_extract_method_and_similar_statements(self):
        code = dedent("""\
            class AClass(object):

                def func1(self):
                    a = 1 + 2
                    b = a
                def func2(self):
                    a = 1 + 2
                    b = a
        """)
        start, end = self._convert_line_range_to_offset(code, 4, 4)
        refactored = self.do_extract_method(code, start, end, "new_func", similar=True)
        expected = dedent("""\
            class AClass(object):

                def func1(self):
                    a = self.new_func()
                    b = a

                def new_func(self):
                    a = 1 + 2
                    return a
                def func2(self):
                    a = self.new_func()
                    b = a
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_and_similar_statements2(self):
        code = dedent("""\
            class AClass(object):

                def func1(self, p1):
                    a = p1 + 2
                def func2(self, p2):
                    a = p2 + 2
        """)
        start = code.rindex("p1")
        end = code.index("2\n") + 1
        refactored = self.do_extract_method(code, start, end, "new_func", similar=True)
        expected = dedent("""\
            class AClass(object):

                def func1(self, p1):
                    a = self.new_func(p1)

                def new_func(self, p1):
                    return p1 + 2
                def func2(self, p2):
                    a = self.new_func(p2)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_and_similar_sttemnts_return_is_different(self):
        code = dedent("""\
            class AClass(object):

                def func1(self, p1):
                    a = p1 + 2
                def func2(self, p2):
                    self.attr = p2 + 2
        """)
        start = code.rindex("p1")
        end = code.index("2\n") + 1
        refactored = self.do_extract_method(code, start, end, "new_func", similar=True)
        expected = dedent("""\
            class AClass(object):

                def func1(self, p1):
                    a = self.new_func(p1)

                def new_func(self, p1):
                    return p1 + 2
                def func2(self, p2):
                    self.attr = self.new_func(p2)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_and_similar_sttemnts_overlapping_regions(self):
        code = dedent("""\
            def func(p):
                a = p
                b = a
                c = b
                d = c
                return d""")
        start = code.index("a")
        end = code.rindex("a") + 1
        refactored = self.do_extract_method(code, start, end, "new_func", similar=True)
        expected = dedent("""\
            def func(p):
                b = new_func(p)
                d = new_func(b)
                return d
            def new_func(p):
                a = p
                b = a
                return b
        """)
        self.assertEqual(expected, refactored)

    def test_definition_should_appear_where_it_is_visible(self):
        code = dedent("""\
            if True:
                a = 1
            else:
                b = 1
        """)
        start = code.rindex("1")
        end = start + 1
        refactored = self.do_extract_variable(code, start, end, "one", similar=True)
        expected = dedent("""\
            one = 1
            if True:
                a = one
            else:
                b = one
        """)
        self.assertEqual(expected, refactored)

    def test_extract_variable_and_similar_statements_in_classes(self):
        code = dedent("""\
            class AClass(object):

                def func1(self):
                    a = 1
                def func2(self):
                    b = 1
        """)
        start = code.index(" 1") + 1
        refactored = self.do_extract_variable(
            code, start, start + 1, "one", similar=True
        )
        expected = dedent("""\
            class AClass(object):

                def func1(self):
                    one = 1
                    a = one
                def func2(self):
                    b = 1
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_in_staticmethods(self):
        code = dedent("""\
            class AClass(object):

                @staticmethod
                def func2():
                    b = 1
        """)
        start = code.index(" 1") + 1
        refactored = self.do_extract_method(code, start, start + 1, "one", similar=True)
        expected = dedent("""\
            class AClass(object):

                @staticmethod
                def func2():
                    b = AClass.one()

                @staticmethod
                def one():
                    return 1
        """)
        self.assertEqual(expected, refactored)

    def test_extract_normal_method_with_staticmethods(self):
        code = dedent("""\
            class AClass(object):

                @staticmethod
                def func1():
                    b = 1
                def func2(self):
                    b = 1
        """)
        start = code.rindex(" 1") + 1
        refactored = self.do_extract_method(code, start, start + 1, "one", similar=True)
        expected = dedent("""\
            class AClass(object):

                @staticmethod
                def func1():
                    b = 1
                def func2(self):
                    b = self.one()

                def one(self):
                    return 1
        """)
        self.assertEqual(expected, refactored)

    def test_extract_similar_in_normal_method_skips_nested_classes(self):
        code = dedent("""\
            class AClass(object):

                def func1(self, n):
                    return (n * 2) + 1

                class Nested(object):

                    def func2(self, n):
                        return (n * 2) + 2

                def func3(self, n):
                    return (n * 2) + 3
        """)
        start = code.index("(n * 2)")
        end = start + len("(n * 2)")
        refactored = self.do_extract_method(code, start, end, "one", similar=True)
        expected = dedent("""\
            class AClass(object):

                def func1(self, n):
                    return (self.one(n)) + 1

                def one(self, n):
                    return (n * 2)

                class Nested(object):

                    def func2(self, n):
                        return (n * 2) + 2

                def func3(self, n):
                    return (self.one(n)) + 3
        """)
        self.assertEqual(expected, refactored)

    def test_extract_similar_to_staticmethod_skips_nested_classes(self):
        code = dedent("""\
            class AClass(object):

                def func(self, n):
                    return (n * 2) + 1

                class Nested(object):
                    pass
        """)
        start = code.index("(n * 2)")
        end = start + len("(n * 2)")
        refactored = self.do_extract_method(code, start, end, "$one", similar=True)
        expected = dedent("""\
            class AClass(object):

                def func(self, n):
                    return (AClass.one(n)) + 1

                @staticmethod
                def one(n):
                    return (n * 2)

                class Nested(object):
                    pass
        """)
        self.assertEqual(expected, refactored)

    def test_extract_variable_with_no_new_lines_at_the_end(self):
        code = "a_var = 10"
        start = code.index("10")
        end = start + 2
        refactored = self.do_extract_variable(code, start, end, "new_var")
        expected = dedent("""\
            new_var = 10
            a_var = new_var""")
        self.assertEqual(expected, refactored)

    def test_extract_method_containing_return_in_functions(self):
        code = dedent("""\
            def f(arg):
                return arg
            print(f(1))
        """)
        start, end = self._convert_line_range_to_offset(code, 1, 3)
        refactored = self.do_extract_method(code, start, end, "a_func")
        expected = dedent("""\

            def a_func():
                def f(arg):
                    return arg
                print(f(1))

            a_func()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_and_varying_first_parameter(self):
        code = dedent("""\
            class C(object):
                def f1(self):
                    print(str(self))
                def f2(self):
                    print(str(1))
        """)
        start = code.index("print(") + 6
        end = code.index("))\n") + 1
        refactored = self.do_extract_method(code, start, end, "to_str", similar=True)
        expected = dedent("""\
            class C(object):
                def f1(self):
                    print(self.to_str())

                def to_str(self):
                    return str(self)
                def f2(self):
                    print(str(1))
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_when_an_attribute_exists_in_function_scope(self):
        code = dedent("""\
            class A(object):
                def func(self):
                    pass
            a = A()
            def f():
                func = a.func()
                print(func)
        """)

        start, end = self._convert_line_range_to_offset(code, 6, 6)
        refactored = self.do_extract_method(code, start, end, "g")
        refactored = refactored[refactored.index("A()") + 4 :]
        expected = dedent("""\
            def f():
                func = g()
                print(func)

            def g():
                func = a.func()
                return func
        """)
        self.assertEqual(expected, refactored)

    def test_global_option_for_extract_method(self):
        code = dedent("""\
            def a_func():
                print(1)
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 2)
        refactored = self.do_extract_method(code, start, end, "extracted", global_=True)
        expected = dedent("""\
            def a_func():
                extracted()

            def extracted():
                print(1)
        """)
        self.assertEqual(expected, refactored)

    def test_global_extract_method(self):
        code = dedent("""\
            class AClass(object):

                def a_func(self):
                    print(1)
        """)
        start, end = self._convert_line_range_to_offset(code, 4, 4)
        refactored = self.do_extract_method(code, start, end, "new_func", global_=True)
        expected = dedent("""\
            class AClass(object):

                def a_func(self):
                    new_func()

            def new_func():
                print(1)
        """)
        self.assertEqual(expected, refactored)

    def test_global_extract_method_with_multiple_methods(self):
        code = dedent("""\
            class AClass(object):
                def a_func(self):
                    print(1)

                def another_func(self):
                    pass
        """)
        start, end = self._convert_line_range_to_offset(code, 3, 3)
        refactored = self.do_extract_method(code, start, end, "new_func", global_=True)
        expected = dedent("""\
            class AClass(object):
                def a_func(self):
                    new_func()

                def another_func(self):
                    pass

            def new_func():
                print(1)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_in_class_body(self):
        code = dedent("""\
            class TSV:
                delimiter = "\\t"

            print(TSV.delimiter)
        """)
        start = code.index('"\\t"')
        end = start + len('"\\t"')
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\

            def extracted():
                return "\\t"

            class TSV:
                delimiter = extracted()

            print(TSV.delimiter)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_in_class_body_reading_class_variables(self):
        code = dedent("""\
            class A:
                a = 1
                b = a + 2
        """)
        start = code.index("a + 2")
        end = start + len("a + 2")
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\

            def extracted(a):
                return a + 2

            class A:
                a = 1
                b = extracted(a)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_in_decorated_class_body(self):
        code = dedent("""\
            @decorator
            class A:
                a = 1 + 2
        """)
        start = code.index("1 + 2")
        end = start + len("1 + 2")
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\

            def extracted():
                return 1 + 2

            @decorator
            class A:
                a = extracted()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_in_class_body_inside_function(self):
        code = dedent("""\
            def f():
                class A:
                    a = 1 + 2
                return A
        """)
        start = code.index("1 + 2")
        end = start + len("1 + 2")
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def f():

                def extracted():
                    return 1 + 2

                class A:
                    a = extracted()
                return A
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_in_nested_class_body(self):
        code = dedent("""\
            class A:
                class B:
                    a = 1 + 2
        """)
        start = code.index("1 + 2")
        end = start + len("1 + 2")
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\

            def extracted():
                return 1 + 2

            class A:
                class B:
                    a = extracted()
        """)
        self.assertEqual(expected, refactored)

    def test_global_extract_method_in_class_body(self):
        code = dedent("""\
            def f():
                class A:
                    a = 1 + 2
                return A
        """)
        start = code.index("1 + 2")
        end = start + len("1 + 2")
        refactored = self.do_extract_method(
            code, start, end, "extracted", global_=True
        )
        expected = dedent("""\
            def f():
                class A:
                    a = extracted()
                return A

            def extracted():
                return 1 + 2
        """)
        self.assertEqual(expected, refactored)

    def test_global_extract_method_in_module_level_class_body(self):
        code = dedent("""\
            class A:
                a = 1 + 2
        """)
        start = code.index("1 + 2")
        end = start + len("1 + 2")
        refactored = self.do_extract_method(
            code, start, end, "extracted", global_=True
        )
        expected = dedent("""\

            def extracted():
                return 1 + 2

            class A:
                a = extracted()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_lines_in_class_body_returns_attributes_read_later(self):
        code = dedent("""\
            class A:
                y = 1
                x = get(y)
                z = x
        """)
        selected = "x = get(y)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\

            def extracted(y):
                x = get(y)
                return x

            class A:
                y = 1
                x = extracted(y)
                z = x
        """)
        self.assertEqual(expected, refactored)

    def test_extract_lines_in_class_body_returns_attributes_not_read_later(self):
        code = dedent("""\
            class A:
                x = get(1)
                y, (z, w) = x
                v = 1
        """)
        selected = "x = get(1)\n    y, (z, w) = x"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\

            def extracted():
                x = get(1)
                y, (z, w) = x
                return x, y, z, w

            class A:
                x, y, z, w = extracted()
                v = 1
        """)
        self.assertEqual(expected, refactored)

    def test_global_extract_lines_in_class_body_returns_attributes(self):
        code = dedent("""\
            class A:
                y = 1
                x = get(y)
        """)
        selected = "x = get(y)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted", global_=True)
        expected = dedent("""\

            def extracted(y):
                x = get(y)
                return x

            class A:
                y = 1
                x = extracted(y)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_lines_in_enum_body_returns_members(self):
        code = dedent("""\
            class E(enum.Enum):
                A = 1
                B = A + 1
                C = 5
        """)
        selected = "A = 1\n    B = A + 1"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\

            def extracted():
                A = 1
                B = A + 1
                return A, B

            class E(enum.Enum):
                A, B = extracted()
                C = 5
        """)
        self.assertEqual(expected, refactored)

    def test_extract_import_in_class_body_returns_imported_names(self):
        code = dedent("""\
            class A:
                import os.path
                from sys import path as p
        """)
        selected = "import os.path\n    from sys import path as p"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\

            def extracted():
                import os.path
                from sys import path as p
                return os, p

            class A:
                os, p = extracted()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_named_expression_in_class_body_returns_attribute(self):
        code = dedent("""\
            class A:
                y = (x := get(1))
        """)
        selected = "x := get(1)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\

            def extracted():
                return (x := get(1))

            class A:
                y = (x := extracted())
        """)
        self.assertEqual(expected, refactored)

    def test_extract_conditional_reassignment_in_class_body(self):
        code = dedent("""\
            class A:
                x = 1
                if get(1):
                    x = 2
        """)
        selected = "if get(1):\n        x = 2"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\

            def extracted(x):
                if get(1):
                    x = 2
                return x

            class A:
                x = 1
                x = extracted(x)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_conditional_assignment_in_class_body_raises_exception(self):
        code = dedent("""\
            class A:
                if get(1):
                    x = 2
                y = 1
        """)
        selected = "if get(1):\n        x = 2"
        start, end = code.index(selected), code.index(selected) + len(selected)
        with self.assertRaisesRegex(rope.base.exceptions.RefactoringError, "assigned conditionally"):
            self.do_extract_method(code, start, end, "extracted")

    def test_extract_annotated_attribute_in_class_body_raises_exception(self):
        code = dedent("""\
            @dataclass
            class A:
                x: int = 2
                y: int = 3
        """)
        selected = "x: int = 2"
        start, end = code.index(selected), code.index(selected) + len(selected)
        with self.assertRaisesRegex(rope.base.exceptions.RefactoringError, "annotations of class attributes"):
            self.do_extract_method(code, start, end, "extracted")

    def test_extract_del_in_class_body_raises_exception(self):
        code = dedent("""\
            class A:
                x = 2
                del x
        """)
        selected = "del x"
        start, end = code.index(selected), code.index(selected) + len(selected)
        with self.assertRaisesRegex(rope.base.exceptions.RefactoringError, "annotations of class attributes or `del`"):
            self.do_extract_method(code, start, end, "extracted")

    def test_extract_attribute_shadowing_global_name_in_class_body(self):
        code = dedent("""\
            x = 1
            class A:
                x = x + 1
        """)
        selected = "x = x + 1"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            x = 1

            def extracted(x):
                x = x + 1
                return x

            class A:
                x = extracted(x)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_in_class_body_ignores_reads_in_nested_scopes(self):
        code = dedent("""\
            y = 1
            class A:
                y = 2
                x = [y for i in range(3)], lambda: y
        """)
        selected = "x = [y for i in range(3)], lambda: y"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            y = 1

            def extracted():
                x = [y for i in range(3)], lambda: y
                return x

            class A:
                y = 2
                x = extracted()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_in_class_body_passes_implicit_names(self):
        code = dedent("""\
            class A:
                log = getLogger(__qualname__)
        """)
        selected = "getLogger(__qualname__)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\

            def extracted(__qualname__):
                return getLogger(__qualname__)

            class A:
                log = extracted(__qualname__)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_augmented_assignment_in_class_body(self):
        code = dedent("""\
            class A:
                x = 1
                x += 2
        """)
        selected = "x += 2"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\

            def extracted(x):
                x += 2
                return x

            class A:
                x = 1
                x = extracted(x)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_definitions_in_class_body_returns_them(self):
        code = dedent("""\
            class A:
                y = 1
                def f(self, a=y):
                    b = y
                async def g(self):
                    pass
                class B:
                    c = 1
                z = 2
        """)
        start, end = code.index("def f"), code.index("    z = 2")
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\

            def extracted(y):
                def f(self, a=y):
                    b = y
                async def g(self):
                    pass
                class B:
                    c = 1
                return f, g, B

            class A:
                y = 1
                f, g, B = extracted(y)
                z = 2
        """)
        self.assertEqual(expected, refactored)

    def test_extract_match_in_class_body_returns_captured_names(self):
        code = dedent("""\
            class A:
                a = b = c = d = 0
                match get(1):
                    case {1: 2, **a}:
                        pass
                    case [1, *b]:
                        pass
                    case [2, _] as c:
                        pass
                    case d:
                        pass
                z = 2
        """)
        start, end = code.index("match"), code.index("    z = 2")
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\

            def extracted(a, b, c, d):
                match get(1):
                    case {1: 2, **a}:
                        pass
                    case [1, *b]:
                        pass
                    case [2, _] as c:
                        pass
                    case d:
                        pass
                return a, b, c, d

            class A:
                a = b = c = d = 0
                a, b, c, d = extracted(a, b, c, d)
                z = 2
        """)
        self.assertEqual(expected, refactored)

    def test_extract_similar_in_class_body_and_before_the_class(self):
        code = dedent("""\
            @deco
            class Z:
                x = get(1)
            a = get(1)
            class A:
                x = get(1)
        """)
        selected = "get(1)"
        start, end = code.rindex(selected), code.rindex(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted", similar=True)
        expected = dedent("""\

            def extracted():
                return get(1)

            @deco
            class Z:
                x = extracted()
            a = extracted()
            class A:
                x = extracted()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_similar_at_module_level_and_in_class_body_before(self):
        code = dedent("""\
            class Z:
                x = get(1)
            a = get(1)
        """)
        selected = "get(1)"
        start, end = code.rindex(selected), code.rindex(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted", similar=True)
        expected = dedent("""\

            def extracted():
                return get(1)

            class Z:
                x = extracted()
            a = extracted()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_in_one_line_class(self):
        code = dedent("""\
            class A: x = get(1)
        """)
        selected = "get(1)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\

            def extracted():
                return get(1)

            class A: x = extracted()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_in_class_body_inside_if(self):
        code = dedent("""\
            if a:
                class A:
                    x = get(1)
            else:
                A = None
        """)
        selected = "get(1)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            if a:

                def extracted():
                    return get(1)

                class A:
                    x = extracted()
            else:
                A = None
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_in_decorator_in_class_body(self):
        code = dedent("""\
            class A:
                y = 1
                @deco(1)
                @deco(get(y))
                def f(self):
                    pass
        """)
        selected = "get(y)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\

            def extracted(y):
                return get(y)

            class A:
                y = 1
                @deco(1)
                @deco(extracted(y))
                def f(self):
                    pass
        """)
        self.assertEqual(expected, refactored)

    def test_where_to_search_when_extracting_global_names(self):
        code = dedent("""\
            def a():
                return 1
            def b():
                return 1
            b = 1
        """)
        start = code.index("1")
        end = start + 1
        refactored = self.do_extract_variable(
            code, start, end, "one", similar=True, global_=True
        )
        expected = dedent("""\
            def a():
                return one
            one = 1
            def b():
                return one
            b = one
        """)
        self.assertEqual(expected, refactored)

    def test_extracting_pieces_with_distinct_temp_names(self):
        code = dedent("""\
            a = 1
            print(a)
            b = 1
            print(b)
        """)
        start = code.index("a")
        end = code.index("\nb")
        refactored = self.do_extract_method(
            code, start, end, "f", similar=True, global_=True
        )
        expected = dedent("""\

            def f():
                a = 1
                print(a)

            f()
            f()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_methods_in_glob_funcs_should_be_glob(self):
        code = dedent("""\
            def f():
                a = 1
            def g():
                b = 1
        """)
        start = code.rindex("1")
        refactored = self.do_extract_method(
            code, start, start + 1, "one", similar=True, global_=False
        )
        expected = dedent("""\
            def f():
                a = one()
            def g():
                b = one()

            def one():
                return 1
        """)
        self.assertEqual(expected, refactored)

    def test_extract_methods_in_glob_funcs_should_be_glob_2(self):
        code = dedent("""\
            if 1:
                var = 2
        """)
        start = code.rindex("2")
        refactored = self.do_extract_method(
            code, start, start + 1, "two", similar=True, global_=False
        )
        expected = dedent("""\

            def two():
                return 2

            if 1:
                var = two()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_and_try_blocks(self):
        code = dedent("""\
            def f():
                try:
                    pass
                except Exception:
                    pass
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 5)
        refactored = self.do_extract_method(code, start, end, "g")
        expected = dedent("""\
            def f():
                g()

            def g():
                try:
                    pass
                except Exception:
                    pass
        """)
        self.assertEqual(expected, refactored)

    @testutils.only_for_versions_higher("3.11")
    def test_extract_method_and_try_except_star_block_1(self):
        code = dedent("""\
            def f():
                try:
                    pass
                except* Exception:
                    pass
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 5)
        refactored = self.do_extract_method(code, start, end, "g")
        expected = dedent("""\
            def f():
                g()

            def g():
                try:
                    pass
                except* Exception:
                    pass
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_and_augmented_assignment_nested_1(self):
        code = dedent("""\
            def f():
                my_var = [[0], [1], [2]]
                my_var[0][0] += 1
                print(1)
        """)
        start, end = self._convert_line_range_to_offset(code, 4, 4)
        refactored = self.do_extract_method(code, start, end, "g")
        expected = dedent("""\
            def f():
                my_var = [[0], [1], [2]]
                my_var[0][0] += 1
                g()

            def g():
                print(1)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_and_augmented_assignment_nested_2(self):
        code = dedent("""\
            def f():
                my_var = [[0], [1], [2]]
                my_var[0][0] += 1
                print(my_var)
        """)
        start, end = self._convert_line_range_to_offset(code, 3, 3)
        refactored = self.do_extract_method(code, start, end, "g")
        expected = dedent("""\
            def f():
                my_var = [[0], [1], [2]]
                g(my_var)
                print(my_var)

            def g(my_var):
                my_var[0][0] += 1
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_and_augmented_assignment_var_to_read_in_lhs(self):
        code = dedent("""\
            def f():
                var_to_read = 0
                my_var = [0, 1, 2]
                my_var[var_to_read] += 1
                print(my_var)
        """)
        start, end = self._convert_line_range_to_offset(code, 4, 4)
        refactored = self.do_extract_method(code, start, end, "g")
        expected = dedent("""\
            def f():
                var_to_read = 0
                my_var = [0, 1, 2]
                g(my_var, var_to_read)
                print(my_var)

            def g(my_var, var_to_read):
                my_var[var_to_read] += 1
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_and_augmented_assignment_in_try_block(self):
        code = dedent("""\
            def f():
                any_subscriptable = [0]
                try:
                    any_subscriptable[0] += 1
                except Exception:
                    pass
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 6)
        refactored = self.do_extract_method(code, start, end, "g")
        expected = dedent("""\
            def f():
                g()

            def g():
                any_subscriptable = [0]
                try:
                    any_subscriptable[0] += 1
                except Exception:
                    pass
        """)
        self.assertEqual(expected, refactored)

    def test_extract_and_not_passing_global_functions(self):
        code = dedent("""\
            def next(p):
                return p + 1
            var = next(1)
        """)
        start = code.rindex("next")
        refactored = self.do_extract_method(code, start, len(code) - 1, "two")
        expected = dedent("""\
            def next(p):
                return p + 1

            def two():
                return next(1)

            var = two()
        """)
        self.assertEqual(expected, refactored)

    def test_extracting_with_only_one_return(self):
        code = dedent("""\
            def f():
                var = 1
                return var
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 3)
        refactored = self.do_extract_method(code, start, end, "g")
        expected = dedent("""\
            def f():
                return g()

            def g():
                var = 1
                return var
        """)
        self.assertEqual(expected, refactored)

    def test_extracting_variable_and_implicit_continuations(self):
        code = dedent("""\
            s = ("1"
              "2")
        """)
        start = code.index('"')
        end = code.rindex('"') + 1
        refactored = self.do_extract_variable(code, start, end, "s2")
        expected = dedent("""\
            s2 = "1" "2"
            s = (s2)
        """)
        self.assertEqual(expected, refactored)

    def test_extracting_method_and_implicit_continuations(self):
        code = dedent("""\
            s = ("1"
              "2")
        """)
        start = code.index('"')
        end = code.rindex('"') + 1
        refactored = self.do_extract_method(code, start, end, "f")
        expected = dedent("""\

            def f():
                return "1" "2"

            s = (f())
        """)
        self.assertEqual(expected, refactored)

    def test_passing_conditional_updated_vars_in_extracted(self):
        code = dedent("""\
            def f(a):
                if 0:
                    a = 1
                print(a)
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 4)
        refactored = self.do_extract_method(code, start, end, "g")
        expected = dedent("""\
            def f(a):
                g(a)

            def g(a):
                if 0:
                    a = 1
                print(a)
        """)
        self.assertEqual(expected, refactored)

    def test_returning_conditional_updated_vars_in_extracted(self):
        code = dedent("""\
            def f(a):
                if 0:
                    a = 1
                print(a)
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 3)
        refactored = self.do_extract_method(code, start, end, "g")
        expected = dedent("""\
            def f(a):
                a = g(a)
                print(a)

            def g(a):
                if 0:
                    a = 1
                return a
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_with_variables_possibly_written_to(self):
        code = dedent("""\
            def a_func(b):
                if b > 0:
                    a = 2
                print(a)
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 3)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def a_func(b):
                a = extracted(b)
                print(a)

            def extracted(b):
                if b > 0:
                    a = 2
                return a
        """)
        self.assertEqual(expected, refactored)

    def test_extract_from_list_comprehension_element(self):
        code = dedent("""\
            def f(xs, k):
                return [g(x, k) for x in xs]
        """)
        selected = "g(x, k)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def f(xs, k):
                return [extracted(k, x) for x in xs]

            def extracted(k, x):
                return g(x, k)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_from_dict_comprehension_value(self):
        code = dedent("""\
            def f(xs, k):
                return {x: g(x) for x in xs}
        """)
        selected = "g(x)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def f(xs, k):
                return {x: extracted(x) for x in xs}

            def extracted(x):
                return g(x)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_from_generator_expression_element(self):
        code = dedent("""\
            def f(xs, k):
                return sum(g(x) for x in xs)
        """)
        selected = "g(x)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def f(xs, k):
                return sum(extracted(x) for x in xs)

            def extracted(x):
                return g(x)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_from_comprehension_condition(self):
        code = dedent("""\
            def f(xs, k):
                return {x for x in xs if g(x)}
        """)
        selected = "g(x)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def f(xs, k):
                return {x for x in xs if extracted(x)}

            def extracted(x):
                return g(x)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_from_second_iterable_of_comprehension(self):
        code = dedent("""\
            def f(xs, k):
                return [y for x in xs for y in g(x)]
        """)
        selected = "g(x)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def f(xs, k):
                return [y for x in xs for y in extracted(x)]

            def extracted(x):
                return g(x)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_from_nested_comprehension(self):
        code = dedent("""\
            def f(xs, k):
                return [[g(x, y) for y in x] for x in xs]
        """)
        selected = "g(x, y)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def f(xs, k):
                return [[extracted(x, y) for y in x] for x in xs]

            def extracted(x, y):
                return g(x, y)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_from_comprehension_with_unpacking(self):
        code = dedent("""\
            def f(xs, k):
                return [g(a, b, c) for a, (b, *c) in xs]
        """)
        selected = "g(a, b, c)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def f(xs, k):
                return [extracted(a, b, c) for a, (b, *c) in xs]

            def extracted(a, b, c):
                return g(a, b, c)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_first_iterable_of_comprehension_ignores_its_target(self):
        code = dedent("""\
            def f():
                return [x for x in g(x)]
        """)
        selected = "g(x)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def f():
                return [x for x in extracted()]

            def extracted():
                return g(x)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_whole_comprehension_does_not_pass_its_target(self):
        code = dedent("""\
            def f(xs, k):
                return h([g(x) for x in xs])
        """)
        selected = "[g(x) for x in xs]"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def f(xs, k):
                return h(extracted(xs))

            def extracted(xs):
                return [g(x) for x in xs]
        """)
        self.assertEqual(expected, refactored)

    def test_extract_from_lambda_body(self):
        code = dedent("""\
            def f(xs, k):
                return lambda x, *args, y=1: g(x, args, y, k)
        """)
        selected = "g(x, args, y, k)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def f(xs, k):
                return lambda x, *args, y=1: extracted(k, x, args, y)

            def extracted(k, x, args, y):
                return g(x, args, y, k)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_lambda_default_ignores_its_parameter(self):
        code = dedent("""\
            def f():
                return lambda x=g(x): x
        """)
        selected = "g(x)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def f():
                return lambda x=extracted(): x

            def extracted():
                return g(x)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_from_module_level_comprehension(self):
        code = dedent("""\
            xs = [1, 2]
            ys = [g(x, xs) for x in xs]
        """)
        selected = "g(x, xs)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            xs = [1, 2]

            def extracted(x):
                return g(x, xs)

            ys = [extracted(x) for x in xs]
        """)
        self.assertEqual(expected, refactored)

    def test_extract_similar_from_comprehensions(self):
        code = dedent("""\
            def f(xs):
                return [g(x) for x in xs] + [g(y) for y in xs]
        """)
        selected = "g(x)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted", similar=True)
        expected = dedent("""\
            def f(xs):
                return [extracted(x) for x in xs] + [extracted(y) for y in xs]

            def extracted(x):
                return g(x)
        """)
        self.assertEqual(expected, refactored)

    def _check_extract_selected(self, code, selected, expected, **kwds):
        start = code.index(selected)
        refactored = self.do_extract_method(
            code, start, start + len(selected), "extracted", **kwds
        )
        self.assertEqual(expected, refactored)

    def test_extract_after_named_expr(self):
        code = dedent("""\
            def f(a):
                return (y := a) and get(y)
        """)
        expected = dedent("""\
            def f(a):
                return (y := a) and extracted(y)

            def extracted(y):
                return get(y)
        """)
        self._check_extract_selected(code, "get(y)", expected)

    def test_extract_from_while_condition_after_named_expr(self):
        code = dedent("""\
            def f(a):
                while (y := a()) and get(y):
                    pass
        """)
        expected = dedent("""\
            def f(a):
                while (y := a()) and extracted(y):
                    pass

            def extracted(y):
                return get(y)
        """)
        self._check_extract_selected(code, "get(y)", expected)

    def test_extract_from_brackets_after_named_expr(self):
        code = dedent("""\
            def f(a):
                return g(
                    (y := a),
                    get(y),
                )
        """)
        expected = dedent("""\
            def f(a):
                return g(
                    (y := a),
                    extracted(y),
                )

            def extracted(y):
                return get(y)
        """)
        self._check_extract_selected(code, "get(y)", expected)

    def test_extract_comprehension_element_with_named_expr_in_condition(self):
        code = dedent("""\
            def f(us):
                return [get(y) for u in us if (y := h(u))]
        """)
        expected = dedent("""\
            def f(us):
                return [extracted(y) for u in us if (y := h(u))]

            def extracted(y):
                return get(y)
        """)
        self._check_extract_selected(code, "get(y)", expected)

    def test_extract_nested_comprehension_reading_named_expr(self):
        code = dedent("""\
            def f(us):
                return [[get(y, v) for v in u] for u in us if u and (y := h(u))]
        """)
        expected = dedent("""\
            def f(us):
                return [extracted(u, y) for u in us if u and (y := h(u))]

            def extracted(u, y):
                return [get(y, v) for v in u]
        """)
        self._check_extract_selected(code, "[get(y, v) for v in u]", expected)

    def test_extract_from_conditional_expression_with_named_expr(self):
        code = dedent("""\
            def f(a, b):
                return (b and get(y)) if (y := a) else None
        """)
        expected = dedent("""\
            def f(a, b):
                return (extracted(b, y)) if (y := a) else None

            def extracted(b, y):
                return (b and get(y))
        """)
        self._check_extract_selected(code, "(b and get(y))", expected)

    def test_extract_reads_named_expr_of_previous_iteration(self):
        code = dedent("""\
            def f(a):
                r = []
                while (not r or get(y)) and (y := a()):
                    r.append(1)
        """)
        expected = dedent("""\
            def f(a):
                r = []
                while (not r or extracted(y)) and (y := a()):
                    r.append(1)

            def extracted(y):
                return get(y)
        """)
        self._check_extract_selected(code, "get(y)", expected)

    def test_extract_does_not_pass_named_expr_without_value(self):
        code = dedent("""\
            def f(a, b):
                return b and (y := a), (b and get(y))
        """)
        expected = dedent("""\
            def f(a, b):
                return b and (y := a), (extracted(b))

            def extracted(b):
                return (b and get(y))
        """)
        self._check_extract_selected(code, "(b and get(y))", expected)

    def test_extract_does_not_pass_later_named_expr(self):
        code = dedent("""\
            def f(a, b):
                return [get(y) for _ in b], (y := a)
        """)
        expected = dedent("""\
            def f(a, b):
                return extracted(b), (y := a)

            def extracted(b):
                return [get(y) for _ in b]
        """)
        self._check_extract_selected(code, "[get(y) for _ in b]", expected)

    def test_extract_after_named_expr_in_module(self):
        code = dedent("""\
            x = (y := 1) and get(y)
        """)
        expected = dedent("""\

            def extracted():
                return get(y)

            x = (y := 1) and extracted()
        """)
        self._check_extract_selected(code, "get(y)", expected)

    def test_extract_after_named_expr_in_module_level_lambda(self):
        code = dedent("""\
            f = lambda a: (y := a) and get(y)
        """)
        expected = dedent("""\

            def extracted(y):
                return get(y)

            f = lambda a: (y := a) and extracted(y)
        """)
        self._check_extract_selected(code, "get(y)", expected)

    def test_extract_global_after_named_expr(self):
        code = dedent("""\
            def f(a):
                return (y := a) and get(y)
        """)
        expected = dedent("""\
            def f(a):
                return (y := a) and extracted(y)

            def extracted(y):
                return get(y)
        """)
        self._check_extract_selected(code, "get(y)", expected, global_=True)

    def test_extract_after_named_expr_with_global_name(self):
        code = dedent("""\
            def f(a):
                global y
                return (y := a) and get(y)
        """)
        expected = dedent("""\
            def f(a):
                global y
                return (y := a) and extracted()

            def extracted():
                return get(y)
        """)
        self._check_extract_selected(code, "get(y)", expected)

    def test_extract_after_named_expr_with_global_name_written_before(self):
        code = dedent("""\
            def f(a):
                global y
                y = 1
                return (y := a) and get(y)
        """)
        expected = dedent("""\
            def f(a):
                global y
                y = 1
                return (y := a) and extracted(y)

            def extracted(y):
                return get(y)
        """)
        self._check_extract_selected(code, "get(y)", expected)

    def test_extract_after_named_expr_with_nonlocal_name(self):
        code = dedent("""\
            def f(a):
                y = 1
                def g():
                    nonlocal y
                    return (y := a) and get(y)
                return g
        """)
        expected = dedent("""\
            def f(a):
                y = 1
                def g():
                    nonlocal y
                    return (y := a) and extracted()

                def extracted():
                    return get(y)
                return g
        """)
        self._check_extract_selected(code, "get(y)", expected)

    def test_extract_global_after_named_expr_with_nonlocal_name(self):
        code = dedent("""\
            def f(a):
                y = 1
                def g():
                    nonlocal y
                    return (y := a) and get(y)
                return g
        """)
        expected = dedent("""\
            def f(a):
                y = 1
                def g():
                    nonlocal y
                    return (y := a) and extracted(y)
                return g

            def extracted(y):
                return get(y)
        """)
        self._check_extract_selected(code, "get(y)", expected, global_=True)

    def test_extract_named_expr_from_lambda_with_nonlocal_name(self):
        code = dedent("""\
            def f():
                y = 1
                def g():
                    nonlocal y
                    return lambda a: (y := a) and (y := get(y))
                return g
        """)
        expected = dedent("""\
            def f():
                y = 1
                def g():
                    nonlocal y
                    return lambda a: (y := a) and (extracted())

                def extracted():
                    nonlocal y
                    return (y := get(y))
                return g
        """)
        self._check_extract_selected(code, "y := get(y)", expected)

    def test_extract_method_after_named_expr(self):
        code = dedent("""\
            class C:
                def f(self, a):
                    return (y := a) and self.get(y)
        """)
        expected = dedent("""\
            class C:
                def f(self, a):
                    return (y := a) and self.extracted(y)

                def extracted(self, y):
                    return self.get(y)
        """)
        self._check_extract_selected(code, "self.get(y)", expected)

    def test_extract_await_after_named_expr(self):
        code = dedent("""\
            async def f(a):
                return (y := await a) and await get(y)
        """)
        expected = dedent("""\
            async def f(a):
                return (y := await a) and await extracted(y)

            async def extracted(y):
                return await get(y)
        """)
        self._check_extract_selected(code, "await get(y)", expected)

    def test_extract_similar_after_named_expr(self):
        code = dedent("""\
            def f(a):
                return (y := a) and get(y), (z := a) and get(z)
        """)
        expected = dedent("""\
            def f(a):
                return (y := a) and extracted(y), (z := a) and extracted(z)

            def extracted(y):
                return get(y)
        """)
        self._check_extract_selected(code, "get(y)", expected, similar=True)

    def test_extract_from_fstring_after_named_expr(self):
        code = dedent("""\
            def f(a):
                return f"{(y := a)} {get(y)}"
        """)
        expected = dedent("""\
            def f(a):
                return f"{(y := a)} {extracted(y)}"

            def extracted(y):
                return get(y)
        """)
        self._check_extract_selected(code, "get(y)", expected)

    def test_extract_named_expr_after_named_expr(self):
        code = dedent("""\
            def f(a):
                r = (y := a) and (z := get(y))
                return r, y, z
        """)
        expected = dedent("""\
            def f(a):
                r = (y := a) and (z := extracted(y))
                return r, y, z

            def extracted(y):
                return (z := get(y))
        """)
        self._check_extract_selected(code, "z := get(y)", expected)

    def test_extract_named_expr_read_in_same_statement(self):
        code = dedent("""\
            def f(us):
                return [get(y) for u in us if (y := h(u))]
        """)
        expected = dedent("""\
            def f(us):
                return [get(y) for u in us if (y := extracted(u))]

            def extracted(u):
                return (y := h(u))
        """)
        self._check_extract_selected(code, "y := h(u)", expected)

    def test_extract_named_expr_does_not_pass_its_target(self):
        code = dedent("""\
            def f(a):
                if a:
                    y = 1
                if y := get(a):
                    return y
        """)
        expected = dedent("""\
            def f(a):
                if a:
                    y = 1
                if y := extracted(a):
                    return y

            def extracted(a):
                return (y := get(a))
        """)
        self._check_extract_selected(code, "y := get(a)", expected)

    def test_extract_from_match_case_after_named_expr_in_guard(self):
        code = dedent("""\
            def f(a, b):
                match a:
                    case 1 if a and (y := b): return b and get(y)
        """)
        expected = dedent("""\
            def f(a, b):
                match a:
                    case 1 if a and (y := b): return extracted(b, y)

            def extracted(b, y):
                return b and get(y)
        """)
        self._check_extract_selected(code, "b and get(y)", expected)

    def test_extract_from_assert_message_after_named_expr(self):
        code = dedent("""\
            def f(a, b):
                assert a or (y := b), b and get(y)
        """)
        expected = dedent("""\
            def f(a, b):
                assert a or (y := b), extracted(b, y)

            def extracted(b, y):
                return b and get(y)
        """)
        self._check_extract_selected(code, "b and get(y)", expected)

    def test_extract_from_else_of_conditional_expression_after_named_expr(self):
        code = dedent("""\
            def f(a, b):
                return 1 if a or (y := b) else b and get(y)
        """)
        expected = dedent("""\
            def f(a, b):
                return 1 if a or (y := b) else extracted(b, y)

            def extracted(b, y):
                return b and get(y)
        """)
        self._check_extract_selected(code, "b and get(y)", expected)

    def test_extract_method_with_list_comprehension(self):
        code = dedent("""\
            def foo():
                x = [e for e in []]
                f = 23

                for e, f in []:
                    def bar():
                        e[42] = 1
        """)
        start, end = self._convert_line_range_to_offset(code, 4, 7)
        refactored = self.do_extract_method(code, start, end, "baz")
        expected = dedent("""\
            def foo():
                x = [e for e in []]
                f = 23

                baz()

            def baz():
                for e, f in []:
                    def bar():
                        e[42] = 1
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_with_list_comprehension_in_class_method(self):
        code = dedent("""\
            class SomeClass:
                def method(self):
                    result = [i for i in range(1)]
                    print(1)
        """)
        start, end = self._convert_line_range_to_offset(code, 4, 4)
        refactored = self.do_extract_method(code, start, end, "baz", similar=True)
        expected = dedent("""\
            class SomeClass:
                def method(self):
                    result = [i for i in range(1)]
                    self.baz()

                def baz(self):
                    print(1)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_with_list_comprehension_and_iter(self):
        code = dedent("""\
            def foo():
                x = [e for e in []]
                f = 23

                for x, f in x:
                    def bar():
                        x[42] = 1
        """)
        start, end = self._convert_line_range_to_offset(code, 4, 7)
        refactored = self.do_extract_method(code, start, end, "baz")
        expected = dedent("""\
            def foo():
                x = [e for e in []]
                f = 23

                baz(x)

            def baz(x):
                for x, f in x:
                    def bar():
                        x[42] = 1
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_with_list_comprehension_and_orelse(self):
        code = dedent("""\
            def foo():
                x = [e for e in []]
                f = 23

                for e, f in []:
                    def bar():
                        e[42] = 1
        """)
        start, end = self._convert_line_range_to_offset(code, 4, 7)
        refactored = self.do_extract_method(code, start, end, "baz")
        expected = dedent("""\
            def foo():
                x = [e for e in []]
                f = 23

                baz()

            def baz():
                for e, f in []:
                    def bar():
                        e[42] = 1
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_with_list_comprehension_multiple_targets(self):
        code = dedent("""\
            def foo():
                x = [(a, b) for a, b in []]
                f = 23
                print("hello")
        """)
        start, end = self._convert_line_range_to_offset(code, 4, 4)
        refactored = self.do_extract_method(code, start, end, "baz")
        expected = dedent("""\
            def foo():
                x = [(a, b) for a, b in []]
                f = 23
                baz()

            def baz():
                print("hello")
        """)
        self.assertEqual(expected, refactored)

    def test_extract_function_with_for_else_statemant(self):
        code = dedent("""\
            def a_func():
                for i in range(10):
                    a = i
                else:
                    a = None
        """)
        start = code.index("for")
        end = len(code) - 1
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def a_func():
                new_func()

            def new_func():
                for i in range(10):
                    a = i
                else:
                    a = None
        """)
        self.assertEqual(expected, refactored)

    def test_extract_function_with_for_else_statemant_more(self):
        """TODO: fixed code to test passed"""
        code = dedent("""\
            def a_func():
                for i in range(10):
                    a = i
                else:
                    for i in range(5):
                        b = i
                    else:
                        b = None
                a = None
        """)

        start = code.index("for")
        end = len(code) - 1
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def a_func():
                new_func()

            def new_func():
                for i in range(10):
                    a = i
                else:
                    for i in range(5):
                        b = i
                    else:
                        b = None
                a = None
        """)
        self.assertEqual(expected, refactored)

    def test_extract_function_with_for_else_statemant_outside_loops(self):
        code = dedent("""\
            def a_func():
                for i in range(10):
                    a = i
                else:
                    a=None
        """)
        start = code.index("a = i")
        end = len(code) - 1
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            self.do_extract_method(code, start, end, "new_func")

    def test_extract_function_with_inline_assignment_in_method(self):
        code = dedent("""\
            def foo():
                i = 1
                i += 1
                print(i)
        """)
        start, end = self._convert_line_range_to_offset(code, 3, 3)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def foo():
                i = 1
                i = new_func(i)
                print(i)

            def new_func(i):
                i += 1
                return i
        """)
        self.assertEqual(expected, refactored)

    def test_extract_function_statement_with_inline_assignment_in_condition(self):
        code = dedent("""\
            def foo(a):
                if i := a == 5:
                    i += 1
                print(i)
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 3)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def foo(a):
                i = new_func(a)
                print(i)

            def new_func(a):
                if i := a == 5:
                    i += 1
                return i
        """)
        self.assertEqual(expected, refactored)

    def test_extract_function_expression_with_inline_assignment_in_condition(self):
        code = dedent("""\
            def foo(a):
                if i := a == 5:
                    i += 1
                print(i)
        """)
        extract_target = "i := a == 5"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def foo(a):
                if i := new_func(a):
                    i += 1
                print(i)

            def new_func(a):
                return (i := a == 5)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_function_expression_with_inline_assignment_complex(self):
        code = dedent("""\
            def foo(a):
                if i := a == (c := 5):
                    i += 1
                    c += 1
                print(i)
        """)
        extract_target = "i := a == (c := 5)"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        with self.assertRaisesRegex(
            rope.base.exceptions.RefactoringError,
            "Extracted piece cannot contain named expression \\(:= operator\\).",
        ):
            self.do_extract_method(code, start, end, "new_func")

    def test_extract_function_expression_with_inline_assignment_in_inner_expression(
        self,
    ):
        code = dedent("""\
            def foo(a):
                if a == (c := 5):
                    c += 1
                print(i)
        """)
        extract_target = "a == (c := 5)"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        with self.assertRaisesRegex(
            rope.base.exceptions.RefactoringError,
            "Extracted piece cannot contain named expression \\(:= operator\\).",
        ):
            self.do_extract_method(code, start, end, "new_func")

    def test_extract_exec(self):
        code = dedent("""\
            exec("def f(): pass", {})
        """)
        start, end = self._convert_line_range_to_offset(code, 1, 1)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\

            def new_func():
                exec("def f(): pass", {})

            new_func()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_async_function(self):
        code = dedent("""\
            async def my_func(my_list):
                for x in my_list:
                    var = x + 1
                return var
        """)
        start, end = self._convert_line_range_to_offset(code, 3, 3)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            async def my_func(my_list):
                for x in my_list:
                    var = new_func(x)
                return var

            def new_func(x):
                var = x + 1
                return var
        """)
        self.assertEqual(expected, refactored)

    def test_extract_inner_async_function(self):
        code = dedent("""\
            def my_func(my_list):
                async def inner_func(my_list):
                    for x in my_list:
                        var = x + 1
                return inner_func
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 4)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def my_func(my_list):
                inner_func = new_func(my_list)
                return inner_func

            def new_func(my_list):
                async def inner_func(my_list):
                    for x in my_list:
                        var = x + 1
                return inner_func
        """)
        self.assertEqual(expected, refactored)

    def test_extract_around_inner_async_function(self):
        code = dedent("""\
            def my_func(lst):
                async def inner_func(obj):
                    for x in obj:
                        var = x + 1
                return map(inner_func, lst)
        """)
        start, end = self._convert_line_range_to_offset(code, 5, 5)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            def my_func(lst):
                async def inner_func(obj):
                    for x in obj:
                        var = x + 1
                return new_func(inner_func, lst)

            def new_func(inner_func, lst):
                return map(inner_func, lst)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_refactor_around_async_for_loop(self):
        code = dedent("""\
            async def my_func(my_list):
                async for x in my_list:
                    var = x + 1
                return var
        """)
        start, end = self._convert_line_range_to_offset(code, 3, 3)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            async def my_func(my_list):
                async for x in my_list:
                    var = new_func(x)
                return var

            def new_func(x):
                var = x + 1
                return var
        """)
        self.assertEqual(expected, refactored)

    def test_extract_refactor_containing_async_for_loop_is_supported_after_py38(self):
        code = dedent("""\
            async def my_func(my_list):
                async for x in my_list:
                    var = x + 1
                return var
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 3)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            async def my_func(my_list):
                var = await new_func(my_list)
                return var

            async def new_func(my_list):
                async for x in my_list:
                    var = x + 1
                return var
        """)
        self.assertEqual(expected, refactored)

    def test_extract_await_expression(self):
        code = dedent("""\
            async def my_func(my_list):
                for url in my_list:
                    resp = await request(url)
                return resp
        """)
        selected = "request(url)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "new_func")
        expected = dedent("""\
            async def my_func(my_list):
                for url in my_list:
                    resp = await new_func(url)
                return resp

            def new_func(url):
                return request(url)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_statements_with_await(self):
        code = dedent("""\
            async def main(url):
                resp = await request(url)
                data = resp.json()
                return data
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 3)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            async def main(url):
                data = await extracted(url)
                return data

            async def extracted(url):
                resp = await request(url)
                data = resp.json()
                return data
        """)
        self.assertEqual(expected, refactored)

    def test_extract_return_with_await(self):
        code = dedent("""\
            async def main(url):
                resp = await request(url)
                return await resp.json()
        """)
        start, end = self._convert_line_range_to_offset(code, 3, 3)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            async def main(url):
                resp = await request(url)
                return await extracted(resp)

            async def extracted(resp):
                return await resp.json()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_expression_with_await_in_method(self):
        code = dedent("""\
            class Client:
                async def fetch(self, url):
                    size = len(await self.get(url)) + 1
                    return size

                async def fetch_again(self, url):
                    return len(await self.get(url))
        """)
        selected = "len(await self.get(url))"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted", similar=True)
        expected = dedent("""\
            class Client:
                async def fetch(self, url):
                    size = await self.extracted(url) + 1
                    return size

                async def extracted(self, url):
                    return len(await self.get(url))

                async def fetch_again(self, url):
                    return await self.extracted(url)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_await_in_staticmethod(self):
        code = dedent("""\
            class Client:
                @staticmethod
                async def fetch(url):
                    return len(await get(url))
        """)
        selected = "await get(url)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            class Client:
                @staticmethod
                async def fetch(url):
                    return len(await Client.extracted(url))

                @staticmethod
                async def extracted(url):
                    return await get(url)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_global_function_with_await_adds_needed_parens(self):
        code = dedent("""\
            async def main(url):
                first = read(await get(url)).body
                second = read(await get(url))[0]
                third = await read(await get(url))
                fourth = read(await get(url)) ** 2
                fifth = (read(await get(url))).body
                return first, second, third, fourth, fifth
        """)
        selected = "read(await get(url))"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(
            code, start, end, "extracted", similar=True, global_=True
        )
        expected = dedent("""\
            async def main(url):
                first = (await extracted(url)).body
                second = (await extracted(url))[0]
                third = await (await extracted(url))
                fourth = await extracted(url) ** 2
                fifth = (await extracted(url)).body
                return first, second, third, fourth, fifth

            async def extracted(url):
                return read(await get(url))
        """)
        self.assertEqual(expected, refactored)

    def test_extract_await_adds_parens_across_lines(self):
        code = dedent("""\
            async def main(url):
                first = read(await get(url)) \\
                    .body
                second = await \\
                    read(await get(url))
                third = (
                    read(await get(url))  # The page
                    .body
                )
                fourth = (
                    await  # Twice
                    read(await get(url))
                )
                return first, second, third, fourth
        """)
        selected = "read(await get(url))"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(
            code, start, end, "extracted", similar=True, global_=True
        )
        expected = dedent("""\
            async def main(url):
                first = (await extracted(url)) \\
                    .body
                second = await \\
                    (await extracted(url))
                third = (
                    (await extracted(url))  # The page
                    .body
                )
                fourth = (
                    await  # Twice
                    (await extracted(url))
                )
                return first, second, third, fourth

            async def extracted(url):
                return read(await get(url))
        """)
        self.assertEqual(expected, refactored)

    def test_extract_await_adds_no_parens_for_the_next_statement(self):
        code = dedent("""\
            async def main(url):
                page = read(await get(url))
                (head, body) = page
                return head
        """)
        selected = "read(await get(url))"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            async def main(url):
                page = await extracted(url)
                (head, body) = page
                return head

            async def extracted(url):
                return read(await get(url))
        """)
        self.assertEqual(expected, refactored)

    def test_extract_async_comprehension(self):
        code = dedent("""\
            async def main(urls):
                pages = [url async for url in urls]
                return pages
        """)
        selected = "[url async for url in urls]"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            async def main(urls):
                pages = await extracted(urls)
                return pages

            async def extracted(urls):
                return [url async for url in urls]
        """)
        self.assertEqual(expected, refactored)

    def test_extract_await_from_comprehension_element(self):
        code = dedent("""\
            async def main(urls):
                return [await get(url) for url in urls]
        """)
        selected = "await get(url)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            async def main(urls):
                return [await extracted(url) for url in urls]

            async def extracted(url):
                return await get(url)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_async_generator_expression_makes_plain_function(self):
        code = dedent("""\
            async def main(urls):
                pages = (await get(url) async for url in urls)
                return pages
        """)
        selected = "(await get(url) async for url in urls)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            async def main(urls):
                pages = extracted(urls)
                return pages

            def extracted(urls):
                return ((await get(url) async for url in urls))
        """)
        self.assertEqual(expected, refactored)

    def test_extract_generator_expression_with_await_in_first_iterable(self):
        code = dedent("""\
            async def main(url):
                pages = list(page for page in await get(url))
                return pages
        """)
        selected = "list(page for page in await get(url))"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            async def main(url):
                pages = await extracted(url)
                return pages

            async def extracted(url):
                return list(page for page in await get(url))
        """)
        self.assertEqual(expected, refactored)

    def test_extract_inner_async_function_makes_plain_function(self):
        code = dedent("""\
            async def main():
                async def inner():
                    await get()
                return inner
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 3)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            async def main():
                inner = extracted()
                return inner

            def extracted():
                async def inner():
                    await get()
                return inner
        """)
        self.assertEqual(expected, refactored)

    def test_extract_inner_function_with_await_in_default(self):
        code = dedent("""\
            async def main():
                def inner(page=await get()):
                    return page
                return inner
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 3)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            async def main():
                inner = await extracted()
                return inner

            async def extracted():
                def inner(page=await get()):
                    return page
                return inner
        """)
        self.assertEqual(expected, refactored)

    def test_extract_from_nested_async_function_with_await(self):
        code = dedent("""\
            def main():
                async def inner(url):
                    page = await get(url)
                    return page
                return inner
        """)
        selected = "await get(url)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def main():
                async def inner(url):
                    page = await extracted(url)
                    return page

                async def extracted(url):
                    return await get(url)
                return inner
        """)
        self.assertEqual(expected, refactored)

    def test_extract_to_staticmethod(self):
        code = dedent("""\
            class A:
                def first_method(self):
                    a_var = 1
                    b_var = a_var + 1
        """)
        extract_target = "a_var + 1"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        refactored = self.do_extract_method(
            code, start, end, "second_method", kind="staticmethod"
        )
        expected = dedent("""\
            class A:
                def first_method(self):
                    a_var = 1
                    b_var = A.second_method(a_var)

                @staticmethod
                def second_method(a_var):
                    return a_var + 1
        """)
        self.assertEqual(expected, refactored)

    def test_extract_to_staticmethod_when_self_in_body(self):
        code = dedent("""\
            class A:
                def first_method(self):
                    a_var = 1
                    b_var = self.a_var + 1
        """)
        extract_target = "self.a_var + 1"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        refactored = self.do_extract_method(
            code, start, end, "second_method", kind="staticmethod"
        )
        expected = dedent("""\
            class A:
                def first_method(self):
                    a_var = 1
                    b_var = A.second_method(self)

                @staticmethod
                def second_method(self):
                    return self.a_var + 1
        """)
        self.assertEqual(expected, refactored)

    def test_extract_from_function_to_staticmethod_raises_exception(self):
        code = dedent("""\
            def first_method():
                a_var = 1
                b_var = a_var + 1
        """)
        extract_target = "a_var + 1"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        with self.assertRaisesRegex(
            rope.base.exceptions.RefactoringError,
            "Cannot extract to staticmethod/classmethod outside class",
        ):
            self.do_extract_method(
                code, start, end, "second_method", kind="staticmethod"
            )

    def test_extract_method_in_classmethods(self):
        code = dedent("""\
            class AClass(object):
                @classmethod
                def func2(cls):
                    b = 1
        """)
        start = code.index(" 1") + 1
        refactored = self.do_extract_method(code, start, start + 1, "one", similar=True)
        expected = dedent("""\
            class AClass(object):
                @classmethod
                def func2(cls):
                    b = AClass.one()

                @classmethod
                def one(cls):
                    return 1
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_in_classmethods_using_cls(self):
        code = dedent("""\
            class AClass:
                @classmethod
                def create(cls, name):
                    return cls.build(name) + 1
        """)
        selected = "cls.build(name)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            class AClass:
                @classmethod
                def create(cls, name):
                    return cls.extracted(name) + 1

                @classmethod
                def extracted(cls, name):
                    return cls.build(name)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_statements_in_classmethods_using_cls(self):
        code = dedent("""\
            class AClass:
                @classmethod
                def create(cls, name):
                    result = cls(name)
                    result.save()
                    return result
        """)
        start, end = self._convert_line_range_to_offset(code, 4, 5)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            class AClass:
                @classmethod
                def create(cls, name):
                    result = cls.extracted(name)
                    return result

                @classmethod
                def extracted(cls, name):
                    result = cls(name)
                    result.save()
                    return result
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_in_classmethods_with_another_name_for_cls(self):
        code = dedent("""\
            class AClass:
                @classmethod
                def create(klass, /, name):
                    return klass.build(name) + 1
        """)
        selected = "klass.build(name)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            class AClass:
                @classmethod
                def create(klass, /, name):
                    return klass.extracted(name) + 1

                @classmethod
                def extracted(klass, name):
                    return klass.build(name)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_in_classmethods_with_only_star_args(self):
        code = dedent("""\
            class AClass:
                @classmethod
                def create(*args):
                    return len(args) + 1
        """)
        selected = "len(args)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            class AClass:
                @classmethod
                def create(*args):
                    return AClass.extracted(args) + 1

                @classmethod
                def extracted(cls, args):
                    return len(args)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_similar_in_classmethods_only_replaces_the_same_class(self):
        code = dedent("""\
            class AClass:
                @classmethod
                def create(cls, name):
                    return cls.build(name) + 1

                @classmethod
                def create_all(cls, name, other):
                    return [cls.build(name), other.build(name)]

                def create_again(self, name):
                    return [AClass.build(name), self.build(name)]
        """)
        selected = "cls.build(name)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted", similar=True)
        expected = dedent("""\
            class AClass:
                @classmethod
                def create(cls, name):
                    return cls.extracted(name) + 1

                @classmethod
                def extracted(cls, name):
                    return cls.build(name)

                @classmethod
                def create_all(cls, name, other):
                    return [cls.extracted(name), other.build(name)]

                def create_again(self, name):
                    return [AClass.extracted(name), self.build(name)]
        """)
        self.assertEqual(expected, refactored)

    def test_extract_global_function_from_classmethods(self):
        code = dedent("""\
            class AClass:
                @classmethod
                def create(cls, name):
                    return cls.build(name) + 1
        """)
        selected = "cls.build(name)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted", global_=True)
        expected = dedent("""\
            class AClass:
                @classmethod
                def create(cls, name):
                    return extracted(cls, name) + 1

            def extracted(cls, name):
                return cls.build(name)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_global_function_from_staticmethods(self):
        code = dedent("""\
            class AClass:
                @staticmethod
                def add(number):
                    return number + 1
        """)
        selected = "number + 1"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted", global_=True)
        expected = dedent("""\
            class AClass:
                @staticmethod
                def add(number):
                    return extracted(number)

            def extracted(number):
                return number + 1
        """)
        self.assertEqual(expected, refactored)

    def test_extract_from_nested_function_in_classmethods(self):
        code = dedent("""\
            class AClass:
                @classmethod
                def create(cls):
                    def build(name):
                        return cls(name) + 1
                    return build
        """)
        selected = "cls(name)"
        start, end = code.index(selected), code.index(selected) + len(selected)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            class AClass:
                @classmethod
                def create(cls):
                    def build(name):
                        return extracted(name) + 1

                    def extracted(name):
                        return cls(name)
                    return build
        """)
        self.assertEqual(expected, refactored)

    def test_extract_from_function_to_classmethod_raises_exception(self):
        code = dedent("""\
            def first_method():
                a_var = 1
                b_var = a_var + 1
        """)
        extract_target = "a_var + 1"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        with self.assertRaisesRegex(
            rope.base.exceptions.RefactoringError,
            "Cannot extract to staticmethod/classmethod outside class",
        ):
            self.do_extract_method(
                code, start, end, "second_method", kind="classmethod"
            )

    def test_extract_to_classmethod_when_self_in_body(self):
        code = dedent("""\
            class A:
                def first_method(self):
                    a_var = 1
                    b_var = self.a_var + 1
        """)
        extract_target = "self.a_var + 1"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        refactored = self.do_extract_method(
            code, start, end, "second_method", kind="classmethod"
        )
        expected = dedent("""\
            class A:
                def first_method(self):
                    a_var = 1
                    b_var = A.second_method(self)

                @classmethod
                def second_method(cls, self):
                    return self.a_var + 1
        """)
        self.assertEqual(expected, refactored)

    def test_extract_to_classmethod(self):
        code = dedent("""\
            class A:
                def first_method(self):
                    a_var = 1
                    b_var = a_var + 1
        """)
        extract_target = "a_var + 1"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        refactored = self.do_extract_method(
            code, start, end, "second_method", kind="classmethod"
        )
        expected = dedent("""\
            class A:
                def first_method(self):
                    a_var = 1
                    b_var = A.second_method(a_var)

                @classmethod
                def second_method(cls, a_var):
                    return a_var + 1
        """)
        self.assertEqual(expected, refactored)

    def test_extract_to_classmethod_when_name_starts_with_at_sign(self):
        code = dedent("""\
            class A:
                def first_method(self):
                    a_var = 1
                    b_var = a_var + 1
        """)
        extract_target = "a_var + 1"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        refactored = self.do_extract_method(code, start, end, "@second_method")
        expected = dedent("""\
            class A:
                def first_method(self):
                    a_var = 1
                    b_var = A.second_method(a_var)

                @classmethod
                def second_method(cls, a_var):
                    return a_var + 1
        """)
        self.assertEqual(expected, refactored)

    def test_extract_to_staticmethod_when_name_starts_with_dollar_sign(self):
        code = dedent("""\
            class A:
                def first_method(self):
                    a_var = 1
                    b_var = a_var + 1
        """)
        extract_target = "a_var + 1"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        refactored = self.do_extract_method(code, start, end, "$second_method")
        expected = dedent("""\
            class A:
                def first_method(self):
                    a_var = 1
                    b_var = A.second_method(a_var)

                @staticmethod
                def second_method(a_var):
                    return a_var + 1
        """)
        self.assertEqual(expected, refactored)

    def test_raises_exception_when_sign_in_name_and_kind_mismatch(self):
        with self.assertRaisesRegex(
            rope.base.exceptions.RefactoringError, "Kind and shortcut in name mismatch"
        ):
            self.do_extract_method("code", 0, 1, "$second_method", kind="classmethod")

    def test_extracting_from_static_with_function_arg(self):
        code = dedent("""\
                class A:
                    @staticmethod
                    def first_method(someargs):
                        b_var = someargs + 1
            """)

        extract_target = "someargs + 1"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        refactored = self.do_extract_method(code, start, end, "second_method")
        expected = dedent("""\
                class A:
                    @staticmethod
                    def first_method(someargs):
                        b_var = A.second_method(someargs)

                    @staticmethod
                    def second_method(someargs):
                        return someargs + 1
            """)

        self.assertEqual(expected, refactored)

    def test_extract_with_list_comprehension(self):
        code = dedent("""\
            def f():
                y = [1,2,3,4]
                a = sum([x for x in y])
                b = sum([x for x in y])

                print(a, b)

            f()
        """)
        extract_target = "    a = sum([x for x in y])\n"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        refactored = self.do_extract_method(code, start, end, "_a")
        expected = dedent("""\
            def f():
                y = [1,2,3,4]
                a = _a(y)
                b = sum([x for x in y])

                print(a, b)

            def _a(y):
                a = sum([x for x in y])
                return a

            f()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_with_generator(self):
        code = dedent("""\
            def f():
                y = [1,2,3,4]
                a = sum(x for x in y)
                b = sum(x for x in y)

                print(a, b)

            f()
        """)
        extract_target = "    a = sum(x for x in y)\n"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        refactored = self.do_extract_method(code, start, end, "_a")
        expected = dedent("""\
            def f():
                y = [1,2,3,4]
                a = _a(y)
                b = sum(x for x in y)

                print(a, b)

            def _a(y):
                a = sum(x for x in y)
                return a

            f()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_with_generator_2(self):
        code = dedent("""\
            def f():
                y = [1,2,3,4]
                a = sum(x for x in y)
        """)
        extract_target = "x for x in y"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        refactored = self.do_extract_method(code, start, end, "_a")
        expected = dedent("""\
            def f():
                y = [1,2,3,4]
                a = sum(_a(y))

            def _a(y):
                return (x for x in y)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_with_set_comprehension(self):
        code = dedent("""\
            def f():
                y = [1,2,3,4]
                a = sum({x for x in y})
                b = sum({x for x in y})

                print(a, b)

            f()
        """)
        extract_target = "    a = sum({x for x in y})\n"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        refactored = self.do_extract_method(code, start, end, "_a")
        expected = dedent("""\
            def f():
                y = [1,2,3,4]
                a = _a(y)
                b = sum({x for x in y})

                print(a, b)

            def _a(y):
                a = sum({x for x in y})
                return a

            f()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_with_dict_comprehension(self):
        code = dedent("""\
            def f():
                y = [1,2,3,4]
                a = sum({x: x for x in y})
                b = sum({x: x for x in y})

                print(a, b)

            f()
        """)
        extract_target = "    a = sum({x: x for x in y})\n"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        refactored = self.do_extract_method(code, start, end, "_a")
        expected = dedent("""\
            def f():
                y = [1,2,3,4]
                a = _a(y)
                b = sum({x: x for x in y})

                print(a, b)

            def _a(y):
                a = sum({x: x for x in y})
                return a

            f()
        """)
        self.assertEqual(expected, refactored)

    @testutils.only_for_versions_higher("3.15")
    def test_extract_unpacked_dict_comprehension(self):
        code = dedent("""\
            def merge(parts):
                return {**part for part in parts}
        """)
        expression = "{**part for part in parts}"
        start = code.index(expression)
        refactored = self.do_extract_variable(
            code, start, start + len(expression), "merged"
        )
        expected = dedent("""\
            def merge(parts):
                merged = {**part for part in parts}
                return merged
        """)
        self.assertEqual(refactored, expected)

    def test_extract_function_expression_with_assignment_to_attribute(self):
        code = dedent("""\
            class A(object):
                def func(self):
                    self.var_a = 1
                    var_bb = self.var_a
        """)
        extract_target = "= self.var_a"
        start, end = (
            code.index(extract_target) + 2,
            code.index(extract_target) + 2 + len(extract_target) - 2,
        )
        refactored = self.do_extract_method(code, start, end, "new_func", similar=True)
        expected = dedent("""\
            class A(object):
                def func(self):
                    self.var_a = 1
                    var_bb = self.new_func()

                def new_func(self):
                    return self.var_a
        """)

        self.assertEqual(expected, refactored)

    def test_extract_function_expression_with_assignment_index(self):
        code = dedent("""\
            class A(object):
                def func(self, val):
                    self[val] = 1
                    var_bb = self[val]
        """)
        extract_target = "= self[val]"
        start, end = (
            code.index(extract_target) + 2,
            code.index(extract_target) + 2 + len(extract_target) - 2,
        )
        refactored = self.do_extract_method(code, start, end, "new_func", similar=True)
        expected = dedent("""\
            class A(object):
                def func(self, val):
                    self[val] = 1
                    var_bb = self.new_func(val)

                def new_func(self, val):
                    return self[val]
        """)

        self.assertEqual(expected, refactored)

    def test_extraction_method_with_global_variable(self):
        code = dedent("""\
            g = None

            def f():
                global g

                g = 2

            f()
            print(g)
        """)
        extract_target = "g = 2"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        refactored = self.do_extract_method(code, start, end, "_g")
        expected = dedent("""\
            g = None

            def f():
                global g

                _g()

            def _g():
                global g
                g = 2

            f()
            print(g)
        """)
        self.assertEqual(expected, refactored)

    def test_extraction_method_with_global_variable_and_global_declaration(self):
        code = dedent("""\
            g = None

            def f():
                global g

                g = 2

            f()
            print(g)
        """)
        start, end = 23, 42
        refactored = self.do_extract_method(code, start, end, "_g")
        expected = dedent("""\
            g = None

            def f():
                _g()

            def _g():
                global g

                g = 2

            f()
            print(g)
        """)
        self.assertEqual(expected, refactored)

    def test_extraction_one_line_with_global_variable_read_only(self):
        code = dedent("""\
            g = None

            def f():
                global g

                a = g

            f()
            print(g)
        """)
        extract_target = "= g"
        start, end = code.index(extract_target) + 2, code.index(extract_target) + 3
        refactored = self.do_extract_method(code, start, end, "_g")
        expected = dedent("""\
            g = None

            def f():
                global g

                a = _g()

            def _g():
                return g

            f()
            print(g)
        """)
        self.assertEqual(expected, refactored)

    def test_extraction_one_line_with_global_variable(self):
        code = dedent("""\
            g = None

            def f():
                global g

                while g := 4:
                    pass

            f()
            print(g)
        """)
        extract_target = "g := 4"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        refactored = self.do_extract_method(code, start, end, "_g")
        expected = dedent("""\
            g = None

            def f():
                global g

                while _g():
                    pass

            def _g():
                global g
                return (g := 4)

            f()
            print(g)
        """)
        self.assertEqual(expected, refactored)

    def test_extraction_one_line_with_global_variable_has_postread(self):
        code = dedent("""\
            g = None

            def f():
                global g

                while g := 4:
                    print(g)

            f()
            print(g)
        """)
        extract_target = "g := 4"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        refactored = self.do_extract_method(code, start, end, "_g")
        expected = dedent("""\
            g = None

            def f():
                global g

                while g := _g():
                    print(g)

            def _g():
                global g
                return (g := 4)

            f()
            print(g)
        """)
        self.assertEqual(expected, refactored)

    def test_extraction_with_nonlocal_variable(self):
        code = dedent("""\
            def outer():
                a = 0
                def inner():
                    nonlocal a
                    a = 3
        """)
        extract_target = "a = 3"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def outer():
                a = 0
                def inner():
                    nonlocal a
                    extracted()

                def extracted():
                    nonlocal a
                    a = 3
        """)
        self.assertEqual(expected, refactored)

    def test_extraction_method_with_nonlocal_variable_and_nonlocal_declaration(self):
        code = dedent("""\
            def outer():
                g = None

                def inner():
                    nonlocal g

                    g = 2

                inner()
                print(g)
        """)
        start, end = 52, 78
        refactored = self.do_extract_method(code, start, end, "_g")
        expected = dedent("""\
            def outer():
                g = None

                def inner():
                    _g()

                def _g():
                    nonlocal g

                    g = 2

                inner()
                print(g)
        """)
        self.assertEqual(expected, refactored)

    def test_extraction_one_line_with_nonlocal_variable_read_only(self):
        code = dedent("""\
            def outer():
                g = None

                def inner():
                    nonlocal g

                    a = g

                inner()
                print(g)
        """)
        extract_target = "= g"
        start, end = code.index(extract_target) + 2, code.index(extract_target) + 3
        refactored = self.do_extract_method(code, start, end, "_g")
        expected = dedent("""\
            def outer():
                g = None

                def inner():
                    nonlocal g

                    a = _g()

                def _g():
                    return g

                inner()
                print(g)
        """)
        self.assertEqual(expected, refactored)

    def test_extraction_one_line_with_nonlocal_variable(self):
        code = dedent("""\
            def outer():
                g = None

                def inner():
                    nonlocal g

                    while g := 4:
                        pass

                inner()
                print(g)
        """)
        extract_target = "g := 4"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        refactored = self.do_extract_method(code, start, end, "_g")
        expected = dedent("""\
            def outer():
                g = None

                def inner():
                    nonlocal g

                    while _g():
                        pass

                def _g():
                    nonlocal g
                    return (g := 4)

                inner()
                print(g)
        """)
        self.assertEqual(expected, refactored)

    def test_extraction_one_line_with_nonlocal_variable_has_postread(self):
        code = dedent("""\
            def outer():
                g = None

                def inner():
                    nonlocal g

                    while g := 4:
                        print(g)

                inner()
                print(g)
        """)
        extract_target = "g := 4"
        start, end = code.index(extract_target), code.index(extract_target) + len(
            extract_target
        )
        refactored = self.do_extract_method(code, start, end, "_g")
        expected = dedent("""\
            def outer():
                g = None

                def inner():
                    nonlocal g

                    while g := _g():
                        print(g)

                def _g():
                    nonlocal g
                    return (g := 4)

                inner()
                print(g)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_with_nested_double_with_as(self):
        code = dedent("""\
            with open("test") as file1:
                with open("test") as file2:
                    print(file1, file2)
        """)
        start, end = self._convert_line_range_to_offset(code, 3, 4)
        refactored = self.do_extract_method(code, start, end, "extracted", global_=True)
        expected = dedent("""\

            def extracted(file1, file2):
                print(file1, file2)

            with open("test") as file1:
                with open("test") as file2:
                    extracted(file1, file2)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_with_double_with_as(self):
        code = dedent("""\
            with open("test") as file1, open("test") as file2:
                print(file1, file2)
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 3)
        refactored = self.do_extract_method(code, start, end, "extracted", global_=True)
        expected = dedent("""\

            def extracted(file1, file2):
                print(file1, file2)

            with open("test") as file1, open("test") as file2:
                extracted(file1, file2)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_with_nested_double_with_as_and_misleading_comment(self):
        code = dedent("""\
            with open("test") as file1, open("test") as file2:
                # with in comment
                bar()
        """)
        start, end = self._convert_line_range_to_offset(code, 3, 3)
        refactored = self.do_extract_method(code, start, end, "extracted", global_=True)
        expected = dedent("""\

            def extracted():
                bar()

            with open("test") as file1, open("test") as file2:
                # with in comment
                extracted()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_async_with_simple(self):
        code = dedent("""\
            async def afunc():
                async with open("test") as file1:
                    print(file1)
        """)
        start, end = self._convert_line_range_to_offset(code, 2, 3)
        refactored = self.do_extract_method(code, start, end, "extracted", global_=True)
        expected = dedent("""\
            async def afunc():
                await extracted()

            async def extracted():
                async with open("test") as file1:
                    print(file1)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_containing_async_with(self):
        code = dedent("""\
            async def afunc():
                async with open("test") as file1, open("test") as file2:
                    print(file1, file2)
        """)
        start, end = self._convert_line_range_to_offset(code, 3, 3)
        refactored = self.do_extract_method(code, start, end, "extracted", global_=True)
        expected = dedent("""\
            async def afunc():
                async with open("test") as file1, open("test") as file2:
                    extracted(file1, file2)

            def extracted(file1, file2):
                print(file1, file2)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_containing_structural_pattern_match(self):
        code = dedent("""\
            match var:
                case Foo("xx"):
                    print(x)
                case Foo(x):
                    print(x)
        """)
        start, end = self._convert_line_range_to_offset(code, 5, 5)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\

            def extracted():
                print(x)

            match var:
                case Foo("xx"):
                    print(x)
                case Foo(x):
                    extracted()
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_containing_structural_pattern_match_2(self):
        code = dedent("""\
            def foo():
                match var:
                    case Foo(x):
                        print(x)
        """)
        start, end = self._convert_line_range_to_offset(code, 4, 4)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def foo():
                match var:
                    case Foo(x):
                        extracted(x)

            def extracted(x):
                print(x)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_method_containing_structural_pattern_match_3(self):
        code = dedent("""\
            def foo():
                match var:
                    case {"hello": x} as y:
                        print(x)
        """)
        start, end = self._convert_line_range_to_offset(code, 4, 4)
        refactored = self.do_extract_method(code, start, end, "extracted")
        expected = dedent("""\
            def foo():
                match var:
                    case {"hello": x} as y:
                        extracted(x)

            def extracted(x):
                print(x)
        """)
        self.assertEqual(expected, refactored)

    def test_extract_variable_keeps_line_separators_in_strings(self):
        string = "'a\x0c  b\x1c  c\x85  d\u2028  e'"
        code = f"def f():\n    print({string})\n"
        start = code.index(string)
        refactored = self.do_extract_variable(code, start, start + len(string), "x")
        self.assertEqual(f"def f():\n    x = {string}\n    print(x)\n", refactored)

    def test_extract_method_keeps_line_separators_in_strings(self):
        string = "'a\x0c  b\x1c  c\x85  d\u2028  e'"
        code = f"def f():\n    print({string})\n"
        start, end = self._convert_line_range_to_offset(code, 2, 2)
        refactored = self.do_extract_method(code, start, end, "g")
        self.assertEqual(
            f"def f():\n    g()\n\ndef g():\n    print({string})\n", refactored
        )
