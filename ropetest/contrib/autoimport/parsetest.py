import logging

import pytest

from rope.contrib.autoimport import parse
from rope.contrib.autoimport.defs import Name, NameType, PartialName, Source


def test_typing_names(typing_path):
    names = list(parse.get_names_from_file(typing_path))
    assert PartialName("Text", NameType.Variable) in names


def test_invalid_source_file_is_skipped_without_writing_to_stdout(tmp_path, caplog, capsys):
    source = tmp_path / "invalid.py"
    source.write_text("€ = 2\n", encoding="utf-8")

    with caplog.at_level(logging.DEBUG, logger=parse.__name__):
        assert list(parse.get_names_from_file(source)) == []

    assert capsys.readouterr().out == ""
    assert f"Skipping invalid source file {source}" in caplog.text


def test_find_sys():
    names = list(parse.get_names_from_compiled("sys", Source.BUILTIN))
    assert Name("exit", "sys", "sys", Source.BUILTIN, NameType.Function) in names


def test_find_underlined():
    names = list(parse.get_names_from_compiled("os", Source.BUILTIN, underlined=True))
    assert Name("_exit", "os", "os", Source.BUILTIN, NameType.Function) in names


@pytest.mark.parametrize(
    ("source_text", "expected"),
    [
        ("from .sub import helper\n", "helper"),
        ("from .sub import helper as h\n", "h"),
    ],
)
def test_names_from_relative_import(tmp_path, source_text, expected):
    source = tmp_path / "mod.py"
    source.write_text(source_text, encoding="utf-8")
    names = list(
        parse.get_names_from_file(
            source, package_name="pkg", process_imports=True
        )
    )
    assert PartialName(expected, NameType.Variable) in names


@pytest.mark.parametrize(
    ("source_text", "package_name"),
    [
        ("from os import path\n", "pkg"),  # absolute import: level == 0
        ("from . import helper\n", "pkg"),  # bare relative: no module
        # Same package: guards the == fix in _names_from_importfrom.
        # A plain "pkg" literal is enough here, since
        # node.module.split(".")[0] always creates a new string object.
        ("from .pkg import thing\n", "pkg"),
    ],
)
def test_import_is_skipped(tmp_path, source_text, package_name):
    source = tmp_path / "mod.py"
    source.write_text(source_text, encoding="utf-8")
    assert (
        list(
            parse.get_names_from_file(
                source, package_name=package_name, process_imports=True
            )
        )
        == []
    )


def test_underlined_import_name_is_skipped_by_default(tmp_path):
    source = tmp_path / "mod.py"
    source.write_text("from .sub import _private\n", encoding="utf-8")
    assert (
        list(
            parse.get_names_from_file(
                source, package_name="pkg", process_imports=True
            )
        )
        == []
    )
    names = list(
        parse.get_names_from_file(
            source, package_name="pkg", process_imports=True, underlined=True
        )
    )
    assert PartialName("_private", NameType.Variable) in names


def test_imports_ignored_without_process_imports(tmp_path):
    source = tmp_path / "mod.py"
    source.write_text("from . import helper\n", encoding="utf-8")
    assert list(parse.get_names_from_file(source, package_name="pkg")) == []
