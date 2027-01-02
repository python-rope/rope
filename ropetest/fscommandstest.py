import tokenize
import unittest
from codecs import BOM_UTF8
from unittest.mock import patch

from rope.base import fscommands


class SourceEncodingTest(unittest.TestCase):
    def _assert_round_trip(self, contents, data):
        self.assertEqual((contents, "\n"), fscommands.file_data_to_unicode(data))
        self.assertEqual(data, fscommands.unicode_to_file_data(contents))

    def test_no_coding_line_means_utf8(self):
        self._assert_round_trip("# Matěj\n", "# Matěj\n".encode())
        self.assertEqual("utf-8", fscommands.read_str_coding("x = 1\n"))

    def test_coding_line_on_the_first_line(self):
        contents = "# coding: iso-8859-2 ř\nx = 1\n"
        self._assert_round_trip(contents, contents.encode("iso-8859-2"))

    def test_coding_line_on_the_second_line(self):
        contents = "#!/usr/bin/python\n# coding: iso-8859-2\n# ř\n"
        self._assert_round_trip(contents, contents.encode("iso-8859-2"))

    def test_non_utf8_bytes_before_the_coding_line(self):
        contents = "# Matěj\n# coding: iso-8859-2\n# ř\n"
        self._assert_round_trip(contents, contents.encode("iso-8859-2"))

    def test_only_ascii_is_given_to_detect_encoding(self):
        # Some Python versions reject other bytes even with a coding line.
        lines = []

        def detect_encoding(readline):
            lines.extend(iter(readline, b""))
            return "iso-8859-2", lines

        data = "# Matěj\n# coding: iso-8859-2\n# ř\n".encode("iso-8859-2")
        with patch.object(tokenize, "detect_encoding", detect_encoding):
            fscommands.read_str_coding(data)
        self.assertEqual([b"# Mat?j\n", b"# coding: iso-8859-2"], lines)

    def test_coding_line_after_code_is_ignored(self):
        contents = "x = 1\n# coding: iso-8859-2\n# ř\n"
        self._assert_round_trip(contents, contents.encode())

    def test_non_utf8_bytes_without_a_coding_line_are_read_as_latin1(self):
        contents, _ = fscommands.file_data_to_unicode(b"# \xef\n")
        self.assertEqual("# \xef\n", contents)

    def test_unknown_encoding(self):
        contents, _ = fscommands.file_data_to_unicode(b"# coding: foo\n# \xef\n")
        self.assertEqual("# coding: foo\n# \xef\n", contents)
        with self.assertRaises(SyntaxError):
            fscommands.read_str_coding(contents)

    def test_bom_wins_over_a_conflicting_coding_line(self):
        contents = "# coding: latin-1\n# ř\n"
        data = BOM_UTF8 + contents.encode()
        self.assertEqual((contents, "\n"), fscommands.file_data_to_unicode(data))
        self.assertEqual(
            data, fscommands.unicode_to_file_data(contents, preserve_utf8_bom=True)
        )
        self.assertEqual(data, fscommands.unicode_to_file_data("\ufeff" + contents))
        with self.assertRaises(SyntaxError):
            fscommands.read_str_coding(data)

    def test_bom_is_not_doubled(self):
        data = BOM_UTF8 + b"x = 1\n"
        for contents in ["x = 1\n", "\ufeffx = 1\n"]:
            with self.subTest(contents=contents):
                self.assertEqual(
                    data,
                    fscommands.unicode_to_file_data(contents, preserve_utf8_bom=True),
                )
