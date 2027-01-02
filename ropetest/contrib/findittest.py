import unittest
from textwrap import dedent

from rope.base import exceptions
from rope.contrib.findit import find_definition, find_implementations, find_occurrences
from rope.refactor.rename import Rename
from ropetest import testutils


class FindItTest(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.project = testutils.sample_project()

    def tearDown(self):
        testutils.remove_project(self.project)
        super().tearDown()

    def test_finding_occurrences(self):
        mod = testutils.create_module(self.project, "mod")
        mod.write("a_var = 1\n")
        result = find_occurrences(self.project, mod, 1)
        self.assertEqual(mod, result[0].resource)
        self.assertEqual(0, result[0].offset)
        self.assertEqual(False, result[0].unsure)

    def test_finding_occurrences_after_a_form_feed(self):
        mod = testutils.create_module(self.project, "mod")
        code = "\x0c\na_var = 1\n# \u2028\nprint('é', a_var)\n"
        mod.write(code)
        result = find_occurrences(self.project, mod, code.index("a_var"))
        self.assertEqual(
            [(code.index("a_var"), 2), (code.rindex("a_var"), 4)],
            [(item.offset, item.lineno) for item in result],
        )

    def test_finding_occurrences_in_more_than_one_module(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod2 = testutils.create_module(self.project, "mod2")
        mod1.write("a_var = 1\n")
        mod2.write(dedent("""\
            import mod1
            my_var = mod1.a_var"""))
        result = find_occurrences(self.project, mod1, 1)
        self.assertEqual(2, len(result))
        modules = (result[0].resource, result[1].resource)
        self.assertTrue(mod1 in modules and mod2 in modules)

    def test_finding_occurrences_matching_when_unsure(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(dedent("""\
            class C(object):
                def a_func(self):
                    pass
            def f(arg):
                arg.a_func()
        """))
        result = find_occurrences(
            self.project, mod1, mod1.read().index("a_func"), unsure=True
        )
        self.assertEqual(2, len(result))

    def test_find_occurrences_resources_parameter(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod2 = testutils.create_module(self.project, "mod2")
        mod1.write("a_var = 1\n")
        mod2.write(dedent("""\
            import mod1
            my_var = mod1.a_var"""))
        result = find_occurrences(self.project, mod1, 1, resources=[mod1])
        self.assertEqual(1, len(result))
        self.assertEqual((mod1, 0), (result[0].resource, result[0].offset))

    def test_find_occurrences_and_class_hierarchies(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(dedent("""\
            class A(object):
                def f():
                    pass
            class B(A):
                def f():
                    pass
        """))
        offset = mod1.read().rindex("f")
        result1 = find_occurrences(self.project, mod1, offset)
        result2 = find_occurrences(self.project, mod1, offset, in_hierarchy=True)
        self.assertEqual(1, len(result1))
        self.assertEqual(2, len(result2))

    def test_trivial_find_implementations(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(dedent("""\
            class A(object):
                def f(self):
                    pass
        """))
        offset = mod1.read().rindex("f(")
        result = find_implementations(self.project, mod1, offset)
        self.assertEqual([], result)

    def test_find_implementations_and_not_returning_parents(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(dedent("""\
            class A(object):
                def f(self):
                    pass
            class B(A):
                def f(self):
                    pass
        """))
        offset = mod1.read().rindex("f(")
        result = find_implementations(self.project, mod1, offset)
        self.assertEqual([], result)

    def test_find_implementations_real_implementation(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write(dedent("""\
            class A(object):
                def f(self):
                    pass
            class B(A):
                def f(self):
                    pass
        """))
        offset = mod1.read().index("f(")
        result = find_implementations(self.project, mod1, offset)
        self.assertEqual(1, len(result))
        self.assertEqual(mod1.read().rindex("f("), result[0].offset)

    def test_find_implementations_at_call_on_constructed_instance(self):
        mod = testutils.create_module(self.project, "mod")
        code = dedent("""\
            class Base:
                def run(self):
                    pass
            class Child(Base):
                def run(self):
                    pass
            obj: Base = Base()
            obj.run()
        """)
        mod.write(code)
        offset = code.index("obj.run") + len("obj.")
        result = find_implementations(self.project, mod, offset)
        self.assertEqual([code.index("run(self)")], [loc.offset for loc in result])

    def test_find_implementations_real_implementation_simple(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write("class A(object):\n    pass\n")
        offset = mod1.read().index("A")
        with self.assertRaises(exceptions.BadIdentifierError):
            find_implementations(self.project, mod1, offset)

    def test_find_definition_global_function(self):
        code = dedent("""\
            def target():
                pass
            target()""")
        result = find_definition(self.project, code, code.rindex("target"))
        start = code.index("target")
        self.assertEqual(start, result.offset)
        self.assertEqual(None, result.resource)
        self.assertEqual(1, result.lineno)
        self.assertEqual((start, start + len("target")), result.region)

    def test_find_definition_global_async_function(self):
        code = dedent("""\
            async def target():
                pass

            async def run():
                await target()
        """)
        call_offset = code.rindex("target")
        result = find_definition(self.project, code, call_offset)
        def_offset = code.index("target")
        self.assertIsNotNone(result)
        self.assertEqual(def_offset, result.offset)

    def test_find_definition_instance_method(self):
        code = dedent("""\
            class C(object):
                def target(self):
                    pass

                def run(self):
                    self.target()
        """)
        call_offset = code.rindex("target")
        result = find_definition(self.project, code, call_offset)
        def_offset = code.index("target")
        self.assertIsNotNone(result)
        self.assertEqual(def_offset, result.offset)

    def test_find_definition_async_instance_method(self):
        code = dedent("""\
            class C(object):
                async def target(self):
                    pass

                async def run(self):
                    await self.target()
        """)
        call_offset = code.rindex("target")
        result = find_definition(self.project, code, call_offset)
        def_offset = code.index("target")
        self.assertIsNotNone(result)
        self.assertEqual(def_offset, result.offset)

    def test_find_definition_in_other_modules(self):
        mod1 = testutils.create_module(self.project, "mod1")
        mod1.write("var = 1\n")
        code = dedent("""\
            import mod1
            print(mod1.var)
        """)
        result = find_definition(self.project, code, code.index("var"))
        self.assertEqual(mod1, result.resource)
        self.assertEqual(0, result.offset)

    def test_find_definition_of_async_method_extra_whitespace(self):
        # `async  def` (two spaces) / `async\tdef` are valid Python and must
        # be recognised too, not just canonical single-space `async def`.
        code = dedent("""\
            class C(object):
                async  def target(self):
                    pass

                async  def run(self):
                    await self.target()
        """)
        call_offset = code.rindex("target")
        result = find_definition(self.project, code, call_offset)
        def_offset = code.index("target")
        self.assertIsNotNone(result)
        self.assertEqual(def_offset, result.offset)

    def test_find_definition_of_async_method_tab_separated(self):
        # `async\tdef` (tab-separated) is valid Python; the normalised
        # predicate must recognise it too.
        code = dedent("""\
            class C(object):
                async\tdef target(self):
                    pass

                async\tdef run(self):
                    await self.target()
        """)
        call_offset = code.rindex("target")
        result = find_definition(self.project, code, call_offset)
        def_offset = code.index("target")
        self.assertIsNotNone(result)
        self.assertEqual(def_offset, result.offset)

    @testutils.only_for_versions_higher("3.12")
    def test_definition_and_rename_after_fstring_literal_bracket(self):
        mod = testutils.create_module(self.project, "example")
        code = dedent(
            '''\
            class C:
                def run(self):
                    label = f"[{self}"
                    self.target()

                def target(self):
                    pass

            def module_target():
                pass

            module_target()
            '''
        )
        mod.write(code)
        for name, call, definition in (
            ("target", "self.target", "def target"),
            ("module_target", "module_target()\n", "def module_target"),
        ):
            with self.subTest(name=name):
                offset = (
                    code.index(call) + len("self.")
                    if name == "target"
                    else code.rindex(call)
                )
                found = find_definition(self.project, code, offset, resource=mod)
                self.assertIsNotNone(found)
                self.assertEqual(code.index(definition) + len("def "), found.offset)

        rename = Rename(self.project, mod, code.index("self.target") + len("self."))
        self.project.do(rename.get_changes("renamed"))
        self.assertEqual(code.replace("self.target", "self.renamed").replace(
            "def target", "def renamed"
        ), mod.read())
