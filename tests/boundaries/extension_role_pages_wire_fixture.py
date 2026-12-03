"""Bounded actual role-page responses for extension tests; memory/no-socket ASGI only.

The delegated factory fixture supplies the actual authorization and CAS routes.
Only public response documents and aggregate SQL-read evidence leave this process.
No ASGI lifespan, listener, provider, model, browser, or native client is started.
"""
from contextlib import ExitStack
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
_spec = importlib.util.spec_from_file_location(
    "extension_role_pages_memory", ROOT / "tests/api/test_session_management_contract.py"
)
_fixture = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fixture)

BASE = "/v1/sessions/session/roles"
PAGE_SIZE = 20
MAX_REQUESTS = 12
ROW_KEYS = {"user_id", "role", "revoked", "version"}
PAGE_KEYS = {"kind", "tenant_id", "session_id", "version", "page_size", "after", "next", "previous", "row_cursors"}
TARGET = "extension-wire-0204"


def seed(case):
    """205 team members, sparse scoped rowids, timestamp ties and three role tuples."""
    now, created = time.time(), 1700000000.0
    gaps = []
    with case.store.transaction() as db:
        # Remove unrelated synthetic transcript/track content, not any public identity.
        db.execute("DELETE FROM segments WHERE session_id='session'")
        db.execute("DELETE FROM tracks WHERE session_id='session'")
        db.execute("UPDATE memberships SET created=?", (created,))
        db.execute("UPDATE session_roles SET created=?", (created,))
        db.execute(
            "INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,created,started_at,expires_at) VALUES('extension-peer','owner','team','Synthetic peer','conversation','yue-zh-CN',?,?,?)",
            (now, now, now + 600),
        )
        for index in range(205):
            user = f"extension-wire-{204 - index:04d}"
            db.execute("INSERT INTO users VALUES(?,'team',?,?,'not-a-password')",
                       (user, user + "@example.test", f"Synthetic extension member {index}"))
            db.execute("INSERT INTO memberships VALUES('team',?,'member','active',1,?)", (user, created))
            if index % 9 == 0:
                gap = db.execute("INSERT INTO session_roles VALUES('session',?,'viewer',0,1,?)", (user, created)).lastrowid
                # Preserve a higher foreign rowid before deleting, so SQLite cannot reuse the gap.
                db.execute("INSERT INTO session_roles VALUES('extension-peer',?,'viewer',0,1,?)", (user, created))
                db.execute("DELETE FROM session_roles WHERE session_id='session' AND user_id=? AND role='viewer'", (user,))
                gaps.append(str(gap))
            version = 3 if index == 0 else 1
            db.execute("INSERT INTO session_roles VALUES('session',?,'viewer',0,?,?)", (user, version, created))
            if index == 0:
                for role, revoked, version in (("collector", 0, 7), ("controller", 1, 11)):
                    db.execute("INSERT INTO session_roles VALUES('session',?,?,?,?,?)", (user, role, revoked, version, created))
    assert case.store.one("SELECT COUNT(*) AS n FROM memberships WHERE tenant_id='team'")["n"] == 209
    assert case.store.one("SELECT COUNT(*) AS n FROM session_roles WHERE session_id='session'")["n"] == 210
    assert case.store.one("SELECT COUNT(DISTINCT created) AS n FROM session_roles WHERE session_id='session'")["n"] == 1
    assert case.store.one("SELECT rowid FROM session_roles WHERE rowid=?", (int(gaps[0]),)) is None
    # Actual snapshot capabilities remain disabled without calling any provider method.
    case.app.state.readiness.value = {"ready": False, "profile": "disabled-fixture"}
    case.app.state.readiness.expires = time.monotonic() + 60
    return {"synthetic_members": 205, "member_count": 209, "role_count": 210,
            "created_ties": True, "deleted_cursors": gaps, "compound_user_id": TARGET,
            "compound_versions": {"viewer": 3, "collector": 7, "controller": 11}}


def main(case):
    seed_proof = seed(case)
    request_count, page_read_count = 0, 0

    def page(after="0", version=None, *, status=200, code=None):
        nonlocal request_count, page_read_count
        request_count += 1
        page_read_count += 1
        assert request_count <= MAX_REQUESTS
        params = {"page_size": "20", "after": after}
        if version is not None:
            params["directory_version"] = version
        statements = []
        before = case.store.db.total_changes
        case.store.db.set_trace_callback(statements.append)
        try:
            reply = case.request("GET", BASE, params=params)
        finally:
            case.store.db.set_trace_callback(None)
        changes = case.store.db.total_changes
        verbs = [statement.lstrip().split(None, 1)[0].upper() for statement in statements]
        assert changes == before, "paged GET wrote to SQLite"
        assert set(verbs) <= {"SELECT", "BEGIN", "COMMIT", "ROLLBACK"}
        assert verbs.count("BEGIN") == 1 and verbs.count("ROLLBACK") == 1
        assert all(statement.strip().upper() == "BEGIN" for statement in statements if statement.lstrip().upper().startswith("BEGIN"))
        assert reply.status_code == status, "unexpected role-page status"
        assert "set-cookie" not in reply.headers
        document = reply.json()
        result = {"status": status, "document": document,
                  "request": {"after": after, "version": version},
                  "path": reply.request.url.raw_path.decode("ascii"),
                  "headers": {"cache_control": reply.headers.get("cache-control"), "has_set_cookie": False},
                  "read_proof": {"total_changes_before": before, "total_changes_after": changes,
                                 "verbs": sorted(set(verbs)), "statement_count": len(verbs),
                                 "begin_count": verbs.count("BEGIN"), "rollback_count": verbs.count("ROLLBACK")}}
        if status == 200:
            assert set(document) == {"roles", "directory_page"}
            assert set(document["directory_page"]) == PAGE_KEYS
            assert len(document["roles"]) <= PAGE_SIZE
            assert all(set(row) == ROW_KEYS and type(row["revoked"]) is int for row in document["roles"])
            assert reply.headers.get("cache-control") == "no-store"
            ordered = case.store.all(
                "SELECT rowid AS anchor,user_id,role,revoked,version FROM session_roles WHERE session_id='session' AND rowid>? ORDER BY rowid LIMIT 20", (int(after),))
            result["expected_roles"] = [{key: row[key] for key in ROW_KEYS} for row in ordered]
            result["expected_cursors"] = [str(row["anchor"]) for row in ordered]
            assert document["roles"] == result["expected_roles"]
            assert document["directory_page"]["row_cursors"] == result["expected_cursors"]
        else:
            assert document["error"]["code"] == code
            assert not ({"roles", "directory_page"} & set(document))
        return result

    def triplet():
        first = page()
        metadata = first["document"]["directory_page"]
        assert int(metadata["next"]) > PAGE_SIZE
        following = page(metadata["next"], metadata["version"])
        previous = following["document"]["directory_page"]["previous"]
        assert previous == "0"
        back = page(previous, metadata["version"])
        assert back["document"] == first["document"]
        return {"first": first, "next": following, "previous": back}

    def post(body, status, code=None):
        nonlocal request_count
        request_count += 1
        assert request_count <= MAX_REQUESTS
        before = case.store.db.total_changes
        reply = case.request("POST", BASE, json=body)
        assert reply.status_code == status, "unexpected compound-role CAS status"
        assert "set-cookie" not in reply.headers
        document = reply.json()
        if code is None:
            assert set(document) == {"role"} and set(document["role"]) == ROW_KEYS
            assert type(document["role"]["revoked"]) is bool
            assert case.store.db.total_changes > before
        else:
            assert document["error"]["code"] == code
            assert case.store.db.total_changes == before
        return {"status": status, "request_body": body, "document": document,
                "db_changes": case.store.db.total_changes - before}

    def preflight(path):
        nonlocal request_count
        request_count += 1
        assert request_count <= MAX_REQUESTS
        reply = case.request("GET", path)
        assert reply.status_code == 200, "actual preflight GET failed"
        assert "set-cookie" not in reply.headers
        document = reply.json()
        if path == "/v1/workspaces":
            assert set(document) == {"workspaces", "active_tenant_id"}
            assert all(set(row) == {"id", "name", "role", "version"} for row in document["workspaces"])
        else:
            # Only the actual public preflight projection is exported; no ID is renamed.
            fields = ("id", "tenant_id", "owner_id", "title", "version", "state", "completed", "expires_at", "permissions", "tracks", "segments")
            document = {key: document[key] for key in fields}
            assert document["id"] == "session" and document["tenant_id"] == "team" and document["owner_id"] == "owner"
            assert document["tracks"] == [] and document["segments"] == []
        return {"path": path, "status": 200, "document": document}

    preflights = {"workspaces": preflight("/v1/workspaces"), "snapshot": preflight("/v1/sessions/session")}
    initial = triplet()
    initial_page = initial["first"]["document"]["directory_page"]
    body = {"user_id": TARGET, "role": "collector", "expected_version": 7, "revoked": True}
    saved = post(body, 200)
    stale = page(initial_page["next"], initial_page["version"], status=409, code="directory_version_conflict")
    stale_cas = post(body, 409, "version_conflict")
    offpage_cas = post({**body, "expected_version": 0}, 409, "version_conflict")
    fresh = triplet()
    assert fresh["first"]["document"]["directory_page"]["version"] != initial_page["version"]
    assert request_count == 12 and page_read_count == 7
    return {"mode": "synthetic-memory-no-socket-ASGI", "scope": {"tenantId": "team", "sessionId": "session"},
            "seed": seed_proof, "request_count": request_count, "page_read_count": page_read_count,
            "preflight": preflights, "initial": initial, "saved": saved, "stale_next": stale,
            "stale_cas": stale_cas, "offpage_cas": offpage_cas, "fresh": fresh}


def public_output(value):
    encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    assert len(encoded.encode("utf-8")) < 1024 * 1024
    for user in ("owner", "viewer", "collector", "controller", "foreign"):
        assert "fixture-" + user not in encoded
        assert _fixture.digest("fixture-" + user) not in encoded
    assert "@example.test" not in encoded and "not-a-password" not in encoded
    assert re.search(r'"(?:email|password(?:_hash)?|auth_hash|token_hash|csrf|created|directory_row_id)"\s*:', encoded) is None
    assert re.search(r"\b(?:SELECT|INSERT|UPDATE|DELETE)\s+(?:FROM|INTO|SET|[a-z_]+\s+SET)\b", encoded, re.I) is None
    return encoded


if __name__ == "__main__":
    case = _fixture.SessionManagementContractTests()
    with ExitStack() as guards:
        socket_guards = [guards.enter_context(patch.object(socket.socket, name, side_effect=AssertionError("socket use forbidden")))
                         for name in ("bind", "listen", "connect", "connect_ex")]
        socket_guards += [guards.enter_context(patch.object(socket, name, side_effect=AssertionError("network use forbidden")))
                          for name in ("socketpair", "getaddrinfo", "create_connection")]
        provider_guards = [guards.enter_context(patch.object(_fixture._fixture.Provider, name, side_effect=AssertionError("provider use forbidden")))
                           for name in ("health", "transcribe", "translate")]
        try:
            case.setUp()
            lifespan = guards.enter_context(patch.object(case.app.state.streams, "start", side_effect=AssertionError("lifespan forbidden")))
            result = main(case)
            assert all(guard.call_count == 0 for guard in socket_guards + provider_guards + [lifespan])
            result["guards"] = {"socket_calls": 0, "provider_calls": 0, "lifespan_calls": 0}
            print(public_output(result))
        finally:
            case.doCleanups()
