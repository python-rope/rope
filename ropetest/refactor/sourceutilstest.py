import unittest

from rope.refactor import sourceutils


class IndentLinesTest(unittest.TestCase):
    def test_only_indents_at_newlines(self):
        for char in "\x0c\x1c\x85\u2028":
            with self.subTest(char=char):
                code = f"x = 'a{char}  b'\n"
                self.assertEqual("    " + code, sourceutils.indent_lines(code, 4))
                self.assertEqual(code, sourceutils.indent_lines("    " + code, -4))

    def test_indents_after_a_form_feed(self):
        self.assertEqual(
            "    def f():\n\n\x0c        pass\n",
            sourceutils.indent_lines("def f():\n\x0c\n\x0c    pass\n", 4),
        )

    def test_dedents_after_a_form_feed(self):
        self.assertEqual(
            "    if x:\n\x0c        pass\n",
            sourceutils.indent_lines("        if x:\n\x0c            pass\n", -4),
        )

    def test_fixing_indentation_after_a_form_feed(self):
        self.assertEqual(
            "if x:\n\x0c    pass\n",
            sourceutils.fix_indentation("    if x:\n\x0c        pass\n", 0),
        )


class GroupExpressionTest(unittest.TestCase):
    def _group(self, source, expression):
        start = source.index("var")
        end = start + len("var")
        return sourceutils.group_expression(source, start, end, expression)

    def test_adds_parentheses_where_needed(self):
        self.assertEqual("(1 + 2)", self._group("var * 3", "1 + 2"))
        self.assertEqual("1 + 2", self._group("var", "1 + 2"))

    def test_only_drops_a_comment_at_the_end(self):
        for expression, expected in [
            ("1  # one", "1"),
            ("'# a' + b  # a", "('# a' + b)"),
            ("(1  # one\n)", "(1  # one\n)"),
            ("(1 +  # one\n 2)  # two", "(1 +  # one\n 2)"),
        ]:
            with self.subTest(expression=expression):
                self.assertEqual(expected, self._group("var * 3", expression))

    def test_leaves_code_that_cannot_be_parsed_alone(self):
        self.assertEqual("1 + 2", self._group("var * (", "1 + 2"))
        self.assertEqual("1 +", self._group("var * 3", "1 +"))


class StripTrailingCommentTest(unittest.TestCase):
    def test_leaves_code_that_cannot_be_tokenized_alone(self):
        source = "total(1,  # subtotal"
        self.assertEqual(source, sourceutils.strip_trailing_comment(source))


class SimpleStatementEndTest(unittest.TestCase):
    def test_code_that_cannot_be_tokenized(self):
        source = "total(1; 2"
        self.assertEqual(
            len(source), sourceutils.simple_statement_end(source, 0, len(source))
        )
