"""Real in-process ASGI wire + finite mobile publication model; no native execution.

The existing API fixture denies socket bind/listen/connect and uses NoSocketLoop,
ASGITransport, fake readiness and a forbidden provider, without ASGI lifespan.
Stop, held response publication and final-slot settlement below are explicit
reference interleavings, not Android/iOS task scheduling or device evidence.
"""
import importlib.util
import json
from dataclasses import asdict
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests/native"))
from mobile_event_reference import MobileEventFlow

spec = importlib.util.spec_from_file_location(
    "mobile_event_change_wire_api", ROOT / "tests/api/test_mobile_events_contract.py")
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
case = fixture.MobileEventContractTests()


def model(flow):
    return {
        "cursor": flow.detector.cursor,
        "metadata_at": flow.detector.metadata_at,
        "metadata_publications": flow.metadata_publications,
        "capture_fresh": flow.capture_fresh,
        "pending": flow.detector.pending is not None,
        "actual_gets": flow.actual_gets,
        "events_gets": flow.events_gets,
        "final_gets": flow.final_gets,
        "stopping": flow.stopping,
        "slot_kind": None if flow.slot is None else flow.slot.kind,
    }


def proposal_summary(proposal):
    return {"needs_snapshot": proposal.needs_snapshot, "summary": asdict(proposal.summary)}


def get_wire(path, *, after=None):
    # SQLite total_changes catches even an unintended write subsequently reverted.
    before = case.store.db.total_changes
    readiness = case.capabilities.calls
    reply = (case.events(after, user="collector") if after is not None else
             case.req("GET", path, user="collector", bearer=True, headers={"Origin": None}))
    assert reply.status_code == 200, "synthetic ASGI GET failed"
    assert case.store.db.total_changes == before, "GET changed the durable store"
    assert len(reply.content) <= 8 * 1024 * 1024
    return {
        "path": path,
        "payload": reply.json(),
        "readonly": case.store.db.total_changes == before,
        "readiness_calls": case.capabilities.calls - readiness,
        "body_bytes": len(reply.content),
        "cache_control": reply.headers.get("cache-control"),
        "content_type": reply.headers.get("content-type"),
        "sets_cookie": "set-cookie" in reply.headers,
    }


def events(after):
    return get_wire(f"/v1/sessions/{case.sid}/events?after={after}&limit=100", after=after)


def snapshot():
    return get_wire(f"/v1/sessions/{case.sid}")


try:
    case.setUp()
    # MobileEventFlow uses sid=session. Seed that ACTUAL server SID and grants;
    # never relabel/normalize a payload from a different server identifier.
    case.session("session")
    case.sid = "session"
    for role in ("controller", "collector"):
        case.store.execute("INSERT INTO session_roles VALUES(?,?,?,0,1,?)",
                           (case.sid, "user-" + role, role, time.time()))
    case.state_event("live")
    case.state_event("idle")  # Nonzero baseline permits a genuinely quiet delta.
    assert case.head() != "0"
    flow = MobileEventFlow()
    flow.start()

    ticket = flow.begin()
    initial = {"wire": events("0"), "before": model(flow)}
    proposal = flow.event_page(ticket, initial["wire"]["payload"], now=0)
    initial["proposal"] = proposal_summary(proposal)
    initial["prepared"] = model(flow)
    # An embedded event snapshot is not a mobile metadata publication.
    initial["actual_snapshot"] = snapshot()
    initial["published"] = flow.publish(ticket, proposal, volatile=False, now=0)
    initial["accepted"] = model(flow)
    flow.settle(ticket)

    # A real controller mutation changes capture metadata but not event history.
    gate_cursor = case.head()
    paused = case.req("POST", user="controller", body={
        "expected_version": 0, "paused": True, "confirmed": True})
    assert paused.status_code == 200, "synthetic capture-gate mutation failed"
    assert case.head() == gate_cursor
    ticket = flow.begin()
    quiet = {"wire": events(flow.detector.cursor), "before": model(flow)}
    proposal = flow.event_page(ticket, quiet["wire"]["payload"], now=1)
    quiet["proposal"] = proposal_summary(proposal)
    quiet["accepted"] = model(flow)
    flow.settle(ticket)

    # Hold an actual full GET response just before publication, then model Stop.
    case.segment("before-stop")
    old_ticket = flow.begin()
    changed = {"wire": events(flow.detector.cursor), "before": model(flow)}
    old_proposal = flow.event_page(old_ticket, changed["wire"]["payload"], now=2)
    changed["proposal"] = proposal_summary(old_proposal)
    changed["prepared"] = model(flow)
    changed["held_snapshot"] = snapshot()
    flow.stop()
    stopped = {"after_stop": model(flow)}
    stopped["automatic_blocked"] = flow.begin() is None
    stopped["final_waited_for_old_slot"] = flow.request_final() is None and flow.final_waiting
    stopped["late_publish"] = flow.publish(old_ticket, old_proposal, volatile=False, now=2)
    try:
        flow.detector.commit(old_proposal, snapshot_accepted=True)
    except ValueError as error:
        stopped["late_commit_error"] = str(error)
    else:
        raise AssertionError("stopped proposal unexpectedly committed")
    stopped["after_late_attempts"] = model(flow)

    # A durable source arrives AFTER the held response and Stop. The final
    # snapshot must read the actual route; an empty hint cannot supply this row.
    final_id = "after-stop-final"
    final_source = "synthetic durable source inserted after Stop"
    case.store.execute(
        "INSERT INTO segments VALUES(?,? ,'event-track',100,200,?,NULL,1,1,1,'fixture-profile','pending')",
        (final_id, case.sid, final_source))
    final = {"quiet_hint": events(case.head())}
    final_ticket = flow.settle(old_ticket)
    assert final_ticket is not None and final_ticket.kind == "final"
    final["old_settle_preserved_final_slot"] = (
        flow.settle(old_ticket) is None and flow.slot == final_ticket)
    final["before_publish"] = model(flow)
    final["actual_snapshot"] = snapshot()
    final["published"] = flow.publish(final_ticket, volatile=False, now=3)
    final["accepted"] = model(flow)
    flow.settle(final_ticket)
    final["settled"] = model(flow)
    final["automatic_still_blocked"] = flow.begin() is None
    final["server_head"] = case.head()
    final["segment_id"] = final_id
    final["source_text"] = final_source
    final["stored_source"] = case.store.one(
        "SELECT source_text FROM segments WHERE id=? AND session_id=?",
        (final_id, case.sid))["source_text"]

    output = {"session_id": case.sid, "initial": initial, "quiet": quiet,
              "changed": changed, "stopped": stopped, "final": final,
              "durable_segments": case.store.one(
                  "SELECT COUNT(*) AS n FROM segments WHERE session_id=?", (case.sid,))["n"],
              "usage_samples": case.store.one(
                  "SELECT sample_count FROM usage WHERE session_id=?", (case.sid,))["sample_count"]}
    raw = json.dumps(output, ensure_ascii=False, separators=(",", ":"))
    secrets = [f"{kind}-{user}" for kind in ("bearer", "cookie", "csrf")
               for user in ("owner", "controller", "collector", "viewer", "admin", "foreign")]
    secrets += ["invite-viewer", "private-invite-hash", "not-a-password"]
    assert not any(secret in raw for secret in secrets), "fixture output must not contain credentials"
    assert len(raw.encode("utf-8")) < 8 * 1024 * 1024
    print(raw)
finally:
    case.doCleanups()
