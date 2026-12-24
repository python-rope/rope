import ast
import unittest
from textwrap import dedent
from unittest.mock import patch

from rope.refactor import similarfinder, wildcards
from ropetest import testutils


class SimilarFinderTest(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.project = testutils.sample_project()
        self.mod = testutils.create_module(self.project, "mod")

    def tearDown(self):
        testutils.remove_project(self.project)
        super().tearDown()

    def _create_finder(self, source, **kwds):
        self.mod.write(source)
        pymodule = self.project.get_pymodule(self.mod)
        return similarfinder.SimilarFinder(pymodule, **kwds)

    def test_calls_matches_import_identity_across_arities_and_shadowing(self):
        finder = self._create_finder(
            "from pathlib import Path as P\n"
            "import pathlib\n"
            "use(P())\n"
            "use(pathlib.Path(root, name))\n"
            "use(P(*parts))\n"
            "use(P)\n"
            "use(other.Path(root))\n"
            "def inner(P):\n"
            "    use(P(root))\n"
        )
        matches = finder.get_matches("${value}", {"value": "calls=pathlib.Path"})
        self.assertEqual(
            ["P()", "pathlib.Path(root, name)", "P(*parts)"],
            [self.mod.read()[slice(*match.get_region())] for match in matches],
        )

    def test_guarded_wildcard_requires_same_unmodified_receiver(self):
        for body, expected in [
            ("if value.ready: use(value)", 1),
            ("if other.ready: use(value)", 0),
            ("if value.ready: pass\nelse: use(value)", 0),
            ("if value.ready: value = other; use(value)", 0),
            ("if value.ready: value.ready = False; use(value)", 0),
            ("if value.ready: import other as value; use(value)", 0),
            ("if value.ready: [use(value) for value in others]", 0),
            ("if value.ready:\n    def inner(value): use(value)", 0),
            ("if value.ready:\n    if other.ready: use(value)", 1),
        ]:
            with self.subTest(body=body):
                finder = self._create_finder("value = other = None\n" + body + "\n")
                matches = finder.get_matches("use(${item})", {"item": "guarded_by=ready"})
                self.assertEqual(expected, len(list(matches)))

    def test_single_argument_and_decoded_string_constraints(self):
        finder = self._create_finder(
            'read(*items)\nread("r" "t")\nread(mode)\nread(b"r")\nread("rb")\n'
        )
        pattern = "read(${arg})"
        self.assertEqual(4, len(list(finder.get_matches(pattern, {"arg": "scalar"}))))
        literal = {"arg": "string_literal=rt?"}
        matches = list(finder.get_matches(pattern, literal))
        self.assertEqual(1, len(matches))
        start, end = matches[0].get_capture_region("arg")
        self.assertEqual('"r" "t"', finder.source[start:end])

    def test_compile_constraints_validates_all_alternatives(self):
        compile_args = wildcards.DefaultWildcard.compile_constraints
        with self.assertRaises(ValueError):
            compile_args(["scalar", "unsupported=yes"])
        finder = self._create_finder('use("a")\nuse("b")\nuse("c")\n')
        choices = compile_args(["string_literal=a", "string_literal=b"])
        matches = finder.get_matches("use(${arg})", {"arg": choices})
        self.assertEqual(2, len(list(matches)))
        with self.assertRaises(ValueError):
            list(finder.get_matches("use(${arg})", {"arg": "unsupported=yes"}))

    def _assert_try_else_with_finally_regions(self, handler):
        source = dedent(
            f"""\
            before = module.Model
            try:
                value = 1
            {handler} ValueError:
                value = 2
            else:
                value = module.Model
            finally:
                value = 3
            """
        )
        first = source.index("module.Model")
        last = source.rindex("module.Model")
        size = len("module.Model")
        for warm_ast in (False, True):
            with self.subTest(warm_ast=warm_ast):
                finder = self._create_finder(source)
                if warm_ast:
                    finder = similarfinder.SimilarFinder(
                        self.project.get_pymodule(self.mod)
                    )
                self.assertEqual(
                    [(first, first + size), (last, last + size)],
                    sorted(finder.get_match_regions("module.Model")),
                )
                self.assertEqual(
                    [(first, first + size)],
                    list(finder.get_match_regions("module.Model", end=first + size)),
                )

    def test_matching_try_else_with_finally(self):
        self._assert_try_else_with_finally_regions("except")

    @testutils.only_for("3.11")
    def test_matching_try_star_else_with_finally(self):
        self._assert_try_else_with_finally_regions("except*")

    def test_trivial_case(self):
        finder = self._create_finder("")
        self.assertEqual([], list(finder.get_match_regions("10")))

    def test_matching_argument_annotation(self):
        source = "def foo(l: list):\n    pass\n"
        finder = similarfinder.RawSimilarFinder(source)
        regions = [match.get_region() for match in finder.get_matches("${a}")]
        start = source.index("list")
        self.assertEqual([(start, start + len("list"))], regions)

    def test_matching_nested_argument_annotation(self):
        source = "def foo(items: list[list[int]] = None):\n    pass\n"
        finder = self._create_finder(source)
        regions = list(finder.get_match_regions("list"))
        first = source.index("list")
        second = source.index("list", first + 1)
        self.assertEqual([(first, first + 4), (second, second + 4)], regions)
    def test_return_annotation_names_have_match_regions(self):
        source = "def f() -> target:\n    return target\n"
        finder = self._create_finder(source)
        self.assertEqual(
            [
                (source.rindex("target"), source.rindex("target") + len("target")),
                (source.index("target"), source.index("target") + len("target")),
            ],
            list(finder.get_match_regions("target")),
        )

    def test_async_return_annotation_expression_has_match_region(self):
        source = "async def f() -> list[target]:\n    return []\n"
        finder = self._create_finder(source)
        start = source.index("list[target]")
        self.assertEqual(
            [(start, start + len("list[target]"))],
            list(finder.get_match_regions("list[target]")),
        )

    def test_region_filter_can_pass_names_in_return_annotations(self):
        source = "def f() -> target:\n    return target\n"
        finder = self._create_finder(source)
        start = source.rindex("target")
        end = start + len("target")
        self.assertEqual(
            [(start, end)],
            list(finder.get_match_regions("target", start=start, end=end)),
        )

    def test_metaclass_only_header_names_have_match_regions(self):
        source = "class C(metaclass=target):\n    pass\n"
        finder = self._create_finder(source)
        start = source.index("target")
        self.assertEqual(
            [(start, start + len("target"))],
            list(finder.get_match_regions("target")),
        )

    @testutils.only_for_versions_higher("3.12")
    def test_type_parameter_bounds_have_match_regions(self):
        source = "class Box[T: int]:\n    pass\ntype Alias[U: int] = list[U]\n"
        finder = self._create_finder(source)
        first = source.index("int")
        second = source.index("int", first + 1)
        self.assertEqual(
            [(first, first + len("int")), (second, second + len("int"))],
            list(finder.get_match_regions("int")),
        )

    def test_fstring_literal_pieces_are_not_matched(self):
        source = 'def f(x):\n    return f"a{x}b"\n'
        finder = self._create_finder(source)
        self.assertEqual([], list(finder.get_match_regions('"a"')))
        self.assertEqual([], list(finder.get_match_regions('"b"')))

    def test_fstring_format_specs_are_not_matched(self):
        source = 'def f(x):\n    return f"{x:%Y%m%d}"\n'
        finder = self._create_finder(source)
        self.assertEqual([], list(finder.get_match_regions('"%Y%m%d"')))

    def test_fstring_replacement_fields_have_match_regions(self):
        source = 'def f(p, w):\n    return f"a{p.attr}b{p.when:{w}}"\n'
        finder = self._create_finder(source)
        start = source.index("p.attr")
        self.assertEqual(
            [(start, start + len("p.attr"))],
            list(finder.get_match_regions("p.attr")),
        )
        start = source.index("{w}") + 1
        self.assertEqual(
            [(start, start + 1)],
            list(finder.get_match_regions("w", start=start)),
        )

    def test_interleaved_class_header_names_have_match_regions(self):
        source = "class C(Base, metaclass=Meta, *bases, **options):\n    pass\n"
        finder = self._create_finder(source)
        for name in ("Base", "Meta", "bases", "options"):
            with self.subTest(name=name):
                start = source.index(name)
                self.assertEqual(
                    [(start, start + len(name))],
                    list(finder.get_match_regions(name)),
                )

    def test_constant_integer(self):
        source = "a = 10\n"
        finder = self._create_finder(source)
        result = [(source.index("10"), source.index("10") + 2)]
        self.assertEqual(result, list(finder.get_match_regions("10")))

    def test_bool_is_not_similar_to_integer(self):
        source = dedent("""\
            a = False
            b = 0""")
        finder = self._create_finder(source)
        result = [(source.index("False"), source.index("False") + len("False"))]
        self.assertEqual(result, list(finder.get_match_regions("False")))

    def _count_checked_nodes(self, source, pattern, **region):
        checked = []

        def does_match(node, name):
            checked.append(node)
            return isinstance(node, ast.expr)

        finder = similarfinder.RawSimilarFinder(source, does_match=does_match)
        regions = [m.get_region() for m in finder.get_matches(pattern, **region)]
        return regions, len(checked)

    def test_searching_a_region_leaves_the_rest_of_the_module_alone(self):
        source = "".join(f"a{i} = f(b{i})\n" for i in range(50))
        start = source.index("a20")
        end = source.index("\n", start)
        call = start + len("a20 = ")
        regions, checked = self._count_checked_nodes(
            source, "${f}(${x})", start=start, end=end
        )
        self.assertEqual([(call, end)], regions)
        self.assertEqual(2, checked)

    def test_searching_a_region_finds_matches_touching_its_ends(self):
        source = "f(1)\nf(2)\nf(3)\n"
        regions, _ = self._count_checked_nodes(source, "f(${x})", start=5, end=9)
        self.assertEqual([(5, 9)], regions)
        regions, _ = self._count_checked_nodes(source, "f(${x})", start=5, end=8)
        self.assertEqual([], regions)

    def test_a_name_absent_from_the_module_ends_the_search(self):
        source = "a = b.c[f(1)]\n"
        finder = similarfinder.RawSimilarFinder(source)
        with patch.object(similarfinder, "_ASTMatcher") as matcher:
            for pattern in ("${x}.missing", "${x} = 'missing'", "${f}(True)"):
                self.assertEqual([], list(finder.get_matches(pattern)))
        matcher.assert_not_called()

    def test_fixed_names_are_found_wherever_a_module_can_hold_them(self):
        for source, pattern in (
            ("x = f'{a.name}'\n", "${o}.name"),
            ("def g():\n    global one, two\n", "global one, two"),
            ("f(key=1)\n", "f(key=${v})"),
            ("from m import n as k\n", "from m import n as k"),
            ("x = 'text'\n", '${x} = "text"'),
        ):
            with self.subTest(pattern=pattern):
                regions, _ = self._count_checked_nodes(source, pattern)
                self.assertEqual(1, len(regions))

    def test_simple_addition(self):
        source = "a = 1 + 2\n"
        finder = self._create_finder(source)
        result = [(source.index("1"), source.index("2") + 1)]
        self.assertEqual(result, list(finder.get_match_regions("1 + 2")))

    def test_simple_addition2(self):
        source = "a = 1 +2\n"
        finder = self._create_finder(source)
        result = [(source.index("1"), source.index("2") + 1)]
        self.assertEqual(result, list(finder.get_match_regions("1 + 2")))

    def test_simple_assign_statements(self):
        source = "a = 1 + 2\n"
        finder = self._create_finder(source)
        self.assertEqual(
            [(0, len(source) - 1)], list(finder.get_match_regions("a = 1 + 2"))
        )

    def test_simple_multiline_statements(self):
        source = dedent("""\
            a = 1
            b = 2
        """)
        finder = self._create_finder(source)
        self.assertEqual(
            [(0, len(source) - 1)], list(finder.get_match_regions("a = 1\nb = 2"))
        )

    def test_multiple_matches(self):
        source = "a = 1 + 1\n"
        finder = self._create_finder(source)
        result = list(finder.get_match_regions("1"))
        self.assertEqual(2, len(result))
        start1 = source.index("1")
        self.assertEqual((start1, start1 + 1), result[0])
        start2 = source.rindex("1")
        self.assertEqual((start2, start2 + 1), result[1])

    def test_multiple_matches2(self):
        source = dedent("""\
            a = 1
            b = 2

            a = 1
            b = 2
        """)
        finder = self._create_finder(source)
        self.assertEqual(2, len(list(finder.get_match_regions("a = 1\nb = 2"))))

    def test_restricting_the_region_to_search(self):
        source = "1\n\n1\n"
        finder = self._create_finder(source)
        result = list(finder.get_match_regions("1", start=2))
        start = source.rfind("1")
        self.assertEqual([(start, start + 1)], result)

    def test_matching_basic_patterns(self):
        source = "b = a\n"
        finder = self._create_finder(source)
        result = list(finder.get_match_regions("${a}", args={"a": "exact"}))
        start = source.rfind("a")
        self.assertEqual([(start, start + 1)], result)

    def test_match_get_ast(self):
        source = "b = a\n"
        finder = self._create_finder(source)
        result = list(finder.get_matches("${a}", args={"a": "exact"}))
        self.assertEqual("a", result[0].get_ast("a").id)

    def test_match_get_ast_for_statements(self):
        source = "b = a\n"
        finder = self._create_finder(source)
        result = list(finder.get_matches("b = ${a}"))
        self.assertEqual("a", result[0].get_ast("a").id)

    def test_expression_capture_region(self):
        source = 'value = "é" + module.member\n'
        finder = self._create_finder(source)
        match = next(finder.get_matches('"é" + ${value}'))
        start = source.index("module.member")
        self.assertEqual(
            (start, start + len("module.member")), match.get_capture_region("value")
        )

    def test_statement_capture_region(self):
        source = "before = 0\nvalue = (first,\n         second)\n"
        finder = self._create_finder(source)
        match = next(finder.get_matches("value = ${value}"))
        start = source.index("(first")
        end = source.index(")") + 1
        self.assertEqual((start, end), match.get_capture_region("value"))

    def test_missing_capture_region(self):
        finder = self._create_finder("value = 1\n")
        match = next(finder.get_matches("value = ${value}"))
        with self.assertRaisesRegex(ValueError, "missing"):
            match.get_capture_region("missing")

    def test_matching_multiple_patterns(self):
        source = "c = a + b\n"
        finder = self._create_finder(source)
        result = list(finder.get_matches("${a} + ${b}"))
        self.assertEqual("a", result[0].get_ast("a").id)
        self.assertEqual("b", result[0].get_ast("b").id)

    def test_matching_any_patterns(self):
        source = "b = a\n"
        finder = self._create_finder(source)
        result = list(finder.get_matches("b = ${x}"))
        self.assertEqual("a", result[0].get_ast("x").id)

    def test_matching_any_patterns_repeating(self):
        source = "b = 1 + 1\n"
        finder = self._create_finder(source)
        result = list(finder.get_matches("b = ${x} + ${x}"))
        self.assertEqual(1, result[0].get_ast("x").value)

    def test_matching_any_patterns_not_matching_different_nodes(self):
        source = "b = 1 + 2\n"
        finder = self._create_finder(source)
        result = list(finder.get_matches("b = ${x} + ${x}"))
        self.assertEqual(0, len(result))

    def test_matching_normal_names_and_assname(self):
        source = "a = 1\n"
        finder = self._create_finder(source)
        result = list(finder.get_matches("${a} = 1"))
        self.assertEqual("a", result[0].get_ast("a").id)

    def test_matching_normal_names_and_assname2(self):
        source = "a = 1\n"
        finder = self._create_finder(source)
        result = list(finder.get_matches("${a}", args={"a": "exact"}))
        self.assertEqual(1, len(result))

    def test_matching_normal_names_and_attributes(self):
        source = "x.a = 1\n"
        finder = self._create_finder(source)
        result = list(finder.get_matches("${a} = 1", args={"a": "exact"}))
        self.assertEqual(0, len(result))

    def test_functions_not_matching_when_only_first_parameters(self):
        source = "f(1, 2)\n"
        finder = self._create_finder(source)
        self.assertEqual(0, len(list(finder.get_matches("f(1)"))))

    def test_matching_nested_try_finally(self):
        source = dedent("""\
            if 1:
                try:
                    pass
                except:
                    pass
        """)
        pattern = dedent("""\
            try:
                pass
            except:
                pass
        """)
        finder = self._create_finder(source)
        self.assertEqual(1, len(list(finder.get_matches(pattern))))

    def test_matching_dicts_inside_functions(self):
        source = dedent("""\
            def f(p):
                d = {1: p.x}
        """)
        pattern = "{1: ${a}.x}"
        finder = self._create_finder(source)
        self.assertEqual(1, len(list(finder.get_matches(pattern))))

    def test_matching_expression_in_class_header(self):
        expression = 'choose(")")'
        for arguments in (
            f"metaclass={expression}",
            f"Base, metaclass={expression}",
            f"metaclass={expression}, *bases, **options",
        ):
            with self.subTest(arguments=arguments):
                source = f"class A({arguments}): pass\n"
                start = source.index(expression)
                finder = self._create_finder(source)
                self.assertEqual(
                    [(start, start + len(expression))],
                    list(finder.get_match_regions(expression)),
                )

    def test_matching_return_annotations(self):
        for definition in ("def", "async def"):
            for annotation in ("pkg.Result", 'Container[Name("(")]'):
                with self.subTest(definition=definition, annotation=annotation):
                    source = f"{definition} f() -> {annotation}:\n    pass\n"
                    start = source.index(annotation)
                    finder = self._create_finder(source)
                    self.assertEqual(
                        [(start, start + len(annotation))],
                        list(finder.get_match_regions(annotation)),
                    )


class RawSimilarFinderTest(unittest.TestCase):
    def test_wildcards_are_checked_only_once_the_shape_matches(self):
        source = "if cond():\n    work()\nif other:\n    pass\n"
        checked = []

        def does_match(node, name):
            checked.append(source[slice(*node.region)])
            return True

        finder = similarfinder.RawSimilarFinder(source, does_match=does_match)
        matches = list(finder.get_matches("if ${guard}:\n    pass"))

        self.assertEqual(["other"], checked)
        self.assertEqual(1, len(matches))

    def test_statement_wildcards_wait_for_every_statement_shape(self):
        source = "first = load()\nother()\nsecond = load()\nreturn_value = 1\n"
        checked = []

        def does_match(node, name):
            checked.append(source[slice(*node.region)])
            return True

        finder = similarfinder.RawSimilarFinder(source, does_match=does_match)
        matches = list(finder.get_matches("${target} = load()\n${name} = 1"))

        self.assertEqual(["second", "return_value"], checked)
        self.assertEqual(1, len(matches))


class CheckingFinderTest(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.project = testutils.sample_project()
        self.mod1 = testutils.create_module(self.project, "mod1")

    def tearDown(self):
        testutils.remove_project(self.project)
        super().tearDown()

    def test_trivial_case(self):
        self.mod1.write("")
        pymodule = self.project.get_pymodule(self.mod1)
        finder = similarfinder.SimilarFinder(pymodule)
        self.assertEqual([], list(finder.get_matches("10", {})))

    def test_simple_finding(self):
        self.mod1.write(dedent("""\
            class A(object):
                pass
            a = A()
        """))
        pymodule = self.project.get_pymodule(self.mod1)
        finder = similarfinder.SimilarFinder(pymodule)
        result = list(finder.get_matches("${anything} = ${A}()", {}))
        self.assertEqual(1, len(result))

    def test_not_matching_when_the_name_does_not_match(self):
        self.mod1.write(dedent("""\
            class A(object):
                pass
            a = list()
        """))
        pymodule = self.project.get_pymodule(self.mod1)
        finder = similarfinder.SimilarFinder(pymodule)
        result = list(finder.get_matches("${anything} = ${C}()", {"C": "name=mod1.A"}))
        self.assertEqual(0, len(result))

    def test_not_matching_unknowns_finding(self):
        self.mod1.write(dedent("""\
            class A(object):
                pass
            a = unknown()
        """))
        pymodule = self.project.get_pymodule(self.mod1)
        finder = similarfinder.SimilarFinder(pymodule)
        result = list(finder.get_matches("${anything} = ${C}()", {"C": "name=mod1.A"}))
        self.assertEqual(0, len(result))

    def test_finding_and_matching_pyobjects(self):
        source = dedent("""\
            class A(object):
                pass
            NewA = A
            a = NewA()
        """)
        self.mod1.write(source)
        pymodule = self.project.get_pymodule(self.mod1)
        finder = similarfinder.SimilarFinder(pymodule)
        result = list(
            finder.get_matches("${anything} = ${A}()", {"A": "object=mod1.A"})
        )
        self.assertEqual(1, len(result))
        start = source.rindex("a =")
        self.assertEqual((start, len(source) - 1), result[0].get_region())

    def test_finding_and_matching_types(self):
        source = dedent("""\
            class A(object):
                def f(self):
                    pass
            a = A()
            b = a.f()
        """)
        self.mod1.write(source)
        pymodule = self.project.get_pymodule(self.mod1)
        finder = similarfinder.SimilarFinder(pymodule)
        result = list(
            finder.get_matches("${anything} = ${inst}.f()", {"inst": "type=mod1.A"})
        )
        self.assertEqual(1, len(result))
        start = source.rindex("b")
        self.assertEqual((start, len(source) - 1), result[0].get_region())

    def test_checking_the_type_of_an_ass_name_node(self):
        self.mod1.write(dedent("""\
            class A(object):
                pass
            an_a = A()
        """))
        pymodule = self.project.get_pymodule(self.mod1)
        finder = similarfinder.SimilarFinder(pymodule)
        result = list(finder.get_matches("${a} = ${assigned}", {"a": "type=mod1.A"}))
        self.assertEqual(1, len(result))

    def test_checking_instance_of_an_ass_name_node(self):
        self.mod1.write(dedent("""\
            class A(object):
                pass
            class B(A):
                pass
            b = B()
        """))
        pymodule = self.project.get_pymodule(self.mod1)
        finder = similarfinder.SimilarFinder(pymodule)
        result = list(
            finder.get_matches("${a} = ${assigned}", {"a": "instance=mod1.A"})
        )
        self.assertEqual(1, len(result))

    def test_builtin_decorator_identity_preserves_aliases_and_shadowing(self):
        cases = (
            ("", "", "classmethod", True),
            (
                "from builtins import classmethod as native_classmethod\n",
                "",
                "native_classmethod",
                True,
            ),
            ("import builtins as native\n", "", "native.classmethod", True),
            (
                "def classmethod(method):\n    return method\n",
                "",
                "classmethod",
                False,
            ),
            (
                "from builtins import classmethod as native_classmethod\n",
                "    native_classmethod = lambda method: method\n",
                "native_classmethod",
                False,
            ),
        )
        for imports, class_body, decorator, matches_builtin in cases:
            source = (
                imports
                + "class Owner:\n"
                + class_body
                + f"    @{decorator}\n"
                + "    def deliver(cls):\n        return cls\n"
            )
            self.mod1.write(source)
            module = self.project.get_pymodule(self.mod1)
            first = source.index("@") + 1
            last = first + len(decorator)
            for identity in ("__builtin__.classmethod", "builtins.classmethod"):
                with self.subTest(decorator=decorator, identity=identity, source=source):
                    finder = similarfinder.SimilarFinder(module)
                    regions = [
                        match.get_region()
                        for match in finder.get_matches(
                            "${decorator}",
                            {"decorator": f"name={identity}"},
                            start=first,
                            end=source.index("    def deliver"),
                        )
                    ]
                    self.assertEqual([(first, last)] if matches_builtin else [], regions)

    def test_checking_equality_of_imported_pynames(self):
        mod2 = testutils.create_module(self.project, "mod2")
        mod2.write(dedent("""\
            class A(object):
                pass
        """))
        self.mod1.write(dedent("""\
            from mod2 import A
            an_a = A()
        """))
        pymod1 = self.project.get_pymodule(self.mod1)
        finder = similarfinder.SimilarFinder(pymod1)
        result = list(finder.get_matches("${a_class}()", {"a_class": "name=mod2.A"}))
        self.assertEqual(1, len(result))


class TemplateTest(unittest.TestCase):
    def test_simple_templates(self):
        template = similarfinder.CodeTemplate("${a}\n")
        self.assertEqual({"a"}, set(template.get_names()))

    def test_ignoring_matches_in_comments(self):
        template = similarfinder.CodeTemplate("#${a}\n")
        self.assertEqual({}.keys(), template.get_names())

    def test_ignoring_matches_in_strings(self):
        template = similarfinder.CodeTemplate("'${a}'\n")
        self.assertEqual({}.keys(), template.get_names())

    def test_simple_substitution(self):
        template = similarfinder.CodeTemplate("${a}\n")
        self.assertEqual("b\n", template.substitute({"a": "b"}))

    def test_substituting_multiple_names(self):
        template = similarfinder.CodeTemplate("${a}, ${b}\n")
        self.assertEqual("1, 2\n", template.substitute({"a": "1", "b": "2"}))
