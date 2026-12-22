import contextlib
import io
import pathlib
import typing
import unittest

from rope.contrib.autoimport import parse
from rope.contrib.autoimport.defs import Name, NameType, PartialName, Source
from ropetest import testutils


class ParseTest(unittest.TestCase):
    def test_typing_names(self):
        names = list(parse.get_names_from_file(pathlib.Path(typing.__file__)))
        self.assertIn(PartialName("Text", NameType.Variable), names)

    def test_invalid_source_file_is_skipped_without_writing_to_stdout(self):
        source = testutils.make_tmp_dir(self) / "invalid.py"
        source.write_text("€ = 2\n", encoding="utf-8")

        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout), self.assertLogs(
            parse.__name__, level="DEBUG"
        ) as logs:
            self.assertEqual([], list(parse.get_names_from_file(source)))

        self.assertEqual("", stdout.getvalue())
        self.assertIn(f"Skipping invalid source file {source}", "\n".join(logs.output))

    def test_find_sys(self):
        names = list(parse.get_names_from_compiled("sys", Source.BUILTIN))
        self.assertIn(Name("exit", "sys", "sys", Source.BUILTIN, NameType.Function), names)

    def test_find_underlined(self):
        names = list(parse.get_names_from_compiled("os", Source.BUILTIN, underlined=True))
        self.assertIn(Name("_exit", "os", "os", Source.BUILTIN, NameType.Function), names)
