"""Frozen-v1 schema tests: generated toy strings only, never a real corpus."""

from copy import deepcopy
import unittest
from unittest.mock import patch

from tooling.offline_evaluation.schema import (
    EvaluationSchemaError,
    validate_reference,
    validate_results,
)


INVALID = "eval_schema_invalid"


def reference_item(item_id="item_1", **updates):
    item = {
        "id": item_id,
        "split": "holdout",
        "speaker_id": "speaker_1",
        "source_group": "group_1",
        "strata": ["near_field"],
        "reference_status": "scorable",
        "source_text": "a",
        "duration_ms": 1,
        "latency_group": "warm",
    }
    item.update(updates)
    return item


def reference_doc(count=1, **item_updates):
    return {
        "schema_version": 1,
        "dataset_id": "toy_dataset",
        "kind": "synthetic",
        "authorization": {"basis": "synthetic"},
        "normalization": "nfc-drop-whitespace-v1",
        "items": [reference_item(f"item_{index + 1}", **item_updates) for index in range(count)],
    }


def review(reviewer_id="reviewer_1", fidelity=5, major_errors=None):
    return {
        "reviewer_id": reviewer_id,
        "fidelity": fidelity,
        "major_errors": [] if major_errors is None else major_errors,
    }


def result_item(item_id="item_1", asr_text="a", mt_text="b"):
    return {
        "id": item_id,
        "asr": {"status": "ok", "text": asr_text},
        "mt": {"status": "ok", "text": mt_text, "reviews": [], "adjudication": None},
        "timing": None,
    }


def results_doc(reference=None):
    reference = reference_doc() if reference is None else reference
    return {
        "schema_version": 1,
        "dataset_id": reference["dataset_id"],
        "run_id": "toy_run",
        "model_profile": "toy_model-v1",
        "evidence_kind": reference["kind"],
        "translation_input": "asr-output",
        "conditions": {
            "hardware_profile": "toy_hardware",
            "network_profile": "toy_network",
            "concurrency": 1,
            "model_warmup": "warm",
        },
        "results": [result_item(item["id"]) for item in reference["items"]],
    }


def timing(**updates):
    value = {
        "clock_domain": "same-client-monotonic",
        "speech_start_ms": 10,
        "speech_end_ms": 20,
        "partial_render_ms": 15,
        "source_final_render_ms": 25,
        "translation_final_render_ms": 30,
    }
    value.update(updates)
    return value


class SchemaTests(unittest.TestCase):
    def assert_error(self, function, *args, code=INVALID):
        before = deepcopy(args)
        with self.assertRaises(EvaluationSchemaError) as caught:
            function(*args)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(str(caught.exception), code)
        self.assertEqual(caught.exception.args, (code,))
        self.assertEqual(args, before)

    def test_reference_roundtrip_detaches_without_normalizing_or_io(self):
        doc = reference_doc(source_text=" e\u0301\t \u3000a\n")
        before = deepcopy(doc)
        with patch("builtins.open", side_effect=AssertionError("No file reads")):
            validated = validate_reference(doc)
        self.assertEqual(validated, before)
        self.assertEqual(validate_reference(validated), before)
        self.assertIsNot(validated, doc)
        self.assertIsNot(validated["authorization"], doc["authorization"])
        self.assertIsNot(validated["items"][0], doc["items"][0])
        validated["items"][0]["strata"].append("noise")
        validated["authorization"]["basis"] = "changed"
        self.assertEqual(doc, before)

    def test_results_roundtrip_detaches_all_nested_values(self):
        reference = reference_doc()
        doc = results_doc(reference)
        mt = doc["results"][0]["mt"]
        mt["reviews"] = [review(), review("reviewer_2", 4, ["number"])]
        mt["adjudication"] = review("reviewer_3", 4, ["number"])
        doc["results"][0]["timing"] = timing()
        before = deepcopy(doc)
        reference_before = deepcopy(reference)
        with patch("builtins.open", side_effect=AssertionError("No file reads")):
            validated = validate_results(doc, reference)
        self.assertEqual(validated, before)
        self.assertEqual(validate_results(validated, reference), before)
        validated["conditions"]["concurrency"] = 2
        validated["results"][0]["asr"]["text"] = "changed"
        validated["results"][0]["mt"]["reviews"][0]["major_errors"].append("subject")
        validated["results"][0]["mt"]["adjudication"]["major_errors"].clear()
        validated["results"][0]["timing"]["speech_start_ms"] = 0
        self.assertEqual(doc, before)
        self.assertEqual(reference, reference_before)

    def test_authorization_is_exact_local_attestation_and_cannot_upgrade(self):
        operator = reference_doc()
        operator["kind"] = "operator-attested"
        operator["authorization"] = {
            "basis": "operator-attested",
            "evidence_sha256": "a" * 64,
            "purpose": "local-evaluation",
        }
        self.assertEqual(validate_reference(operator), operator)
        self.assertEqual(validate_results(results_doc(operator), operator)["evidence_kind"], "operator-attested")
        for authorization in (
            {"basis": "synthetic", "notes": "not allowed"},
            {"basis": "operator-attested"},
            None,
        ):
            doc = reference_doc()
            doc["authorization"] = authorization
            self.assert_error(validate_reference, doc)
        for field, value in (
            ("basis", "synthetic"), ("purpose", "legal-proof"),
            ("evidence_sha256", "A" * 64), ("evidence_sha256", "a" * 63),
        ):
            doc = deepcopy(operator)
            doc["authorization"][field] = value
            self.assert_error(validate_reference, doc)
        for reference in (reference_doc(), operator):
            doc = results_doc(reference)
            doc["evidence_kind"] = "synthetic" if reference["kind"] == "operator-attested" else "operator-attested"
            self.assert_error(validate_results, doc, reference)

    def test_reference_frozen_keys_and_container_bounds(self):
        for value in (None, [], "document", 1):
            self.assert_error(validate_reference, value)
        for field in reference_doc():
            doc = reference_doc()
            del doc[field]
            self.assert_error(validate_reference, doc)
        for field in ("notes", "audio_path", "uri"):
            doc = reference_doc()
            doc[field] = "forbidden locator"
            self.assert_error(validate_reference, doc)
            doc = reference_doc()
            doc["items"][0][field] = "forbidden locator"
            self.assert_error(validate_reference, doc)
        for value in (True, 1.0, "1", 0, 2):
            doc = reference_doc()
            doc["schema_version"] = value
            self.assert_error(validate_reference, doc)
        for value in ([], (), {}, None, [None]):
            doc = reference_doc()
            doc["items"] = value
            self.assert_error(validate_reference, doc)
        doc = reference_doc()
        doc["normalization"] = "other"
        self.assert_error(validate_reference, doc)
        self.assertEqual(len(validate_reference(reference_doc(1000))["items"]), 1000)
        self.assert_error(validate_reference, reference_doc(1001))

    def test_all_identifier_positions_are_bounded_ascii(self):
        invalid_ids = ("", "a" * 129, "a.b", "a/b", "a:b", "a b", "é", "a\n", True, 1, [])
        for value in invalid_ids:
            for field in ("dataset_id", "id", "speaker_id", "source_group"):
                doc = reference_doc()
                target = doc if field == "dataset_id" else doc["items"][0]
                target[field] = value
                self.assert_error(validate_reference, doc)
            for field in ("dataset_id", "run_id", "model_profile", "hardware_profile", "network_profile"):
                doc = results_doc()
                target = doc["conditions"] if field.endswith("profile") and field != "model_profile" else doc
                target[field] = value
                self.assert_error(validate_results, doc, reference_doc())
            doc = results_doc()
            doc["results"][0]["mt"]["reviews"] = [review(value)]
            self.assert_error(validate_results, doc, reference_doc(), code="eval_review_invalid")
        doc = reference_doc()
        doc["dataset_id"] = "A_-0" * 32
        self.assertEqual(validate_reference(doc), doc)

    def test_item_enums_unique_strata_and_duplicate_ids(self):
        for field, values in {
            "split": ["test", None, []],
            "reference_status": ["unknown", None, {}],
            "latency_group": ["mixed", None, 1],
            "strata": [[], (), None, ["unknown"], ["noise", "noise"], [["noise"]]],
        }.items():
            for value in values:
                doc = reference_doc()
                doc["items"][0][field] = value
                self.assert_error(validate_reference, doc)
        doc = reference_doc(2)
        doc["items"][1]["id"] = doc["items"][0]["id"]
        self.assert_error(validate_reference, doc)
        doc = reference_doc()
        doc["items"][0]["strata"] = ["near_field", "far_field", "noise", "overlap", "code_switch", "terms", "numbers", "names", "negation", "profanity"]
        self.assertEqual(validate_reference(doc), doc)

    def test_reference_text_nullability_nonblank_and_codepoint_limit(self):
        for source in (None, 1, [], {}, "", " \t\n\u3000", "a" * 2001):
            doc = reference_doc(source_text=source)
            self.assert_error(validate_reference, doc)
        doc = reference_doc(source_text="a" * 2000)
        self.assertEqual(validate_reference(doc), doc)
        doc = reference_doc(reference_status="unintelligible", source_text=None)
        self.assertEqual(validate_reference(doc), doc)
        for source in ("", "a", 0, False, []):
            doc["items"][0]["source_text"] = source
            self.assert_error(validate_reference, doc)

    def test_all_transcript_text_rejects_format_surrogate_and_nonwhite_controls(self):
        for character in ("\x00", "\x07", "\x7f", "\u200b", "\u200d", "\u202e", "\ufeff", "\ud800", "\udfff"):
            self.assert_error(validate_reference, reference_doc(source_text="a" + character))
            for channel in ("asr", "mt"):
                doc = results_doc()
                doc["results"][0][channel]["text"] = "a" + character
                self.assert_error(validate_results, doc, reference_doc())
        doc = reference_doc(source_text="a\t\n\r\u0085\u3000")
        self.assertEqual(validate_reference(doc), doc)

    def test_speaker_and_source_group_each_prevent_split_leakage(self):
        for leaked_field in ("speaker_id", "source_group"):
            doc = reference_doc(2)
            other = doc["items"][1]
            other.update(split="development", speaker_id="other_speaker", source_group="other_group")
            other[leaked_field] = doc["items"][0][leaked_field]
            self.assert_error(validate_reference, doc, code="eval_split_leakage")
            results = results_doc()
            results["results"] = []
            self.assert_error(validate_results, results, doc, code="eval_split_leakage")
        doc = reference_doc(2)
        self.assertEqual(validate_reference(doc), doc)
        doc["items"][1].update(split="development", speaker_id="other", source_group="other")
        self.assertEqual(validate_reference(doc), doc)

    def test_duration_actual_integer_range_and_48_hour_total(self):
        for duration in (True, False, 1.0, "1", None, 0, -1, 7_200_001):
            self.assert_error(validate_reference, reference_doc(duration_ms=duration))
        doc = reference_doc(24, duration_ms=7_200_000)
        self.assertEqual(validate_reference(doc), doc)
        self.assert_error(validate_reference, reference_doc(25, duration_ms=7_200_000), code="eval_budget")

    def test_reference_normalized_character_budget_counts_nfc_and_drops_whitespace(self):
        doc = reference_doc(100, source_text="a" * 2000)
        self.assertEqual(validate_reference(doc), doc)
        self.assert_error(validate_reference, reference_doc(101, source_text="a" * 2000), code="eval_budget")
        separated = reference_doc(151, source_text="e \u0301" * 666)
        self.assertEqual(validate_reference(separated), separated)
        self.assert_error(validate_reference, reference_doc(source_text="\u0344" * 1001), code="eval_budget")
        for source in ("e\u0301" * 1000, "a " * 1000):
            doc = reference_doc(200, source_text=source)
            self.assertEqual(validate_reference(doc), doc)
            self.assert_error(validate_reference, reference_doc(201, source_text=source), code="eval_budget")

    def test_results_frozen_keys_conditions_and_containers(self):
        for value in (None, [], "document", 1):
            self.assert_error(validate_results, value, reference_doc())
        for field in results_doc():
            doc = results_doc()
            del doc[field]
            self.assert_error(validate_results, doc, reference_doc())
        for target_name, field, code in (
            ("top", "notes", INVALID), ("conditions", "clock", INVALID),
            ("result", "audio_path", INVALID), ("asr", "uri", INVALID), ("mt", "notes", INVALID),
        ):
            doc = results_doc()
            target = {"top": doc, "conditions": doc["conditions"], "result": doc["results"][0], "asr": doc["results"][0]["asr"], "mt": doc["results"][0]["mt"]}[target_name]
            target[field] = "forbidden"
            self.assert_error(validate_results, doc, reference_doc(), code=code)
        for value in (True, 1.0, "1", 0, 65):
            doc = results_doc()
            doc["conditions"]["concurrency"] = value
            self.assert_error(validate_results, doc, reference_doc())
        for value in (True, 1.0, "1", 0, 2):
            doc = results_doc()
            doc["schema_version"] = value
            self.assert_error(validate_results, doc, reference_doc())
        for value in (None, {}, (), [None]):
            doc = results_doc()
            doc["results"] = value
            self.assert_error(validate_results, doc, reference_doc())
        doc = results_doc()
        doc["results"] = [result_item() for _ in range(1001)]
        self.assert_error(validate_results, doc, reference_doc())
        for warmup in ("warm", "cold", "mixed"):
            doc = results_doc()
            doc["conditions"].update(concurrency=64, model_warmup=warmup)
            self.assertEqual(validate_results(doc, reference_doc()), doc)
        doc["conditions"]["model_warmup"] = "unknown"
        self.assert_error(validate_results, doc, reference_doc())

    def test_result_identity_mismatch_unknown_duplicates_and_missing(self):
        doc = results_doc()
        doc["dataset_id"] = "another_dataset"
        self.assert_error(validate_results, doc, reference_doc(), code="eval_dataset_mismatch")
        doc = results_doc()
        doc["results"][0]["id"] = "unknown"
        self.assert_error(validate_results, doc, reference_doc(), code="eval_unknown_result")
        doc = results_doc()
        doc["results"].append(deepcopy(doc["results"][0]))
        self.assert_error(validate_results, doc, reference_doc())
        reference = reference_doc(2)
        for selected in ([], [result_item("item_2")]):
            doc = results_doc(reference)
            doc["results"] = selected
            self.assertEqual(validate_results(doc, reference), doc)

    def test_asr_and_mt_status_text_contracts(self):
        for status in ("failed", "not_run"):
            doc = results_doc()
            item = doc["results"][0]
            item["asr"] = {"status": status, "text": None}
            item["mt"].update(status=status, text=None)
            self.assertEqual(validate_results(doc, reference_doc()), doc)
            for channel in ("asr", "mt"):
                broken = deepcopy(doc)
                broken["results"][0][channel]["text"] = ""
                self.assert_error(validate_results, broken, reference_doc())
            broken = deepcopy(doc)
            broken["results"][0]["mt"]["reviews"] = [review()]
            self.assert_error(validate_results, broken, reference_doc(), code="eval_review_invalid")
            broken = deepcopy(doc)
            broken["results"][0]["mt"]["adjudication"] = review()
            self.assert_error(validate_results, broken, reference_doc(), code="eval_review_invalid")
        doc = results_doc()
        doc["results"][0]["asr"]["text"] = ""
        self.assertEqual(validate_results(doc, reference_doc()), doc)
        for channel, values in {"asr": [None, 0, [], "a" * 2001], "mt": [None, 0, [], "", " \t\n", "a" * 4001]}.items():
            for value in values:
                doc = results_doc()
                doc["results"][0][channel]["text"] = value
                self.assert_error(validate_results, doc, reference_doc())
        for channel in ("asr", "mt"):
            doc = results_doc()
            doc["results"][0][channel]["status"] = "unknown"
            self.assert_error(validate_results, doc, reference_doc())

    def test_translation_input_dependencies_are_explicit(self):
        for status in ("failed", "not_run"):
            doc = results_doc()
            doc["results"][0]["asr"] = {"status": status, "text": None}
            self.assert_error(validate_results, doc, reference_doc())
            doc["translation_input"] = "reference-source"
            self.assertEqual(validate_results(doc, reference_doc()), doc)
        reference = reference_doc(reference_status="unintelligible", source_text=None)
        doc = results_doc(reference)
        self.assertEqual(validate_results(doc, reference), doc)
        doc["translation_input"] = "reference-source"
        self.assert_error(validate_results, doc, reference)
        doc["translation_input"] = "unknown"
        self.assert_error(validate_results, doc, reference)

    def test_review_exact_shape_bounds_distinctness_and_error_sets(self):
        invalid_reviews = [
            None, (), [None], [review(), review(), review("reviewer_3")],
            [review(), review()], [review(fidelity=True)], [review(fidelity=1.0)],
            [review(fidelity=0)], [review(fidelity=6)], [review(major_errors=["number", "number"])],
            [review(major_errors=["unknown"])], [review(major_errors=())],
            [{**review(), "notes": "forbidden"}], [{"reviewer_id": "reviewer_1", "fidelity": 5}],
        ]
        for reviews in invalid_reviews:
            doc = results_doc()
            doc["results"][0]["mt"]["reviews"] = reviews
            self.assert_error(validate_results, doc, reference_doc(), code="eval_review_invalid")
        doc = results_doc()
        doc["results"][0]["mt"]["reviews"] = [review(fidelity=1, major_errors=["number", "negation", "person_name", "unit_amount", "date_timezone", "subject", "profanity"]), review("reviewer_2")]
        self.assertEqual(validate_results(doc, reference_doc()), doc)

    def test_adjudication_only_for_two_discordant_independent_reviews(self):
        for second in (review("reviewer_2", 4), review("reviewer_2", 5, ["number"])):
            doc = results_doc()
            mt = doc["results"][0]["mt"]
            mt["reviews"] = [review(), second]
            self.assertEqual(validate_results(doc, reference_doc()), doc)  # Pending is valid.
            mt["adjudication"] = review("reviewer_3")
            self.assertEqual(validate_results(doc, reference_doc()), doc)
            mt["adjudication"]["reviewer_id"] = "reviewer_2"
            self.assert_error(validate_results, doc, reference_doc(), code="eval_review_invalid")
        for reviews in ([], [review()], [review(), review("reviewer_2")], [review(major_errors=["number", "negation"]), review("reviewer_2", major_errors=["negation", "number"]) ]):
            doc = results_doc()
            doc["results"][0]["mt"].update(reviews=reviews, adjudication=review("reviewer_3"))
            self.assert_error(validate_results, doc, reference_doc(), code="eval_review_invalid")
        doc = results_doc()
        doc["results"][0]["mt"].update(reviews=[review(), review("reviewer_2", 4)], adjudication=[])
        self.assert_error(validate_results, doc, reference_doc(), code="eval_review_invalid")

    def test_timing_exact_clock_anchor_types_and_safe_integer_bounds(self):
        for value in ([], {}, "clock", timing(clock_domain="wall-clock"), {**timing(), "timezone": "UTC"}):
            doc = results_doc()
            doc["results"][0]["timing"] = value
            self.assert_error(validate_results, doc, reference_doc(), code="eval_timing_invalid")
        for field in timing():
            doc = results_doc()
            doc["results"][0]["timing"] = timing()
            del doc["results"][0]["timing"][field]
            self.assert_error(validate_results, doc, reference_doc(), code="eval_timing_invalid")
        for field in ("speech_start_ms", "speech_end_ms", "partial_render_ms", "source_final_render_ms", "translation_final_render_ms"):
            for value in (True, False, 20.0, "20", -1, 2**53):
                doc = results_doc()
                doc["results"][0]["timing"] = timing(**{field: value})
                self.assert_error(validate_results, doc, reference_doc(), code="eval_timing_invalid")
        for field in ("speech_start_ms", "speech_end_ms"):
            doc = results_doc()
            doc["results"][0]["timing"] = timing(**{field: None})
            self.assert_error(validate_results, doc, reference_doc(), code="eval_timing_invalid")
        for anchor in (0, 2**53 - 1):
            doc = results_doc()
            doc["results"][0]["timing"] = timing(**{field: anchor for field in timing() if field != "clock_domain"})
            self.assertEqual(validate_results(doc, reference_doc()), doc)

    def test_timing_order_nullable_coverage_and_render_status_dependencies(self):
        for value in (
            timing(speech_end_ms=9), timing(partial_render_ms=9),
            timing(source_final_render_ms=19), timing(translation_final_render_ms=19),
            timing(partial_render_ms=26), timing(translation_final_render_ms=24),
            timing(partial_render_ms=31, source_final_render_ms=None),
        ):
            doc = results_doc()
            doc["results"][0]["timing"] = value
            self.assert_error(validate_results, doc, reference_doc(), code="eval_timing_invalid")
        doc = results_doc()
        doc["results"][0]["timing"] = timing(partial_render_ms=None, source_final_render_ms=None, translation_final_render_ms=None)
        self.assertEqual(validate_results(doc, reference_doc()), doc)
        doc["translation_input"] = "reference-source"
        doc["results"][0]["asr"] = {"status": "not_run", "text": None}
        doc["results"][0]["timing"]["translation_final_render_ms"] = 30
        self.assertEqual(validate_results(doc, reference_doc()), doc)
        for field in ("partial_render_ms", "source_final_render_ms"):
            broken = deepcopy(doc)
            broken["results"][0]["timing"][field] = 25
            self.assert_error(validate_results, broken, reference_doc(), code="eval_timing_invalid")
        doc["results"][0]["mt"].update(status="failed", text=None)
        self.assert_error(validate_results, doc, reference_doc(), code="eval_timing_invalid")

    def test_total_result_characters_count_raw_asr_and_mt_together(self):
        reference = reference_doc(100)
        doc = results_doc(reference)
        for item in doc["results"]:
            item["asr"]["text"] = "a" * 2000
            item["mt"]["text"] = "b" * 2000
        self.assertEqual(validate_results(doc, reference), doc)
        doc["results"][-1]["mt"]["text"] += " "
        self.assert_error(validate_results, doc, reference, code="eval_budget")

    def test_metric_cells_per_item_and_total_use_normalized_pairs_once(self):
        reference = reference_doc(20, source_text="a" * 1000)
        doc = results_doc(reference)
        for item in doc["results"]:
            item["asr"]["text"] = "b" * 1000
        self.assertEqual(validate_results(doc, reference), doc)
        reference["items"].append(reference_item("item_21", source_text="a" * 1000))
        doc["results"].append(result_item("item_21", asr_text="b" * 1000))
        self.assert_error(validate_results, doc, reference, code="eval_budget")
        for source in ("e\u0301" * 1000, "a " * 1000, "e \u0301" * 666):
            reference = reference_doc(source_text=source)
            reference["items"][0]["strata"] = ["near_field", "noise"]
            doc = results_doc(reference)
            doc["results"][0]["asr"]["text"] = "b" * 1000
            self.assertEqual(validate_results(doc, reference), doc)
        reference = reference_doc()
        doc = results_doc(reference)
        doc["results"][0]["asr"]["text"] = "\u0344" * 1001
        self.assert_error(validate_results, doc, reference, code="eval_budget")
        reference = reference_doc(source_text="a" * 1001)
        doc = results_doc(reference)
        doc["results"][0]["asr"]["text"] = "b" * 1000
        self.assert_error(validate_results, doc, reference, code="eval_budget")
        doc["results"][0]["asr"] = {"status": "failed", "text": None}
        doc["results"][0]["mt"].update(status="not_run", text=None)
        self.assertEqual(validate_results(doc, reference), doc)
        reference = reference_doc(reference_status="unintelligible", source_text=None)
        doc = results_doc(reference)
        doc["results"][0]["asr"]["text"] = "b" * 2000
        self.assertEqual(validate_results(doc, reference), doc)
        doc["results"][0]["asr"]["text"] = "\u0344" * 1001
        self.assert_error(validate_results, doc, reference, code="eval_budget")

    def test_malformed_nested_types_and_errors_never_echo_submitted_values(self):
        sentinel = "private-sentinel-path-or-secret"
        for field in ("asr", "mt"):
            for value in (None, [], sentinel, 1):
                doc = results_doc()
                doc["results"][0][field] = value
                self.assert_error(validate_results, doc, reference_doc())
        for value in (None, [], sentinel, 1):
            doc = results_doc()
            doc["conditions"] = value
            self.assert_error(validate_results, doc, reference_doc())
        for value in (None, [], {}, True, 1.5, sentinel + "\u200b", "a\u200b"):
            doc = reference_doc(source_text=value)
            with self.assertRaises(EvaluationSchemaError) as caught:
                validate_reference(doc)
            self.assertEqual(caught.exception.args, (INVALID,))
            self.assertNotIn(sentinel, repr(caught.exception))
        for code in (sentinel, [], True):
            error = EvaluationSchemaError(code)
            self.assertEqual(error.code, INVALID)
            self.assertEqual(str(error), INVALID)
        allowed = {INVALID, "eval_split_leakage", "eval_dataset_mismatch", "eval_unknown_result", "eval_budget", "eval_timing_invalid", "eval_review_invalid"}
        for code in allowed:
            self.assertEqual(str(EvaluationSchemaError(code)), code)


if __name__ == "__main__":
    unittest.main()
