"""Actual authorized ASGI snapshot fields + independent finite oracle, never native evidence.

The existing NativeTranslationDraftContractTests fixture owns every socket patch,
NoSocketLoop, memory database, cookie request and cleanup. Toy drafts are seeded
directly with seed_draft; no observe/poll/translate/provider work is scheduled.
Consumer-only variants are explicitly separate from actual response fields.
"""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
import unicodedata
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests/native"))
from translation_draft_reference import project

spec = importlib.util.spec_from_file_location(
    "native_translation_draft_wire_api", ROOT / "tests/api/test_native_translation_draft_contract.py")
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)
case = api.NativeTranslationDraftContractTests()


def facts():
    return {
        "durable_counts": {table: case.store.one("SELECT COUNT(*) AS n FROM " + table)["n"]
                           for table in ("segments", "transcript_history", "human_edits", "session_events")},
        "sample_count": case.store.one("SELECT sample_count FROM usage WHERE session_id='session'")["sample_count"],
        "version": case.store.one("SELECT version FROM sessions WHERE id='session'")["version"],
        "provider_calls": len(case.provider.calls),
    }


async def actual_snapshot():
    reply = await case.request("/v1/sessions/session")
    assert reply.status_code == 200, "authorized in-process snapshot failed"
    body = reply.json()
    assert body["id"] == "session" and body["permissions"]["read"] is True
    # Copy only actual response fields needed by the two consumers; no ID aliases
    # or normalization and no auth, headers, result hashes or account metadata.
    snapshot = {key: body[key] for key in
                ("id", "version", "state", "completed", "permissions", "segments", "partial_segments")}
    snapshot["tracks"] = [{key: track[key] for key in ("id", "source_type", "state")}
                          for track in body["tracks"]]
    if "translation_drafts" in body:
        snapshot["translation_drafts"] = body["translation_drafts"]
    assert [track["id"] for track in snapshot["tracks"]] == ["track"]
    for row in snapshot["partial_segments"] + snapshot.get("translation_drafts", []):
        assert (row["session_id"], row["track_id"], row["segment_id"]) == ("session", "track", "native")
    return {"snapshot": snapshot, "projection": project(snapshot)}


async def durable_exclusions():
    # Query while the candidate is actually visible, not merely after clearing it.
    results = []
    for path in ("/v1/sessions/session/export?format=json",
                 "/v1/sessions/session/transcript/export?format=json&edition=machine",
                 "/v1/sessions/session/transcript/export?format=txt&edition=reviewed",
                 "/v1/sessions/session/search?q=synthetic"):
        reply = await case.request(path)
        assert reply.status_code == 200, "durable-only in-process read failed"
        absent = "synthetic native draft" not in reply.text and "translation_drafts" not in reply.text
        assert absent, "volatile draft leaked into durable read"
        results.append({"path": path, "status": reply.status_code, "draft_absent": absent})
    history = await case.request("/v1/sessions/session/segments/native/history")
    assert history.status_code == 404, "volatile-only segment acquired durable history"
    results.append({"path": "/v1/sessions/session/segments/native/history",
                    "status": history.status_code, "draft_absent": "synthetic native draft" not in history.text})
    return results


def consumer_copy(snapshot, operation):
    """Mutate an actual row copy; these are NOT claimed as server responses."""
    result = deepcopy(snapshot)
    target = operation["target"]
    if target == "omitted":
        result.pop("translation_drafts")
    elif target == "array":
        result["translation_drafts"] = deepcopy(operation["value"])
    elif target == "row":
        result["translation_drafts"][0].update(deepcopy(operation["patch"]))
    elif target == "missing":
        del result["translation_drafts"][0][operation["key"]]
    elif target == "duplicate":
        result["translation_drafts"].append(deepcopy(result["translation_drafts"][0]))
    elif target == "same-key-final":
        # Consumer-only final precedence: preserve the actual source identity,
        # do not pretend an online final was executed or rename a native ID.
        final = deepcopy(result["partial_segments"][0])
        final.update(id=final["segment_id"], is_final=True, type="asr.final")
        result["segments"] = [final]
        result["translation_drafts"][0]["revision"] = 9007199254740991
    elif target == "late-null":
        result["translation_drafts"].append(None)
    elif target == "late-stale-malformed":
        row = deepcopy(result["translation_drafts"][0])
        row.update(source_revision=row["source_revision"] + 1, translated_text=None)
        result["translation_drafts"].append(row)
    else:
        raise AssertionError("unknown bounded consumer-copy operation")
    return result


def variant(name, source, operation, actual):
    snapshot = consumer_copy(actual[source]["snapshot"], operation)
    try:
        expected = {"rejected": False, "projection": project(snapshot)}
    except ValueError:
        expected = {"rejected": True}
    return {"name": name, "source": source, "operation": operation, "oracle": expected}


async def exercise():
    before = facts()
    actual = {}
    case.seed_draft()
    actual["observed_prefix"] = await actual_snapshot()
    exclusions = await durable_exclusions()

    case.seed_draft("max-wait", revision=19)
    case.context.online_draft["source_text"] = case.context.online_partial["source_text"]
    actual["max_wait"] = await actual_snapshot()

    case.seed_draft(source_revision=8, revision=21)
    # Ordinary whitespace, combining marks and an astral scalar avoid the known
    # JS/native Unicode White_Space policy difference (not lexical-parity proof).
    nfd = "Cafe\u0301 粵語😀"
    case.context.online_partial["source_text"] = nfd + "仍未完成"
    case.context.online_draft["source_text"] = nfd
    actual["literal_nfd_prefix"] = await actual_snapshot()
    case.context.online_partial["source_text"] = unicodedata.normalize("NFC", nfd) + "仍未完成"
    actual["canonical_but_not_literal"] = await actual_snapshot()

    for name, changes in (
            ("current_revision_changed", {"source_revision": 8, "revision": 8}),
            ("current_start_changed", {"start_ms": 1}),
            ("current_end_changed", {"end_ms": 2001}),
            ("current_prefix_changed", {"source_text": "全新改寫不再匹配原文"})):
        case.seed_draft()
        case.context.online_partial.update(changes)
        actual[name] = await actual_snapshot()
    case.seed_draft()
    case.context.online_draft = None
    actual["empty_projection"] = await actual_snapshot()
    after_drafts = facts()
    assert after_drafts == before, "draft snapshots changed durable state or called translation"

    valid = [
        variant("legacy_omitted_field", "observed_prefix", {"target": "omitted"}, actual),
        variant("optional_ws_discriminant", "observed_prefix",
                {"target": "row", "patch": {"type": "translation.partial"}}, actual),
        variant("same_key_final_beats_higher_draft_revision", "observed_prefix",
                {"target": "same-key-final"}, actual),
        variant("stale_source_revision", "observed_prefix",
                {"target": "row", "patch": {"source_revision": 8}}, actual),
        variant("stale_start", "observed_prefix", {"target": "row", "patch": {"start_ms": 1}}, actual),
        variant("stale_end", "observed_prefix", {"target": "row", "patch": {"end_ms": 2001}}, actual),
        variant("nonprefix", "observed_prefix",
                {"target": "row", "patch": {"source_text": "全新但合法的候選"}}, actual),
        variant("nfc_candidate_not_nfd_prefix", "literal_nfd_prefix",
                {"target": "row", "patch": {"source_text": unicodedata.normalize("NFC", nfd)}}, actual),
    ]
    invalid_specs = [
        ("present_null", {"target": "array", "value": None}),
        ("present_object", {"target": "array", "value": {}}),
        ("null_source", {"target": "row", "patch": {"source_text": None}}),
        ("numeric_translation", {"target": "row", "patch": {"translated_text": 1}}),
        ("boolean_revision", {"target": "row", "patch": {"revision": True}}),
        ("string_source_revision", {"target": "row", "patch": {"source_revision": "7"}}),
        ("numeric_false", {"target": "row", "patch": {"is_final": 0}}),
        ("extra_alias", {"target": "row", "patch": {"id": "native"}}),
        ("extra_cursor", {"target": "row", "patch": {"cursor": "1"}}),
        ("missing_profile", {"target": "missing", "key": "model_profile_version"}),
        ("unknown_track", {"target": "row", "patch": {"track_id": "unknown"}}),
        ("duplicate_track", {"target": "duplicate"}),
        ("valid_then_null", {"target": "late-null"}),
        ("valid_then_stale_malformed", {"target": "late-stale-malformed"}),
        ("stale_malformed_before_filter", {"target": "row",
                                           "patch": {"source_revision": 8, "translated_text": None}}),
        ("ordinary_forbidden_control", {"target": "row", "patch": {"translated_text": "bad\u0000text"}}),
    ]
    rejected = [variant(name, "observed_prefix", operation, actual) for name, operation in invalid_specs]
    assert all(value["oracle"]["rejected"] for value in rejected)
    assert not any(value["oracle"]["rejected"] for value in valid)

    case.seed_draft()
    actual["before_stop"] = await actual_snapshot()
    # Explicit synthetic durable fixture insertion, NOT final-pipeline/model
    # execution. Preserve the actual session/track/native identity and source.
    source = case.context.online_partial
    case.store.execute("INSERT INTO segments VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                       (source["segment_id"], source["session_id"], source["track_id"],
                        source["start_ms"], source["end_ms"], source["source_text"], None,
                        source["revision"], source["source_revision"], 1,
                        source["model_profile_version"], "pending"))
    after_final_seed = facts()
    case.context.online_draft["revision"] = 99
    actual["durable_final"] = await actual_snapshot()
    assert actual["durable_final"]["snapshot"]["segments"][0]["segment_id"] == source["segment_id"]
    assert actual["durable_final"]["snapshot"]["translation_drafts"][0]["revision"] == 99
    assert actual["durable_final"]["projection"] == []
    assert facts() == after_final_seed, "draft read changed explicit final fixture state"
    case.manager.begin_drain(case.context)
    assert case.context.online_draft is None and case.scheduler.closed
    actual["after_stop"] = await actual_snapshot()
    assert actual["after_stop"]["snapshot"]["translation_drafts"] == []
    assert not case.scheduler.poller and not case.scheduler.job
    return {"actual": actual, "consumer_only_valid": valid, "consumer_only_rejected": rejected,
            "exclusions": exclusions, "before": before, "after_drafts": after_drafts,
            "after_final_seed": after_final_seed, "after_stop": facts(),
            "no_socket_loop": True, "stop_closed_draft_scheduler": case.scheduler.closed}


try:
    case.setUp()
    assert isinstance(case.loop, api.fixture.fixture.NoSocketLoop)
    # The inherited provider is toy-only; fail even a synthetic translation call.
    with patch.object(case.provider, "translate", side_effect=AssertionError("no translation work allowed")):
        result = case.run_async(exercise)
    raw = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
    assert len(raw.encode("utf-8")) < 8 * 1024 * 1024
    # Do not deliver response headers, credentials, hashes, passwords or fixture account data.
    for forbidden in ("fixture-draft-auth", "fixture-csrf", "not-a-password", "token_hash", "auth_hash",
                      "password_hash", "result_version", "term_profile_hash"):
        assert forbidden not in raw, "private fixture data escaped"
    print(raw)
finally:
    case.doCleanups()
