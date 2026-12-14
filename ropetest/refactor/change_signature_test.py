import unittest
from textwrap import dedent

import rope.base.exceptions
from rope.refactor import change_signature
from ropetest import testutils


class ChangeSignatureTest(unittest.TestCase):
    def test_removing_argument_preserves_parameter_annotations(self):
        code = dedent("""\
            def keep(value: tuple[str, int], unused: object, *, required: str, flag: bool = False) -> tuple:
                return value, required, flag
            positional = keep(("kept", 1), object(), required="first")
            keyword = keep(value=("kept", 2), unused=object(), required="second", flag=True)
        """)
        self.mod.write(code)
        signature = change_signature.ChangeSignature(
            self.project, self.mod, code.index("keep")
        )
        self.project.do(signature.get_changes([change_signature.ArgumentRemover(1)]))
        namespace = {}
        exec(self.mod.read(), namespace)
        self.assertEqual((("kept", 1), "first", False), namespace["positional"])
        self.assertEqual((("kept", 2), "second", True), namespace["keyword"])
        self.assertEqual(
            {"value": tuple[str, int], "required": str, "flag": bool, "return": tuple},
            namespace["keep"].__annotations__,
        )
        self.assertEqual({"flag": False}, namespace["keep"].__kwdefaults__)

    def test_removing_argument_preserves_keyword_evaluation_order(self):
        code = dedent("""\
            events = []
            def mark(value):
                events.append(value)
                return value
            def keep(unused, value, *, required):
                return value, required
            result = keep(unused=0, required=mark("required"), value=mark("value"))
        """)
        original = {}
        exec(code, original)
        self.assertEqual(["required", "value"], original["events"])
        self.mod.write(code)
        signature = change_signature.ChangeSignature(
            self.project, self.mod, code.index("keep")
        )
        self.project.do(signature.get_changes([change_signature.ArgumentRemover(0)]))
        namespace = {}
        exec(self.mod.read(), namespace)
        self.assertEqual(original["result"], namespace["result"])
        self.assertEqual(original["events"], namespace["events"])

    def test_removing_argument_preserves_ordinary_keyword_order(self):
        rewritten = self._assert_removal_preserves_execution(
            """\
            def keep(unused, value, other):
                return value, other
            result = keep(unused=0, other=mark("other"), value=mark("value"))
            """,
            [0],
            ["other", "value"],
            ("value", "other"),
        )
        self.assertIn('keep(other=mark("other"), value=mark("value"))', rewritten)

    def test_removing_keyword_only_argument_preserves_keyword_order(self):
        rewritten = self._assert_removal_preserves_execution(
            """\
            def keep(prefix, value, *, unused=None, required, **options):
                return prefix, value, required, options
            result = keep(mark("prefix"), extra=mark("extra"), unused=0,
                          required=mark("required"), value=mark("value"))
            """,
            [2],
            ["prefix", "extra", "required", "value"],
            ("prefix", "value", "required", {"extra": "extra"}),
        )
        self.assertIn(
            'keep(mark("prefix"), extra=mark("extra"), '
            'required=mark("required"), value=mark("value"))',
            rewritten,
        )

    def test_removing_argument_preserves_bound_receiver_order(self):
        rewritten = self._assert_removal_preserves_execution(
            """\
            class Owner:
                def keep(self, unused, value, *, required):
                    return value, required
            owner = Owner()
            def receiver():
                events.append("receiver")
                return owner
            result = receiver().keep(unused=0, required=mark("required"),
                                     value=mark("value"))
            """,
            [1],
            ["receiver", "required", "value"],
            ("value", "required"),
        )
        self.assertIn(
            'receiver().keep(required=mark("required"), value=mark("value"))',
            rewritten,
        )

    def test_removing_argument_preserves_unbound_receiver_order(self):
        rewritten = self._assert_removal_preserves_execution(
            """\
            class Owner:
                def keep(self, unused, value, *, required):
                    return value, required
            owner = Owner()
            def receiver():
                events.append("receiver")
                return owner
            result = Owner.keep(receiver(), unused=0, required=mark("required"),
                                value=mark("value"))
            """,
            [1],
            ["receiver", "required", "value"],
            ("value", "required"),
        )
        self.assertIn(
            'Owner.keep(receiver(), required=mark("required"), value=mark("value"))',
            rewritten,
        )

    def test_removing_argument_preserves_constructor_keyword_order(self):
        rewritten = self._assert_removal_preserves_execution(
            """\
            class Owner:
                def __init__(self, unused, value, *, required):
                    self.result = value, required
            result = Owner(unused=0, required=mark("required"),
                           value=mark("value")).result
            """,
            [1],
            ["required", "value"],
            ("value", "required"),
            name="__init__",
        )
        self.assertIn(
            'Owner(required=mark("required"), value=mark("value")).result',
            rewritten,
        )

    def test_removing_argument_preserves_static_method_keyword_order(self):
        rewritten = self._assert_removal_preserves_execution(
            """\
            class Owner:
                @staticmethod
                def keep(unused, value, *, required):
                    return value, required
            result = Owner.keep(unused=0, required=mark("required"),
                                value=mark("value"))
            """,
            [0],
            ["required", "value"],
            ("value", "required"),
        )
        self.assertIn(
            'Owner.keep(required=mark("required"), value=mark("value"))',
            rewritten,
        )

    def test_removing_argument_preserves_class_method_keyword_order(self):
        rewritten = self._assert_removal_preserves_execution(
            """\
            class Owner:
                @classmethod
                def keep(cls, unused, value, *, required):
                    return cls.__name__, value, required
            result = Owner.keep(unused=0, required=mark("required"),
                                value=mark("value"))
            """,
            [1],
            ["required", "value"],
            ("Owner", "value", "required"),
        )
        self.assertIn(
            'Owner.keep(required=mark("required"), value=mark("value"))',
            rewritten,
        )

    def test_successive_removals_preserve_surviving_keyword_order(self):
        rewritten = self._assert_removal_preserves_execution(
            """\
            def keep(first_unused, value, second_unused, *, required):
                return value, required
            result = keep(first_unused=0, required=mark("required"),
                          second_unused=0, value=mark("value"))
            """,
            [0, 1],
            ["required", "value"],
            ("value", "required"),
        )
        self.assertIn(
            'keep(required=mark("required"), value=mark("value"))', rewritten
        )

    def test_removing_argument_preserves_first_surviving_exception(self):
        self._assert_removal_preserves_execution(
            """\
            def fail():
                events.append("required")
                raise ValueError("stop")
            def keep(unused, value, *, required):
                return value, required
            try:
                keep(unused=0, required=fail(), value=mark("value"))
            except ValueError as error:
                result = str(error)
            """,
            [0],
            ["required"],
            "stop",
        )

    def test_removing_argument_preserves_starred_evaluation_order(self):
        rewritten = self._assert_removal_preserves_execution(
            """\
            def expand():
                events.append("star")
                return ("tail",)
            def keep(unused, value, *rest, required, **options):
                return value, rest, required, options
            result = keep(0, mark("value"), required=mark("required"),
                          extra=mark("extra"), *expand())
            """,
            [0],
            ["value", "star", "required", "extra"],
            ("value", ("tail",), "required", {"extra": "extra"}),
        )
        self.assertIn(
            'keep(mark("value"), required=mark("required"), '
            'extra=mark("extra"), *expand())',
            rewritten,
        )

    def test_removing_keyword_only_argument_keeps_variadic_bindings(self):
        code = dedent("""\
            def keep(value, *rest, unused=None, required, **options):
                return value, rest, required, options
            result = keep(1, 2, unused=3, required=4, extra=5)
        """)
        self.mod.write(code)
        signature = change_signature.ChangeSignature(
            self.project, self.mod, code.index("keep")
        )
        self.project.do(signature.get_changes([change_signature.ArgumentRemover(1)]))
        namespace = {}
        exec(self.mod.read(), namespace)
        self.assertEqual((1, (2,), 4, {"extra": 5}), namespace["result"])

    def test_removing_argument_retains_supported_parameter_annotations(self):
        code = dedent("""\
            def keep(value: tuple[str, int], unused: object, flag: bool = False) -> tuple[str, int]:
                return value
            result = keep(("kept", 1), object(), flag=True)
        """)
        self.mod.write(code)
        signature = change_signature.ChangeSignature(
            self.project, self.mod, code.index("keep")
        )
        self.project.do(signature.get_changes([change_signature.ArgumentRemover(1)]))
        namespace = {}
        exec(self.mod.read(), namespace)
        self.assertEqual(("kept", 1), namespace["result"])
        self.assertEqual(
            {"value": tuple[str, int], "flag": bool, "return": tuple[str, int]},
            namespace["keep"].__annotations__,
        )

    def test_removing_argument_retains_unicode_source_spans(self):
        code = dedent('''\
            def keep(café: str, unused: object, next: tuple[str, int]) -> str:
                return café
            result = keep("ação", object(), ("próximo", 1))
        ''')
        self.mod.write(code)
        signature = change_signature.ChangeSignature(self.project, self.mod, code.index("keep"))
        self.project.do(signature.get_changes([change_signature.ArgumentRemover(1)]))
        namespace = {}
        exec(self.mod.read(), namespace)
        self.assertEqual("ação", namespace["result"])
        self.assertEqual(
            {"café": str, "next": tuple[str, int], "return": str},
            namespace["keep"].__annotations__,
        )

    def test_removing_argument_retains_defaults_and_variadic_annotations(self):
        code = dedent('''\
            def keep(value: int = 1, unused: object = None, *rest: str, **options: int) -> tuple:
                return value, rest, options
            result = keep(7, None, "ação", count=2)
            defaults = keep()
        ''')
        self.mod.write(code)
        signature = change_signature.ChangeSignature(self.project, self.mod, code.index("keep"))
        self.project.do(signature.get_changes([change_signature.ArgumentRemover(1)]))
        namespace = {}
        exec(self.mod.read(), namespace)
        self.assertEqual((7, ("ação",), {"count": 2}), namespace["result"])
        self.assertEqual((1, (), {}), namespace["defaults"])
        self.assertEqual(
            {"value": int, "rest": str, "options": int, "return": tuple},
            namespace["keep"].__annotations__,
        )

    def setUp(self):
        super().setUp()
        self.project = testutils.sample_project()
        self.pycore = self.project.pycore
        self.mod = testutils.create_module(self.project, "mod")

    def tearDown(self):
        testutils.remove_project(self.project)
        super().tearDown()

    def _assert_removal_preserves_execution(
        self, code, indexes, expected_events, expected_result, *, name="keep"
    ):
        code = dedent("""\
            events = []
            def mark(value):
                events.append(value)
                return value
        """) + dedent(code)
        original = {}
        exec(code, original)
        self.assertEqual(expected_events, original["events"])
        self.assertEqual(expected_result, original["result"])
        self.mod.write(code)
        signature = change_signature.ChangeSignature(
            self.project, self.mod, code.index(name)
        )
        self.project.do(
            signature.get_changes(
                [change_signature.ArgumentRemover(index) for index in indexes]
            )
        )
        namespace = {}
        exec(self.mod.read(), namespace)
        self.assertEqual(original["result"], namespace["result"])
        self.assertEqual(original["events"], namespace["events"])
        return self.mod.read()

    def test_normalizing_parameters_for_trivial_case(self):
        code = dedent("""\
            def a_func():
                pass
            a_func()""")
        self.mod.write(code)
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentNormalizer()]))
        self.assertEqual(code, self.mod.read())

    def test_normalizing_parameters_for_trivial_case2(self):
        code = dedent("""\
            def a_func(param):
                pass
            a_func(2)""")
        self.mod.write(code)
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentNormalizer()]))
        self.assertEqual(code, self.mod.read())

    def test_normalizing_parameters_for_unneeded_keyword(self):
        self.mod.write(dedent("""\
            def a_func(param):
                pass
            a_func(param=1)"""))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentNormalizer()]))
        self.assertEqual(
            dedent("""\
                def a_func(param):
                    pass
                a_func(1)"""),
            self.mod.read(),
        )

    def test_normalizing_parameters_for_unneeded_keyword_for_methods(self):
        code = dedent("""\
            class A(object):
                def a_func(self, param):
                    pass
            a_var = A()
            a_var.a_func(param=1)
        """)
        self.mod.write(code)
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentNormalizer()]))
        expected = dedent("""\
            class A(object):
                def a_func(self, param):
                    pass
            a_var = A()
            a_var.a_func(1)
        """)
        self.assertEqual(expected, self.mod.read())

    def test_normalizing_parameters_for_unsorted_keyword(self):
        self.mod.write(dedent("""\
            def a_func(p1, p2):
                pass
            a_func(p2=2, p1=1)"""))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentNormalizer()]))
        self.assertEqual(
            dedent("""\
                def a_func(p1, p2):
                    pass
                a_func(1, 2)"""),
            self.mod.read(),
        )

    def test_removing_argument_preserves_non_ascii_defaults(self):
        self.mod.write(dedent("""\
            def a_func(unused, label="café", value=7):
                pass
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentRemover(0)]))
        self.assertEqual(
            dedent("""\
                def a_func(label="café", value=7):
                    pass
            """),
            self.mod.read(),
        )

    def test_normalizing_call_preserves_non_ascii_arguments(self):
        self.mod.write(dedent("""\
            def a_func(label, value):
                pass
            a_func("中文", value=7)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentNormalizer()]))
        self.assertEqual(
            dedent("""\
                def a_func(label, value):
                    pass
                a_func("中文", 7)
            """),
            self.mod.read(),
        )

    def test_raising_exceptions_for_non_functions(self):
        self.mod.write("a_var = 10")
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            change_signature.ChangeSignature(
                self.project, self.mod, self.mod.read().index("a_var") + 1
            )

    def test_normalizing_parameters_for_args_parameter(self):
        self.mod.write(dedent("""\
            def a_func(*arg):
                pass
            a_func(1, 2)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentNormalizer()]))
        self.assertEqual(
            dedent("""\
                def a_func(*arg):
                    pass
                a_func(1, 2)
            """),
            self.mod.read(),
        )

    def test_normalizing_parameters_for_args_parameter_and_keywords(self):
        self.mod.write(dedent("""\
            def a_func(param, *args):
                pass
            a_func(*[1, 2, 3])
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentNormalizer()]))
        self.assertEqual(
            dedent("""\
                def a_func(param, *args):
                    pass
                a_func(*[1, 2, 3])
            """),
            self.mod.read(),
        )

    def test_normalizing_functions_from_other_modules(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(dedent("""\
            def a_func(param):
                pass
        """))
        self.mod.write(dedent("""\
            import mod1
            mod1.a_func(param=1)
        """))
        signature = change_signature.ChangeSignature(
            self.project, mod1, mod1.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentNormalizer()]))
        self.assertEqual(
            dedent("""\
                import mod1
                mod1.a_func(1)
            """),
            self.mod.read(),
        )

    def test_normalizing_parameters_for_keyword_parameters(self):
        self.mod.write(dedent("""\
            def a_func(p1, **kwds):
                pass
            a_func(p2=2, p1=1)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentNormalizer()]))
        self.assertEqual(
            dedent("""\
                def a_func(p1, **kwds):
                    pass
                a_func(1, p2=2)
            """),
            self.mod.read(),
        )

    def test_removing_arguments(self):
        self.mod.write(dedent("""\
            def a_func(p1):
                pass
            a_func(1)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentRemover(0)]))
        self.assertEqual(
            dedent("""\
                def a_func():
                    pass
                a_func()
            """),
            self.mod.read(),
        )

    def test_removing_arguments_with_multiple_args(self):
        self.mod.write(dedent("""\
            def a_func(p1, p2):
                pass
            a_func(1, 2)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentRemover(0)]))
        self.assertEqual(
            dedent("""\
                def a_func(p2):
                    pass
                a_func(2)
            """),
            self.mod.read(),
        )

    def test_removing_arguments_passed_as_keywords(self):
        self.mod.write(dedent("""\
            def a_func(p1):
                pass
            a_func(p1=1)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentRemover(0)]))
        self.assertEqual(
            dedent("""\
                def a_func():
                    pass
                a_func()
            """),
            self.mod.read(),
        )

    def test_removing_arguments_with_defaults(self):
        self.mod.write(dedent("""\
            def a_func(p1=1):
                pass
            a_func(1)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentRemover(0)]))
        self.assertEqual(
            dedent("""\
                def a_func():
                    pass
                a_func()
            """),
            self.mod.read(),
        )

    def test_removing_arguments_star_args(self):
        self.mod.write(dedent("""\
            def a_func(p1, *args):
                pass
            a_func(1)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentRemover(1)]))
        self.assertEqual(
            dedent("""\
                def a_func(p1):
                    pass
                a_func(1)
            """),
            self.mod.read(),
        )

    def test_removing_keyword_arg(self):
        self.mod.write(dedent("""\
            def a_func(p1, **kwds):
                pass
            a_func(1)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentRemover(1)]))
        self.assertEqual(
            dedent("""\
                def a_func(p1):
                    pass
                a_func(1)
            """),
            self.mod.read(),
        )

    def test_removing_keyword_arg2(self):
        self.mod.write(dedent("""\
            def a_func(p1, *args, **kwds):
                pass
            a_func(1)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentRemover(2)]))
        self.assertEqual(
            dedent("""\
                def a_func(p1, *args):
                    pass
                a_func(1)
            """),
            self.mod.read(),
        )

    # XXX: What to do here for star args?
    @unittest.skip("How to deal with start args?")
    def xxx_test_removing_arguments_star_args2(self):
        self.mod.write(dedent("""\
            def a_func(p1, *args):
                pass
            a_func(2, 3, p1=1)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentRemover(1)]))
        self.assertEqual(
            dedent("""\
                def a_func(p1):
                    pass
                a_func(p1=1)
            """),
            self.mod.read(),
        )

    # XXX: What to do here for star args?
    def xxx_test_removing_arguments_star_args3(self):
        self.mod.write(dedent("""\
            def a_func(p1, *args):
                pass
            a_func(*[1, 2, 3])
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentRemover(1)]))
        self.assertEqual(
            dedent("""\
                def a_func(p1):
                    pass
                a_func(*[1, 2, 3])
            """),
            self.mod.read(),
        )

    def test_adding_arguments_for_normal_args_changing_definition(self):
        self.mod.write(dedent("""\
            def a_func():
                pass
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(
            signature.get_changes([change_signature.ArgumentAdder(0, "p1")])
        )
        self.assertEqual(
            dedent("""\
                def a_func(p1):
                    pass
            """),
            self.mod.read(),
        )

    def test_adding_arguments_for_normal_args_with_defaults(self):
        self.mod.write(dedent("""\
            def a_func():
                pass
            a_func()
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        adder = change_signature.ArgumentAdder(0, "p1", "None")
        self.project.do(signature.get_changes([adder]))
        self.assertEqual(
            dedent("""\
                def a_func(p1=None):
                    pass
                a_func()
            """),
            self.mod.read(),
        )

    def test_adding_arguments_for_normal_args_changing_calls(self):
        self.mod.write(dedent("""\
            def a_func():
                pass
            a_func()
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        adder = change_signature.ArgumentAdder(0, "p1", "None", "1")
        self.project.do(signature.get_changes([adder]))
        self.assertEqual(
            dedent("""\
                def a_func(p1=None):
                    pass
                a_func(1)
            """),
            self.mod.read(),
        )

    def test_adding_arguments_for_norm_args_chang_calls_with_kwords(self):
        self.mod.write(dedent("""\
            def a_func(p1=0):
                pass
            a_func()
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        adder = change_signature.ArgumentAdder(1, "p2", "0", "1")
        self.project.do(signature.get_changes([adder]))
        self.assertEqual(
            dedent("""\
                def a_func(p1=0, p2=0):
                    pass
                a_func(p2=1)
            """),
            self.mod.read(),
        )

    def test_adding_arguments_for_norm_args_chang_calls_with_no_value(self):
        self.mod.write(dedent("""\
            def a_func(p2=0):
                pass
            a_func(1)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        adder = change_signature.ArgumentAdder(0, "p1", "0", None)
        self.project.do(signature.get_changes([adder]))
        self.assertEqual(
            dedent("""\
                def a_func(p1=0, p2=0):
                    pass
                a_func(p2=1)
            """),
            self.mod.read(),
        )

    def test_adding_duplicate_parameter_and_raising_exceptions(self):
        self.mod.write(dedent("""\
            def a_func(p1):
                pass
        """))
        with self.assertRaises(rope.base.exceptions.RefactoringError):
            signature = change_signature.ChangeSignature(
                self.project, self.mod, self.mod.read().index("a_func") + 1
            )
            self.project.do(
                signature.get_changes([change_signature.ArgumentAdder(1, "p1")])
            )

    def test_inlining_default_arguments(self):
        self.mod.write(dedent("""\
            def a_func(p1=0):
                pass
            a_func()
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(
            signature.get_changes([change_signature.ArgumentDefaultInliner(0)])
        )
        self.assertEqual(
            dedent("""\
                def a_func(p1=0):
                    pass
                a_func(0)
            """),
            self.mod.read(),
        )

    def test_inlining_default_arguments2(self):
        self.mod.write(dedent("""\
            def a_func(p1=0):
                pass
            a_func(1)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(
            signature.get_changes([change_signature.ArgumentDefaultInliner(0)])
        )
        self.assertEqual(
            dedent("""\
                def a_func(p1=0):
                    pass
                a_func(1)
            """),
            self.mod.read(),
        )

    def test_preserving_args_and_keywords_order(self):
        self.mod.write(dedent("""\
            def a_func(*args, **kwds):
                pass
            a_func(3, 1, 2, a=1, c=3, b=2)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentNormalizer()]))
        self.assertEqual(
            dedent("""\
                def a_func(*args, **kwds):
                    pass
                a_func(3, 1, 2, a=1, c=3, b=2)
            """),
            self.mod.read(),
        )

    def test_change_order_for_only_one_parameter(self):
        self.mod.write(dedent("""\
            def a_func(p1):
                pass
            a_func(1)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(
            signature.get_changes([change_signature.ArgumentReorderer([0])])
        )
        self.assertEqual(
            dedent("""\
                def a_func(p1):
                    pass
                a_func(1)
            """),
            self.mod.read(),
        )

    def test_change_order_for_two_parameter(self):
        self.mod.write(dedent("""\
            def a_func(p1, p2):
                pass
            a_func(1, 2)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(
            signature.get_changes([change_signature.ArgumentReorderer([1, 0])])
        )
        self.assertEqual(
            dedent("""\
                def a_func(p2, p1):
                    pass
                a_func(2, 1)
            """),
            self.mod.read(),
        )

    def test_reordering_multi_line_function_headers(self):
        self.mod.write(dedent("""\
            def a_func(p1,
                p2):
                pass
            a_func(1, 2)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(
            signature.get_changes([change_signature.ArgumentReorderer([1, 0])])
        )
        self.assertEqual(
            dedent("""\
                def a_func(p2, p1):
                    pass
                a_func(2, 1)
            """),
            self.mod.read(),
        )

    def test_changing_order_with_static_params(self):
        self.mod.write(dedent("""\
            def a_func(p1, p2=0, p3=0):
                pass
            a_func(1, 2)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(
            signature.get_changes([change_signature.ArgumentReorderer([0, 2, 1])])
        )
        self.assertEqual(
            dedent("""\
                def a_func(p1, p3=0, p2=0):
                    pass
                a_func(1, p2=2)
            """),
            self.mod.read(),
        )

    def test_doing_multiple_changes(self):
        changers = []
        self.mod.write(dedent("""\
            def a_func(p1):
                pass
            a_func(1)
        """))
        changers.append(change_signature.ArgumentRemover(0))
        changers.append(change_signature.ArgumentAdder(0, "p2", None, None))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        signature.get_changes(changers).do()
        self.assertEqual(
            dedent("""\
                def a_func(p2):
                    pass
                a_func()
            """),
            self.mod.read(),
        )

    def test_doing_multiple_changes2(self):
        changers = []
        self.mod.write(dedent("""\
            def a_func(p1, p2):
                pass
            a_func(p2=2)
        """))
        changers.append(change_signature.ArgumentAdder(2, "p3", None, "3"))
        changers.append(change_signature.ArgumentReorderer([1, 0, 2]))
        changers.append(change_signature.ArgumentRemover(1))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        signature.get_changes(changers).do()
        self.assertEqual(
            dedent("""\
                def a_func(p2, p3):
                    pass
                a_func(2, 3)
            """),
            self.mod.read(),
        )

    def test_changing_signature_in_subclasses(self):
        self.mod.write(dedent("""\
            class A(object):
                def a_method(self):
                    pass
            class B(A):
                def a_method(self):
                    pass
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_method") + 1
        )
        signature.get_changes(
            [change_signature.ArgumentAdder(1, "p1")], in_hierarchy=True
        ).do()
        self.assertEqual(
            dedent("""\
                class A(object):
                    def a_method(self, p1):
                        pass
                class B(A):
                    def a_method(self, p1):
                        pass
            """),
            self.mod.read(),
        )

    def test_differentiating_class_accesses_from_instance_accesses(self):
        self.mod.write(dedent("""\
            class A(object):
                def a_func(self, param):
                    pass
            a_var = A()
            A.a_func(a_var, param=1)"""))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("a_func") + 1
        )
        self.project.do(signature.get_changes([change_signature.ArgumentRemover(1)]))
        self.assertEqual(
            dedent("""\
                class A(object):
                    def a_func(self):
                        pass
                a_var = A()
                A.a_func(a_var)"""),
            self.mod.read(),
        )

    def test_changing_signature_for_constructors(self):
        self.mod.write(dedent("""\
            class C(object):
                def __init__(self, p):
                    pass
            c = C(1)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("C") + 1
        )
        signature.get_changes([change_signature.ArgumentRemover(1)]).do()
        self.assertEqual(
            dedent("""\
                class C(object):
                    def __init__(self):
                        pass
                c = C()
            """),
            self.mod.read(),
        )

    def test_changing_signature_for_constructors2(self):
        self.mod.write(dedent("""\
            class C(object):
                def __init__(self, p):
                    pass
            c = C(1)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("__init__") + 1
        )
        signature.get_changes([change_signature.ArgumentRemover(1)]).do()
        self.assertEqual(
            dedent("""\
                class C(object):
                    def __init__(self):
                        pass
                c = C()
            """),
            self.mod.read(),
        )

    def test_changing_signature_for_constructors_when_using_super(self):
        self.mod.write(dedent("""\
            class A(object):
                def __init__(self, p):
                    pass
            class B(A):
                def __init__(self, p):
                    super(B, self).__init__(p)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("__init__") + 1
        )
        signature.get_changes([change_signature.ArgumentRemover(1)]).do()
        self.assertEqual(
            dedent("""\
                class A(object):
                    def __init__(self):
                        pass
                class B(A):
                    def __init__(self, p):
                        super(B, self).__init__()
            """),
            self.mod.read(),
        )

    def test_changing_signature_for_function_local_constructor(self):
        code = dedent("""\
            def make():
                class Local:
                    def __init__(self, value):
                        pass
                item = Local(1)
                item.__init__(2)
                return item
        """)
        expected = dedent("""\
            def make():
                class Local:
                    def __init__(self):
                        pass
                item = Local()
                item.__init__()
                return item
        """)
        offsets = (
            code.index("Local"),
            code.index("__init__"),
            code.rindex("Local"),
            code.rindex("__init__"),
        )
        for offset in offsets:
            with self.subTest(offset=offset):
                self.mod.write(code)
                signature = change_signature.ChangeSignature(
                    self.project, self.mod, offset
                )
                self.project.do(
                    signature.get_changes([change_signature.ArgumentRemover(1)])
                )
                self.assertEqual(expected, self.mod.read())

    def test_function_local_constructors_with_the_same_name_are_distinct(self):
        self.mod.write(dedent("""\
            def first():
                class Local:
                    def __init__(self, value):
                        pass
                return Local(1)
            def second():
                class Local:
                    def __init__(self, value):
                        pass
                return Local(2)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("__init__")
        )
        self.project.do(signature.get_changes([change_signature.ArgumentRemover(1)]))
        self.assertEqual(
            dedent("""\
                def first():
                    class Local:
                        def __init__(self):
                            pass
                    return Local()
                def second():
                    class Local:
                        def __init__(self, value):
                            pass
                    return Local(2)
            """),
            self.mod.read(),
        )

    def test_changing_signature_for_class_nested_constructor(self):
        self.mod.write(dedent("""\
            class Outer:
                class Inner:
                    def __init__(self, value):
                        pass
            item = Outer.Inner(1)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().index("__init__")
        )
        self.project.do(signature.get_changes([change_signature.ArgumentRemover(1)]))
        self.assertEqual(
            dedent("""\
                class Outer:
                    class Inner:
                        def __init__(self):
                            pass
                item = Outer.Inner()
            """),
            self.mod.read(),
        )

    def test_redordering_arguments_reported_by_mft(self):
        self.mod.write(dedent("""\
            def f(a, b, c):
                pass
            f(1, 2, 3)
        """))
        signature = change_signature.ChangeSignature(
            self.project, self.mod, self.mod.read().rindex("f")
        )
        signature.get_changes([change_signature.ArgumentReorderer([1, 2, 0])]).do()
        self.assertEqual(
            dedent("""\
                def f(b, c, a):
                    pass
                f(2, 3, 1)
            """),
            self.mod.read(),
        )

    def test_resources_parameter(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write("def a_func(param):\n    pass\n")
        self.mod.write(dedent("""\
            import mod1
            mod1.a_func(1)
        """))
        signature = change_signature.ChangeSignature(
            self.project, mod1, mod1.read().index("a_func") + 1
        )
        signature.get_changes(
            [change_signature.ArgumentRemover(0)], resources=[mod1]
        ).do()
        self.assertEqual(
            dedent("""\
                import mod1
                mod1.a_func(1)
            """),
            self.mod.read(),
        )
        self.assertEqual(
            dedent("""\
                def a_func():
                    pass
            """),
            mod1.read(),
        )

    def test_reordering_and_automatic_defaults(self):
        code = dedent("""\
            def f(p1, p2=2):
                pass
            f(1, 2)
        """)
        self.mod.write(code)
        signature = change_signature.ChangeSignature(
            self.project, self.mod, code.index("f(")
        )
        reorder = change_signature.ArgumentReorderer([1, 0], autodef="1")
        signature.get_changes([reorder]).do()
        expected = dedent("""\
            def f(p2=2, p1=1):
                pass
            f(2, 1)
        """)
        self.assertEqual(expected, self.mod.read())
