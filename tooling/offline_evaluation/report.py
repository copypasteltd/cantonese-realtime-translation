"""Deterministic offline text/timing evidence. No model, audio, server or I/O."""
from __future__ import annotations

import hashlib
import json

from .metrics import align_characters, normalize_source, summarize_latency
from .schema import validate_reference, validate_results

SCORING_VERSION = "offline-caption-evaluation-v1"
GROUPS = ("warm", "cold", "short")
ERRORS = ("number", "negation", "person_name", "unit_amount", "date_timezone", "subject", "profanity")
LATENCIES = ("first_partial", "source_final", "translation_final")
STRATA = ("near_field", "far_field", "noise", "overlap", "code_switch", "terms", "numbers", "names", "negation", "profanity")


def document_digest(value):
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _asr(items, by_id, alignments):
    counts = dict(expected=len(items), scorable=0, unintelligible=0, results_missing=0,
                  ok=0, failed=0, not_run=0, empty_ok=0,
                  reference_units=0, hypothesis_units=0, substitutions=0, deletions=0, insertions=0, distance=0)
    for item in items:
        result = by_id.get(item["id"])
        if result is None:
            counts["results_missing"] += 1
            hypothesis = ""
        else:
            stage = result["asr"]
            counts[stage["status"]] += 1
            hypothesis = stage["text"] if stage["status"] == "ok" else ""
            if stage["status"] == "ok" and not normalize_source(hypothesis):
                counts["empty_ok"] += 1
        if item["reference_status"] == "unintelligible":
            counts["unintelligible"] += 1
            continue
        counts["scorable"] += 1
        aligned = alignments[item["id"]]
        for key in ("reference_units", "hypothesis_units", "substitutions", "deletions", "insertions", "distance"):
            counts[key] += aligned[key]
    counts["cer"] = counts["distance"] / counts["reference_units"] if counts["reference_units"] else None
    counts["missing_and_failed_policy"] = "empty_hypothesis_deletions_for_every_scorable_reference"
    return counts


def _review_signature(review):
    return review["fidelity"], frozenset(review["major_errors"])


def _mt(items, by_id):
    value = dict(expected=len(items), results_missing=0, ok=0, failed=0, not_run=0,
                 review_missing=0, single_review=0, dual_agreement=0,
                 pending_adjudication=0, adjudicated=0, rated=0,
                 fidelity_histogram={str(score): 0 for score in range(1, 6)},
                 major_error_items={key: 0 for key in ERRORS},
                 observed_major_error_flags={key: 0 for key in ERRORS},
                 unresolved_major_error_flags={key: 0 for key in ERRORS})
    score_sum = 0
    for item in items:
        result = by_id.get(item["id"])
        if result is None:
            value["results_missing"] += 1
            continue
        mt = result["mt"]
        value[mt["status"]] += 1
        if mt["status"] != "ok":
            continue
        reviews = mt["reviews"]
        # Allegations remain visible even when not accepted for mean fidelity.
        # Observed flags are entered review claims, not independently confirmed facts.
        observed = set().union(*(set(review["major_errors"]) for review in reviews))
        if mt["adjudication"] is not None:
            observed.update(mt["adjudication"]["major_errors"])
        for category in observed:
            value["observed_major_error_flags"][category] += 1
        unresolved = len(reviews) == 1 or (len(reviews) == 2
            and _review_signature(reviews[0]) != _review_signature(reviews[1])
            and mt["adjudication"] is None)
        if unresolved:
            for category in observed:
                value["unresolved_major_error_flags"][category] += 1
        if not reviews:
            value["review_missing"] += 1
            continue
        if len(reviews) == 1:
            value["single_review"] += 1
            continue
        if _review_signature(reviews[0]) == _review_signature(reviews[1]):
            value["dual_agreement"] += 1
            chosen = reviews[0]
        elif mt["adjudication"] is None:
            value["pending_adjudication"] += 1
            continue
        else:
            value["adjudicated"] += 1
            chosen = mt["adjudication"]
        value["rated"] += 1
        score_sum += chosen["fidelity"]
        value["fidelity_histogram"][str(chosen["fidelity"])] += 1
        for category in chosen["major_errors"]:
            value["major_error_items"][category] += 1
    value["mean_fidelity"] = score_sum / value["rated"] if value["rated"] else None
    value["major_error_items_denominator"] = "rated_items_only_accepted_review_or_adjudication"
    value["observed_flags_policy"] = "union_of_all_entered_reviews_not_confirmed_facts"
    value["rating_policy"] = "two_independent_agreeing_reviews_or_distinct_adjudicator"
    value["coverage_denominator"] = "all_selected_reference_items_not_only_successful_translations"
    return value


def _latency(items, by_id):
    buckets = {group: {metric: [] for metric in LATENCIES} for group in GROUPS}
    expected = {group: 0 for group in GROUPS}
    for item in items:
        group = item["latency_group"]
        expected[group] += 1
        record = by_id.get(item["id"])
        timing = record["timing"] if record else None
        if timing is None:
            continue
        starts = {"first_partial": "speech_start_ms", "source_final": "speech_end_ms", "translation_final": "speech_end_ms"}
        ends = {"first_partial": "partial_render_ms", "source_final": "source_final_render_ms", "translation_final": "translation_final_render_ms"}
        for metric in LATENCIES:
            rendered = timing[ends[metric]]
            if rendered is not None:
                buckets[group][metric].append(rendered - timing[starts[metric]])
    result = {}
    for group in GROUPS:
        result[group] = {}
        for metric in LATENCIES:
            summary = summarize_latency(buckets[group][metric])
            result[group][metric] = {**summary, "expected": expected[group],
                                     "missing": expected[group] - summary["count"]}
    return {"clock_contract": "same-client-monotonic_operator-asserted",
            "anchors": {"first_partial": "speech_start_to_meaningful_partial_render",
                        "source_final": "speech_end_to_source_final_render",
                        "translation_final": "speech_end_to_translation_final_render"},
            "quantile": "nearest-rank_ceiling(p*n/100)_no_interpolation",
            "groups": result,
            "missing_policy": "unobserved_render_is_missing_not_zero_not_a_latency_success"}


def evaluate(reference, results, *, split="holdout"):
    """Validate all inputs (including other split), then summarize without content/IDs."""
    if type(split) is not str or split not in {"holdout", "development", "all"}:
        raise ValueError("eval_split_invalid")
    reference = validate_reference(reference)
    results = validate_results(results, reference)
    by_id = {row["id"]: row for row in results["results"]}
    items = [item for item in reference["items"] if split == "all" or item["split"] == split]
    alignments = {}
    for item in items:
        if item["reference_status"] != "scorable":
            continue
        result = by_id.get(item["id"])
        hypothesis = result["asr"]["text"] if result and result["asr"]["status"] == "ok" else ""
        alignments[item["id"]] = align_characters(item["source_text"], hypothesis)
    groups = {stratum: [item for item in items if stratum in item["strata"]] for stratum in STRATA}
    return {
        "schema_version": 1,
        "scoring_version": SCORING_VERSION,
        "phase": "offline-analysis-only",
        "product_acceptance": "not_evaluated",
        "release_gate": "not_evaluated",
        "evidence_kind": results["evidence_kind"],
        "authorization": "synthetic_fixture" if reference["kind"] == "synthetic" else "operator_attestation_not_independently_verified",
        "reference_document_sha256": document_digest(reference),
        "results_document_sha256": document_digest(results),
        "normalization": reference["normalization"],
        "split": split,
        "scope": {"reference_items_total": len(reference["items"]), "selected_items": len(items),
                  "selected_duration_ms": sum(item["duration_ms"] for item in items),
                  "selected_speakers": len({item["speaker_id"] for item in items}),
                  "selected_source_groups": len({item["source_group"] for item in items}),
                  "empty_selection": not items,
                  "split_leakage": "checked_for_declared_speaker_and_source_group_ids_only"},
        "conditions": {"concurrency": results["conditions"]["concurrency"],
                       "model_warmup": results["conditions"]["model_warmup"],
                       "labels": "withheld_from_report_committed_in_results_digest"},
        "asr": _asr(items, by_id, alignments),
        "translation_input": results["translation_input"],
        "translation": _mt(items, by_id),
        "latency": _latency(items, by_id),
        "strata": {name: {"items": len(rows), "asr": _asr(rows, by_id, alignments), "translation": _mt(rows, by_id),
                           "latency": _latency(rows, by_id)} for name, rows in groups.items() if rows},
        "limitations": ["no_audio_or_model_executed", "no_native_or_browser_runtime_evidence",
                        "declared_labels_do_not_authenticate_real_speakers_or_rights",
                        "no_reference_translation_metric_or_automatic_fidelity_claim",
                        "human_review_records_not_independently_authenticated",
                        "timing_provenance_not_independently_measured",
                        "latency_coverage_and_condition_labels_must_be_reviewed",
                        "strata_overlap_counts_are_not_additive",
                        "no_signed_quality_threshold_or_production_release_decision"],
    }
