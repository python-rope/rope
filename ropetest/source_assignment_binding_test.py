"""Source binding identity for assignment targets and call keywords."""

from textwrap import dedent

from rope.base import codeanalyze, evaluate
from rope.base.project import Project


def test_string_argument_candidates_follow_lexical_bindings(tmp_path):
    project = Project(str(tmp_path), save_objectdb=False, save_history=False)
    try:
        source = dedent("""\
            name = "outer"
            def invoke(obj, condition):
                name = "first" if condition else "second"
                alias = name
                getattr(obj, alias)()
                invoke_by_name(method=alias)
            receive(name)
            keys = {"run": None}
            getattr(obj, *keys)()
            getattr(obj, *{"reset": None})()
            def shadow(name):
                receive(name)
            a = b
            b = a
            receive(a)
        """)
        resource = project.root.create_file("subject.py")
        resource.write(source)
        index = project.get_pymodule(resource).get_source_binding_index()
        assert index.string_argument_candidates() == (
            (source.index("getattr"), "first"),
            (source.index("getattr"), "second"),
            (source.index("invoke_by_name"), "first"),
            (source.index("invoke_by_name"), "second"),
            (source.index("receive"), "outer"),
            (source.index("getattr(obj, *keys"), "run"),
            (source.index("getattr(obj, *{"), "reset"),
        )
    finally:
        project.close()


def test_unpack_targets_resolve_to_later_references_and_preserve_keywords(tmp_path):
    project = Project(str(tmp_path), save_objectdb=False, save_history=False)
    try:
        source = dedent('''\
            def receive(option=None):
                return option

            def process(value):
                título = "á"
                first, second = value, value
                (left, (middle,
                        last)) = (value, (value, value))
                receive(option=last)
                return first, second, left, middle, last, título
        ''')
        resource = project.root.create_file('subject.py')
        resource.write(source)
        module = project.get_pymodule(resource)
        for name, target in (
            ('second', 'second = value'),
            ('last', 'last)) ='),
            ('título', 'título ='),
        ):
            declared = evaluate.eval_location(module, source.index(target))
            used = evaluate.eval_location(module, source.rindex(name))
            assert declared is not None
            assert declared is used
        parameter = evaluate.eval_location(module, source.index('option=None'))
        keyword = evaluate.eval_location(module, source.index('option=last'))
        assert parameter is not None
        assert keyword is parameter
    finally:
        project.close()


def test_name_offsets_exclude_literals_and_comments_and_include_fstrings():
    source = 'árvore = 1  # árvore\ntext = "árvore"\nprint(fr"{árvore}")\n'
    assert codeanalyze.name_offsets(source, 'árvore') == (
        source.index('árvore'),
        source.rindex('árvore'),
    )


def test_occurrences_share_tokens_until_source_changes(tmp_path, monkeypatch):
    from rope.base.libutils import get_string_module
    from rope.refactor.occurrences import Finder

    project = Project(str(tmp_path), save_objectdb=False, save_history=False)
    try:
        modules = [
            get_string_module(project, f"left = {i}\nright = left\n")
            for i in range(40)
        ]
        scanned = []
        tokenize = codeanalyze._token_names

        def count(source):
            scanned.append(source)
            return tokenize(source)

        monkeypatch.setattr(codeanalyze, "_token_names", count)
        for name, expected in (("left", 2), ("right", 1)):
            finder = Finder(project, name)
            for module in modules:
                assert len(list(finder.find_occurrences(pymodule=module))) == expected
        assert len(scanned) == len(set(scanned))
        changed = get_string_module(project, "right = 0\n")
        assert not list(Finder(project, "left").find_occurrences(pymodule=changed))
    finally:
        project.close()


def test_assignment_docstrings_are_bound_to_the_next_statement(tmp_path):
    project = Project(str(tmp_path), save_objectdb=False, save_history=False)
    try:
        source = dedent('''\
            título: str = "café"
            # Attribute documentation may span physical lines.
            ("short" " description")
            other = 1
            b"binary"
            first = second = 2
            "ambiguous"
        ''')
        resource = project.root.create_file("attributes.py")
        resource.write(source)
        index = project.get_pymodule(resource).get_source_binding_index()
        title, other, chained = index.assignment_layouts()
        assert source[slice(*title.attribute_docstring)] == '("short" " description")'
        assert other.attribute_docstring is None
        assert chained.attribute_docstring is None
    finally:
        project.close()


def test_annotation_context_excludes_the_assignment_value(tmp_path):
    from rope.base.libutils import get_string_module

    project = Project(str(tmp_path), save_objectdb=False, save_history=False)
    try:
        for prefix in ("", "from __future__ import annotations\n"):
            source = prefix + "class C:\n    item: list[Token] = [Token()]\n"
            module = get_string_module(project, source)
            index = module.get_source_binding_index()
            hint = index.context_at(source.index("Token"))
            value = index.context_at(source.rindex("Token"))
            assert hint.role == "variable-annotation"
            assert hint.annotation_owner is module.get_ast().body[-1].body[0]
            assert value.annotation_owner is None
    finally:
        project.close()


def test_runtime_alias_imports_respect_guard_and_type_parameter_identity(tmp_path):
    import sys

    import pytest

    from rope.base.libutils import get_string_module

    if sys.version_info < (3, 12):
        pytest.skip("PEP 695 syntax requires Python 3.12")
    project = Project(str(tmp_path), save_objectdb=False, save_history=False)
    try:
        source = dedent("""\
            from typing import TYPE_CHECKING as check
            if check:
                from pathlib import Path as P, PurePath
                type Static = PurePath
            type Local[P] = P
            type Runtime = tuple[P, ...]
        """)
        index = get_string_module(project, source).get_source_binding_index()
        changes = codeanalyze.ChangeCollector(source)
        for edit in index.runtime_alias_import_edits(lambda *_: "lib.paths"):
            changes.add_change(*edit)
        changed = changes.get_changed()
        assert "from lib import paths" in changed
        assert "from pathlib import PurePath" in changed
        assert "type Local[P] = P" in changed
        assert "type Runtime = tuple[paths.P, ...]" in changed
        revised = get_string_module(project, changed).get_source_binding_index()
        assert revised.runtime_alias_import_edits() == ()
    finally:
        project.close()


def test_runtime_generic_alias_only_for_plain_unsubscriptable_classes(tmp_path):
    import sys

    import pytest

    from rope.base.libutils import get_string_module

    if sys.version_info < (3, 12):
        pytest.skip("PEP 695 syntax requires Python 3.12")
    project = Project(str(tmp_path), save_objectdb=False, save_history=False)
    try:
        project.root.create_file("provider.py").write(
            "class Plain: pass\n"
            "class Generic:\n"
            "    def __class_getitem__(cls, item): return item\n"
            "class Child(Generic): pass\n"
        )
        source = dedent("""\
            from typing import TYPE_CHECKING
            if TYPE_CHECKING:
                import provider as api
            type First = api.Plain[str]
            type Second = api.Child[str]
        """)
        module = get_string_module(project, source)
        changes = codeanalyze.ChangeCollector(source)
        for edit in module.get_source_binding_index().runtime_generic_alias_edits():
            changes.add_change(*edit)
        changed = changes.get_changed()
        assert "types.GenericAlias(api.Plain, str)" in changed
        assert changed.count("type Second = api.Child[str]") == 1
        assert "types.GenericAlias(api.Child" not in changed
    finally:
        project.close()


def test_import_contexts_share_nested_branch_decisions_with_dependencies(tmp_path):
    from rope.base.libutils import get_string_module

    project = Project(str(tmp_path), save_objectdb=False, save_history=False)
    try:
        source = dedent("""\
            import typing as ty
            if ty.TYPE_CHECKING:
                from a import A
                def inner():
                    import b
            if not ty.TYPE_CHECKING:
                import c
            else:
                import d
            def f(ty):
                if ty.TYPE_CHECKING:
                    import e
            item: ty.Literal["value"]
            ref: list["Model"]
        """)
        index = get_string_module(project, source).get_source_binding_index()
        assert [
            (entry.module_name or entry.aliases[0][0], owner, static)
            for entry, owner, static in index.import_contexts()
        ] == [
            ("typing", True, False),
            ("a", True, True),
            ("b", False, True),
            ("c", True, False),
            ("d", True, True),
            ("e", False, False),
        ]
        assert index.import_dependencies("pkg") == (
            {"typing", "c", "e"}, {"a", "a.A", "b", "d"}
        )
        assert index.quoted_annotation_lines() == (14,)
    finally:
        project.close()


def test_direct_definitions_distinguish_rebinding_from_mutation(tmp_path):
    from rope.base.libutils import get_string_module

    project = Project(str(tmp_path), save_objectdb=False, save_history=False)
    try:
        source = dedent("""\
            from provider import first, other
            first, (second, *rest) = values
            class Owner: nested = 1
            async def action(): ...
            def run(): local = 1
            defined: int = 1
            other: int
            obj.attr = 42
            items[[x for x in seq]] = 1
            if flag: optional = 2
        """)
        index = get_string_module(project, source).get_source_binding_index()
        assert index.direct_definition_names() == {
            "first", "second", "rest", "Owner", "action", "run", "defined"
        }
    finally:
        project.close()


def test_guard_resolution_preserves_cleanup_shadowing_and_inline_imports(tmp_path):
    from rope.base.libutils import get_string_module

    project = Project(str(tmp_path), save_objectdb=False, save_history=False)
    try:
        source = dedent("""\
            from builtins import ImportError as Missing
            class ImportError(Exception): pass
            try: import a; import b  # preserve
            except (Missing, ModuleNotFoundError): pass
            try: import c
            except ImportError: pass
            try: import d
            except Missing: pass
            finally: cleanup()
            try: import e
            except Missing: pass
            else: success()
        """)
        index = get_string_module(project, source).get_source_binding_index()
        assert index.import_guard_edits((ImportError, ModuleNotFoundError)) == (
            (3, 4, ("import a; import b  # preserve",)),
        )
    finally:
        project.close()


def test_direct_bindings_keep_captured_aliases_and_competing_providers(tmp_path):
    from rope.base.libutils import get_string_module

    project = Project(str(tmp_path), save_objectdb=False, save_history=False)
    try:
        module = get_string_module(project, dedent("""\
            from pkg import T
            old = T
            T = int
            fresh: type = T
            from first import X
            from second import X
            import pkg.left
            def inner():
                from first import X
                import pkg.right
                import other
                from pkg import fresh
                import pkg.left
        """))
        index = module.get_source_binding_index()
        assert index.direct_alias_name("old") == "old"
        assert index.direct_alias_name("fresh") == "int"
        body = module.get_ast().body
        inline = body[-1].body
        assert [
            index.competing_import_matches(node, node.names[0]) for node in inline
        ] == [False, False, None, False, True]
        assert index.compatible_import(inline[1], inline[1].names[0], body[-2])
    finally:
        project.close()
