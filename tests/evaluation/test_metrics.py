"""Synthetic, offline-only contract tests; these are not ASR quality evidence."""

from itertools import product
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tooling.offline_evaluation.metrics import (
    MetricError,
    align_characters,
    nearest_rank,
    normalize_source,
    summarize_latency,
)


def full_matrix_oracle(reference, hypothesis):
    """Independent small-input oracle: scalar matrix, then explicit backtrack."""
    rows, columns = len(reference), len(hypothesis)
    costs = [[0] * (columns + 1) for _ in range(rows + 1)]
    for row in range(rows + 1):
        costs[row][0] = row
    for column in range(columns + 1):
        costs[0][column] = column
    for row in range(1, rows + 1):
        for column in range(1, columns + 1):
            costs[row][column] = min(
                costs[row - 1][column - 1]
                + (reference[row - 1] != hypothesis[column - 1]),
                costs[row - 1][column] + 1,
                costs[row][column - 1] + 1,
            )
    substitutions = deletions = insertions = 0
    row, column = rows, columns
    while row or column:
        if row and column and costs[row][column] == (
            costs[row - 1][column - 1]
            + (reference[row - 1] != hypothesis[column - 1])
        ):
            substitutions += reference[row - 1] != hypothesis[column - 1]
            row -= 1
            column -= 1
        elif row and costs[row][column] == costs[row - 1][column] + 1:
            deletions += 1
            row -= 1
        else:
            insertions += 1
            column -= 1
    return {
        "reference_units": rows,
        "hypothesis_units": columns,
        "substitutions": substitutions,
        "deletions": deletions,
        "insertions": insertions,
        "distance": costs[rows][columns],
        "cer": costs[rows][columns] / rows if rows else None,
    }


class MetricsTests(unittest.TestCase):
    def assert_metric_error(self, code, function, *args, **kwargs):
        with self.assertRaises(MetricError) as caught:
            function(*args, **kwargs)
        self.assertIsInstance(caught.exception, ValueError)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(str(caught.exception), code)
        self.assertEqual(caught.exception.args, (code,))

    def test_metric_error_codes_are_fixed(self):
        for code in ("metric_invalid_text", "metric_invalid_input", "metric_budget"):
            error = MetricError(code)
            self.assertIsInstance(error, ValueError)
            self.assertEqual(error.code, code)
            self.assertEqual(str(error), code)
        self.assertEqual(str(MetricError("private input")), "metric_invalid_input")
        self.assertEqual(str(MetricError(None)), "metric_invalid_input")

    def test_normalize_nfc_and_content_preservation(self):
        text = " e\u0301 A,a!? 口語字嘅咗係喺 裏里 １２3 a "
        expected = "éA,a!?口語字嘅咗係喺裏里１２3a"
        self.assertEqual(normalize_source(text), expected)
        self.assertEqual(normalize_source(expected), expected)
        self.assertNotEqual(normalize_source("Aa"), normalize_source("aa"))
        self.assertEqual(normalize_source(""), "")

    def test_normalize_removes_all_unicode_whitespace(self):
        whitespace = (
            "\t\n\v\f\r\x1c\x1d\x1e\x1f \x85\xa0\u1680"
            "\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
            "\u2028\u2029\u202f\u205f\u3000"
        )
        self.assertTrue(all(character.isspace() for character in whitespace))
        self.assertEqual(normalize_source(whitespace), "")
        self.assertEqual(normalize_source(whitespace + "A，a" + whitespace), "A，a")

    def test_normalize_rejects_non_actual_strings_utf8_and_controls(self):
        class TextSubclass(str):
            pass

        invalid = [
            None, b"text", 0, True, [], TextSubclass("text"),
            "\ud800", "\udfff", "A\x00B", "\x08", "\x7f", "\x9f",
            "\u200b", "\u200d", "\ufeff", "\u202e", "\U000e0001",
        ]
        for value in invalid:
            with self.subTest(value=repr(value)):
                self.assert_metric_error("metric_invalid_text", normalize_source, value)

    def test_normalize_enforces_original_and_normalized_codepoint_limits(self):
        self.assertEqual(normalize_source("😀" * 2000), "😀" * 2000)
        for value in ("a" * 2001, " " * 2001, "e\u0301" * 1001):
            self.assert_metric_error("metric_invalid_text", normalize_source, value)
        # U+0344 expands to two combining codepoints under NFC.
        self.assertEqual(len(normalize_source("\u0344" * 1000)), 2000)
        self.assert_metric_error("metric_invalid_text", normalize_source, "\u0344" * 1001)

    def test_align_identity_normalization_and_codepoint_output(self):
        result = align_characters("e\u0301 😀 a\u20dd", "é😀a\u20dd")
        self.assertEqual(result, {
            "reference_units": 4, "hypothesis_units": 4,
            "substitutions": 0, "deletions": 0, "insertions": 0,
            "distance": 0, "cer": 0.0,
        })
        self.assertTrue(all(type(value) is int for key, value in result.items() if key != "cer"))
        self.assertEqual(align_characters("A!", "a?")["substitutions"], 2)
        self.assertEqual(align_characters("裏嘅", "里既")["distance"], 2)

    def test_align_substitution_insertion_and_deletion(self):
        cases = [("abc", "axc", (1, 0, 0)), ("ac", "abc", (0, 0, 1)),
                 ("abc", "ac", (0, 1, 0)), ("kitten", "sitting", (2, 0, 1))]
        for reference, hypothesis, expected in cases:
            with self.subTest(reference=reference, hypothesis=hypothesis):
                result = align_characters(reference, hypothesis)
                self.assertEqual(tuple(result[key] for key in
                                       ("substitutions", "deletions", "insertions")), expected)
                self.assertEqual(result["distance"], sum(expected))

    def test_align_cer_can_exceed_one(self):
        result = align_characters("a", "bbbb")
        self.assertEqual(result["substitutions"], 1)
        self.assertEqual(result["insertions"], 3)
        self.assertEqual(result["distance"], 4)
        self.assertEqual(result["cer"], 4.0)

    def test_align_empty_denominator_and_zero_cell_paths(self):
        self.assertEqual(align_characters(" \t", "😀a", max_cells=1), {
            "reference_units": 0, "hypothesis_units": 2, "substitutions": 0,
            "deletions": 0, "insertions": 2, "distance": 2, "cer": None,
        })
        self.assertEqual(align_characters("", "")["cer"], None)
        self.assertEqual(align_characters("", "a" * 2000, max_cells=1)["distance"], 2000)
        deleted = align_characters("a" * 2000, " \n", max_cells=1)
        self.assertEqual((deleted["distance"], deleted["deletions"], deleted["cer"]), (2000, 2000, 1.0))

    def test_align_diagonal_then_deletion_then_insertion_ties(self):
        diagonal = align_characters("ab", "ba")
        self.assertEqual((diagonal["substitutions"], diagonal["deletions"],
                          diagonal["insertions"]), (2, 0, 0))
        deletion = align_characters("abab", "baaba")
        self.assertEqual((deletion["substitutions"], deletion["deletions"],
                          deletion["insertions"]), (0, 1, 2))
        reverse = align_characters("abbab", "baba")
        self.assertEqual((reverse["substitutions"], reverse["deletions"],
                          reverse["insertions"]), (2, 1, 0))

    def test_align_matches_independent_full_matrix_oracle(self):
        words = ["".join(characters) for length in range(4)
                 for characters in product("ab😀", repeat=length)]
        for reference in words:
            for hypothesis in words:
                with self.subTest(reference=reference, hypothesis=hypothesis):
                    result = align_characters(reference, hypothesis)
                    self.assertEqual(result, full_matrix_oracle(reference, hypothesis))
                    self.assertEqual(result["distance"], result["substitutions"]
                                     + result["deletions"] + result["insertions"])
                    self.assertEqual(result["hypothesis_units"] - result["reference_units"],
                                     result["insertions"] - result["deletions"])

    def test_align_work_budget_boundaries(self):
        self.assertEqual(align_characters("a b", "c d", max_cells=4)["distance"], 2)
        self.assert_metric_error("metric_budget", align_characters, "ab", "cd", max_cells=3)
        self.assertEqual(align_characters("a" * 1000, "a" * 1000)["distance"], 0)
        self.assert_metric_error("metric_budget", align_characters, "a" * 1001, "a" * 1000)
        self.assertEqual(align_characters("a" * 2000, "b" * 2000,
                                         max_cells=4_000_000)["distance"], 2000)

    def test_align_rejects_invalid_text_and_budget_parameters(self):
        class IntSubclass(int):
            pass

        for budget in (False, True, 0, -1, 4_000_001, 1.0, None, "4", IntSubclass(4)):
            with self.subTest(budget=repr(budget)):
                self.assert_metric_error("metric_invalid_input", align_characters, "", "", max_cells=budget)
        for reference, hypothesis in ((None, "a"), ("a", "\u200b"), ("a" * 2001, "")):
            self.assert_metric_error("metric_invalid_text", align_characters, reference, hypothesis)

    def test_nearest_rank_numeric_order_and_ceiling(self):
        self.assertEqual(nearest_rank([100, 2, 12, 1, 11], 50), 11)
        self.assertEqual(nearest_rank(list(range(20, 0, -1)), 95), 19)
        self.assertEqual(nearest_rank(list(range(21, 0, -1)), 95), 20)
        self.assertEqual(nearest_rank(list(range(21, 0, -1)), 99), 21)
        self.assertEqual(nearest_rank([0, 0, 4, 4], 50), 0)

    def test_nearest_rank_empty_tuple_and_nonmutation(self):
        values = [9, 1, 3, 2]
        original = values.copy()
        for percentile in (50, 95, 99):
            self.assertEqual(nearest_rank(values, percentile), nearest_rank(tuple(values), percentile))
            self.assertIsNone(nearest_rank([], percentile))
            self.assertIsNone(nearest_rank((), percentile))
            self.assertEqual(nearest_rank([7], percentile), 7)
        self.assertEqual(values, original)

    def test_nearest_rank_strict_values_containers_and_percentiles(self):
        class IntSubclass(int):
            pass

        for value in (True, False, -1, 2**53, 1.0, float("nan"), float("inf"), "1", None, IntSubclass(1)):
            for container in ([value], (value,)):
                self.assert_metric_error("metric_invalid_input", nearest_rank, container, 50)
        for values in (None, "123", {1, 2}, {"x": 1}, iter([1]), range(3)):
            self.assert_metric_error("metric_invalid_input", nearest_rank, values, 50)
        for percentile in (True, False, 0, 49, 51, 100, 50.0, float("nan"), "95", None, IntSubclass(50)):
            self.assert_metric_error("metric_invalid_input", nearest_rank, [], percentile)

    def test_nearest_rank_and_summary_count_and_safe_integer_limits(self):
        values = [0] * 99_999 + [2**53 - 1]
        self.assertEqual(nearest_rank(values, 99), 0)
        self.assertEqual(nearest_rank([2**53 - 1], 50), 2**53 - 1)
        summary = summarize_latency(values)
        self.assertEqual((summary["count"], summary["min_ms"], summary["max_ms"]),
                         (100_000, 0, 2**53 - 1))
        for function, args in ((nearest_rank, ([0] * 100_001, 50)),
                               (summarize_latency, ([0] * 100_001,))):
            self.assert_metric_error("metric_invalid_input", function, *args)

    def test_summarize_latency_fields_and_nonmutation(self):
        values = list(range(100, 0, -1))
        original = values.copy()
        expected = {"count": 100, "p50_ms": 50, "p95_ms": 95,
                    "p99_ms": 99, "min_ms": 1, "max_ms": 100}
        self.assertEqual(summarize_latency(values), expected)
        self.assertEqual(summarize_latency(tuple(values)), expected)
        self.assertEqual(values, original)

    def test_summarize_latency_empty_and_strict_inputs(self):
        expected = {"count": 0, "p50_ms": None, "p95_ms": None,
                    "p99_ms": None, "min_ms": None, "max_ms": None}
        self.assertEqual(summarize_latency([]), expected)
        self.assertEqual(summarize_latency(()), expected)
        for values in (None, "1", [float("nan")], [float("inf")], [1.5], [True], [-1], [2**53]):
            self.assert_metric_error("metric_invalid_input", summarize_latency, values)


if __name__ == "__main__":
    unittest.main()
