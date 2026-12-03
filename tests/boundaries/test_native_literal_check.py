"""Test a narrow source lexer only; never execute a C#/Swift/Kotlin compiler."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("caption_literal_check", ROOT / "tooling/native_literal_check.py")
check = importlib.util.module_from_spec(spec); spec.loader.exec_module(check)


class NativeLiteralTests(unittest.TestCase):
    def test_accidental_newline_is_rejected_in_all_three_languages(self):
        for suffix in (".cs", ".swift", ".kt"):
            with self.subTest(suffix=suffix):
                errors = check.check_literals('let value = "captions\ncontinued"', suffix)
                self.assertTrue(any(error["code"] == "physical_newline_in_regular_literal" for error in errors))
                self.assertEqual(errors[0]["line"], 1)

    def test_escaped_newlines_quotes_and_unicode_are_ordinary_data(self):
        for suffix in (".cs", ".swift", ".kt"):
            self.assertEqual(check.check_literals('value = "临时字幕 \\n \\"quoted\\" 😀"\n', suffix), [])

    def test_comments_and_explicit_multiline_literals_are_not_compiler_claims(self):
        text = '// "ignored\n/* " comment\n ignored */\nvalue = """multi\nline"""\n'
        for suffix in (".cs", ".swift", ".kt"):
            self.assertEqual(check.check_literals(text, suffix), [])
        self.assertEqual(check.check_literals('value = @"multi\nline ""quote""";', ".cs"), [])

    def test_nested_comments_supported_only_where_the_language_supports_them(self):
        text = '/* outer /* inner */ " still comment */\nlet value = "ok"'
        for suffix in (".swift", ".kt"):
            self.assertEqual(check.check_literals(text, suffix), [])

    def test_crlf_newline_is_reported_once_without_a_native_parser(self):
        errors = check.check_literals('let value = "captions\r\ncontinued"', ".swift")
        self.assertEqual(errors[0], {"line": 1, "code": "physical_newline_in_regular_literal"})

    def test_unclosed_quote_is_reported_without_native_code_execution(self):
        self.assertEqual(check.check_literals('let value = "missing', ".swift"),
                         [{"line": 1, "code": "unclosed_regular_literal"}])
        self.assertEqual(check.check_literals('ignored "', ".py"), [])


if __name__ == "__main__": unittest.main()
