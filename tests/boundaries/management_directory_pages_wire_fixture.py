"""Actual management pages from memory/no-socket ASGI; synthetic public data only.

A bounded wire pack, not a service, browser, native/provider, or full traversal test.
The existing fixture delegates to DesktopContentContractTests.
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
    "management_pages_wire_memory", ROOT / "tests/api/test_session_management_contract.py"
)
_fixture = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fixture)

PAGE_SIZE = 20
MAX_REQUESTS = 30
PUBLIC = {
    "members": {"user_id", "role", "status", "version", "display_name"},
    "roles": {"user_id", "role", "revoked", "version"},
}
BASES = {"members": "/v1/workspaces/team/members", "roles": "/v1/sessions/session/roles"}
LITERAL_NAME = '<img src=x onerror="notExecuted()"> & <b>synthetic</b> 𠮷'


def seed(case):
    """Tie timestamps, reverse user IDs, and retain foreign rows around SQL gaps."""
    now, created = time.time(), 1700000000.0
    gaps = {"members": [], "roles": []}
    foreign_anchors = {}
    with case.store.transaction() as db:
        # The delegated owner starts as a member, not an organization administrator.
        db.execute("UPDATE memberships SET role='org_admin' WHERE tenant_id='team' AND user_id='owner'")
        db.execute("UPDATE memberships SET created=?", (created,))
        db.execute("UPDATE session_roles SET created=?", (created,))
        for sid, owner, tenant in (("peer-session", "owner", "team"), ("foreign-session", "foreign", "foreign")):
            db.execute(
                "INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,created,started_at,expires_at) VALUES(?,?,?,'Synthetic directory','conversation','yue-zh-CN',?,?,?)",
                (sid, owner, tenant, now, now, now + 600),
            )
        db.execute("INSERT INTO session_roles VALUES('foreign-session','foreign','viewer',0,1,?)", (created,))
        for index in range(205):
            user = f"wire-{204 - index:04d}"
            name = LITERAL_NAME if index == 0 else f"Synthetic directory user {index}"
            db.execute("INSERT INTO users VALUES(?,'team',?,?,'not-a-password')", (user, user + "@example.test", name))
            if index % 11 == 0:
                # Insert a later foreign row BEFORE deletion so SQLite cannot reuse this rowid.
                gap = db.execute("INSERT INTO memberships VALUES('team',?,'member','active',1,?)", (user, created)).lastrowid
                foreign = db.execute("INSERT INTO memberships VALUES('foreign',?,'member','active',1,?)", (user, created)).lastrowid
                db.execute("DELETE FROM memberships WHERE tenant_id='team' AND user_id=?", (user,))
                gaps["members"].append(str(gap))
                foreign_anchors.setdefault("members", str(foreign))
                gap = db.execute("INSERT INTO session_roles VALUES('session',?,'viewer',0,1,?)", (user, created)).lastrowid
                foreign = db.execute("INSERT INTO session_roles VALUES('peer-session',?,'viewer',0,1,?)", (user, created)).lastrowid
                db.execute("DELETE FROM session_roles WHERE session_id='session' AND user_id=? AND role='viewer'", (user,))
                gaps["roles"].append(str(gap))
                foreign_anchors.setdefault("roles", str(foreign))
            elif index % 7 == 0:
                db.execute("INSERT INTO memberships VALUES('foreign',?,'member','active',1,?)", (user, created))
                db.execute("INSERT INTO session_roles VALUES('peer-session',?,'viewer',0,1,?)", (user, created))
            db.execute("INSERT INTO memberships VALUES('team',?,'member','active',1,?)", (user, created))
            db.execute("INSERT INTO session_roles VALUES('session',?,'viewer',0,1,?)", (user, created))
            if index == 0:
                for role, revoked in (("collector", 0), ("controller", 1)):
                    db.execute("INSERT INTO session_roles VALUES('session',?,?,?,1,?)", (user, role, revoked, created))
    member_count = case.store.one("SELECT COUNT(*) AS n FROM memberships WHERE tenant_id='team'")["n"]
    role_count = case.store.one("SELECT COUNT(*) AS n FROM session_roles WHERE session_id='session'")["n"]
    assert member_count == 209 and role_count == 210
    ties = {
        "members": case.store.one("SELECT COUNT(DISTINCT created) AS n FROM memberships WHERE tenant_id='team'")["n"] == 1,
        "roles": case.store.one("SELECT COUNT(DISTINCT created) AS n FROM session_roles WHERE session_id='session'")["n"] == 1,
    }
    assert all(ties.values())
    for kind, table, scope in (("members", "memberships", "tenant_id='team'"), ("roles", "session_roles", "session_id='session'")):
        # These SQL identifiers are fixture constants, never response/query input.
        assert case.store.one(f"SELECT rowid FROM {table} WHERE {scope} AND rowid=?", (int(foreign_anchors[kind]),)) is None
        assert case.store.one(f"SELECT rowid FROM {table} WHERE rowid=?", (int(gaps[kind][0]),)) is None
    return {"seed_user_count": 205, "member_count": member_count, "role_count": role_count,
            "created_ties": ties, "deleted_cursors": gaps, "foreign_anchors": foreign_anchors,
            "target_user_id": "wire-0204", "literal_display_name": LITERAL_NAME}


def expected_rows(case, kind, after):
    if kind == "members":
        rows = case.store.all(
            "SELECT m.rowid AS anchor,m.user_id,m.role,m.status,m.version,u.display_name FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.tenant_id='team' AND m.rowid>? ORDER BY m.rowid LIMIT 20", (int(after),)
        )
    else:
        rows = case.store.all(
            "SELECT rowid AS anchor,user_id,role,revoked,version FROM session_roles WHERE session_id='session' AND rowid>? ORDER BY rowid LIMIT 20", (int(after),)
        )
    return [{key: row[key] for key in row if key != "anchor"} for row in rows], [str(row["anchor"]) for row in rows]


def main(case):
    seed_proof = seed(case)
    request_count, read_count = 0, 0

    def get_page(kind, after="0", version=None, *, status=200, code=None, user="owner", auth_first=False):
        nonlocal request_count, read_count
        request_count += 1
        read_count += 1
        assert request_count <= MAX_REQUESTS
        params = {"page_size": "20", "after": after}
        if version is not None:
            params["directory_version"] = version
        statements = []
        before = case.store.db.total_changes
        case.store.db.set_trace_callback(statements.append)
        try:
            reply = case.request("GET", BASES[kind], params=params, user=user)
        finally:
            case.store.db.set_trace_callback(None)
        after_changes = case.store.db.total_changes
        assert after_changes == before, "directory GET changed SQLite"
        verbs = [statement.lstrip().split(None, 1)[0].upper() for statement in statements]
        assert set(verbs) <= {"SELECT", "BEGIN", "COMMIT", "ROLLBACK"}
        assert verbs.count("BEGIN") == 1 and verbs.count("ROLLBACK") == 1
        assert all(statement.strip().upper() == "BEGIN" for statement in statements if statement.lstrip().upper().startswith("BEGIN"))
        scans = sum("AS DIRECTORY_ROW_ID" in statement.upper() for statement in statements)
        if auth_first:
            assert scans == 0, "unauthorized request reached directory digest/page scans"
        assert reply.status_code == status, "unexpected management GET status"
        assert "set-cookie" not in reply.headers
        document = reply.json()
        if status == 200:
            assert reply.headers.get("cache-control") == "no-store"
            assert set(document) == {kind, "directory_page"}
            assert len(document[kind]) <= PAGE_SIZE
            assert all(set(row) == PUBLIC[kind] for row in document[kind])
            rows, cursors = expected_rows(case, kind, after)
            assert document[kind] == rows and document["directory_page"]["row_cursors"] == cursors
        else:
            assert document["error"]["code"] == code
            assert not ({"members", "roles", "directory_page"} & set(document))
            rows, cursors = None, None
        record = {"status": reply.status_code, "document": document,
                  "request": {"after": after, "version": version, "pageSize": PAGE_SIZE},
                  "path": reply.request.url.raw_path.decode("ascii"),
                  "headers": {"cache_control": reply.headers.get("cache-control"), "has_set_cookie": "set-cookie" in reply.headers},
                  "read_proof": {"total_changes_before": before, "total_changes_after": after_changes,
                                 "verbs": sorted(set(verbs)), "statement_count": len(verbs),
                                 "begin_count": verbs.count("BEGIN"), "rollback_count": verbs.count("ROLLBACK"),
                                 "directory_select_count": scans}}
        if rows is not None:
            record["expected_rows"], record["expected_row_cursors"] = rows, cursors
        return record

    def post(kind, body, status, code=None):
        nonlocal request_count
        request_count += 1
        assert request_count <= MAX_REQUESTS
        before = case.store.db.total_changes
        reply = case.request("POST", BASES[kind], json=body)
        assert reply.status_code == status, "unexpected management CAS status"
        assert "set-cookie" not in reply.headers
        document = reply.json()
        if code is not None:
            assert document["error"]["code"] == code
            assert case.store.db.total_changes == before
        else:
            assert case.store.db.total_changes > before
        return {"status": reply.status_code, "document": document,
                "db_changes": case.store.db.total_changes - before}

    def triplet(kind):
        first = get_page(kind)
        page = first["document"]["directory_page"]
        assert page["next"] is not None and int(page["next"]) > PAGE_SIZE
        next_page = get_page(kind, page["next"], page["version"])
        previous = next_page["document"]["directory_page"]["previous"]
        assert previous == "0"
        back = get_page(kind, previous, page["version"])
        assert back["document"] == first["document"]
        return {"first": first, "next": next_page, "previous": back}

    directories = {kind: {"base": BASES[kind], "initial": triplet(kind)} for kind in ("members", "roles")}
    target = seed_proof["target_user_id"]
    for kind in ("members", "roles"):
        directory = directories[kind]
        initial = directory["initial"]["first"]["document"]["directory_page"]
        body = {"user_id": target, "role": "org_admin" if kind == "members" else "viewer", "expected_version": 1}
        if kind == "roles":
            body["revoked"] = True
        directory["saved"] = post(kind, body, 200)
        directory["stale_next"] = get_page(kind, initial["next"], initial["version"], status=409, code="directory_version_conflict")
        directory["stale_cas"] = post(kind, body, 409, "version_conflict")
        directory["fresh"] = triplet(kind)
        assert directory["fresh"]["first"]["document"]["directory_page"]["version"] != initial["version"]
        # An unrelated kind's public directory does not change this kind's pin.
        other = "roles" if kind == "members" else "members"
        reference = directories[other].get("fresh", directories[other]["initial"])["first"]["document"]["directory_page"]
        directories[other]["unrelated_change"] = get_page(other, "0", reference["version"])

    for kind, directory in directories.items():
        old = directory["initial"]["first"]["document"]["directory_page"]
        current = directory["fresh"]["first"]["document"]["directory_page"]
        directory["foreign_anchor"] = get_page(kind, seed_proof["foreign_anchors"][kind], current["version"], status=422, code="directory_cursor_not_found")
        directory["unauthorized"] = [
            get_page(kind, old["next"], old["version"], status=404,
                     code="resource_not_found" if kind == "members" else "session_not_found", user="viewer", auth_first=True),
            get_page(kind, "01", old["version"], status=404,
                     code="resource_not_found" if kind == "members" else "session_not_found", user="viewer", auth_first=True),
            get_page(kind, old["next"], old["version"], status=404,
                     code="resource_not_found" if kind == "members" else "session_not_found", user="foreign", auth_first=True),
        ]
    assert request_count == 28 and read_count == 24
    result = {"mode": "synthetic-memory-no-socket-ASGI", "scope": {"tenantId": "team", "sessionId": "session"},
              "seed": seed_proof, "request_count": request_count, "read_count": read_count, "directories": directories}
    encoded = json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    assert len(encoded.encode("utf-8")) < 1024 * 1024
    for user in ("owner", "viewer", "collector", "controller", "foreign"):
        assert "fixture-" + user not in encoded
        assert _fixture.digest("fixture-" + user) not in encoded
    assert "@example.test" not in encoded and "not-a-password" not in encoded
    assert re.search(r'"(?:email|password(?:_hash)?|auth_hash|token_hash|csrf|created|directory_row_id)"\s*:', encoded) is None
    print(encoded)


if __name__ == "__main__":
    case = _fixture.SessionManagementContractTests()
    with ExitStack() as guards:
        for name in ("bind", "listen", "connect", "connect_ex"):
            guards.enter_context(patch.object(socket.socket, name, side_effect=AssertionError("socket use forbidden")))
        guards.enter_context(patch.object(socket, "socketpair", side_effect=AssertionError("socketpair forbidden")))
        guards.enter_context(patch.object(socket, "getaddrinfo", side_effect=AssertionError("DNS forbidden")))
        provider_guards = [guards.enter_context(patch.object(_fixture._fixture.Provider, name, side_effect=AssertionError("provider use forbidden")))
                           for name in ("health", "transcribe", "translate")]
        try:
            case.setUp()
            guards.enter_context(patch.object(case.app.state.streams, "start", side_effect=AssertionError("service lifespan forbidden")))
            main(case)
            assert all(guard.call_count == 0 for guard in provider_guards)
        finally:
            case.doCleanups()
