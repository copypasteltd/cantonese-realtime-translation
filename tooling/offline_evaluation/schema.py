"""Strict, pure-stdlib validation of frozen offline-evaluation v1 documents.

Only plain JSON-shaped values are accepted. Successful validation returns a
detached copy without normalization or additional public fields. Operator
attestation is a local assertion, not independently verified legal authority.
This module neither reads paths nor performs evaluation or human-quality gating.
"""

from copy import deepcopy
import re
import unicodedata


__all__ = ["EvaluationSchemaError", "validate_reference", "validate_results"]

_INVALID = "eval_schema_invalid"
_SPLIT = "eval_split_leakage"
_DATASET = "eval_dataset_mismatch"
_UNKNOWN = "eval_unknown_result"
_BUDGET = "eval_budget"
_TIMING = "eval_timing_invalid"
_REVIEW = "eval_review_invalid"
_ERROR_CODES = frozenset({_INVALID, _SPLIT, _DATASET, _UNKNOWN, _BUDGET, _TIMING, _REVIEW})
_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_MAX_SAFE_INT = 2**53 - 1

_REFERENCE_FIELDS = frozenset({
    "schema_version", "dataset_id", "kind", "authorization",
    "normalization", "items",
})
_ITEM_FIELDS = frozenset({
    "id", "split", "speaker_id", "source_group", "strata",
    "reference_status", "source_text", "duration_ms", "latency_group",
})
_RESULTS_FIELDS = frozenset({
    "schema_version", "dataset_id", "run_id", "model_profile",
    "evidence_kind", "translation_input", "conditions", "results",
})
_CONDITION_FIELDS = frozenset({
    "hardware_profile", "network_profile", "concurrency", "model_warmup",
})
_RESULT_FIELDS = frozenset({"id", "asr", "mt", "timing"})
_ASR_FIELDS = frozenset({"status", "text"})
_MT_FIELDS = frozenset({"status", "text", "reviews", "adjudication"})
_REVIEW_FIELDS = frozenset({"reviewer_id", "fidelity", "major_errors"})
_TIMING_FIELDS = frozenset({
    "clock_domain", "speech_start_ms", "speech_end_ms", "partial_render_ms",
    "source_final_render_ms", "translation_final_render_ms",
})
_KINDS = frozenset({"synthetic", "operator-attested"})
_STATUSES = frozenset({"ok", "failed", "not_run"})
_STRATA = frozenset({
    "near_field", "far_field", "noise", "overlap", "code_switch",
    "terms", "numbers", "names", "negation", "profanity",
})
_MAJOR_ERRORS = frozenset({
    "number", "negation", "person_name", "unit_amount",
    "date_timezone", "subject", "profanity",
})


class EvaluationSchemaError(ValueError):
    """An allowlisted error code, never a submitted value or diagnostic path."""

    def __init__(self, code):
        if type(code) is not str or code not in _ERROR_CODES:
            code = _INVALID
        self.code = code
        super().__init__(code)


def _fail(code=_INVALID):
    raise EvaluationSchemaError(code) from None


def _object(value, fields, code=_INVALID):
    if type(value) is not dict:
        _fail(code)
    if any(type(key) is not str for key in value) or value.keys() != fields:
        _fail(code)
    return value


def _list(value, minimum, maximum, code=_INVALID):
    if type(value) is not list or not minimum <= len(value) <= maximum:
        _fail(code)
    return value


def _integer(value, minimum, maximum, code=_INVALID):
    if type(value) is not int or not minimum <= value <= maximum:
        _fail(code)
    return value


def _choice(value, allowed, code=_INVALID):
    if type(value) is not str or value not in allowed:
        _fail(code)
    return value


def _identifier(value, code=_INVALID):
    if type(value) is not str or _ID.fullmatch(value) is None:
        _fail(code)
    return value


def _text(value, maximum, *, nonblank=False):
    if type(value) is not str or len(value) > maximum:
        _fail()
    # Reject invisible format controls and surrogates; whitespace controls are
    # allowed because normalization explicitly drops str.isspace characters.
    for character in value:
        if unicodedata.category(character) in {"Cf", "Cs", "Cc"} and not character.isspace():
            _fail()
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeEncodeError:
        _fail()
    if nonblank and not any(not character.isspace() for character in value):
        _fail()
    return value


def _normalized_length(value):
    # Share the metric's exact order: drop str.isspace first, then apply NFC.
    normalized = unicodedata.normalize("NFC", "".join(
        character for character in value if not character.isspace()
    ))
    if len(normalized) > 2000:
        _fail(_BUDGET)
    return len(normalized)


def _unique_choices(value, allowed, minimum, maximum, code=_INVALID):
    values = _list(value, minimum, maximum, code)
    seen = set()
    for entry in values:
        _choice(entry, allowed, code)
        if entry in seen:
            _fail(code)
        seen.add(entry)
    return seen


def _authorization(value, kind):
    if kind == "synthetic":
        _object(value, frozenset({"basis"}))
        _choice(value["basis"], {"synthetic"})
    else:
        _object(value, frozenset({"basis", "evidence_sha256", "purpose"}))
        _choice(value["basis"], {"operator-attested"})
        _choice(value["purpose"], {"local-evaluation"})
        digest = value["evidence_sha256"]
        if type(digest) is not str or _SHA256.fullmatch(digest) is None:
            _fail()


def validate_reference(doc):
    """Validate all reference items and split isolation, then detach the document."""
    _object(doc, _REFERENCE_FIELDS)
    _integer(doc["schema_version"], 1, 1)
    _identifier(doc["dataset_id"])
    kind = _choice(doc["kind"], _KINDS)
    _authorization(doc["authorization"], kind)
    _choice(doc["normalization"], {"nfc-drop-whitespace-v1"})
    items = _list(doc["items"], 1, 1000)
    seen_ids = set()
    speakers = {}
    source_groups = {}
    duration_total = 0
    normalized_total = 0
    for item in items:
        _object(item, _ITEM_FIELDS)
        item_id = _identifier(item["id"])
        if item_id in seen_ids:
            _fail()
        seen_ids.add(item_id)
        split = _choice(item["split"], {"development", "holdout"})
        speaker = _identifier(item["speaker_id"])
        source_group = _identifier(item["source_group"])
        for identity, split_map in ((speaker, speakers), (source_group, source_groups)):
            if identity in split_map and split_map[identity] != split:
                _fail(_SPLIT)
            split_map[identity] = split
        _unique_choices(item["strata"], _STRATA, 1, 10)
        status = _choice(item["reference_status"], {"scorable", "unintelligible"})
        if status == "scorable":
            source = _text(item["source_text"], 2000, nonblank=True)
            normalized_total += _normalized_length(source)
        elif item["source_text"] is not None:
            _fail()
        duration_total += _integer(item["duration_ms"], 1, 7_200_000)
        _choice(item["latency_group"], {"warm", "cold", "short"})
    if duration_total > 172_800_000 or normalized_total > 200_000:
        _fail(_BUDGET)
    return deepcopy(doc)


def _review(value):
    _object(value, _REVIEW_FIELDS, _REVIEW)
    _identifier(value["reviewer_id"], _REVIEW)
    _integer(value["fidelity"], 1, 5, _REVIEW)
    return _unique_choices(value["major_errors"], _MAJOR_ERRORS, 0, 7, _REVIEW)


def _asr(value):
    _object(value, _ASR_FIELDS)
    status = _choice(value["status"], _STATUSES)
    if status == "ok":
        _text(value["text"], 2000)
    elif value["text"] is not None:
        _fail()
    return status


def _mt(value):
    _object(value, _MT_FIELDS)
    status = _choice(value["status"], _STATUSES)
    reviews = _list(value["reviews"], 0, 2, _REVIEW)
    adjudication = value["adjudication"]
    if status != "ok":
        if value["text"] is not None:
            _fail()
        if reviews or adjudication is not None:
            _fail(_REVIEW)
        return status
    _text(value["text"], 4000, nonblank=True)
    reviewer_ids = set()
    error_sets = []
    for review in reviews:
        error_sets.append(_review(review))
        reviewer_id = review["reviewer_id"]
        if reviewer_id in reviewer_ids:
            _fail(_REVIEW)
        reviewer_ids.add(reviewer_id)
    if adjudication is not None:
        _review(adjudication)
        disagreement = len(reviews) == 2 and (
            reviews[0]["fidelity"] != reviews[1]["fidelity"]
            or error_sets[0] != error_sets[1]
        )
        if not disagreement or adjudication["reviewer_id"] in reviewer_ids:
            _fail(_REVIEW)
    # Disagreement without adjudication is valid pending human review.
    return status


def _timing(value, asr_status, mt_status):
    if value is None:
        return
    _object(value, _TIMING_FIELDS, _TIMING)
    _choice(value["clock_domain"], {"same-client-monotonic"}, _TIMING)
    start = _integer(value["speech_start_ms"], 0, _MAX_SAFE_INT, _TIMING)
    end = _integer(value["speech_end_ms"], 0, _MAX_SAFE_INT, _TIMING)
    if end < start:
        _fail(_TIMING)
    render_values = []
    for field, earliest, required_status in (
        ("partial_render_ms", start, asr_status),
        ("source_final_render_ms", end, asr_status),
        ("translation_final_render_ms", end, mt_status),
    ):
        rendered = value[field]
        if rendered is not None:
            _integer(rendered, 0, _MAX_SAFE_INT, _TIMING)
            if rendered < earliest or required_status != "ok":
                _fail(_TIMING)
            render_values.append(rendered)
    if any(later < earlier for earlier, later in zip(render_values, render_values[1:])):
        _fail(_TIMING)


def validate_results(doc, reference):
    """Validate every result and all work budgets against the entire reference.

    Missing result IDs and missing timing/adjudication remain valid coverage gaps.
    The metric budget counts each scorable, successful-ASR pair once, independent
    of strata membership; failed/not-run ASR has no alignment pair.
    """
    reference = validate_reference(reference)
    _object(doc, _RESULTS_FIELDS)
    _integer(doc["schema_version"], 1, 1)
    dataset_id = _identifier(doc["dataset_id"])
    if dataset_id != reference["dataset_id"]:
        _fail(_DATASET)
    _identifier(doc["run_id"])
    _identifier(doc["model_profile"])
    evidence_kind = _choice(doc["evidence_kind"], _KINDS)
    if evidence_kind != reference["kind"]:
        _fail()
    translation_input = _choice(doc["translation_input"], {"asr-output", "reference-source"})
    conditions = _object(doc["conditions"], _CONDITION_FIELDS)
    _identifier(conditions["hardware_profile"])
    _identifier(conditions["network_profile"])
    _integer(conditions["concurrency"], 1, 64)
    _choice(conditions["model_warmup"], {"warm", "cold", "mixed"})
    results = _list(doc["results"], 0, 1000)
    reference_items = {item["id"]: item for item in reference["items"]}
    seen_ids = set()
    text_total = 0
    work_total = 0
    for result in results:
        _object(result, _RESULT_FIELDS)
        item_id = _identifier(result["id"])
        if item_id not in reference_items:
            _fail(_UNKNOWN)
        if item_id in seen_ids:
            _fail()
        seen_ids.add(item_id)
        item = reference_items[item_id]
        asr_status = _asr(result["asr"])
        mt_status = _mt(result["mt"])
        if mt_status == "ok":
            if translation_input == "asr-output" and asr_status != "ok":
                _fail()
            if translation_input == "reference-source" and item["reference_status"] != "scorable":
                _fail()
            text_total += len(result["mt"]["text"])
        if asr_status == "ok":
            text = result["asr"]["text"]
            text_total += len(text)
            normalized_asr_length = _normalized_length(text)
            if item["reference_status"] == "scorable":
                cells = _normalized_length(item["source_text"]) * normalized_asr_length
                if cells > 1_000_000:
                    _fail(_BUDGET)
                work_total += cells
        _timing(result["timing"], asr_status, mt_status)
        if text_total > 400_000 or work_total > 20_000_000:
            _fail(_BUDGET)
    return deepcopy(doc)
