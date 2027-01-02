import sys
import unittest
from textwrap import dedent

import rope.base.codeanalyze
import rope.refactor.occurrences
from rope.base import exceptions
from rope.refactor import rename
from rope.refactor.rename import Rename
from ropetest import testutils


class RenameTestMixin:
    def setUp(self):
        super().setUp()
        self.project = testutils.sample_project()

    def tearDown(self):
        testutils.remove_project(self.project)
        super().tearDown()

    def _local_rename(self, source_code, offset, new_name, **kwds):
        testmod = testutils.create_module(self.project, "testmod")
        testmod.write(source_code)
        changes = Rename(self.project, testmod, offset).get_changes(
            new_name, resources=[testmod], **kwds
        )
        self.project.do(changes)
        return testmod.read()

    def _rename(self, resource, offset, new_name, **kwds):
        changes = Rename(self.project, resource, offset).get_changes(new_name, **kwds)
        self.project.do(changes)


class RenameRefactoringTest(RenameTestMixin, unittest.TestCase):
    @testutils.only_for_versions_higher("3.15")
    def test_rename_method_on_item_from_unpacked_list_comprehension(self):
        code = dedent("""\
            class Item:
                def label(self):
                    pass

            rows = [[Item()]]
            flat = [*row for row in rows]
            flat[0].label()
        """)
        refactored = self._local_rename(code, code.index("label"), "title")
        self.assertEqual(code.replace("label", "title"), refactored)

    def test_local_variable_but_not_parameter(self):
        code = dedent("""\
            a = 10
            foo = dict(a=a)
        """)

        refactored = self._local_rename(code, 1, "new_a")
        self.assertEqual(
            dedent("""\
                new_a = 10
                foo = dict(a=new_a)
            """),
            refactored,
        )

    def test_simple_global_variable_renaming(self):
        refactored = self._local_rename("a_var = 20\n", 2, "new_var")
        self.assertEqual("new_var = 20\n", refactored)

    def test_variable_renaming_only_in_its_scope(self):
        refactored = self._local_rename(
            dedent("""\
                a_var = 20
                def a_func():
                    a_var = 10
            """),
            32,
            "new_var",
        )
        self.assertEqual(
            dedent("""\
                a_var = 20
                def a_func():
                    new_var = 10
            """),
            refactored,
        )

    def test_not_renaming_dot_name(self):
        refactored = self._local_rename(
            dedent("""\
                replace = True
                'aaa'.replace('a', 'b')
            """),
            1,
            "new_var",
        )
        self.assertEqual(
            dedent("""\
                new_var = True
                'aaa'.replace('a', 'b')
            """),
            refactored,
        )

    def test_renaming_multiple_names_in_the_same_line(self):
        refactored = self._local_rename(
            dedent("""\
                a_var = 10
                a_var = 10 + a_var / 2
            """),
            2,
            "new_var",
        )
        self.assertEqual(
            dedent("""\
                new_var = 10
                new_var = 10 + new_var / 2
            """),
            refactored,
        )

    def test_renaming_names_when_getting_some_attribute(self):
        refactored = self._local_rename(
            dedent("""\
                a_var = 'a b c'
                a_var.split('\\n')
            """),
            2,
            "new_var",
        )
        self.assertEqual(
            dedent("""\
                new_var = 'a b c'
                new_var.split('\\n')
            """),
            refactored,
        )

    def test_renaming_names_when_getting_some_attribute2(self):
        refactored = self._local_rename(
            dedent("""\
                a_var = 'a b c'
                a_var.split('\\n')
            """),
            20,
            "new_var",
        )
        self.assertEqual(
            dedent("""\
                new_var = 'a b c'
                new_var.split('\\n')
            """),
            refactored,
        )

    def test_renaming_function_parameters1(self):
        refactored = self._local_rename(
            dedent("""\
                def f(a_param):
                    print(a_param)
            """),
            8,
            "new_param",
        )
        self.assertEqual(
            dedent("""\
                def f(new_param):
                    print(new_param)
            """),
            refactored,
        )

    def test_renaming_function_parameters2(self):
        refactored = self._local_rename(
            dedent("""\
                def f(a_param):
                    print(a_param)
            """),
            30,
            "new_param",
        )
        self.assertEqual(
            dedent("""\
                def f(new_param):
                    print(new_param)
            """),
            refactored,
        )

    def test_renaming_occurrences_inside_functions(self):
        code = dedent("""\
            def a_func(p1):
                a = p1
            a_func(1)
        """)
        refactored = self._local_rename(code, code.index("p1") + 1, "new_param")
        self.assertEqual(
            dedent("""\
                def a_func(new_param):
                    a = new_param
                a_func(1)
            """),
            refactored,
        )

    def test_renaming_comprehension_loop_variables(self):
        code = "[b_var for b_var, c_var in d_var if b_var == c_var]"
        refactored = self._local_rename(code, code.index("b_var") + 1, "new_var")
        self.assertEqual(
            "[new_var for new_var, c_var in d_var if new_var == c_var]", refactored
        )

    def test_renaming_list_comprehension_loop_variables_in_assignment(self):
        code = "a_var = [b_var for b_var, c_var in d_var if b_var == c_var]"
        refactored = self._local_rename(code, code.index("b_var") + 1, "new_var")
        self.assertEqual(
            "a_var = [new_var for new_var, c_var in d_var if new_var == c_var]",
            refactored,
        )

    def test_renaming_generator_comprehension_loop_variables(self):
        code = "a_var = (b_var for b_var, c_var in d_var if b_var == c_var)"
        refactored = self._local_rename(code, code.index("b_var") + 1, "new_var")
        self.assertEqual(
            "a_var = (new_var for new_var, c_var in d_var if new_var == c_var)",
            refactored,
        )

    def test_renaming_comprehension_loop_variables_scope(self):
        code = dedent("""\
            [b_var for b_var, c_var in d_var if b_var == c_var]
            b_var = 10
        """)
        refactored = self._local_rename(code, code.index("b_var") + 1, "new_var")
        self.assertEqual(
            dedent("""\
                [new_var for new_var, c_var in d_var if new_var == c_var]
                b_var = 10
            """),
            refactored,
        )

    def test_renaming_inline_assignment(self):
        code = dedent("""\
            while a_var := next(foo):
                print(a_var)
        """)
        refactored = self._local_rename(code, code.index("a_var") + 1, "new_var")
        self.assertEqual(
            dedent("""\
                while new_var := next(foo):
                    print(new_var)
            """),
            refactored,
        )

    @testutils.only_for_versions_higher("3.12")
    def test_renaming_type_alias(self):
        code = dedent("""\
            type old_name = int
            x: old_name = 1
        """)
        refactored = self._local_rename(code, code.index("old_name") + 1, "new_name")
        self.assertEqual(
            dedent("""\
                type new_name = int
                x: new_name = 1
            """),
            refactored,
        )

    @testutils.only_for_versions_higher("3.12")
    def test_renaming_type_alias_from_its_usage(self):
        code = dedent("""\
            type old_name = int
            def a_func(param: old_name) -> old_name:
                pass
        """)
        offset = code.rindex("old_name") + 1
        refactored = self._local_rename(code, offset, "new_name")
        self.assertEqual(
            dedent("""\
                type new_name = int
                def a_func(param: new_name) -> new_name:
                    pass
            """),
            refactored,
        )

    @testutils.only_for_versions_higher("3.12")
    def test_renaming_type_alias_in_function_scope(self):
        code = dedent("""\
            old_name = 1
            def a_func():
                type old_name = int
                x: old_name = 1
        """)
        offset = code.index("old_name", code.index("type")) + 1
        refactored = self._local_rename(code, offset, "new_name")
        self.assertEqual(
            dedent("""\
                old_name = 1
                def a_func():
                    type new_name = int
                    x: new_name = 1
            """),
            refactored,
        )

    @testutils.only_for_versions_higher("3.12")
    def test_renaming_generic_type_alias(self):
        code = dedent("""\
            type OldAlias[T] = list[T]
            x: OldAlias[int] = []
        """)
        refactored = self._local_rename(code, code.index("OldAlias") + 1, "NewAlias")
        self.assertEqual(
            dedent("""\
                type NewAlias[T] = list[T]
                x: NewAlias[int] = []
            """),
            refactored,
        )

    def test_renaming_arguments_for_normal_args_changing_calls(self):
        code = dedent("""\
            def a_func(p1=None, p2=None):
                pass
            a_func(p2=1)
        """)
        refactored = self._local_rename(code, code.index("p2") + 1, "p3")
        self.assertEqual(
            dedent("""\
                def a_func(p1=None, p3=None):
                    pass
                a_func(p3=1)
            """),
            refactored,
        )

    def test_renaming_function_parameters_of_class_init(self):
        code = dedent("""\
            class A(object):
                def __init__(self, a_param):
                    pass
            a_var = A(a_param=1)
        """)
        refactored = self._local_rename(code, code.index("a_param") + 1, "new_param")
        expected = dedent("""\
            class A(object):
                def __init__(self, new_param):
                    pass
            a_var = A(new_param=1)
        """)
        self.assertEqual(expected, refactored)

    def test_rename_functions_parameters_and_occurrences_in_other_modules(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod2 = testutils.create_module(self.project, "mod2")
        mod1.write(dedent("""\
            def a_func(a_param):
                print(a_param)
        """))
        mod2.write(dedent("""\
            from mod1 import a_func
            a_func(a_param=10)
        """))
        self._rename(mod1, mod1.read().index("a_param") + 1, "new_param")
        self.assertEqual(
            dedent("""\
                def a_func(new_param):
                    print(new_param)
            """),
            mod1.read(),
        )
        self.assertEqual(
            dedent("""\
                from mod1 import a_func
                a_func(new_param=10)
            """),
            mod2.read(),
        )

    def test_renaming_with_backslash_continued_names(self):
        code = dedent("""\
            replace = True
            'ali'.\\
            replace
        """)
        refactored = self._local_rename(
            code, 2, "is_replace"
        )
        expected = dedent("""\
            is_replace = True
            'ali'.\\
            replace
        """)
        self.assertEqual(expected, refactored)

    def test_renaming_occurrence_in_f_string(self):
        code = dedent("""\
            a_var = 20
            a_string=f'value: {a_var}'
        """)
        expected = dedent("""\
            new_var = 20
            a_string=f'value: {new_var}'
        """)
        refactored = self._local_rename(code, 2, "new_var")
        self.assertEqual(expected, refactored)

    @testutils.only_for_versions_higher("3.14")
    def test_renaming_occurrence_in_t_string(self):
        code = dedent("""\
            a = 20
            a_string = f(t"{a}(", ")")
        """)
        expected = dedent("""\
            new_var = 20
            a_string = f(t"{new_var}(", ")")
        """)
        refactored = self._local_rename(code, 0, "new_var")
        self.assertEqual(expected, refactored)

    def test_renaming_occurrence_in_nested_f_string(self):
        code = dedent("""\
            a_var = 20
            a_string=f'{f"{a_var}"}'
        """)
        expected = dedent("""\
            new_var = 20
            a_string=f'{f"{new_var}"}'
        """)
        refactored = self._local_rename(code, 2, "new_var")
        self.assertEqual(expected, refactored)

    def test_renaming_occurrence_in_f_string_with_reused_quotes(self):
        code = dedent('''\
            a_var = {"key": 20}
            a_string=f"{a_var['key']} and {a_var['key']:>2}"
        ''')
        expected = dedent('''\
            new_var = {"key": 20}
            a_string=f"{new_var['key']} and {new_var['key']:>2}"
        ''')
        refactored = self._local_rename(code, 2, "new_var")
        self.assertEqual(expected, refactored)

    @testutils.only_for_versions_higher("3.12")
    def test_renaming_occurrence_after_f_string_field_reusing_outer_quotes(self):
        code = dedent('''\
            a_var = {"key": 20}
            a_string = f"{a_var["key"]} and {a_var}"
            other = f'{a_var['key']}'; print(a_var)
        ''')
        expected = dedent('''\
            new_var = {"key": 20}
            a_string = f"{new_var["key"]} and {new_var}"
            other = f'{new_var['key']}'; print(new_var)
        ''')
        refactored = self._local_rename(code, 2, "new_var")
        self.assertEqual(expected, refactored)

    @testutils.only_for_versions_higher("3.12")
    def test_renaming_after_f_string_field_with_quoted_brace(self):
        code = dedent('''\
            def fmt(s, d, sep):
                return f"{s.rstrip('}')} {d["key"]}{sep}"
        ''')
        expected = dedent('''\
            def fmt(s, d, separator):
                return f"{s.rstrip('}')} {d["key"]}{separator}"
        ''')
        refactored = self._local_rename(code, code.index("sep"), "separator")
        self.assertEqual(expected, refactored)

    def test_renaming_occurrence_in_f_string_format_spec(self):
        code = dedent("""\
            a_var = 4
            a_string=f"{a_var:>{a_var}}"
        """)
        expected = dedent("""\
            new_var = 4
            a_string=f"{new_var:>{new_var}}"
        """)
        refactored = self._local_rename(code, 2, "new_var")
        self.assertEqual(expected, refactored)

    def test_renaming_attribute_occurrences_in_f_string(self):
        code = dedent("""\
            class MyClass:
                def __init__(self):
                    self.abc = 123

                def func(obj):
                    print(f'{obj.abc}')
                    return obj.abc
        """)
        expected = dedent("""\
            class MyClass:
                def __init__(self):
                    self.new_var = 123

                def func(obj):
                    print(f'{obj.new_var}')
                    return obj.new_var
        """)
        refactored = self._local_rename(code, code.index('abc'), "new_var")
        self.assertEqual(expected, refactored)

    def test_renaming_keyword_arg_occurrences_in_f_string(self):
        code = dedent("""\
            def func(target):
                print(target)

            print(f"{func(target=10)}")
        """)
        expected = dedent("""\
            def func(new_var):
                print(new_var)

            print(f"{func(new_var=10)}")
        """)
        refactored = self._local_rename(code, code.index('target'), "new_var")
        self.assertEqual(expected, refactored)

    def test_not_renaming_f_string_prefix(self):
        code = dedent("""\
            f = open("out.txt", "w")
            f.write(f"{f.name}")
        """)
        expected = dedent("""\
            fh = open("out.txt", "w")
            fh.write(f"{fh.name}")
        """)
        refactored = self._local_rename(code, 0, "fh")
        self.assertEqual(expected, refactored)

    def test_not_renaming_bytes_string_prefix(self):
        code = dedent("""\
            b = 1
            print(b"x", rb"y", b)
        """)
        expected = dedent("""\
            new_b = 1
            print(b"x", rb"y", new_b)
        """)
        refactored = self._local_rename(code, 0, "new_b")
        self.assertEqual(expected, refactored)

    def test_not_renaming_string_contents_in_f_string(self):
        code = dedent("""\
            a_var = 20
            a_string=f'{"a_var"}'
        """)
        refactored = self._local_rename(
            code, 2, "new_var"
        )
        self.assertEqual(
            dedent("""\
                new_var = 20
                a_string=f'{"a_var"}'
            """),
            refactored,
        )

    def test_not_renaming_string_contents(self):
        code = dedent("""\
            a_var = 20
            a_string='a_var'
        """)
        refactored = self._local_rename(code, 2, "new_var")
        self.assertEqual(
            dedent("""\
                new_var = 20
                a_string='a_var'
            """),
            refactored,
        )

    def test_not_renaming_comment_contents(self):
        code = dedent("""\
            a_var = 20
            # a_var
        """)
        refactored = self._local_rename(code, 2, "new_var")
        self.assertEqual(
            dedent("""\
                new_var = 20
                # a_var
            """),
            refactored,
        )

    def test_renaming_all_occurrences_in_containing_scope(self):
        code = dedent("""\
            if True:
                a_var = 1
            else:
                a_var = 20
        """)
        refactored = self._local_rename(code, 16, "new_var")
        self.assertEqual(
            dedent("""\
                if True:
                    new_var = 1
                else:
                    new_var = 20
            """),
            refactored,
        )

    def test_renaming_a_variable_with_arguement_name(self):
        code = dedent("""\
            a_var = 10
            def a_func(a_var):
                print(a_var)
        """)
        refactored = self._local_rename(code, 1, "new_var")
        self.assertEqual(
            dedent("""\
                new_var = 10
                def a_func(a_var):
                    print(a_var)
            """),
            refactored,
        )

    def test_renaming_an_arguement_with_variable_name(self):
        code = dedent("""\
            a_var = 10
            def a_func(a_var):
                print(a_var)
        """)
        refactored = self._local_rename(code, len(code) - 3, "new_var")
        self.assertEqual(
            dedent("""\
                a_var = 10
                def a_func(new_var):
                    print(new_var)
            """),
            refactored,
        )

    def test_renaming_function_with_local_variable_name(self):
        code = dedent("""\
            def a_func():
                a_func=20
            a_func()""")
        refactored = self._local_rename(code, len(code) - 3, "new_func")
        self.assertEqual(
            dedent("""\
                def new_func():
                    a_func=20
                new_func()"""),
            refactored,
        )

    def test_renaming_functions(self):
        code = dedent("""\
            def a_func():
                pass
            a_func()
        """)
        refactored = self._local_rename(code, len(code) - 5, "new_func")
        self.assertEqual(
            dedent("""\
                def new_func():
                    pass
                new_func()
            """),
            refactored,
        )

    def test_renaming_async_function(self):
        code = dedent("""\
            async def a_func():
                pass
            a_func()""")
        refactored = self._local_rename(code, len(code) - 5, "new_func")
        self.assertEqual(
            dedent("""\
                async def new_func():
                    pass
                new_func()"""),
            refactored,
        )

    def test_rename_async_method(self):
        code = dedent("""\
            class C(object):
                async def target(self):
                    pass

                async def run(self):
                    await self.target()
        """)
        refactored = self._local_rename(code, code.index("target"), "new_func")
        self.assertEqual(
            dedent("""\
                class C(object):
                    async def new_func(self):
                        pass

                    async def run(self):
                        await self.new_func()
                """),
            refactored,
        )

    def test_renaming_await(self):
        code = dedent("""\
            async def b_func():
                pass
            async def a_func():
                await b_func()""")
        refactored = self._local_rename(code, len(code) - 5, "new_func")
        self.assertEqual(
            dedent("""\
                async def new_func():
                    pass
                async def a_func():
                    await new_func()"""),
            refactored,
        )

    def test_renaming_functions_across_modules(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(dedent("""\
            def a_func():
                pass
            a_func()
        """))
        mod2 = testutils.create_module(self.project, "mod2")
        mod2.write(dedent("""\
            import mod1
            mod1.a_func()
        """))
        self._rename(mod1, len(mod1.read()) - 5, "new_func")
        self.assertEqual(
            dedent("""\
                def new_func():
                    pass
                new_func()
            """),
            mod1.read(),
        )
        self.assertEqual(
            dedent("""\
                import mod1
                mod1.new_func()
            """),
            mod2.read(),
        )

    def test_renaming_from_import_at_end_of_file_without_newline(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write("def a_func():\n    pass\n")
        mod2 = testutils.create_module(self.project, "mod2")
        mod2.write("from mod1 import a_func")
        mod3 = testutils.create_module(self.project, "mod3")
        mod3.write("from mod2 import a_func\na_func()\n")
        self._rename(mod3, mod3.read().rindex("a_func"), "new_func")
        self.assertEqual("def new_func():\n    pass\n", mod1.read())
        self.assertEqual("from mod1 import new_func", mod2.read())
        self.assertEqual("from mod2 import new_func\nnew_func()\n", mod3.read())

    def test_renaming_functions_across_modules_from_import(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(dedent("""\
            def a_func():
                pass
            a_func()
        """))
        mod2 = testutils.create_module(self.project, "mod2")
        mod2.write(dedent("""\
            from mod1 import a_func
            a_func()
        """))
        self._rename(mod1, len(mod1.read()) - 5, "new_func")
        self.assertEqual(
            dedent("""\
                def new_func():
                    pass
                new_func()
            """),
            mod1.read(),
        )
        self.assertEqual(
            dedent("""\
                from mod1 import new_func
                new_func()
            """),
            mod2.read(),
        )

    def test_renaming_functions_from_another_module(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(dedent("""\
            def a_func():
                pass
            a_func()
        """))
        mod2 = testutils.create_module(self.project, "mod2")
        mod2.write(dedent("""\
            import mod1
            mod1.a_func()
        """))
        self._rename(mod2, len(mod2.read()) - 5, "new_func")
        self.assertEqual(
            dedent("""\
                def new_func():
                    pass
                new_func()
            """),
            mod1.read(),
        )
        self.assertEqual(
            dedent("""\
                import mod1
                mod1.new_func()
            """),
            mod2.read(),
        )

    def test_renaming_external_import_preserves_imported_name(self):
        self.project.prefs.add("extension_modules", "builtins")
        code = "from builtins import zip\nresult = list(zip([1], [2]))\n"
        refactored = self._local_rename(code, code.rindex("zip"), "pairs")
        self.assertEqual(
            "from builtins import zip as pairs\nresult = list(pairs([1], [2]))\n",
            refactored,
        )
        namespace = {}
        exec(refactored, namespace)
        self.assertEqual([(1, 2)], namespace["result"])

    def test_renaming_external_import_with_same_alias(self):
        code = "from builtins import zip as zip\nresult = zip([], [])\n"
        refactored = self._local_rename(code, code.rindex("zip"), "pairs")
        self.assertEqual(
            "from builtins import zip as pairs\nresult = pairs([], [])\n",
            refactored,
        )

    def test_renaming_external_import_with_different_alias(self):
        code = "from builtins import zip as pairs\nresult = pairs([], [])\n"
        refactored = self._local_rename(code, code.rindex("pairs"), "new_pairs")
        self.assertEqual(
            "from builtins import zip as new_pairs\nresult = new_pairs([], [])\n",
            refactored,
        )

    def test_renaming_multiline_external_import_after_unicode(self):
        code = dedent("""\
            café = 1; from builtins import (
                zip as  # Keep the imported name.
                zip,
            )
            result = zip([], [])
        """)
        refactored = self._local_rename(code, code.rindex("zip"), "pairs")
        self.assertEqual(
            dedent("""\
                café = 1; from builtins import (
                    zip as  # Keep the imported name.
                    pairs,
                )
                result = pairs([], [])
            """),
            refactored,
        )

    def test_renaming_conditional_external_import_from_another_module(self):
        compat = testutils.create_module(self.project, "compat")
        compat.write(dedent("""\
            import sys
            if sys.version_info[0] >= 3:
                from builtins import map, zip
            else:
                zip = lambda *args: None
        """))
        mod = testutils.create_module(self.project, "mod")
        mod.write("from compat import zip\nresult = list(zip([1], [2]))\n")
        self._rename(mod, mod.read().rindex("zip"), "pairs")
        self.assertEqual(
            dedent("""\
                import sys
                if sys.version_info[0] >= 3:
                    from builtins import map, zip as pairs
                else:
                    pairs = lambda *args: None
            """),
            compat.read(),
        )
        self.assertEqual(
            "from compat import pairs\nresult = list(pairs([1], [2]))\n",
            mod.read(),
        )

    def test_renaming_import_from_external_python_module(self):
        external_project = testutils.sample_project()
        self.addCleanup(testutils.remove_project, external_project)
        external = testutils.create_module(external_project, "external")
        external.write("value = 42\n")
        self.project.prefs.add("python_path", external_project.address)
        code = "from external import value\nresult = value\n"
        refactored = self._local_rename(code, code.rindex("value"), "new_value")
        self.assertEqual(
            "from external import value as new_value\nresult = new_value\n",
            refactored,
        )
        self.assertEqual("value = 42\n", external.read())

    def test_renaming_external_import_does_not_resolve_unrelated_import(self):
        invalid = testutils.create_module(self.project, "invalid")
        invalid.write("def broken(:\n")
        code = (
            "from invalid import other\n"
            "from builtins import zip\n"
            "result = zip([], [])\n"
        )
        refactored = self._local_rename(code, code.rindex("zip"), "pairs")
        self.assertEqual(
            "from invalid import other\n"
            "from builtins import zip as pairs\n"
            "result = pairs([], [])\n",
            refactored,
        )

    def test_renaming_import_from_unresolvable_module(self):
        code = "from nosuchmod import thing\nresult = thing\n"
        refactored = self._local_rename(code, code.rindex("thing"), "other")
        self.assertEqual(
            "from nosuchmod import thing as other\nresult = other\n",
            refactored,
        )

    def test_renaming_relative_import_from_package_init(self):
        pkg = testutils.create_package(self.project, "pkg")
        init = pkg.get_child("__init__.py")
        init.write("value = 1\n")
        mod = testutils.create_module(self.project, "mod", pkg)
        mod.write("from . import value\nresult = value\n")
        self._rename(mod, mod.read().rindex("value"), "new_value")
        self.assertEqual("new_value = 1\n", init.read())
        self.assertEqual("from . import new_value\nresult = new_value\n", mod.read())

    def test_applying_all_changes_together(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(dedent("""\
            import mod2
            mod2.a_func()
        """))
        mod2 = testutils.create_module(self.project, "mod2")
        mod2.write(dedent("""\
            def a_func():
                pass
            a_func()
        """))
        self._rename(mod2, len(mod2.read()) - 5, "new_func")
        self.assertEqual(
            dedent("""\
                import mod2
                mod2.new_func()
            """),
            mod1.read(),
        )
        self.assertEqual(
            dedent("""\
                def new_func():
                    pass
                new_func()
            """),
            mod2.read(),
        )

    def test_renaming_modules(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(dedent("""\
            def a_func():
                pass
        """))
        mod2 = testutils.create_module(self.project, "mod2")
        mod2.write("from mod1 import a_func\n")
        self._rename(mod2, mod2.read().index("mod1") + 1, "newmod")
        self.assertTrue(
            not mod1.exists() and self.project.find_module("newmod") is not None
        )
        self.assertEqual("from newmod import a_func\n", mod2.read())

    def test_renaming_modules_aliased(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(dedent("""\
            def a_func():
                pass
        """))
        mod2 = testutils.create_module(self.project, "mod2")
        mod2.write(dedent("""\
            import mod1 as m
            m.a_func()
        """))
        self._rename(mod1, None, "newmod")
        self.assertTrue(
            not mod1.exists() and self.project.find_module("newmod") is not None
        )
        self.assertEqual("import newmod as m\nm.a_func()\n", mod2.read())

    def test_renaming_packages(self):
        pkg = testutils.create_package(self.project, "pkg")
        mod1 = testutils.create_module(self.project, "mod1", pkg)
        mod1.write(dedent("""\
            def a_func():
                pass
        """))
        mod2 = testutils.create_module(self.project, "mod2", pkg)
        mod2.write("from pkg.mod1 import a_func\n")
        self._rename(mod2, 6, "newpkg")
        self.assertTrue(self.project.find_module("newpkg.mod1") is not None)
        new_mod2 = self.project.find_module("newpkg.mod2")
        self.assertEqual("from newpkg.mod1 import a_func\n", new_mod2.read())

    def test_module_dependencies(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(dedent("""\
            class AClass(object):
                pass
        """))
        mod2 = testutils.create_module(self.project, "mod2")
        mod2.write(dedent("""\
            import mod1
            a_var = mod1.AClass()
        """))
        self.project.get_pymodule(mod2).get_attributes()["mod1"]
        mod1.write(dedent("""\
            def AClass():
                return 0
        """))

        self._rename(mod2, len(mod2.read()) - 3, "a_func")
        self.assertEqual(
            dedent("""\
                def a_func():
                    return 0
            """),
            mod1.read(),
        )
        self.assertEqual(
            dedent("""\
                import mod1
                a_var = mod1.a_func()
            """),
            mod2.read(),
        )

    def test_renaming_class_attributes(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(dedent("""\
            class AClass(object):
                def __init__(self):
                    self.an_attr = 10
        """))
        mod2 = testutils.create_module(self.project, "mod2")
        mod2.write(dedent("""\
            import mod1
            a_var = mod1.AClass()
            another_var = a_var.an_attr"""))

        self._rename(mod1, mod1.read().index("an_attr"), "attr")
        self.assertEqual(
            dedent("""\
                class AClass(object):
                    def __init__(self):
                        self.attr = 10
            """),
            mod1.read(),
        )
        self.assertEqual(
            dedent("""\
                import mod1
                a_var = mod1.AClass()
                another_var = a_var.attr"""),
            mod2.read(),
        )

    def test_renaming_class_attributes2(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(dedent("""\
            class AClass(object):
                def __init__(self):
                    an_attr = 10
                    self.an_attr = 10
        """))
        mod2 = testutils.create_module(self.project, "mod2")
        mod2.write(dedent("""\
            import mod1
            a_var = mod1.AClass()
            another_var = a_var.an_attr"""))

        self._rename(mod1, mod1.read().rindex("an_attr"), "attr")
        self.assertEqual(
            dedent("""\
                class AClass(object):
                    def __init__(self):
                        an_attr = 10
                        self.attr = 10
            """),
            mod1.read(),
        )
        self.assertEqual(
            dedent("""\
                import mod1
                a_var = mod1.AClass()
                another_var = a_var.attr"""),
            mod2.read(),
        )

    def test_undoing_refactorings(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(dedent("""\
            def a_func():
                pass
            a_func()
        """))
        self._rename(mod1, len(mod1.read()) - 5, "new_func")
        self.project.history.undo()
        self.assertEqual(
            dedent("""\
                def a_func():
                    pass
                a_func()
            """),
            mod1.read(),
        )

    def test_undoing_renaming_modules(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(dedent("""\
            def a_func():
                pass
        """))
        mod2 = testutils.create_module(self.project, "mod2")
        mod2.write("from mod1 import a_func\n")
        self._rename(mod2, 6, "newmod")
        self.project.history.undo()
        self.assertEqual("mod1.py", mod1.path)
        self.assertEqual("from mod1 import a_func\n", mod2.read())

    def test_rename_in_module_renaming_one_letter_names_for_expressions(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write("a = 10\nprint(1+a)\n")
        pymod = self.project.get_module("mod1")
        old_pyname = pymod["a"]
        finder = rope.refactor.occurrences.create_finder(self.project, "a", old_pyname)
        refactored = rename.rename_in_module(
            finder, "new_var", pymodule=pymod, replace_primary=True
        )
        self.assertEqual(
            dedent("""\
                new_var = 10
                print(1+new_var)
            """),
            refactored,
        )

    def test_renaming_for_loop_variable(self):
        code = dedent("""\
            for var in range(10):
                print(var)
        """)
        refactored = self._local_rename(code, code.find("var") + 1, "new_var")
        self.assertEqual(
            dedent("""\
                for new_var in range(10):
                    print(new_var)
            """),
            refactored,
        )

    def test_renaming_async_for_loop_variable(self):
        code = dedent("""\
            async def func():
                async for var in range(10):
                    print(var)
        """)
        refactored = self._local_rename(code, code.find("var") + 1, "new_var")
        self.assertEqual(
            dedent("""\
                async def func():
                    async for new_var in range(10):
                        print(new_var)
            """),
            refactored,
        )

    def test_renaming_async_with_context_manager(self):
        code = dedent("""\
            def a_cm(): pass
            async def a_func():
                async with a_cm() as x: pass""")
        refactored = self._local_rename(code, code.find("a_cm") + 1, "another_cm")
        expected = dedent("""\
            def another_cm(): pass
            async def a_func():
                async with another_cm() as x: pass""")
        self.assertEqual(refactored, expected)

    def test_renaming_async_with_as_variable(self):
        code = dedent("""\
            async def func():
                async with a_func() as var:
                    print(var)
        """)
        refactored = self._local_rename(code, code.find("var") + 1, "new_var")
        self.assertEqual(
            dedent("""\
                async def func():
                    async with a_func() as new_var:
                        print(new_var)
            """),
            refactored,
        )

    def test_renaming_parameters(self):
        code = dedent("""\
            def a_func(param):
                print(param)
            a_func(param=hey)
        """)
        refactored = self._local_rename(code, code.find("param") + 1, "new_param")
        self.assertEqual(
            dedent("""\
                def a_func(new_param):
                    print(new_param)
                a_func(new_param=hey)
            """),
            refactored,
        )

    def test_renaming_assigned_parameters(self):
        code = dedent("""\
            def f(p):
                p = p + 1
                return p
            f(p=1)
        """)
        refactored = self._local_rename(code, code.find("p"), "arg")
        self.assertEqual(
            dedent("""\
                def f(arg):
                    arg = arg + 1
                    return arg
                f(arg=1)
            """),
            refactored,
        )

    def test_renaming_parameters_not_renaming_others(self):
        code = dedent("""\
            def a_func(param):
                print(param)
            param=10
            a_func(param)
        """)
        refactored = self._local_rename(code, code.find("param") + 1, "new_param")
        self.assertEqual(
            dedent("""\
                def a_func(new_param):
                    print(new_param)
                param=10
                a_func(param)
            """),
            refactored,
        )

    def test_renaming_parameters_not_renaming_others2(self):
        code = dedent("""\
            def a_func(param):
                print(param)
            param=10
            a_func(param=param)""")
        refactored = self._local_rename(code, code.find("param") + 1, "new_param")
        self.assertEqual(
            dedent("""\
                def a_func(new_param):
                    print(new_param)
                param=10
                a_func(new_param=param)"""),
            refactored,
        )

    def test_renaming_parameters_with_multiple_params(self):
        code = dedent("""\
            def a_func(param1, param2):
                print(param1)
            a_func(param1=1, param2=2)
        """)
        refactored = self._local_rename(code, code.find("param1") + 1, "new_param")
        self.assertEqual(
            dedent("""\
                def a_func(new_param, param2):
                    print(new_param)
                a_func(new_param=1, param2=2)
            """),
            refactored,
        )

    def test_renaming_parameters_with_multiple_params2(self):
        code = dedent("""\
            def a_func(param1, param2):
                print(param1)
            a_func(param1=1, param2=2)
        """)
        refactored = self._local_rename(code, code.rfind("param2") + 1, "new_param")
        self.assertEqual(
            dedent("""\
                def a_func(param1, new_param):
                    print(param1)
                a_func(param1=1, new_param=2)
            """),
            refactored,
        )

    def test_renaming_parameters_on_calls(self):
        code = dedent("""\
            def a_func(param):
                print(param)
            a_func(param = hey)
        """)
        refactored = self._local_rename(code, code.rfind("param") + 1, "new_param")
        self.assertEqual(
            dedent("""\
                def a_func(new_param):
                    print(new_param)
                a_func(new_param = hey)
            """),
            refactored,
        )

    def test_renaming_parameters_spaces_before_call(self):
        code = dedent("""\
            def a_func(param):
                print(param)
            a_func  (param=hey)
        """)
        refactored = self._local_rename(code, code.rfind("param") + 1, "new_param")
        self.assertEqual(
            dedent("""\
                def a_func(new_param):
                    print(new_param)
                a_func  (new_param=hey)
            """),
            refactored,
        )

    def test_renaming_parameter_like_objects_after_keywords(self):
        code = dedent("""\
            def a_func(param):
                print(param)
            dict(param=hey)
        """)
        refactored = self._local_rename(code, code.find("param") + 1, "new_param")
        self.assertEqual(
            dedent("""\
                def a_func(new_param):
                    print(new_param)
                dict(param=hey)
            """),
            refactored,
        )

    def test_renaming_variables_in_init_dot_pys(self):
        pkg = testutils.create_package(self.project, "pkg")
        init_dot_py = pkg.get_child("__init__.py")
        init_dot_py.write("a_var = 10\n")
        mod = testutils.create_module(self.project, "mod")
        mod.write("import pkg\nprint(pkg.a_var)\n")
        self._rename(mod, mod.read().index("a_var") + 1, "new_var")
        self.assertEqual("new_var = 10\n", init_dot_py.read())
        self.assertEqual("import pkg\nprint(pkg.new_var)\n", mod.read())

    def test_renaming_variables_in_init_dot_pys2(self):
        pkg = testutils.create_package(self.project, "pkg")
        init_dot_py = pkg.get_child("__init__.py")
        init_dot_py.write("a_var = 10\n")
        mod = testutils.create_module(self.project, "mod")
        mod.write("import pkg\nprint(pkg.a_var)\n")
        self._rename(init_dot_py, init_dot_py.read().index("a_var") + 1, "new_var")
        self.assertEqual("new_var = 10\n", init_dot_py.read())
        self.assertEqual("import pkg\nprint(pkg.new_var)\n", mod.read())

    def test_renaming_variables_in_init_dot_pys3(self):
        pkg = testutils.create_package(self.project, "pkg")
        init_dot_py = pkg.get_child("__init__.py")
        init_dot_py.write("a_var = 10\n")
        mod = testutils.create_module(self.project, "mod")
        mod.write("import pkg\nprint(pkg.a_var)\n")
        self._rename(mod, mod.read().index("a_var") + 1, "new_var")
        self.assertEqual("new_var = 10\n", init_dot_py.read())
        self.assertEqual("import pkg\nprint(pkg.new_var)\n", mod.read())

    def test_renaming_resources_using_rename_module_refactoring(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod2 = testutils.create_module(self.project, "mod2")
        mod1.write("a_var = 1")
        mod2.write("import mod1\nmy_var = mod1.a_var\n")
        renamer = rename.Rename(self.project, mod1)
        renamer.get_changes("newmod").do()
        self.assertEqual("import newmod\nmy_var = newmod.a_var\n", mod2.read())

    def test_renam_resources_using_rename_module_refactor_for_packages(self):
        mod1 = testutils.create_module(self.project, "mod1")
        pkg = testutils.create_package(self.project, "pkg")
        mod1.write("import pkg\nmy_pkg = pkg")
        renamer = rename.Rename(self.project, pkg)
        renamer.get_changes("newpkg").do()
        self.assertEqual("import newpkg\nmy_pkg = newpkg", mod1.read())

    def test_renam_resources_use_rename_module_refactor_for_init_dot_py(self):
        mod1 = testutils.create_module(self.project, "mod1")
        pkg = testutils.create_package(self.project, "pkg")
        mod1.write("import pkg\nmy_pkg = pkg")
        renamer = rename.Rename(self.project, pkg.get_child("__init__.py"))
        renamer.get_changes("newpkg").do()
        self.assertEqual("import newpkg\nmy_pkg = newpkg", mod1.read())

    def test_renaming_global_variables(self):
        code = dedent("""\
            a_var = 1
            def a_func():
                global a_var
                var = a_var
        """)
        refactored = self._local_rename(code, code.index("a_var"), "new_var")
        self.assertEqual(
            dedent("""\
                new_var = 1
                def a_func():
                    global new_var
                    var = new_var
            """),
            refactored,
        )

    def test_renaming_global_variables2(self):
        code = dedent("""\
            a_var = 1
            def a_func():
                global a_var
                var = a_var
        """)
        refactored = self._local_rename(code, code.rindex("a_var"), "new_var")
        self.assertEqual(
            dedent("""\
                new_var = 1
                def a_func():
                    global new_var
                    var = new_var
            """),
            refactored,
        )

    _nonlocal_code = dedent("""\
        var_x = "global"
        def outer():
            def inner1():
                nonlocal var_x
                var_x = 1
            def inner2():
                nonlocal var_x
                var_x = 2
            def inner3():
                print(var_x)
            def inner4():
                var_x = 4
            var_x = None
            return var_x
    """)

    _nonlocal_expected = dedent("""\
        var_x = "global"
        def outer():
            def inner1():
                nonlocal new_var
                new_var = 1
            def inner2():
                nonlocal new_var
                new_var = 2
            def inner3():
                print(new_var)
            def inner4():
                var_x = 4
            new_var = None
            return new_var
    """)

    def test_renaming_nonlocal_variables(self):
        code = self._nonlocal_code
        refactored = self._local_rename(code, code.index("var_x", code.index("nonlocal")), "new_var")
        self.assertEqual(self._nonlocal_expected, refactored)

    def test_renaming_nonlocal_variables_from_enclosing_function(self):
        code = self._nonlocal_code
        refactored = self._local_rename(code, code.index("var_x = None"), "new_var")
        self.assertEqual(self._nonlocal_expected, refactored)

    def test_renaming_nonlocal_variables_skips_class_bodies(self):
        code = dedent("""\
            def outer():
                var_x = None
                class C:
                    var_x = "class attribute"
                    def method(self):
                        nonlocal var_x
                        var_x = 1
                return var_x
        """)
        expected = dedent("""\
            def outer():
                new_var = None
                class C:
                    var_x = "class attribute"
                    def method(self):
                        nonlocal new_var
                        new_var = 1
                return new_var
        """)
        refactored = self._local_rename(code, code.index("var_x", code.index("nonlocal")), "new_var")
        self.assertEqual(expected, refactored)

    def test_renaming_nonlocal_variables_without_matching_enclosing_function(self):
        code = dedent("""\
            var_x = "global"
            def outer():
                def inner():
                    nonlocal var_x
                    var_x = 1
                    return var_x
                return inner
        """)
        expected = dedent("""\
            var_x = "global"
            def outer():
                def inner():
                    nonlocal new_var
                    new_var = 1
                    return new_var
                return inner
        """)
        refactored = self._local_rename(code, code.index("var_x", code.index("nonlocal")), "new_var")
        self.assertEqual(expected, refactored)

    def test_renaming_when_unsure(self):
        code = dedent("""\
            class C(object):
                def a_func(self):
                    pass
            def f(arg):
                arg.a_func()
        """)
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(code)
        self._rename(mod1, code.index("a_func"), "new_func", unsure=self._true)
        self.assertEqual(
            dedent("""\
                class C(object):
                    def new_func(self):
                        pass
                def f(arg):
                    arg.new_func()
            """),
            mod1.read(),
        )

    def _true(self, *args):
        return True

    def test_renaming_when_unsure_with_confirmation(self):
        def confirm(occurrence):
            return False

        code = dedent("""\
            class C(object):
                def a_func(self):
                    pass
            def f(arg):
                arg.a_func()
        """)
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(code)
        self._rename(mod1, code.index("a_func"), "new_func", unsure=confirm)
        self.assertEqual(
            dedent("""\
                class C(object):
                    def new_func(self):
                        pass
                def f(arg):
                    arg.a_func()
            """),
            mod1.read(),
        )

    def test_renaming_when_unsure_not_renaming_knowns(self):
        code = dedent("""\
            class C1(object):
                def a_func(self):
                    pass
            class C2(object):
                def a_func(self):
                    pass
            c1 = C1()
            c1.a_func()
            c2 = C2()
            c2.a_func()
        """)
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(code)
        self._rename(mod1, code.index("a_func"), "new_func", unsure=self._true)
        self.assertEqual(
            dedent("""\
                class C1(object):
                    def new_func(self):
                        pass
                class C2(object):
                    def a_func(self):
                        pass
                c1 = C1()
                c1.new_func()
                c2 = C2()
                c2.a_func()
            """),
            mod1.read(),
        )

    def test_rename_updates_exports_used_by_star_import(self):
        source = testutils.create_module(self.project, "source")
        source.write(dedent("""\
            __all__ = ['old_name']
            old_name = 1
            label = "old_name"
        """))
        consumer = testutils.create_module(self.project, "consumer")
        consumer.write(dedent("""\
            from source import *
            print(old_name)
        """))

        self._rename(source, source.read().index("old_name ="), "new_name")

        self.assertEqual(
            dedent("""\
                __all__ = ['new_name']
                new_name = 1
                label = "old_name"
            """),
            source.read(),
        )
        self.assertEqual(
            dedent("""\
                from source import *
                print(new_name)
            """),
            consumer.read(),
        )

    def test_rename_updates_only_exports_of_the_same_binding(self):
        source = testutils.create_module(self.project, "source")
        source.write("def old_name(): pass\n")
        facade = testutils.create_module(self.project, "facade")
        facade.write(dedent("""\
            from source import old_name
            __all__ = ("café", "old_name")
        """))
        other = testutils.create_module(self.project, "other")
        original = dedent("""\
            old_name = 0
            __all__ = ["old_name"]
        """)
        other.write(original)

        self._rename(source, source.read().index("old_name"), "new_name")

        self.assertEqual(
            dedent("""\
                from source import new_name
                __all__ = ("café", "new_name")
            """),
            facade.read(),
        )
        self.assertEqual(original, other.read())

    def test_rename_updates_exports_of_names_from_outside_the_project(self):
        code = dedent("""\
            from os.path import join
            __all__ = ["join"]
            path = join("a", "b")
        """)
        refactored = self._local_rename(code, code.index("join"), "new_name")
        self.assertEqual(
            dedent("""\
                from os.path import join as new_name
                __all__ = ["new_name"]
                path = new_name("a", "b")
            """),
            refactored,
        )

    def test_rename_updates_exports_only_once_with_docs(self):
        code = dedent("""\
            old_name = 1
            __all__ = ["old_name"]
        """)
        refactored = self._local_rename(code, 0, "new_name", docs=True)
        self.assertEqual(code.replace("old_name", "new_name"), refactored)

    def test_renaming_in_strings_and_comments(self):
        code = dedent("""\
            a_var = 1
            # a_var
        """)
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(code)
        self._rename(mod1, code.index("a_var"), "new_var", docs=True)
        self.assertEqual(
            dedent("""\
                new_var = 1
                # new_var
            """),
            mod1.read(),
        )

    def test_not_renaming_in_strings_and_comments_where_not_visible(self):
        code = dedent("""\
            def f():
                a_var = 1
            # a_var
        """)
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(code)
        self._rename(mod1, code.index("a_var"), "new_var", docs=True)
        self.assertEqual(
            dedent("""\
                def f():
                    new_var = 1
                # a_var
            """),
            mod1.read(),
        )

    def test_not_renaming_all_text_occurrences_in_strings_and_comments(self):
        code = dedent("""\
            a_var = 1
            # a_vard _a_var
        """)
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(code)
        self._rename(mod1, code.index("a_var"), "new_var", docs=True)
        self.assertEqual(
            dedent("""\
                new_var = 1
                # a_vard _a_var
            """),
            mod1.read(),
        )

    def test_renaming_occurrences_in_overwritten_scopes(self):
        refactored = self._local_rename(
            dedent("""\
                a_var = 20
                def f():
                    print(a_var)
                def f():
                    print(a_var)
            """),
            2,
            "new_var",
        )
        self.assertEqual(
            dedent("""\
                new_var = 20
                def f():
                    print(new_var)
                def f():
                    print(new_var)
            """),
            refactored,
        )

    def test_renaming_occurrences_in_overwritten_scopes2(self):
        code = dedent("""\
            def f():
                a_var = 1
                print(a_var)
            def f():
                a_var = 1
                print(a_var)
        """)
        refactored = self._local_rename(code, code.index("a_var") + 1, "new_var")
        self.assertEqual(code.replace("a_var", "new_var", 2), refactored)

    def test_renaming_in_generalized_dict_unpacking(self):
        code = dedent("""\
            a_var = {**{'stuff': 'can'}, **{'stuff': 'crayon'}}

            if "stuff" in a_var:
                print("ya")
        """)
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(code)
        refactored = self._local_rename(code, code.index("a_var") + 1, "new_var")
        expected = dedent("""\
            new_var = {**{'stuff': 'can'}, **{'stuff': 'crayon'}}

            if "stuff" in new_var:
                print("ya")
        """)
        self.assertEqual(expected, refactored)

    def test_dos_line_ending_and_renaming(self):
        code = "\r\na = 1\r\n\r\nprint(2 + a + 2)\r\n"
        offset = code.replace("\r\n", "\n").rindex("a")
        refactored = self._local_rename(code, offset, "b")
        self.assertEqual(
            "\nb = 1\n\nprint(2 + b + 2)\n", refactored.replace("\r\n", "\n")
        )

    def test_multi_byte_strs_and_renaming(self):
        s = "{LATIN SMALL LETTER I WITH DIAERESIS}" * 4
        code = "# -*- coding: utf-8 -*-\n# " + s + "\na = 1\nprint(2 + a + 2)\n"
        refactored = self._local_rename(code, code.rindex("a"), "b")
        self.assertEqual(
            "# -*- coding: utf-8 -*-\n# " + s + "\nb = 1\nprint(2 + b + 2)\n",
            refactored,
        )

    def test_resources_parameter(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod2 = testutils.create_module(self.project, "mod2")
        mod1.write(dedent("""\
            def f():
                pass
        """))
        mod2.write(dedent("""\
            import mod1
            mod1.f()
        """))
        self._rename(mod1, mod1.read().rindex("f"), "g", resources=[mod1])
        self.assertEqual(
            dedent("""\
                def g():
                    pass
            """),
            mod1.read(),
        )
        self.assertEqual(
            dedent("""\
                import mod1
                mod1.f()
            """),
            mod2.read(),
        )

    def test_resources_parameter_not_changing_defining_module(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod2 = testutils.create_module(self.project, "mod2")
        mod1.write(dedent("""\
            def f():
                pass
        """))
        mod2.write(dedent("""\
            import mod1
            mod1.f()
        """))
        self._rename(mod1, mod1.read().rindex("f"), "g", resources=[mod2])
        self.assertEqual(
            dedent("""\
                def f():
                    pass
            """),
            mod1.read(),
        )
        self.assertEqual(
            dedent("""\
                import mod1
                mod1.g()
            """),
            mod2.read(),
        )

    # XXX: with variables should not leak
    def xxx_test_with_statement_variables_should_not_leak(self):
        code = dedent("""\
            f = 1
            with open("1.txt") as f:
                print(f)
        """)
        if sys.version_info < (2, 6, 0):
            code = "from __future__ import with_statement\n" + code
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(code)
        self._rename(mod1, code.rindex("f"), "file")
        expected = dedent("""\
            f = 1
            with open("1.txt") as file:
                print(file)
        """)
        self.assertEqual(expected, mod1.read())

    def test_rename_outside_list_comprehension(self):
        code = dedent("""\
            some_var = 1
            compr = [some_var for some_var in range(10)]
        """)
        offset = code.index("some_var")
        refactored = self._local_rename(code, offset, "new_var")
        expected = dedent("""\
            new_var = 1
            compr = [some_var for some_var in range(10)]
        """)
        self.assertEqual(refactored, expected)

    def test_renaming_modules_aliased_with_dots(self):
        pkg = testutils.create_package(self.project, "json")
        mod1 = testutils.create_module(self.project, "utils", pkg)

        mod2 = testutils.create_module(self.project, "mod2")
        mod2.write(dedent("""\
            import json.utils as stdlib_json_utils
        """))
        self._rename(pkg, None, "new_json")
        self.assertTrue(
            not mod1.exists() and self.project.find_module("new_json.utils") is not None
        )
        self.assertEqual("import new_json.utils as stdlib_json_utils\n", mod2.read())

    def test_renaming_modules_aliased_many_dots(self):
        pkg = testutils.create_package(self.project, "json")
        mod1 = testutils.create_module(self.project, "utils", pkg)

        mod2 = testutils.create_module(self.project, "mod2")
        mod2.write(dedent("""\
            import json.utils.a as stdlib_json_utils
        """))
        self._rename(pkg, None, "new_json")
        self.assertTrue(
            not mod1.exists() and self.project.find_module("new_json.utils") is not None
        )
        self.assertEqual("import new_json.utils.a as stdlib_json_utils\n", mod2.read())

    def test_rename_refuses_renaming_to_python_keyword(self):
        with self.assertRaises(
            exceptions.RefactoringError,
            msg="Invalid refactoring target name. 'class' is a Python keyword.",
        ):
            self._local_rename("a_var = 20\n", 2, "class")


class RenameNewTypeTest(RenameTestMixin, unittest.TestCase):
    def _rename_my_type(self, code, new_name="NewMyType", **kwds):
        return self._local_rename(code, code.index("MyType"), new_name, **kwds)

    def test_rename_typing_newtype_attribute_call(self):
        code = dedent("""\
            import typing
            MyType = typing.NewType('MyType', int)
            x = MyType(1)
        """)
        self.assertEqual(
            dedent("""\
                import typing
                NewMyType = typing.NewType('NewMyType', int)
                x = NewMyType(1)
            """),
            self._rename_my_type(code),
        )

    def test_rename_newtype_imported_by_name_with_double_quotes(self):
        code = dedent("""\
            from typing import NewType
            MyType = NewType("MyType", int)
        """)
        self.assertEqual(
            dedent("""\
                from typing import NewType
                NewMyType = NewType("NewMyType", int)
            """),
            self._rename_my_type(code),
        )

    def test_rename_newtype_imported_with_alias(self):
        code = dedent("""\
            from typing import NewType as NT
            MyType = NT('MyType', int)
        """)
        self.assertEqual(
            dedent("""\
                from typing import NewType as NT
                NewMyType = NT('NewMyType', int)
            """),
            self._rename_my_type(code),
        )

    def test_rename_newtype_from_a_usage_in_another_module(self):
        defs = testutils.create_module(self.project, "defs")
        defs.write(
            dedent("""\
                from typing import NewType
                MyType = NewType('MyType', int)
            """)
        )
        user = testutils.create_module(self.project, "user")
        user.write("from defs import MyType\nx = MyType(1)\n")
        self._rename(user, user.read().index("MyType"), "NewMyType")
        self.assertEqual(
            "from typing import NewType\nNewMyType = NewType('NewMyType', int)\n",
            defs.read(),
        )
        self.assertEqual("from defs import NewMyType\nx = NewMyType(1)\n", user.read())

    def test_rename_newtype_after_non_ascii_text_on_the_same_line(self):
        code = "from typing import NewType\ns = '\u00e9\u00e9'; MyType = NewType('MyType', int)\n"
        self.assertEqual(
            "from typing import NewType\n"
            "s = '\u00e9\u00e9'; NewMyType = NewType('NewMyType', int)\n",
            self._rename_my_type(code),
        )

    def test_rename_newtype_with_docs_enabled(self):
        code = dedent("""\
            from typing import NewType
            MyType = NewType('MyType', int)
        """)
        self.assertEqual(
            dedent("""\
                from typing import NewType
                NewMyType = NewType('NewMyType', int)
            """),
            self._rename_my_type(code, docs=True),
        )

    def test_unrelated_strings_are_not_renamed(self):
        code = dedent("""\
            from typing import NewType
            MyType = NewType('MyType', int)
            s = 'MyType'
            t = ['MyType']
        """)
        self.assertEqual(
            dedent("""\
                from typing import NewType
                NewMyType = NewType('NewMyType', int)
                s = 'MyType'
                t = ['MyType']
            """),
            self._rename_my_type(code),
        )

    def test_string_that_differs_from_the_name_is_not_renamed(self):
        code = dedent("""\
            from typing import NewType
            MyType = NewType('Other', int)
        """)
        self.assertEqual(
            dedent("""\
                from typing import NewType
                NewMyType = NewType('Other', int)
            """),
            self._rename_my_type(code),
        )

    def test_user_defined_function_named_newtype_is_not_touched(self):
        code = dedent("""\
            def NewType(name, tp):
                return tp
            MyType = NewType('MyType', int)
        """)
        self.assertEqual(
            dedent("""\
                def NewType(name, tp):
                    return tp
                NewMyType = NewType('MyType', int)
            """),
            self._rename_my_type(code),
        )

    def test_user_defined_class_named_newtype_is_not_touched(self):
        code = dedent("""\
            class NewType:
                def __init__(self, name, tp):
                    pass
            MyType = NewType('MyType', int)
        """)
        self.assertEqual(
            dedent("""\
                class NewType:
                    def __init__(self, name, tp):
                        pass
                NewMyType = NewType('MyType', int)
            """),
            self._rename_my_type(code),
        )

    def test_rename_newtype_through_an_aliased_typing_module(self):
        code = dedent("""\
            import typing as t
            MyType = t.NewType('MyType', int)
        """)
        self.assertEqual(
            dedent("""\
                import typing as t
                NewMyType = t.NewType('NewMyType', int)
            """),
            self._rename_my_type(code),
        )

    def _create_local_typing(self, as_package=False):
        local_newtype = "def NewType(name, tp):\n    return tp\n"
        if as_package:
            package = testutils.create_package(self.project, "typing")
            package.get_child("__init__.py").write(local_newtype)
        else:
            testutils.create_module(self.project, "typing").write(local_newtype)

    def test_project_local_typing_module_is_not_the_standard_library(self):
        self._create_local_typing()
        code = dedent("""\
            from typing import NewType
            MyType = NewType("MyType", int)
        """)
        self.assertEqual(
            dedent("""\
                from typing import NewType
                NewMyType = NewType("MyType", int)
            """),
            self._rename_my_type(code),
        )

    def test_project_local_typing_module_used_through_attribute_access(self):
        self._create_local_typing()
        code = dedent("""\
            import typing
            MyType = typing.NewType('MyType', int)
        """)
        self.assertEqual(
            dedent("""\
                import typing
                NewMyType = typing.NewType('MyType', int)
            """),
            self._rename_my_type(code),
        )

    def test_project_local_typing_module_imported_with_alias(self):
        self._create_local_typing()
        code = dedent("""\
            from typing import NewType as NT
            MyType = NT('MyType', int)
        """)
        self.assertEqual(
            dedent("""\
                from typing import NewType as NT
                NewMyType = NT('MyType', int)
            """),
            self._rename_my_type(code),
        )

    def test_project_local_typing_package_is_not_the_standard_library(self):
        self._create_local_typing(as_package=True)
        code = dedent("""\
            from typing import NewType
            MyType = NewType('MyType', int)
        """)
        self.assertEqual(
            dedent("""\
                from typing import NewType
                NewMyType = NewType('MyType', int)
            """),
            self._rename_my_type(code),
        )

    def test_renaming_something_else_leaves_the_newtype_string_alone(self):
        code = dedent("""\
            from typing import NewType
            MyType = NewType('MyType', int)
            other = 1
        """)
        self.assertEqual(
            dedent("""\
                from typing import NewType
                MyType = NewType('MyType', int)
                renamed = 1
            """),
            self._local_rename(code, code.index("other"), "renamed"),
        )

    def test_rename_annotated_newtype(self):
        code = dedent("""\
            from typing import NewType
            MyType: type = NewType('MyType', int)
        """)
        self.assertEqual(
            dedent("""\
                from typing import NewType
                NewMyType: type = NewType('NewMyType', int)
            """),
            self._rename_my_type(code),
        )

    def test_rename_newtype_with_keyword_supertype(self):
        code = dedent("""\
            from typing import NewType
            MyType = NewType('MyType', tp=int)
        """)
        self.assertEqual(
            dedent("""\
                from typing import NewType
                NewMyType = NewType('NewMyType', tp=int)
            """),
            self._rename_my_type(code),
        )

    def test_rename_newtype_from_typing_extensions(self):
        external_project = testutils.sample_project(
            foldername="external_newtype_project"
        )
        self.addCleanup(testutils.remove_project, external_project)
        external = testutils.create_module(external_project, "typing_extensions")
        external.write("class NewType:\n    def __init__(self, name, tp):\n        pass\n")
        self.project.prefs.add("python_path", external_project.address)
        code = dedent("""\
            from typing_extensions import NewType
            MyType = NewType('MyType', int)
        """)
        self.assertEqual(
            dedent("""\
                from typing_extensions import NewType
                NewMyType = NewType('NewMyType', int)
            """),
            self._rename_my_type(code),
        )

    def test_rename_newtype_reexported_under_another_name(self):
        compat = testutils.create_module(self.project, "compat")
        compat.write("from typing import NewType as NT\n")
        code = dedent("""\
            from compat import NT
            MyType = NT('MyType', int)
        """)
        self.assertEqual(
            dedent("""\
                from compat import NT
                NewMyType = NT('NewMyType', int)
            """),
            self._rename_my_type(code),
        )


class RenameRefactoringWithSuperclassTest(RenameTestMixin, unittest.TestCase):
    ORIGINAL_CODE = dedent("""\
        class Parent:
            def a_method(self):
                pass

        class Child(Parent):
            def a_method(self, strg):
                return super(Child, self).a_method(strg, *args, **kwargs)
    """)
    BOTH_RENAMED = dedent("""\
        class Parent:
            def new_method(self):
                pass

        class Child(Parent):
            def new_method(self, strg):
                return super(Child, self).new_method(strg, *args, **kwargs)
    """)

    PARENT_RENAMED = dedent("""\
        class Parent:
            def new_method(self):
                pass

        class Child(Parent):
            def a_method(self, strg):
                return super(Child, self).new_method(strg, *args, **kwargs)
    """)

    CHILD_RENAMED = dedent("""\
        class Parent:
            def a_method(self):
                pass

        class Child(Parent):
            def new_method(self, strg):
                return super(Child, self).a_method(strg, *args, **kwargs)
    """)

    FROM_PARENT = "a_method(self)"  # from Parent.a_method
    FROM_CHILD = "a_method(self, strg"  # from Child.a_method
    FROM_CALLER = "a_method(strg, *args"  # from super() line

    def test_rename_with_superclass_in_hierarchy_from_parent(self):
        code = self.ORIGINAL_CODE
        offset = code.index(self.FROM_PARENT)
        refactored = self._local_rename(code, offset, "new_method", in_hierarchy=True)
        self.assertEqual(refactored, self.BOTH_RENAMED)

    def test_rename_with_superclass_not_in_hierarchy_from_parent(self):
        code = self.ORIGINAL_CODE
        offset = code.index(self.FROM_PARENT)
        refactored = self._local_rename(code, offset, "new_method", in_hierarchy=False)
        self.assertEqual(refactored, self.PARENT_RENAMED)

    def test_rename_with_superclass_in_hierarchy_from_child(self):
        code = self.ORIGINAL_CODE
        offset = code.index(self.FROM_CHILD)
        refactored = self._local_rename(code, offset, "new_method", in_hierarchy=True)
        self.assertEqual(refactored, self.BOTH_RENAMED)

    def test_rename_with_superclass_not_in_hierarchy_from_child(self):
        code = self.ORIGINAL_CODE
        offset = code.index(self.FROM_CHILD)
        refactored = self._local_rename(code, offset, "new_method", in_hierarchy=False)
        self.assertEqual(refactored, self.CHILD_RENAMED)

    def test_rename_with_superclass_in_hierarchy_from_caller(self):
        code = self.ORIGINAL_CODE
        offset = code.index(self.FROM_CALLER)
        refactored = self._local_rename(code, offset, "new_method", in_hierarchy=True)
        self.assertEqual(refactored, self.BOTH_RENAMED)

    def test_rename_with_superclass_not_in_hierarchy_from_caller(self):
        code = self.ORIGINAL_CODE
        offset = code.index(self.FROM_CALLER)
        refactored = self._local_rename(code, offset, "new_method", in_hierarchy=False)
        self.assertEqual(refactored, self.PARENT_RENAMED)

    def test_renaming_methods_in_subclasses(self):
        mod = testutils.create_module(self.project, "mod1")
        mod.write(dedent("""\
            class A(object):
                def a_method(self):
                    pass
            class B(A):
                def a_method(self):
                    pass
        """))

        self._rename(
            mod, mod.read().rindex("a_method") + 1, "new_method", in_hierarchy=True
        )
        self.assertEqual(
            dedent("""\
                class A(object):
                    def new_method(self):
                        pass
                class B(A):
                    def new_method(self):
                        pass
            """),
            mod.read(),
        )

    def test_renaming_methods_in_sibling_classes(self):
        mod = testutils.create_module(self.project, "mod1")
        mod.write(dedent("""\
            class A(object):
                def a_method(self):
                    pass
            class B(A):
                def a_method(self):
                    pass
            class C(A):
                def a_method(self):
                    pass
        """))

        self._rename(
            mod, mod.read().rindex("a_method") + 1, "new_method", in_hierarchy=True
        )
        self.assertEqual(
            dedent("""\
                class A(object):
                    def new_method(self):
                        pass
                class B(A):
                    def new_method(self):
                        pass
                class C(A):
                    def new_method(self):
                        pass
            """),
            mod.read(),
        )

    def test_not_renaming_methods_in_hierarchies(self):
        mod = testutils.create_module(self.project, "mod1")
        mod.write(dedent("""\
            class A(object):
                def a_method(self):
                    pass
            class B(A):
                def a_method(self):
                    pass
        """))

        self._rename(
            mod, mod.read().rindex("a_method") + 1, "new_method", in_hierarchy=False
        )
        self.assertEqual(
            dedent("""\
                class A(object):
                    def a_method(self):
                        pass
                class B(A):
                    def new_method(self):
                        pass
            """),
            mod.read(),
        )


class ChangeOccurrencesTest(unittest.TestCase):
    def setUp(self):
        self.project = testutils.sample_project()
        self.mod = testutils.create_module(self.project, "mod")

    def tearDown(self):
        testutils.remove_project(self.project)
        super().tearDown()

    def test_simple_case(self):
        self.mod.write(dedent("""\
            a_var = 1
            print(a_var)
        """))
        changer = rename.ChangeOccurrences(
            self.project, self.mod, self.mod.read().index("a_var")
        )
        changer.get_changes("new_var").do()
        self.assertEqual(
            dedent("""\
                new_var = 1
                print(new_var)
            """),
            self.mod.read(),
        )

    def test_only_performing_inside_scopes(self):
        self.mod.write(dedent("""\
            a_var = 1
            new_var = 2
            def f():
                print(a_var)
        """))
        changer = rename.ChangeOccurrences(
            self.project, self.mod, self.mod.read().rindex("a_var")
        )
        changer.get_changes("new_var").do()
        self.assertEqual(
            dedent("""\
                a_var = 1
                new_var = 2
                def f():
                    print(new_var)
            """),
            self.mod.read(),
        )

    def test_only_performing_on_calls(self):
        self.mod.write(dedent("""\
            def f1():
                pass
            def f2():
                pass
            g = f1
            a = f1()
        """))
        changer = rename.ChangeOccurrences(
            self.project, self.mod, self.mod.read().rindex("f1")
        )
        changer.get_changes("f2", only_calls=True).do()
        self.assertEqual(
            dedent("""\
                def f1():
                    pass
                def f2():
                    pass
                g = f1
                a = f2()
            """),
            self.mod.read(),
        )

    def test_only_performing_on_reads(self):
        self.mod.write(dedent("""\
            a = 1
            b = 2
            print(a)
        """))
        changer = rename.ChangeOccurrences(
            self.project, self.mod, self.mod.read().rindex("a")
        )
        changer.get_changes("b", writes=False).do()
        self.assertEqual(
            dedent("""\
                a = 1
                b = 2
                print(b)
            """),
            self.mod.read(),
        )


class ImplicitInterfacesTest(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.project = testutils.sample_project(validate_objectdb=True)
        self.pycore = self.project.pycore
        self.mod1 = testutils.create_module(self.project, "mod1")
        self.mod2 = testutils.create_module(self.project, "mod2")

    def tearDown(self):
        testutils.remove_project(self.project)
        super().tearDown()

    def _rename(self, resource, offset, new_name, **kwds):
        changes = Rename(self.project, resource, offset).get_changes(new_name, **kwds)
        self.project.do(changes)

    def test_performing_rename_on_parameters(self):
        self.mod1.write("def f(arg):\n    arg.run()\n")
        self.mod2.write(dedent("""\
            import mod1


            class A(object):
                def run(self):
                    pass
            class B(object):
                def run(self):
                    pass
            mod1.f(A())
            mod1.f(B())
        """))
        self.pycore.analyze_module(self.mod2)
        self._rename(self.mod1, self.mod1.read().index("run"), "newrun")
        self.assertEqual("def f(arg):\n    arg.newrun()\n", self.mod1.read())
        self.assertEqual(
            dedent("""\
                import mod1


                class A(object):
                    def newrun(self):
                        pass
                class B(object):
                    def newrun(self):
                        pass
                mod1.f(A())
                mod1.f(B())
            """),
            self.mod2.read(),
        )


class RenameWithFormFeedTest(RenameTestMixin, unittest.TestCase):
    """`str.splitlines()` splits at more characters than Python does"""

    def setUp(self):
        super().setUp()
        self.mod = testutils.create_module(self.project, "mod")

    def _assert_renamed(self, code):
        self.mod.write(code)
        self._rename(self.mod, code.index("old"), "renamed")
        self.assertEqual(code.replace("old", "renamed"), self.mod.read())

    def test_form_feed(self):
        for code in [
            "\x0c\nold = 1\nprint(old)\n",
            "import os\n\x0c\nold = 1\n\x0c\n\x0c\nprint('é', old, old)\n",
            "x = 1\n\x0cold = 1\n\x0c\x0cprint(old)\n",
            "\x0c\ndef old():\n    pass\n\x0c\nold()\n",
            "class C:\n\x0c\n    def old(self):\n        pass\n\x0c\nC().old()\n",
            "\x0c\nold = 1\nprint(f'é{old}', f'{old=}')\n",
        ]:
            with self.subTest(code=code):
                self._assert_renamed(code)

    def test_line_separators_in_strings_and_comments(self):
        for char in "\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029":
            for code in [
                f"# a{char}b\nold = 1\nprint(old)\n",
                f"x = 'a{char}b'\nold = 1\nprint(old)\n",
                f"x = '''a{char}\n{char}b'''\nold = 1\nprint(old)\n",
            ]:
                with self.subTest(code=code):
                    self._assert_renamed(code)

    def test_form_feed_with_other_newlines(self):
        for newline in [b"\r\n", b"\r"]:
            with self.subTest(newline=newline):
                mod = testutils.create_module(self.project, f"mod{len(newline)}")
                code = b"x = 1\n\x0c\nold = 1\nprint(old)\n".replace(b"\n", newline)
                mod.pathlib.write_bytes(code)
                self._rename(mod, mod.read().index("old"), "renamed")
                self.assertEqual(code.replace(b"old", b"renamed"), mod.read_bytes())
