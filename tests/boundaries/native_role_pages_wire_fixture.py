"""Actual memory/no-socket role-page wire against a finite native lifecycle oracle.

This imports the existing actual factory fixture, not any native implementation.
Only paged GETs claim SQL purity; no snapshot/workspace preflight or lifespan runs.
Public documents and finite facts are emitted, never credentials or SQL text.
"""
from contextlib import ExitStack
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import re
import socket
import sys
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from native_role_page_reference import NativeRolePages, read_page

_spec = importlib.util.spec_from_file_location(
    "native_role_pages_actual_factory", ROOT / "tests/api/test_management_directory_integration.py")
_fixture = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fixture)
BASE = "/v1/sessions/session/roles"
TARGET = "native-wire-0204"
ROW_KEYS = {"user_id", "role", "revoked", "version"}
MAX_REQUESTS = 30
MAX_BYTES = 1024 * 1024


def seed(case):
    """205 extra users plus the unchanged factory identities; sparse anchors/ties."""
    created, now, deleted, foreign = 1700000000.0, time.time(), [], []
    with case.store.transaction() as db:
        db.execute("UPDATE session_roles SET created=?", (created,))
        db.execute("UPDATE memberships SET created=?", (created,))
        db.execute("INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,created,started_at,expires_at) VALUES(?,?,?,?,?,?,?,?,?)",
                   ("native-peer", "owner", "team", "Synthetic peer", "conversation", "yue-zh-CN", now, now, now + 600))
        for index in range(205):
            user = f"native-wire-{204 - index:04d}"
            db.execute("INSERT INTO users VALUES(?,?,?,?,?)",
                       (user, "team", user + "@example.test", "Synthetic native member", "not-a-password"))
            db.execute("INSERT INTO memberships VALUES(?,?,?,?,?,?)", ("team", user, "member", "active", 1, created))
            if index % 9 == 0:
                deleted.append(str(db.execute("INSERT INTO session_roles VALUES(?,?,?,?,?,?)", ("session", user, "viewer", 0, 1, created)).lastrowid))
                foreign.append(str(db.execute("INSERT INTO session_roles VALUES(?,?,?,?,?,?)", ("native-peer", user, "viewer", 0, 1, created)).lastrowid))
                db.execute("DELETE FROM session_roles WHERE session_id=? AND user_id=? AND role=?", ("session", user, "viewer"))
            db.execute("INSERT INTO session_roles VALUES(?,?,?,?,?,?)", ("session", user, "viewer", 0, 3 if index == 0 else 1, created))
            if index == 0:
                for role, revoked, version in (("collector", 0, 7), ("controller", 1, 11)):
                    db.execute("INSERT INTO session_roles VALUES(?,?,?,?,?,?)", ("session", user, role, revoked, version, created))
    assert case.store.one("SELECT COUNT(*) AS n FROM memberships WHERE tenant_id=?", ("team",))["n"] == 209
    assert case.store.one("SELECT COUNT(DISTINCT created) AS n FROM session_roles WHERE session_id=?", ("session",))["n"] == 1
    ordered = case.store.all("SELECT rowid AS anchor,user_id,role,revoked,version FROM session_roles WHERE session_id=? ORDER BY rowid", ("session",))
    assert len(ordered) == 210 and len(deleted) == 23
    return {"extra_users": 205, "member_count": 209, "role_count": 210, "created_ties": True,
            "deleted_cursors": deleted, "foreign_cursors": foreign, "compound_user_id": TARGET,
            "compound_versions": {"viewer": 3, "collector": 7, "controller": 11}}, ordered


def rejected(call):
    try:
        call()
    except ValueError:
        return True
    raise AssertionError("finite oracle unexpectedly admitted a value")


def malformed(first, following):
    """Copied real documents; finite ordinary-JSON checks, not a native decoder."""
    result = []

    def add(name, record, edit, request=None):
        document = deepcopy(record["document"])
        edit(document)
        requested = dict(record["request"] if request is None else request)
        rejected(lambda: read_page(document, after=requested["after"], pin=requested["version"]))
        result.append({"name": name, "request": requested, "document": document, "oracle_rejected": True})

    add("missing-page", first, lambda d: d.pop("directory_page"))
    add("missing-rows", first, lambda d: d.pop("roles"))
    add("null-page", first, lambda d: d.update(directory_page=None))
    add("null-rows", first, lambda d: d.update(roles=None))
    add("extra-metadata", first, lambda d: d["directory_page"].update(extra=0))
    add("missing-previous", first, lambda d: d["directory_page"].pop("previous"))
    for name, value in (("kind", "members"), ("tenant_id", "foreign"), ("session_id", "native-peer"),
                        ("page_size", True), ("after", "00"), ("version", "A" * 64), ("previous", "0")):
        add("scope-" + name, first, lambda d, key=name, v=value: d["directory_page"].update({key: v}))
    add("wrong-requested-pin", following, lambda d: d["directory_page"].update(version="0" * 64))
    add("missing-requested-pin", following, lambda d: None, {"after": following["request"]["after"], "version": None})
    add("previous-not-smaller", following, lambda d: d["directory_page"].update(previous=d["directory_page"]["after"]))
    add("next-not-last", first, lambda d: d["directory_page"].update(next=d["directory_page"]["row_cursors"][-2]))
    add("cursor-count", first, lambda d: d["directory_page"]["row_cursors"].pop())
    for name, value in (("number", 1), ("leading-zero", "01"), ("unsafe", "9007199254740992"), ("unicode", "１")):
        add("last-cursor-" + name, first, lambda d, v=value: d["directory_page"]["row_cursors"].__setitem__(-1, v))
    add("last-cursor-duplicate", first, lambda d: d["directory_page"]["row_cursors"].__setitem__(-1, d["directory_page"]["row_cursors"][-2]))
    for name, key, value in (("bool-revoked", "revoked", True), ("zero-version", "version", 0),
                             ("fraction-version", "version", 1.5), ("unsafe-version", "version", 9007199254740992),
                             ("owner-role", "role", "owner"), ("unsafe-id", "user_id", "invalid/id")):
        add("last-row-" + name, first, lambda d, k=key, v=value: d["roles"][-1].update({k: v}))
    add("last-row-duplicate-tuple", first, lambda d: d["roles"].__setitem__(-1, deepcopy(d["roles"][0])))

    def overfull(d):
        d["roles"].append({"user_id": "extra-row", "role": "viewer", "revoked": 0, "version": 1})
        d["directory_page"]["row_cursors"].append(str(int(d["directory_page"]["row_cursors"][-1]) + 1))
    add("twenty-first-row", first, overfull)
    return result


def lifecycle(pages, errors):
    """Finite state facts using actual page bytes; no native code/transport executes."""
    flow = NativeRolePages()
    initial = flow.initial(pages["first"]["document"], 1000, content=350000)
    flow.draft = {"user": TARGET, "role": "collector", "revoked": True}
    flow.confirm = True
    draft = deepcopy(flow.draft)
    pre_io = []
    for name, loaded, direction in (("copied-object", deepcopy(initial), "next"),
                                     ("arbitrary-direction", initial, "17"),
                                     ("unadvertised-previous", initial, "previous")):
        before = (flow.request, flow.loaded, flow.pending, flow.blocked)
        rejected(lambda: flow.begin(loaded, direction, 1001))
        assert (flow.request, flow.loaded, flow.pending, flow.blocked) == before
        pre_io.append(name)

    def facts(source, now):
        expected = None if flow.blocked or now >= flow.loaded.deadline else {
            role: flow.expected(TARGET, role, now) for role in ("viewer", "collector", "controller")}
        return {"source": source, "row_count": len(flow.loaded.document["rows"]),
                "after": flow.loaded.document["page"]["after"], "pin": flow.loaded.document["page"]["version"],
                "deadline": flow.loaded.deadline, "blocked": flow.blocked, "draft": deepcopy(flow.draft),
                "confirm": flow.confirm, "expected": expected}

    states = {"initial": facts("first", 1000)}
    operation = flow.begin(initial, "next", 1002)
    assert flow.blocked and flow.pending is operation
    rejected(lambda: flow.expected(TARGET, "collector", 1002))
    assert flow.publish(operation, pages["next"]["document"], 1200)
    current = flow.loaded
    assert current is not initial and current.deadline == initial.deadline
    assert flow.draft == draft and not flow.confirm
    states["next"] = facts("next", 1200)
    assert flow.expected(TARGET, "collector", 1200) == 0
    before = (flow.request, flow.loaded, flow.pending, flow.blocked)
    rejected(lambda: flow.begin(initial, "next", 1201))
    flow.fail(operation)
    assert (flow.request, flow.loaded, flow.pending, flow.blocked) == before

    flow.confirm = True
    back = flow.begin(current, "previous", 1300)
    assert back.after == "0"
    assert flow.publish(back, pages["previous"]["document"], 1400)
    assert flow.expected(TARGET, "collector", 1400) == 7
    states["previous"] = facts("previous", 1400)
    flow.confirm = True
    bad_operation = flow.begin(flow.loaded, "next", 1500)
    bad = deepcopy(pages["next"]["document"])
    bad["roles"][-1]["revoked"] = True
    display = flow.loaded
    rejected(lambda: flow.publish(bad_operation, bad, 1600))
    assert flow.loaded is display and flow.blocked
    flow.fail(bad_operation)
    assert flow.pending is None and flow.draft == draft and flow.confirm
    rejected(lambda: flow.expected(TARGET, "collector", 1600))
    rejected(lambda: flow.begin(flow.loaded, "next", 1600))
    states["failed"] = facts("previous", 1600)

    flow.initial(pages["fresh_first"]["document"], 2000, content=5000)
    flow.fail(bad_operation)
    assert not flow.blocked
    states["reload"] = facts("fresh_first", 2000)
    shorter = flow.begin(flow.loaded, "next", 2100)
    assert flow.publish(shorter, pages["fresh_next"]["document"], 2200, content=4500)
    states["shorter"] = facts("fresh_next", 2200)
    request = flow.request
    rejected(lambda: flow.begin(flow.loaded, "previous", 4500))
    rejected(lambda: flow.expected(TARGET, "collector", 4500))
    assert flow.request == request

    # Reset/rebind fences old completion/failure without harming the successor.
    flow.reset()
    old = flow.initial(pages["fresh_first"]["document"], 10)
    pending = flow.begin(old, "next", 11)
    flow.reset()
    successor = flow.initial(pages["fresh_first"]["document"], 20)
    assert not flow.publish(pending, pages["fresh_next"]["document"], 21)
    flow.fail(pending)
    assert flow.loaded is successor and not flow.blocked and flow.pending is None
    assert flow.draft == {} and not flow.confirm

    failures = []
    for label in ("stale_pin", "nonowner", "membership", "credential", "expired"):
        record = errors[label]
        trial = NativeRolePages()
        loaded = trial.initial(pages["first"]["document"], 1000)
        trial.draft = deepcopy(draft)
        trial.confirm = True
        op = trial.begin(loaded, "next", 1001)
        rejected(lambda: trial.publish(op, record["document"], 1002))
        trial.fail(op)
        rejected(lambda: trial.expected(TARGET, "collector", 1003))
        assert trial.loaded is loaded and trial.draft == draft and trial.confirm and trial.blocked
        failures.append({"label": label, "status": record["status"], "blocked": True,
                         "display_preserved": True, "draft_preserved": True, "confirm_preserved": True})
    return {"kind": "finite-Python-native-lifecycle-oracle-not-native-execution", "states": states,
            "pre_io_rejections": pre_io, "old_object_did_not_clear_successor": True,
            "accepted_transition_blocks_before_io": True, "rotated_loaded_object": True,
            "expired_without_new_request": True, "reset_fenced_old_operation": True, "failures": failures}


def main(case):
    seed_proof, ordered = seed(case)
    request_count = page_count = response_bytes = 0

    def account(reply):
        nonlocal request_count, response_bytes
        request_count += 1
        response_bytes += len(reply.content)
        assert request_count <= MAX_REQUESTS and response_bytes < MAX_BYTES
        assert "set-cookie" not in reply.headers

    def page(after="0", pin=None, *, status=200, code=None, user="owner"):
        nonlocal page_count
        page_count += 1
        params = {"page_size": "20", "after": after}
        if pin is not None:
            params["directory_version"] = pin
        trace, before = [], case.store.db.total_changes
        case.store.db.set_trace_callback(trace.append)
        try:
            reply = case.request("GET", BASE, user=user, params=params)
        finally:
            case.store.db.set_trace_callback(None)
        account(reply)
        verbs = [sql.lstrip().split(None, 1)[0].upper() for sql in trace]
        assert case.store.db.total_changes == before
        assert set(verbs) <= {"SELECT", "BEGIN", "COMMIT", "ROLLBACK"}
        assert verbs.count("BEGIN") == verbs.count("ROLLBACK") == 1
        assert all(sql.strip().upper() == "BEGIN" for sql in trace if sql.lstrip().upper().startswith("BEGIN"))
        assert reply.status_code == status, "actual page status differed"
        document = reply.json()
        result = {"status": status, "request": {"after": after, "version": pin}, "document": document,
                  "path": reply.request.url.raw_path.decode("ascii"),
                  "headers": {"cache_control": reply.headers.get("cache-control"), "has_set_cookie": False},
                  "read_proof": {"total_changes_before": before, "total_changes_after": case.store.db.total_changes,
                                 "verbs": sorted(set(verbs)), "statement_count": len(verbs),
                                 "begin_count": verbs.count("BEGIN"), "rollback_count": verbs.count("ROLLBACK")}}
        if status == 200:
            assert set(document) == {"roles", "directory_page"}
            assert all(set(row) == ROW_KEYS and type(row["revoked"]) is int for row in document["roles"])
            assert reply.headers["cache-control"] == "no-store"
            expected = case.store.all("SELECT rowid AS anchor,user_id,role,revoked,version FROM session_roles WHERE session_id=? AND rowid>? ORDER BY rowid LIMIT 20", ("session", int(after)))
            assert document["roles"] == [{key: row[key] for key in ROW_KEYS} for row in expected]
            assert document["directory_page"]["row_cursors"] == [str(row["anchor"]) for row in expected]
            result["oracle"] = read_page(document, after=after, pin=pin)
        else:
            assert not ({"roles", "directory_page"} & set(document))
            if code is not None:
                assert document["error"]["code"] == code
            rejected(lambda: read_page(document, after=after, pin=pin))
        return result

    def post(body, status):
        before = case.store.db.total_changes
        reply = case.request("POST", BASE, json=body)
        account(reply)
        assert reply.status_code == status, "actual tuple CAS status differed"
        document = reply.json()
        if status == 200:
            assert set(document) == {"role"} and set(document["role"]) == ROW_KEYS
            assert type(document["role"]["revoked"]) is bool
        else:
            assert document["error"]["code"] == "version_conflict"
            assert case.store.db.total_changes == before
            assert "roles" not in document and "role" not in document
        return {"status": status, "request_body": body, "document": document,
                "db_changes": case.store.db.total_changes - before}

    pages, errors = {}, {}
    pages["first"] = page()
    meta = pages["first"]["document"]["directory_page"]
    pages["next"] = page(meta["next"], meta["version"])
    assert pages["next"]["document"]["directory_page"]["previous"] == "0"
    pages["previous"] = page("0", meta["version"])
    assert pages["previous"]["document"] == pages["first"]["document"]
    pages["tail"] = page(str(ordered[199]["anchor"]), meta["version"])
    pages["empty"] = page(str(ordered[-1]["anchor"]), meta["version"])
    assert len(pages["tail"]["document"]["roles"]) == 10 and not pages["empty"]["document"]["roles"]
    for label, anchor, code in (("deleted_anchor", seed_proof["deleted_cursors"][0], "directory_cursor_not_found"),
                                ("foreign_anchor", seed_proof["foreign_cursors"][0], "directory_cursor_not_found"),
                                ("max_anchor", "9007199254740991", "directory_cursor_not_found"),
                                ("unsafe_anchor", "9007199254740992", "invalid_directory_cursor")):
        errors[label] = page(anchor, meta["version"], status=422, code=code)
    body = {"user_id": TARGET, "role": "collector", "expected_version": 7, "revoked": True}
    saved = post(body, 200)
    errors["stale_pin"] = page(meta["next"], meta["version"], status=409, code="directory_version_conflict")
    stale_cas = post(body, 409)
    offpage_cas = post({**body, "expected_version": 0}, 409)
    pages["fresh_first"] = page()
    fresh_meta = pages["fresh_first"]["document"]["directory_page"]
    pages["fresh_next"] = page(fresh_meta["next"], fresh_meta["version"])
    pages["fresh_previous"] = page("0", fresh_meta["version"])
    assert fresh_meta["version"] != meta["version"]
    errors["nonowner"] = page(status=404, user="viewer")
    errors["foreign_identity"] = page(status=404, user="foreign")
    case.store.execute("UPDATE memberships SET role=? WHERE user_id=?", ("org_admin", "controller"))
    errors["admin_not_owner"] = page(status=404, user="controller")
    case.store.execute("UPDATE memberships SET status=? WHERE tenant_id=? AND user_id=?", ("removed", "team", "owner"))
    errors["membership"] = page(status=403)
    case.store.execute("UPDATE memberships SET status=? WHERE tenant_id=? AND user_id=?", ("active", "team", "owner"))
    case.store.execute("INSERT INTO memberships VALUES(?,?,?,?,?,?)", ("foreign", "owner", "member", "active", 1, time.time()))
    token_hash = _fixture.digest("fixture-owner")
    case.store.execute("UPDATE auth_tokens SET active_tenant_id=? WHERE hash=?", ("foreign", token_hash))
    errors["selected_tenant"] = page(status=404)
    case.store.execute("UPDATE auth_tokens SET active_tenant_id=?,expires=? WHERE hash=?", ("team", time.time() - 1, token_hash))
    errors["credential"] = page(status=401)
    case.store.execute("UPDATE auth_tokens SET expires=? WHERE hash=?", (time.time() + 600, token_hash))
    case.store.execute("UPDATE sessions SET expires_at=?,state=?,retention_blocked=0 WHERE id=?", (time.time() - 1, "live", "session"))
    errors["expired"] = page(status=410)
    case.store.execute("UPDATE sessions SET expires_at=NULL,retention_days=0,completed=1,retention_completed_at=NULL WHERE id=?", ("session",))
    errors["unresolved"] = page(status=409, code="directory_retention_unresolved")
    case.store.execute("UPDATE sessions SET expires_at=NULL,retention_days=30,completed=0,created=? WHERE id=?", (time.time(), "session"))
    pages["derived_expiry"] = page()
    assert case.store.one("SELECT expires_at FROM sessions WHERE id=?", ("session",))["expires_at"] is None
    assert request_count == 25 and page_count == 22
    extra = deepcopy(pages["first"]["document"])
    extra["roles"][-1]["private_note"] = "discarded-synthetic-row-field"
    assert read_page(extra) == pages["first"]["oracle"]
    return {"mode": "actual-factory-memory-no-socket-ASGI", "scope": {"tenantId": "team", "sessionId": "session"},
            "seed": seed_proof, "request_count": request_count, "page_read_count": page_count,
            "response_bytes": response_bytes, "pages": pages, "errors": errors,
            "saved": saved, "stale_cas": stale_cas, "offpage_cas": offpage_cas,
            "malformed": malformed(pages["first"], pages["next"]),
            "row_extra": {"document": extra, "oracle": read_page(extra)}, "lifecycle": lifecycle(pages, errors)}


def public_output(value):
    encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    assert len(encoded.encode("utf-8")) < MAX_BYTES
    for user in ("owner", "viewer", "collector", "controller", "foreign"):
        assert "fixture-" + user not in encoded
        assert _fixture.digest("fixture-" + user) not in encoded
    assert "@example.test" not in encoded and "not-a-password" not in encoded
    assert re.search(r'"(?:email|password(?:_hash)?|auth_hash|token_hash|csrf|created|directory_row_id)"\s*:', encoded) is None
    assert re.search(r"\b(?:SELECT|INSERT|UPDATE|DELETE)\s+(?:FROM|INTO|SET|[a-z_]+\s+SET)\b", encoded, re.I) is None
    return encoded


if __name__ == "__main__":
    case = _fixture.ManagementDirectoryIntegrationTests()
    with ExitStack() as guards:
        network = [guards.enter_context(patch.object(socket, name, side_effect=AssertionError("network forbidden")))
                   for name in ("socketpair", "getaddrinfo", "create_connection")]
        provider = [guards.enter_context(patch.object(_fixture.fixture._fixture.Provider, name, side_effect=AssertionError("provider forbidden")))
                    for name in ("health", "transcribe", "translate")]
        try:
            case.setUp()
            sockets = [guards.enter_context(patch.object(socket.socket, name, side_effect=AssertionError("sockets forbidden")))
                       for name in ("bind", "listen", "connect", "connect_ex")]
            lifespan = guards.enter_context(patch.object(case.app.state.streams, "start", side_effect=AssertionError("lifespan forbidden")))
            actual_app, scopes = case.app, []

            async def http_only(scope, receive, send):
                scopes.append(scope["type"])
                assert scope["type"] == "http", "only no-socket HTTP scopes are admitted"
                await actual_app(scope, receive, send)

            case.app = http_only
            result = main(case)
            assert all(guard.call_count == 0 for guard in network + provider + sockets + [lifespan])
            assert scopes == ["http"] * result["request_count"]
            result["guards"] = {"socket_calls": 0, "provider_calls": 0, "lifespan_calls": 0, "http_scopes": len(scopes)}
            print(public_output(result))
        finally:
            case.doCleanups()
