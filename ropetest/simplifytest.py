import unittest

from rope.base import simplify
from ropetest.testutils import only_for_versions_higher


class SimplifyTest(unittest.TestCase):
    def test_trivial_case(self):
        self.assertEqual("", simplify.real_code(""))

    def test_empty_strs(self):
        code = 's = ""\n'
        self.assertEqual(code, simplify.real_code(code))

    def test_blanking_strs(self):
        code = 's = "..."\n'
        self.assertEqual('s = "   "\n', simplify.real_code(code))

    def test_changing_to_double_quotes(self):
        code = "s = ''\n"
        self.assertEqual('s = ""\n', simplify.real_code(code))

    def test_changing_to_double_quotes2(self):
        code = 's = """\n"""\n'
        self.assertEqual('s = "     "\n', simplify.real_code(code))

    def test_removing_comments(self):
        code = "# c\n"
        self.assertEqual("   \n", simplify.real_code(code))

    def test_removing_comments_that_contain_strings(self):
        code = '# "c"\n'
        self.assertEqual("     \n", simplify.real_code(code))

    def test_removing_strings_containing_comments(self):
        code = '"#c"\n'
        self.assertEqual('"  "\n', simplify.real_code(code))

    def test_joining_implicit_continuations(self):
        code = "(\n)\n"
        self.assertEqual("( )\n", simplify.real_code(code))

    def test_joining_explicit_continuations(self):
        code = "1 + \\\n 2\n"
        self.assertEqual("1 +    2\n", simplify.real_code(code))

    def test_replacing_tabs(self):
        code = "1\t+\t2\n"
        self.assertEqual("1 + 2\n", simplify.real_code(code))

    def test_replacing_semicolons(self):
        code = "a = 1;b = 2\n"
        self.assertEqual("a = 1\nb = 2\n", simplify.real_code(code))

    def test_simplifying_f_string(self):
        code = 's = f"..{hello}.."\n'
        self.assertEqual('s = f"..{hello}.."\n', simplify.real_code(code))

    def test_simplifying_f_string_containing_quotes(self):
        code = """s = f"..'{hello}'.."\n"""
        self.assertEqual("""s = f"..'{hello}'.."\n""", simplify.real_code(code))

    def test_simplifying_uppercase_f_string_containing_quotes(self):
        code = """s = Fr"..'{hello}'.."\n"""
        self.assertEqual("""s = Fr"..'{hello}'.."\n""", simplify.real_code(code))

    @only_for_versions_higher("3.12")
    def test_template_literal_brackets_do_not_fold_following_lines(self):
        for template in (
            'f"[{x}"',
            'f"({n} items"',
            r'f"\x1b[K{x}"',
            'f"{{"',
            'f"{x:>[}"',
            'f"{data["["]}"',
            'f"{[1, 2][0]}"',
            'f"{x:{width}}"',
        ):
            with self.subTest(template=template):
                code = template + "\ndef g():\n    return 1\n"
                self.assertEqual(code, simplify.real_code(code))

    @only_for_versions_higher("3.12")
    def test_multiline_template_field_still_folds_its_internal_newline(self):
        code = 'f"[{1 +\n2}"\ndef g(): pass\n'
        self.assertEqual('f"[{1 + 2}"\ndef g(): pass\n', simplify.real_code(code))

    @only_for_versions_higher("3.12")
    def test_later_unclosed_parenthesis_does_not_disable_template_scan(self):
        code = 'f"[{x}"\ndef g(): pass\n(\n'
        self.assertEqual('f"[{x}"\ndef g(): pass\n( ', simplify.real_code(code))
