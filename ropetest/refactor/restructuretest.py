import typing
import unittest
from textwrap import dedent

import pytest

from rope.refactor import multiproject, restructure, similarfinder
from ropetest import testutils


class RestructureTest(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.project = testutils.sample_project()
        self.pycore = self.project.pycore
        self.mod = testutils.create_module(self.project, "mod")

    def tearDown(self):
        testutils.remove_project(self.project)
        super().tearDown()

    def test_restructuring_with_elif_without_space(self):
        self.mod.write(dedent("""\
            lalala = 44453
            if(lalala == False):
                lalala = 409024
            elif(534 == lalala):
                pass
            else:
                lalala = 55223
        """))
        refactoring = restructure.Restructure(
            self.project, "${a}", "True", args={"a": "name=mod.lalala"}
        )
        self.project.do(refactoring.get_changes())
        self.assertEqual(
            dedent("""\
                True = 44453
                if(True == False):
                    True = 409024
                elif(534 == True):
                    pass
                else:
                    True = 55223
            """),
            self.mod.read(),
        )

    def test_trivial_case(self):
        refactoring = restructure.Restructure(self.project, "a = 1", "a = 0")
        self.mod.write("b = 1\n")
        self.project.do(refactoring.get_changes())
        self.assertEqual("b = 1\n", self.mod.read())

    def test_replacing_simple_patterns(self):
        refactoring = restructure.Restructure(self.project, "a = 1", "a = int(1)")
        self.mod.write("a = 1\nb = 1\n")
        self.project.do(refactoring.get_changes())
        self.assertEqual("a = int(1)\nb = 1\n", self.mod.read())

    def test_replacing_argument_annotations(self):
        source = "def f(items: list[list[int]] = None):\n    return items\n"
        self.mod.write(source)
        refactoring = restructure.Restructure(self.project, "list", "tuple")
        self.project.do(refactoring.get_changes())
        self.assertEqual(
            "def f(items: tuple[tuple[int]] = None):\n    return items\n",
            self.mod.read(),
        )

    def test_replacing_patterns_with_normal_names(self):
        refactoring = restructure.Restructure(
            self.project, "${a} = 1", "${a} = int(1)", args={"a": "exact"}
        )
        self.mod.write("a = 1\nb = 1\n")
        self.project.do(refactoring.get_changes())
        self.assertEqual("a = int(1)\nb = 1\n", self.mod.read())

    def test_replacing_patterns_with_any_names(self):
        refactoring = restructure.Restructure(self.project, "${a} = 1", "${a} = int(1)")
        self.mod.write("a = 1\nb = 1\n")
        self.project.do(refactoring.get_changes())
        self.assertEqual("a = int(1)\nb = int(1)\n", self.mod.read())

    def test_replacing_patterns_with_any_names2(self):
        refactoring = restructure.Restructure(self.project, "${x} + ${x}", "${x} * 2")
        self.mod.write("a = 1 + 1\n")
        self.project.do(refactoring.get_changes())
        self.assertEqual("a = 1 * 2\n", self.mod.read())

    def test_replacing_patterns_with_checks(self):
        self.mod.write(dedent("""\
            def f(p=1):
                return p
            g = f
            g()
        """))
        refactoring = restructure.Restructure(
            self.project, "${f}()", "${f}(2)", args={"f": "object=mod.f"}
        )
        self.project.do(refactoring.get_changes())
        self.assertEqual(
            dedent("""\
                def f(p=1):
                    return p
                g = f
                g(2)
            """),
            self.mod.read(),
        )

    def test_replacing_assignments_with_sets(self):
        refactoring = restructure.Restructure(
            self.project, "${a} = ${b}", "${a}.set(${b})"
        )
        self.mod.write("a = 1\nb = 1\n")
        self.project.do(refactoring.get_changes())
        self.assertEqual("a.set(1)\nb.set(1)\n", self.mod.read())

    def test_replacing_sets_with_assignments(self):
        refactoring = restructure.Restructure(
            self.project, "${a}.set(${b})", "${a} = ${b}"
        )
        self.mod.write("a.set(1)\nb.set(1)\n")
        self.project.do(refactoring.get_changes())
        self.assertEqual(
            dedent("""\
                a = 1
                b = 1
            """),
            self.mod.read(),
        )

    def test_using_make_checks(self):
        self.mod.write(dedent("""\
            def f(p=1):
                return p
            g = f
            g()
        """))
        refactoring = restructure.Restructure(
            self.project, "${f}()", "${f}(2)", args={"f": "object=mod.f"}
        )
        self.project.do(refactoring.get_changes())
        self.assertEqual(
            dedent("""\
                def f(p=1):
                    return p
                g = f
                g(2)
            """),
            self.mod.read(),
        )

    def _restructure_with_checks(self, source, string_checks, args=None, pattern=None):
        self.mod.write(dedent(source))
        refactoring = restructure.Restructure(
            self.project, pattern or "${f}()", "${f}(2)", args=args
        )
        checks = refactoring.make_checks(string_checks)
        with pytest.warns(DeprecationWarning, match="checks parameter"):
            changes = refactoring.get_changes(checks=checks)
        self.project.do(changes)
        return self.mod.read()

    def test_a_name_check_changes_only_that_name(self):
        source = """\
            def f(p=1):
                return p
            def other(p=1):
                return p
            g = f
            f()
            g()
            other()
        """
        self.assertEqual(
            dedent(source).replace("\nf()\n", "\nf(2)\n"),
            self._restructure_with_checks(source, {"f": "mod.f"}),
        )

    def test_a_name_check_accepts_an_assigned_name(self):
        source = """\
            def f(p=1):
                return p
            g = f
            f()
            g()
        """
        self.assertEqual(
            dedent(source).replace("\ng()\n", "\ng(2)\n"),
            self._restructure_with_checks(source, {"f": "mod.g"}),
        )

    def test_an_object_check_changes_every_name_of_the_object(self):
        source = """\
            def f(p=1):
                return p
            def other(p=1):
                return p
            g = f
            f()
            g()
            other()
        """
        self.assertEqual(
            dedent(source)
            .replace("\nf()\n", "\nf(2)\n")
            .replace("\ng()\n", "\ng(2)\n"),
            self._restructure_with_checks(source, {"f.object": "mod.f"}),
        )

    def test_a_type_check_changes_only_that_type(self):
        source = """\
            class A:
                def __call__(self, p=1):
                    return p
            class B:
                def __call__(self, p=1):
                    return p
            a = A()
            b = B()
            a()
            b()
        """
        self.assertEqual(
            dedent(source).replace("\na()\n", "\na(2)\n"),
            self._restructure_with_checks(source, {"f.type": "mod.A"}),
        )

    def test_an_instance_check_reads_the_bases(self):
        source = """\
            class A:
                def __call__(self, p=1):
                    return p
            class B(A):
                pass
            class C:
                def __call__(self, p=1):
                    return p
            b = B()
            c = C()
            b(1)
            c(1)
        """
        self.assertEqual(
            dedent(source).replace("\nb(1)\n", "\nb(2)\n"),
            self._restructure_with_checks(source, {"f.instance": "mod.A"}, pattern="${f}(1)"),
        )

    def test_checks_of_one_wildcard_all_apply(self):
        source = """\
            class A:
                def __call__(self, p=1):
                    return p
            a = A()
            b = A()
            a()
            b()
        """
        self.assertEqual(
            dedent(source).replace("\nb()\n", "\nb(2)\n"),
            self._restructure_with_checks(source, {"f.type": "mod.A", "f": "mod.b"}),
        )

    def test_constraints_of_one_argument_all_apply(self):
        self.mod.write(dedent("""\
            class A:
                def __call__(self, p=1):
                    return p
            def f(p=1):
                return p
            f()
        """))
        refactoring = restructure.Restructure(
            self.project, "${f}()", "${f}(2)", args={"f": "name=mod.f,type=mod.A"}
        )
        self.assertEqual([], refactoring.get_changes().changes)

    def test_checks_keep_the_constraints_of_the_constructor(self):
        source = """\
            def f(p=1):
                return p
            g = f
            f()
            g()
        """
        args = {"f": "exact"}
        self.assertEqual(
            dedent(source).replace("\nf()\n", "\nf(2)\n"),
            self._restructure_with_checks(source, {"f.object": "mod.f"}, args=args),
        )
        self.assertEqual({"f": "exact"}, args)

    def test_checks_apply_to_every_alternative_of_a_wildcard(self):
        source = """\
            def f(p=1):
                return p
            def g(p=1):
                return p
            h = f
            f()
            g()
            h()
        """
        args = {"f": ("default", ("name=mod.f", "name=mod.g"))}
        self.assertEqual(
            dedent(source).replace("\nf()\n", "\nf(2)\n"),
            self._restructure_with_checks(source, {"f.object": "mod.f"}, args=args),
        )

    def test_checks_of_builtin_types(self):
        self.mod.write("a = 1 + 1\nb = 'x' + 'x'\n")
        refactoring = restructure.Restructure(self.project, "${i} + ${i}", "${i} * 2")
        checks = refactoring.make_checks({"i.type": "__builtin__.int"})
        with pytest.warns(DeprecationWarning, match="checks parameter"):
            self.project.do(refactoring.get_changes(checks=checks))
        self.assertEqual("a = 1 * 2\nb = 'x' + 'x'\n", self.mod.read())

    def test_an_unknown_kind_of_check_is_refused(self):
        refactoring = restructure.Restructure(self.project, "${f}()", "${f}(2)")
        with pytest.raises(similarfinder.BadNameInCheckError, match="f.scope"):
            refactoring.make_checks({"f.scope": "mod.f"})
        with pytest.warns(DeprecationWarning), pytest.raises(
            similarfinder.BadNameInCheckError, match="f.scope"
        ):
            refactoring.get_changes(checks={"f.scope": None})

    def test_an_instance_constraint_accepts_a_direct_instance(self):
        self.mod.write(dedent("""\
            class A:
                def __call__(self, p=1):
                    return p
            a = A()
            b = A()
            a()
            b()
        """))
        for constraint in ("name=mod.a,instance=mod.A", "type=mod.A,name=mod.a"):
            with self.subTest(constraint):
                changes = restructure.Restructure(
                    self.project, "${f}()", "${f}(2)", args={"f": constraint}
                ).get_changes()
                self.assertEqual(
                    self.mod.read().replace("\na()\n", "\na(2)\n"),
                    changes.changes[0].new_contents,
                )

    def test_checks_apply_in_every_project(self):
        self.mod.write("def f(*p):\n    pass\nf()\n")
        other = testutils.sample_project(foldername="otherproject")
        self.addCleanup(testutils.remove_project, other)
        use = testutils.create_module(other, "use")
        use.write("import mod\nfrom mod import f\nf()\nmod.f()\nprint()\n")
        refactoring = multiproject.MultiProjectRefactoring(
            restructure.Restructure, [other]
        )(self.project, "${f}()", "${f}(2)")
        checks = refactoring.make_checks({"f.object": "mod.f"})
        with pytest.warns(DeprecationWarning, match="checks parameter"):
            changes = refactoring.get_all_changes(checks=checks)
        multiproject.perform(changes)
        self.assertEqual("def f(*p):\n    pass\nf(2)\n", self.mod.read())
        self.assertEqual(
            "import mod\nfrom mod import f\nf(2)\nmod.f(2)\nprint()\n", use.read()
        )

    def test_checks_stay_valid_after_their_module_changes(self):
        source = "class A:\n    def __call__(self, *p):\n        pass\na = A()\na()\n"
        self.mod.write(source)
        refactoring = restructure.Restructure(self.project, "${f}()", "${f}(2)")
        checks = refactoring.make_checks({"f": "mod.a", "f.type": "mod.A"})
        for _ in range(2):
            with pytest.warns(DeprecationWarning, match="checks parameter"):
                self.project.do(refactoring.get_changes(checks=checks))
            self.assertEqual(source.replace("\na()\n", "\na(2)\n"), self.mod.read())
            self.mod.write(source)

    def test_a_check_keeps_the_validation_of_its_argument(self):
        self.mod.write("def f(*p):\n    pass\nf()\n")
        for wrong in ("nmae=mod.f", "object"):
            refactoring = restructure.Restructure(
                self.project, "${f}()", "${f}(2)", args={"f": wrong}
            )
            checks = refactoring.make_checks({"f": "mod.f"})
            with self.subTest(wrong), pytest.warns(DeprecationWarning), pytest.raises(
                ValueError, match="constraint"
            ):
                refactoring.get_changes(checks=checks)

    def test_checks_given_as_objects(self):
        self.mod.write("def f(*p):\n    pass\ng = f\nf()\ng()\nprint()\n")
        module = self.project.get_pymodule(self.mod)
        for checks, changed in (
            ({"f": module["f"]}, "f(2)\ng()"),
            ({"f": module["f"].get_object()}, "f(2)\ng()"),
            ({"f.object": module["g"]}, "f(2)\ng(2)"),
            ({"f.object": module["f"].get_object()}, "f(2)\ng(2)"),
        ):
            refactoring = restructure.Restructure(self.project, "${f}()", "${f}(2)")
            with self.subTest(changed), pytest.warns(DeprecationWarning):
                changes = refactoring.get_changes(checks=checks)
            self.assertEqual(
                self.mod.read().replace("f()\ng()", changed),
                changes.changes[0].new_contents,
            )
        for unnamed in (module["g"], module, None):
            refactoring = restructure.Restructure(self.project, "${f}()", "${f}(2)")
            with self.subTest(unnamed), pytest.warns(
                DeprecationWarning
            ), pytest.raises(similarfinder.BadNameInCheckError, match="<f>"):
                refactoring.get_changes(checks={"f": unnamed})

    def test_a_check_that_names_nothing_is_refused(self):
        self.mod.write("f = 1\n")
        refactoring = restructure.Restructure(self.project, "${f}()", "${f}(2)")
        with pytest.raises(similarfinder.BadNameInCheckError, match="mod"):
            refactoring.make_checks({"f": "mod"})

    def test_checks_on_another_wildcard_kind_are_refused(self):
        self.mod.write("def f(): pass\nf()\n")
        refactoring = restructure.Restructure(
            self.project, "${f}()", "${f}(2)", args={"f": ("custom", "payload")}
        )
        checks = refactoring.make_checks({"f.object": "mod.f"})
        with pytest.warns(DeprecationWarning), pytest.raises(
            similarfinder.BadNameInCheckError, match="custom"
        ):
            refactoring.get_changes(checks=checks)

    def test_using_make_checking_builtin_types(self):
        self.mod.write("a = 1 + 1\n")
        refactoring = restructure.Restructure(
            self.project, "${i} + ${i}", "${i} * 2", args={"i": "type=__builtin__.int"}
        )
        self.project.do(refactoring.get_changes())
        self.assertEqual("a = 1 * 2\n", self.mod.read())

    def test_auto_indentation_when_no_indentation(self):
        self.mod.write("a = 2\n")
        refactoring = restructure.Restructure(
            self.project, "${a} = 2", "${a} = 1\n${a} += 1"
        )
        self.project.do(refactoring.get_changes())
        self.assertEqual(
            dedent("""\
                a = 1
                a += 1
            """),
            self.mod.read(),
        )

    def test_auto_indentation(self):
        self.mod.write(dedent("""\
            def f():
                a = 2
        """))
        refactoring = restructure.Restructure(
            self.project, "${a} = 2", "${a} = 1\n${a} += 1"
        )
        self.project.do(refactoring.get_changes())
        self.assertEqual(
            dedent("""\
                def f():
                    a = 1
                    a += 1
            """),
            self.mod.read(),
        )

    def test_auto_indentation_and_not_indenting_blanks(self):
        self.mod.write("def f():\n    a = 2\n")
        refactoring = restructure.Restructure(
            self.project, "${a} = 2", "${a} = 1\n\n${a} += 1"
        )
        self.project.do(refactoring.get_changes())
        self.assertEqual("def f():\n    a = 1\n\n    a += 1\n", self.mod.read())

    def test_importing_names(self):
        self.mod.write("a = 2\n")
        refactoring = restructure.Restructure(
            self.project, "${a} = 2", "${a} = myconsts.two", imports=["import myconsts"]
        )
        self.project.do(refactoring.get_changes())
        self.assertEqual(
            dedent("""\
                import myconsts
                a = myconsts.two
            """),
            self.mod.read(),
        )

    def test_not_importing_names_when_there_are_no_changes(self):
        self.mod.write("a = True\n")
        refactoring = restructure.Restructure(
            self.project, "${a} = 2", "${a} = myconsts.two", imports=["import myconsts"]
        )
        self.project.do(refactoring.get_changes())
        self.assertEqual("a = True\n", self.mod.read())

    def test_match_filter_selects_restructured_matches(self):
        self.mod.write("a = 1\nb = 1\n")
        seen = []

        def match_filter(pymodule, match):
            seen.append(pymodule.get_resource())
            return match.get_region()[0] > 0

        refactoring = restructure.Restructure(
            self.project, "${x} = 1", "${x} = 2", match_filter=match_filter
        )
        self.project.do(refactoring.get_changes())
        self.assertEqual("a = 1\nb = 2\n", self.mod.read())
        self.assertEqual([self.mod, self.mod], seen)

    def test_match_filter_rejecting_every_match_changes_nothing(self):
        self.mod.write("a = 1\n")
        refactoring = restructure.Restructure(
            self.project,
            "${x} = 1",
            "${x} = 2",
            imports=["import myconsts"],
            match_filter=lambda pymodule, match: False,
        )
        self.assertEqual([], refactoring.get_changes().changes)
        self.assertEqual("a = 1\n", self.mod.read())

    def test_hook_annotations_resolve_at_runtime(self):
        hints = typing.get_type_hints(restructure.Restructure.__init__)
        self.assertEqual(
            typing.Optional[restructure.MatchFilter], hints["match_filter"]
        )
        self.assertEqual(
            typing.Optional[restructure.ImportFilter], hints["import_filter"]
        )

    def test_import_filter_selects_added_imports(self):
        self.mod.write("a = 2\n")
        received = []

        def import_filter(resource, imports):
            received.append((resource, imports))
            return [declaration for declaration in imports if "other" not in declaration]

        refactoring = restructure.Restructure(
            self.project,
            "${a} = 2",
            "${a} = myconsts.two",
            imports=["import myconsts", "import other"],
            import_filter=import_filter,
        )
        self.project.do(refactoring.get_changes())
        self.assertEqual(
            dedent("""\
                import myconsts
                a = myconsts.two
            """),
            self.mod.read(),
        )
        self.assertEqual([(self.mod, ["import myconsts", "import other"])], received)

    def test_handling_containing_matches(self):
        self.mod.write("a = 1 / 2 / 3\n")
        refactoring = restructure.Restructure(
            self.project, "${a} / ${b}", "${a} // ${b}"
        )
        self.project.do(refactoring.get_changes())
        self.assertEqual("a = 1 // 2 // 3\n", self.mod.read())

    def test_handling_overlapping_matches(self):
        self.mod.write("a = 1\na = 1\na = 1\n")
        refactoring = restructure.Restructure(self.project, "a = 1\na = 1\n", "b = 1")
        self.project.do(refactoring.get_changes())
        self.assertEqual("b = 1\na = 1\n", self.mod.read())

    def test_preventing_stack_overflow_when_matching(self):
        self.mod.write("1\n")
        refactoring = restructure.Restructure(self.project, "${a}", "${a}")
        self.project.do(refactoring.get_changes())
        self.assertEqual("1\n", self.mod.read())

    def test_performing_a_restructuring_to_all_modules(self):
        mod2 = testutils.create_module(self.project, "mod2")
        self.mod.write("a = 1\n")
        mod2.write("b = 1\n")
        refactoring = restructure.Restructure(self.project, "1", "2 / 1")
        self.project.do(refactoring.get_changes())
        self.assertEqual("a = 2 / 1\n", self.mod.read())
        self.assertEqual("b = 2 / 1\n", mod2.read())

    def test_performing_a_restructuring_to_selected_modules(self):
        mod2 = testutils.create_module(self.project, "mod2")
        self.mod.write("a = 1\n")
        mod2.write("b = 1\n")
        refactoring = restructure.Restructure(self.project, "1", "2 / 1")
        self.project.do(refactoring.get_changes(resources=[mod2]))
        self.assertEqual("a = 1\n", self.mod.read())
        self.assertEqual("b = 2 / 1\n", mod2.read())

    def test_unsure_argument_of_default_wildcard(self):
        self.mod.write(dedent("""\
            def f(p):
                return p * 2
            x = "" * 2
            i = 1 * 2
        """))
        refactoring = restructure.Restructure(
            self.project,
            "${s} * 2",
            "dup(${s})",
            args={"s": {"type": "__builtins__.str", "unsure": True}},
        )
        self.project.do(refactoring.get_changes())
        self.assertEqual(
            dedent("""\
                def f(p):
                    return dup(p)
                x = dup("")
                i = 1 * 2
            """),
            self.mod.read(),
        )

    def test_statement_after_string_and_column(self):
        mod_text = dedent("""\
            def f(x):
              if a == "a": raise Exception("test")
        """)
        self.mod.write(mod_text)
        refactoring = restructure.Restructure(self.project, "${a}", "${a}")
        self.project.do(refactoring.get_changes())
        self.assertEqual(mod_text, self.mod.read())

    @testutils.only_for_versions_higher("3.3")
    def test_yield_from(self):
        mod_text = dedent("""\
            def f(lst):
                yield from lst
        """)
        self.mod.write(mod_text)
        refactoring = restructure.Restructure(
            self.project,
            "yield from ${a}",
            dedent("""\
                for it in ${a}:
                   yield it"""),
        )
        self.project.do(refactoring.get_changes())
        self.assertEqual(
            dedent("""\
            def f(lst):
                for it in lst:
                   yield it
            """),
            self.mod.read(),
        )


@pytest.mark.parametrize(
    "source, pattern, goal, expected",
    [
        ("value = 1 + 1\n", "1 + 1", "2", "value = 2\n"),
        ("x = f(f(a))\n", "f(${p})", "g(${p})", "x = g(g(a))\n"),
        ("value = 1\n", "value = 1", "value = 2", "value = 2\n"),
        ("value = 1\n", "other = 1", "other = 2", "value = 1\n"),
    ],
    ids=["expression", "nested expression", "statement", "no match"],
)
def test_replace_source_text(source, pattern, goal, expected):
    assert restructure.replace(source, pattern, goal) == expected


def test_replace_rejects_an_unknown_wildcard_in_the_goal():
    with pytest.raises(
        similarfinder.BadNameInCheckError, match="Unknown name <missing>"
    ):
        restructure.replace("value = 1\n", "value = ${number}", "value = ${missing}")
