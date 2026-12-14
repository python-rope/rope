from textwrap import dedent

from rope.base import libutils
from rope.base.project import get_no_project


def subject(source):
    return libutils.get_string_module(get_no_project(), dedent(source))


def test_import_binding_owner():
    mod = subject("""\
        from original import value
        def replace():
            global value
            from replacement import value, helper
            return value, helper
    """)
    root = mod.get_scope()
    child, = root.get_scopes()
    assert child.lookup("value") is root.lookup("value")
    assert child.lookup("helper") is not root.lookup("helper")


def test_nonlocal_import_binding_owner():
    mod = subject("""\
        def outer():
            import first as item
            def inner():
                nonlocal item
                import second as item
                return item
    """)
    outer, = mod.get_scope().get_scopes()
    inner, = outer.get_scopes()
    assert inner.lookup("item") is outer.lookup("item")


def test_local_alias_shadows_module_name():
    mod = subject("""\
        import original as item
        def local():
            import replacement as item
    """)
    root = mod.get_scope()
    child, = root.get_scopes()
    assert child.lookup("item").module_name == "replacement"
    assert root.lookup("item").module_name == "original"


def test_nonlocal_import_skips_class():
    mod = subject("""\
        def outer(item):
            class Nested:
                import shadow as item
                def local(self):
                    nonlocal item
                    from replacement import value as item, second
    """)
    outer, = mod.get_scope().get_scopes()
    cls, = outer.get_scopes()
    inner, = cls.get_scopes()
    assert inner.lookup("item") is outer.lookup("item")
    assert cls.lookup("item") is not outer.lookup("item")
    assert inner.lookup("second").imported_name == "second"


def test_import_bindings_partition_each_alias_by_lexical_owner():
    mod = subject("""\
        import pkg.child
        from base import value
        def outer(item):
            def inner():
                global value
                nonlocal item
                from .helpers import one as value, two as item, three
            return inner
        def sibling():
            from alternate import value
    """)
    index = mod.get_source_binding_index()
    outer, sibling = mod.get_scope().get_scopes()
    inner, = outer.get_scopes()
    root = index.import_bindings()
    assert set(root) == {"pkg", "value"}
    assert [layout.module_name for layout in root["value"]] == ["base", "helpers"]
    assert index.import_bindings(outer) == {"item": (root["value"][1],)}
    assert index.import_bindings(inner) == {"three": (root["value"][1],)}
    assert index.import_bindings(sibling)["value"][0].module_name == "alternate"
    assert len(index.import_layouts()) == 4


def test_import_bindings_preserve_competing_declarations():
    mod = subject("""\
        if enabled:
            import first as dep
        else:
            from other import dep
        from third import *
    """)
    index = mod.get_source_binding_index()
    assert index.import_bindings() == {"dep": index.import_layouts()[:2]}


def test_direct_import_layouts_exclude_nested_statements():
    mod = subject("""\
        import direct; import second
        if enabled: import conditional
        try:
            import optional
        except ImportError:
            pass
        def f():
            import local
            if enabled: import guarded
            global replacement
            import replacement
    """)
    index = mod.get_source_binding_index()
    root = mod.get_scope()
    function, = root.get_scopes()
    assert len(index.import_layouts()) == 7
    assert [item.aliases[0][0] for item in index.import_layouts(scope=root)] == [
        "direct", "second"
    ]
    assert [item.aliases[0][0] for item in index.import_layouts(scope=function)] == [
        "local", "replacement"
    ]
    assert set(index.import_bindings()) == {
        "direct", "second", "conditional", "optional", "replacement"
    }


def test_name_references_respect_binding_and_native_spans():
    mod = subject("""\
        from pkg import value as δ
        def shadow(δ):
            return δ
        def use():
            return f"literal.attribute {δ.attribute}"
        def clear():
            global δ
            del δ
    """)
    index = mod.get_source_binding_index()
    shadow = mod.get_scope().get_scopes()[0]
    refs = index.name_references("δ")
    assert [ref.context.access for ref in refs] == ["read", "delete"]
    assert all(mod.source_code[ref.start:ref.end] == "δ" for ref in refs)
    assert len(index.name_references("δ", shadow)) == 1
    assert not index.name_references("attribute")
    assert index.accessed_names() == {"δ", "attribute"}
    assert mod.get_occurrence_names() == {"value", "δ", "attribute"}


def test_quoted_cast_types_resolve_the_callee_and_ignore_values():
    source = """from typing import cast as convert
import typing as ty
convert("m.A", None)
ty.cast(typ="m.B", val="m.C")
convert(list["m.D"], [])
def f(convert):
    return convert("m.E", None)
"""
    index = subject(source).get_source_binding_index()
    refs = index.quoted_annotation_references("m")
    assert sorted(start for start, *_ in refs) == [
        source.index(name) for name in ("m.A", "m.B", "m.D")
    ]


def test_external_assignment_keeps_import_identity():
    for source, nested in (
        ("import a as x\ndef f():\n global x\n x=2\n return x\n", False),
        ("def outer():\n import a as x\n def f():\n  nonlocal x\n  x=2\n  return x\n", True),
    ):
        module = subject(source)
        scope = module.get_scope()
        if nested:
            scope, = scope.get_scopes()
        child, = scope.get_scopes()
        assert child.lookup("x") is scope.lookup("x")
        refs = module.get_source_binding_index().name_references("x", scope)
        assert [ref.context.access for ref in refs] == ["write", "read"]


def test_version_branch_requires_an_earlier_unambiguous_import():
    from rope.base import pyobjects

    body = "class Yes: pass\nclass No: pass\nif s.version_info >= (3,):\n result=Yes\nelse:\n result=No\n"
    direct = "import sys as s\n"
    module = subject(direct + body)
    assert module["result"].get_object() is module["Yes"].get_object()
    for source in (
        body + direct,
        "if flag:\n import fake as s\nelse:\n import sys as s\n" + body,
        direct + "s.version_info=(0,)\n" + body,
    ):
        assert subject(source)["result"].get_object() is pyobjects.get_unknown()
