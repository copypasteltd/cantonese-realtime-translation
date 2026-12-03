"""Twenty finite directory API/helper fixtures: memory SQLite, no socket/lifespan.

Only the installed workspace router is exercised: no application factory, model
provider, inference, service, listener or native app. Synthetic rows are not
product/runtime evidence. Old tests/fixtures are imported read-only for their
no-socket event loop, not copied or counted as new tests.
"""
import asyncio
import hashlib
import importlib.util
import json
from pathlib import Path
import socket
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from services.api import management_pages as pages
from services.api.access import WorkspaceAccess
from services.api.retention import RetentionPolicy
from services.api.store import Store, digest
from services.api.workspaces import install_workspaces

_spec = importlib.util.spec_from_file_location("directory_no_socket", Path(__file__).with_name("test_events.py"))
_fixture = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fixture)


class DirectoryError(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code
        super().__init__(code)


class ManagementDirectoryPagesTests(unittest.TestCase):
    def setUp(self):
        self.loop = _fixture.NoSocketLoop()
        self.addCleanup(self.loop.close)
        for operation in ("bind", "listen", "connect", "connect_ex"):
            guard = patch.object(socket.socket, operation, side_effect=AssertionError("no socket operations"))
            guard.start()
            self.addCleanup(guard.stop)
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.access = WorkspaceAccess(self.store)
        self.retention = RetentionPolicy(self.store)
        self.app = FastAPI()  # No lifespan is run by ASGITransport.
        self.manager = SimpleNamespace(connections={})
        self.identity_snapshots = []
        self.owner_calls = 0
        self.now = time.time()
        with self.store.transaction() as db:
            for tenant in ("team", "other"):
                db.execute("INSERT INTO tenants VALUES(?,?)", (tenant, "Fixture " + tenant))
            for user, tenant, role in (("owner", "team", "org_admin"), ("peer", "team", "member"),
                                       ("admin", "team", "org_admin"), ("foreign", "other", "org_admin")):
                db.execute("INSERT INTO users VALUES(?,?,?,?,?)", (user, tenant, user + "@example.test", "Name " + user, "private-hash"))
                db.execute("INSERT INTO memberships VALUES(?,?,?,'active',1,?)", (tenant, user, role, self.now))
                db.execute("INSERT INTO auth_tokens(hash,user_id,kind,csrf,expires,active_tenant_id) VALUES(?,?,'bearer',NULL,?,?)",
                           (digest("fixture-" + user), user, self.now + 3600, tenant))
            for sid, tenant, owner in (("session", "team", "owner"), ("second", "team", "owner"), ("foreign-session", "other", "foreign")):
                db.execute("INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,created,expires_at) VALUES(?,?,?,'Private title','conversation','yue-zh-CN',?,?)",
                           (sid, owner, tenant, self.now, self.now + 3600))
            for role in ("viewer", "collector", "controller"):
                db.execute("INSERT INTO session_roles VALUES('session',?,?,0,1,?)", ("peer", role, self.now))
            db.execute("INSERT INTO session_roles VALUES('second','peer','viewer',0,1,?)", (self.now,))
            db.execute("INSERT INTO session_roles VALUES('foreign-session','foreign','viewer',0,1,?)", (self.now,))

        @self.app.exception_handler(DirectoryError)
        async def error(request, exc):
            return JSONResponse({"error": {"code": exc.code}}, status_code=exc.status, headers={"Cache-Control": "no-store"})

        install_workspaces(self.app, self.store, self.access, self.identity, self.owner, DirectoryError, None, self.manager)
        self.paths = {"members": "/v1/workspaces/team/members", "roles": "/v1/sessions/session/roles"}

    def identity(self, request, mutation=False):
        # Same DB credential/current-selected-membership protocol as app.identity;
        # the parent owns additional production-factory cross-scope wire tests.
        self.identity_snapshots.append(self.store.db.in_transaction)
        authorization = request.headers.get("authorization", "")
        if not authorization.startswith("Bearer "):
            raise DirectoryError(401, "authentication_required")
        row = self.store.one("SELECT a.*,u.tenant_id FROM auth_tokens a JOIN users u ON u.id=a.user_id WHERE a.hash=? AND a.expires>? AND a.kind='bearer'",
                             (digest(authorization[7:]), time.time()))
        if row is None:
            raise DirectoryError(401, "invalid_auth")
        row["tenant_id"] = row["active_tenant_id"] or row["tenant_id"]
        if not self.access.active_member(row["user_id"], row["tenant_id"]):
            raise DirectoryError(403, "membership_required")
        return row

    def owner(self, request, sid, mutation=False):
        self.owner_calls += 1
        user = self.identity(request, mutation)
        row = self.store.one("SELECT * FROM sessions WHERE id=? AND owner_id=? AND tenant_id=?", (sid, user["user_id"], user["tenant_id"]))
        if row is None:
            raise DirectoryError(404, "session_not_found")
        if not self.retention.check_session(sid)["accessible"]:
            raise DirectoryError(410, "content_unavailable")
        return user, row

    async def send(self, path, user="owner", **kwargs):
        headers = {} if user is None else {"Authorization": "Bearer fixture-" + user}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://memory.test") as client:
            return await client.get(path, headers=headers, **kwargs)

    def request(self, path, user="owner", **kwargs):
        return self.loop.run_until_complete(asyncio.wait_for(self.send(path, user, **kwargs), 15))

    def page(self, kind="members", user="owner", **params):
        return self.request(self.paths[kind], user, params={"page_size": "20", "after": "0", **params})

    def assert_error(self, reply, status, code):
        self.assertEqual(reply.status_code, status, reply.text)
        self.assertEqual(reply.json(), {"error": {"code": code}})
        self.assertFalse(self.store.db.in_transaction)

    def add_many(self, count=237):
        with self.store.transaction() as db:
            for number in range(count):
                user = "row-" + str(count - number)
                db.execute("INSERT INTO users VALUES(?,'team',?,?,'private-row-hash')", (user, user + "@example.test", "Tie 𠮷\n"))
                # Foreign rows interleave global rowids; created values all tie.
                db.execute("INSERT INTO memberships VALUES('other',?,'member','active',1,?)", (user, self.now))
                db.execute("INSERT INTO memberships VALUES('team',?,'member','active',1,?)", (user, self.now))
                for role in ("viewer", "collector", "controller"):
                    db.execute("INSERT INTO session_roles VALUES('second',?,?,0,1,?)", (user, role, self.now))
                    db.execute("INSERT INTO session_roles VALUES('session',?,?,0,1,?)", (user, role, self.now))

    def traverse(self, kind):
        after, pin, rows, cursors = "0", None, [], []
        for _ in range(100):
            reply = self.page(kind, **({"directory_version": pin} if pin else {}), after=after)
            self.assertEqual(reply.status_code, 200, reply.text)
            body = reply.json()
            metadata = body["directory_page"]
            self.assertEqual(metadata["after"], after)
            self.assertEqual(metadata["version"], pin or metadata["version"])
            pin = metadata["version"]
            self.assertLessEqual(len(body[kind]), 20)
            self.assertEqual(len(metadata["row_cursors"]), len(body[kind]))
            numbers = [int(cursor) for cursor in metadata["row_cursors"]]
            self.assertTrue(all(value > int(after) for value in numbers))
            self.assertEqual(numbers, sorted(set(numbers)))
            rows.extend(body[kind])
            cursors.extend(numbers)
            if metadata["next"] is None:
                break
            self.assertEqual(len(body[kind]), 20)
            self.assertEqual(metadata["next"], metadata["row_cursors"][-1])
            after = metadata["next"]
        else:
            self.fail("finite traversal failed to terminate")
        return rows, cursors, pin

    def test_01_no_query_legacy_shape_and_created_order_are_exactly_unchanged(self):
        self.store.execute("UPDATE memberships SET created=created-10 WHERE user_id='peer'")
        self.store.execute("UPDATE session_roles SET created=created-10 WHERE role='controller'")
        for kind, sql in (("members", "SELECT m.user_id,m.role,m.status,m.version,u.display_name FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.tenant_id='team' ORDER BY m.created"),
                          ("roles", "SELECT user_id,role,revoked,version FROM session_roles WHERE session_id='session' ORDER BY created")):
            expected = {kind: self.store.all(sql)}
            reply = self.request(self.paths[kind])
            self.assertEqual(reply.status_code, 200, reply.text)
            self.assertEqual(reply.json(), expected)
            self.assertNotIn("directory_page", reply.json())
        self.assertEqual(self.owner_calls, 1)
        self.assertNotEqual(self.page().json()["members"][0]["user_id"], "peer")

    def test_02_over_200_members_traverse_once_with_timestamp_ties_and_rowid_gaps(self):
        self.add_many()
        rows, cursors, _ = self.traverse("members")
        expected = self.store.all("SELECT rowid AS cursor,user_id FROM memberships WHERE tenant_id='team' ORDER BY rowid")
        self.assertEqual(len(rows), 240)
        self.assertEqual([row["user_id"] for row in rows], [row["user_id"] for row in expected])
        self.assertEqual(cursors, [row["cursor"] for row in expected])
        self.assertEqual(len(cursors), len(set(cursors)))
        self.assertTrue(any(right - left > 1 for left, right in zip(cursors, cursors[1:])))

    def test_03_over_200_roles_preserve_all_three_compound_roles_per_user(self):
        self.add_many(79)
        rows, cursors, _ = self.traverse("roles")
        expected = self.store.all("SELECT rowid AS cursor,user_id,role FROM session_roles WHERE session_id='session' ORDER BY rowid")
        self.assertEqual(len(rows), 240)
        self.assertEqual([(row["user_id"], row["role"]) for row in rows], [(row["user_id"], row["role"]) for row in expected])
        self.assertEqual(cursors, [row["cursor"] for row in expected])
        self.assertEqual(len({(row["user_id"], row["role"]) for row in rows}), 240)
        self.assertTrue(all(type(row["revoked"]) is int and row["revoked"] == 0 for row in rows))

    def test_04_previous_roundtrips_and_pinned_zero_empty_terminal_pages(self):
        self.add_many(44)
        for kind in ("members", "roles"):
            first = self.page(kind).json()
            pin = first["directory_page"]["version"]
            second = self.page(kind, after=first["directory_page"]["next"], directory_version=pin).json()
            self.assertEqual(second["directory_page"]["previous"], "0")
            back = self.page(kind, after="0", directory_version=pin).json()
            self.assertEqual(back, first)
            third = self.page(kind, after=second["directory_page"]["next"], directory_version=pin).json()
            back = self.page(kind, after=third["directory_page"]["previous"], directory_version=pin).json()
            self.assertEqual(back, second)
            _, cursors, _ = self.traverse(kind)
            terminal = self.page(kind, after=str(cursors[-1]), directory_version=pin).json()
            self.assertEqual(terminal[kind], [])
            self.assertIsNone(terminal["directory_page"]["next"])
            self.assertLess(int(terminal["directory_page"]["previous"]), cursors[-1])
        self.store.execute("DELETE FROM session_roles WHERE session_id='session'")
        empty = self.page("roles").json()
        self.assertEqual(empty["roles"], [])
        self.assertEqual([empty["directory_page"][key] for key in ("next", "previous")], [None, None])

    def test_05_duplicate_unknown_and_missing_size_queries_have_exact_errors(self):
        malformed = [([(key, "20"), (key, "20")], "invalid_directory_query") for key in ("page_size", "after", "directory_version")]
        malformed += [([("page_size", "20"), (key, "0")], "invalid_directory_query") for key in ("offset", "limit", "tenant_id", "PAGE_SIZE", "page_size[]", "") ]
        malformed += [([(key, value)], "directory_page_size_required") for key, value in (("after", "0"), ("directory_version", "a" * 64))]
        for kind in ("members", "roles"):
            for params, code in malformed:
                with self.subTest(kind=kind, params=params):
                    self.assert_error(self.request(self.paths[kind], params=params), 422, code)
            for debris in ("&", "&&"):
                self.assert_error(self.request(self.paths[kind] + "?" + debris), 422, "invalid_directory_query")
        self.assertIsNone(pages.parse_directory_request([], DirectoryError))

    def test_06_page_size_is_canonical_ascii_integer_one_through_twenty(self):
        for value in ("", "0", "21", "01", "+1", "-1", "1.0", "1e1", " 2", "2\n", "２", "9" * 100):
            self.assert_error(self.page(page_size=value), 422, "invalid_directory_page_size")
        for value in (None, True, 20, 20.0):
            with self.assertRaises(DirectoryError) as error:
                pages.parse_directory_request([("page_size", value)], DirectoryError)
            self.assertEqual(error.exception.code, "invalid_directory_page_size")
        for size in range(1, 21):
            reply = self.page(page_size=str(size))
            self.assertEqual(reply.status_code, 200, reply.text)
            self.assertEqual(reply.json()["directory_page"]["page_size"], size)
            self.assertLessEqual(len(reply.json()["members"]), size)

    def test_07_cursors_are_canonical_maxsafe_strings_and_nonzero_requires_pin(self):
        pin = self.page().json()["directory_page"]["version"]
        for value in ("", "00", "01", "+1", "-1", "1.0", "1e2", " 1", "1\n", "１２", "9007199254740992", "9" * 100):
            self.assert_error(self.page(after=value, directory_version=pin), 422, "invalid_directory_cursor")
        for value in (True, 1, 1.0, None):
            with self.assertRaises(DirectoryError) as error:
                pages.parse_directory_request([("page_size", "20"), ("after", value)], DirectoryError)
            self.assertEqual(error.exception.code, "invalid_directory_cursor")
        self.assert_error(self.page(after="1"), 422, "directory_version_required")
        self.assert_error(self.page(after=str(pages.MAX_ROW_ID), directory_version=pin), 422, "directory_cursor_not_found")
        first = self.page().json()
        self.assertEqual(first["directory_page"]["after"], "0")

    def test_08_versions_are_lower_hex_pins_and_wrong_pin_conflicts_without_rows(self):
        pin = self.page().json()["directory_page"]["version"]
        for value in ("", "a" * 63, "a" * 65, "A" * 64, "g" * 64, "a" * 64 + "\n"):
            self.assert_error(self.page(directory_version=value), 422, "invalid_directory_version")
        for value in (None, True, 1):
            with self.assertRaises(DirectoryError) as error:
                pages.parse_directory_request([("page_size", "20"), ("directory_version", value)], DirectoryError)
            self.assertEqual(error.exception.code, "invalid_directory_version")
        self.assert_error(self.page(directory_version="0" * 64), 409, "directory_version_conflict")
        self.assertEqual(self.page(directory_version=pin).json()["directory_page"]["version"], pin)

    def test_09_authorization_precedes_query_parsing_and_digest_in_same_snapshot(self):
        with patch("services.api.workspaces.parse_directory_request", side_effect=AssertionError("must authorize first")), \
             patch.object(pages, "_directory_version", side_effect=AssertionError("must not digest unauthorized rows")):
            for kind in ("members", "roles"):
                for user, status, code in ((None, 401, "authentication_required"), ("missing", 401, "invalid_auth"),
                                           ("peer", 404, "resource_not_found" if kind == "members" else "session_not_found"),
                                           ("foreign", 404, "resource_not_found" if kind == "members" else "session_not_found")):
                    self.assert_error(self.request(self.paths[kind], user, params=[("after", "bad"), ("after", "bad")]), status, code)
        self.assertTrue(self.identity_snapshots)
        self.assertTrue(all(self.identity_snapshots))

    def test_10_each_page_rechecks_current_credential_membership_owner_and_tenant(self):
        pins = {kind: self.page(kind).json()["directory_page"]["version"] for kind in self.paths}
        self.store.execute("DELETE FROM auth_tokens WHERE user_id='owner'")
        for kind in self.paths:
            self.assert_error(self.page(kind, directory_version=pins[kind]), 401, "invalid_auth")
        self.store.execute("INSERT INTO auth_tokens(hash,user_id,kind,expires,active_tenant_id) VALUES(?,'owner','bearer',?,'team')", (digest("fixture-owner"), self.now + 3600))
        self.store.execute("UPDATE memberships SET status='removed' WHERE tenant_id='team' AND user_id='owner'")
        for kind in self.paths:
            self.assert_error(self.page(kind, directory_version=pins[kind]), 403, "membership_required")
        self.store.execute("UPDATE memberships SET status='active' WHERE tenant_id='team' AND user_id='owner'")
        self.store.execute("INSERT INTO memberships VALUES('other','owner','member','active',1,?)", (self.now,))
        self.store.execute("UPDATE auth_tokens SET active_tenant_id='other' WHERE user_id='owner'")
        self.assert_error(self.page("roles", directory_version=pins["roles"]), 404, "session_not_found")
        # Membership administration keeps legacy requested-workspace authority.
        self.assertEqual(self.page("members", directory_version=pins["members"]).status_code, 200)
        self.store.execute("UPDATE auth_tokens SET active_tenant_id='team' WHERE user_id='owner'")
        self.store.execute("UPDATE sessions SET owner_id='peer' WHERE id='session'")
        self.assert_error(self.page("roles", directory_version=pins["roles"]), 404, "session_not_found")
        self.store.execute("UPDATE sessions SET owner_id='owner' WHERE id='session'")
        self.store.execute("UPDATE session_roles SET revoked=1 WHERE user_id='peer'")
        self.assert_error(self.page("roles", user="peer"), 404, "session_not_found")
        self.assert_error(self.page("roles", user="admin"), 404, "session_not_found")
        self.store.execute("INSERT INTO session_roles VALUES('session','owner','viewer',1,1,?)", (self.now,))
        self.assertEqual(self.page("roles").status_code, 200)  # Revoked explicit owner role cannot remove implicit ownership.

    def test_11_expired_and_blocked_content_deny_before_parse_without_retention_writes(self):
        for expired, blocked, state in ((self.now - 1, 0, "idle"), (self.now - 1, 0, "live"), (self.now + 300, 1, "idle")):
            self.store.execute("UPDATE sessions SET expires_at=?,retention_blocked=?,state=? WHERE id='session'", (expired, blocked, state))
            before = self.store.one("SELECT * FROM sessions WHERE id='session'")
            changes, trace = self.store.db.total_changes, []
            self.store.db.set_trace_callback(trace.append)
            try:
                with patch("services.api.workspaces.parse_directory_request", side_effect=AssertionError("expiry before parse")), \
                     patch.object(self.retention, "check_session", side_effect=AssertionError("no retention hook")):
                    self.assert_error(self.page("roles", after="bad"), 410, "content_unavailable")
            finally:
                self.store.db.set_trace_callback(None)
            self.assertEqual(self.store.db.total_changes, changes)
            self.assertEqual(self.store.one("SELECT * FROM sessions WHERE id='session'"), before)
            self.assertFalse(any(sql.lstrip().upper().startswith(("UPDATE", "INSERT", "DELETE", "BEGIN IMMEDIATE")) for sql in trace), trace)

    def test_12_missing_expiry_uses_readonly_derivation_and_unknown_zero_day_fails_closed(self):
        cases = [(30, 0, None, self.now, 200, None), (1, 0, None, self.now - 90000, 410, "content_unavailable"),
                 (0, 0, None, self.now - 90000, 200, None), (0, 1, self.now, self.now - 90000, 200, None),
                 (0, 1, self.now - 61, self.now, 410, "content_unavailable"),
                 (0, 1, None, self.now, 409, "directory_retention_unresolved")]
        for days, completed, completed_at, created, status, code in cases:
            self.store.execute("UPDATE sessions SET expires_at=NULL,retention_days=?,completed=?,retention_completed_at=?,created=? WHERE id='session'",
                               (days, completed, completed_at, created))
            before = self.store.one("SELECT * FROM sessions WHERE id='session'")
            changes = self.store.db.total_changes
            reply = self.page("roles")
            if code:
                self.assert_error(reply, status, code)
            else:
                self.assertEqual(reply.status_code, status, reply.text)
            self.assertEqual(self.store.db.total_changes, changes)
            self.assertEqual(self.store.one("SELECT * FROM sessions WHERE id='session'"), before)
        # A stored future expiry remains authoritative even for unknown completion.
        self.store.execute("UPDATE sessions SET expires_at=? WHERE id='session'", (self.now + 300,))
        self.assertEqual(self.page("roles").status_code, 200)

    def test_13_every_member_public_value_insertion_deletion_and_rowid_change_invalidates_pin(self):
        self.add_many(23)
        statements = [("UPDATE users SET display_name='Renamed' WHERE id='row-1'", ()),
                      ("UPDATE memberships SET role='org_admin' WHERE tenant_id='team' AND user_id='row-1'", ()),
                      ("UPDATE memberships SET status='removed' WHERE tenant_id='team' AND user_id='row-1'", ()),
                      ("UPDATE memberships SET version=version+1 WHERE tenant_id='team' AND user_id='row-1'", ()),
                      ("UPDATE memberships SET rowid=rowid+1000 WHERE tenant_id='team' AND user_id='row-1'", ()),
                      ("DELETE FROM memberships WHERE tenant_id='team' AND user_id='row-2'", ()),
                      ("INSERT INTO memberships VALUES('team','foreign','member','active',1,?)", (self.now,))]
        for sql, params in statements:
            pin = self.page().json()["directory_page"]["version"]
            self.store.execute(sql, params)
            self.assert_error(self.page(directory_version=pin), 409, "directory_version_conflict")
            self.assertNotEqual(self.page().json()["directory_page"]["version"], pin)

    def test_14_roles_insert_delete_compound_role_revoked_and_version_changes_invalidate_pin(self):
        self.add_many(23)
        statements = [("UPDATE session_roles SET revoked=1 WHERE session_id='session' AND user_id='row-1' AND role='viewer'", ()),
                      ("UPDATE session_roles SET version=version+1 WHERE session_id='session' AND user_id='row-1' AND role='collector'", ()),
                      ("UPDATE session_roles SET rowid=rowid+1000 WHERE session_id='session' AND user_id='row-1' AND role='controller'", ()),
                      ("DELETE FROM session_roles WHERE session_id='session' AND user_id='row-2' AND role='viewer'", ()),
                      ("UPDATE session_roles SET role='viewer' WHERE session_id='session' AND user_id='row-2' AND role='collector'", ()),
                      ("INSERT INTO session_roles VALUES('session','admin','viewer',0,1,?)", (self.now,))]
        for sql, params in statements:
            pin = self.page("roles").json()["directory_page"]["version"]
            self.store.execute(sql, params)
            self.assert_error(self.page("roles", directory_version=pin), 409, "directory_version_conflict")

    def test_15_unrelated_directories_timestamps_private_fields_and_content_do_not_change_pins(self):
        pins = {kind: self.page(kind).json()["directory_page"]["version"] for kind in self.paths}
        self.store.execute("UPDATE memberships SET version=version+1 WHERE tenant_id='other'")
        self.store.execute("UPDATE session_roles SET version=version+1 WHERE session_id='second'")
        self.store.execute("UPDATE memberships SET created=created+100")
        self.store.execute("UPDATE session_roles SET created=created-100")
        self.store.execute("UPDATE users SET email=email||'.changed',password_hash='secret-changed'")
        self.store.execute("UPDATE sessions SET title='changed private title',version=version+1 WHERE id='session'")
        self.store.execute("INSERT INTO usage VALUES('session',12345)")
        for kind, pin in pins.items():
            reply = self.page(kind, directory_version=pin)
            self.assertEqual(reply.status_code, 200, reply.text)
            self.assertEqual(reply.json()["directory_page"]["version"], pin)
        # A name is public in members, but not public in a roles directory.
        self.store.execute("UPDATE users SET display_name='changed display' WHERE id='peer'")
        self.assertEqual(self.page("roles", directory_version=pins["roles"]).status_code, 200)
        self.assert_error(self.page(directory_version=pins["members"]), 409, "directory_version_conflict")

    def test_16_anchors_are_scoped_and_pins_never_authorize_cross_directory_or_session(self):
        pins = {kind: self.page(kind).json()["directory_page"]["version"] for kind in self.paths}
        foreign_member = str(self.store.one("SELECT rowid AS cursor FROM memberships WHERE tenant_id='other'")["cursor"])
        foreign_role = str(self.store.one("SELECT rowid AS cursor FROM session_roles WHERE session_id='foreign-session'")["cursor"])
        for kind, after in (("members", foreign_member), ("roles", foreign_role), ("roles", str(pages.MAX_ROW_ID))):
            self.assert_error(self.page(kind, after=after, directory_version=pins[kind]), 422, "directory_cursor_not_found")
        self.assert_error(self.page("roles", directory_version=pins["members"]), 409, "directory_version_conflict")
        self.assert_error(self.request("/v1/sessions/second/roles", params={"page_size": "20", "directory_version": pins["roles"]}), 409, "directory_version_conflict")
        self.assert_error(self.request("/v1/sessions/foreign-session/roles", params={"page_size": "20", "directory_version": pins["roles"]}), 404, "session_not_found")
        self.assert_error(self.request("/v1/workspaces/other/members", params={"page_size": "20", "directory_version": pins["members"]}), 404, "resource_not_found")

    def test_17_success_and_errors_are_readonly_single_deferred_snapshots_with_no_private_fields(self):
        self.add_many(23)
        for kind in ("members", "roles"):
            trace, changes = [], self.store.db.total_changes
            self.store.db.set_trace_callback(trace.append)
            try:
                reply = self.page(kind)
            finally:
                self.store.db.set_trace_callback(None)
            self.assertEqual(reply.status_code, 200, reply.text)
            self.assertEqual(self.store.db.total_changes, changes)
            self.assertEqual(trace[0], "BEGIN")
            self.assertEqual(trace[-1], "ROLLBACK")
            self.assertFalse(any(sql.lstrip().upper().startswith(("UPDATE", "INSERT", "DELETE", "ALTER", "CREATE", "BEGIN IMMEDIATE")) for sql in trace))
            self.assertTrue(any("LIMIT 21" in sql and ("rowid>0" in sql) for sql in trace), trace)
            body, metadata = reply.json(), reply.json()["directory_page"]
            self.assertEqual(set(metadata), {"kind", "tenant_id", "session_id", "version", "page_size", "after", "next", "previous", "row_cursors"})
            self.assertEqual((metadata["kind"], metadata["tenant_id"], metadata["session_id"]), (kind, "team", None if kind == "members" else "session"))
            self.assertRegex(metadata["version"], r"^[a-f0-9]{64}$")
            allowed = {"user_id", "role", "version", "status", "display_name"} if kind == "members" else {"user_id", "role", "revoked", "version"}
            self.assertTrue(all(set(row) == allowed for row in body[kind]))
            for field in ("email", "password_hash", "auth_hash", "created", "directory_row_id", "title", "private-hash", "fixture-owner"):
                self.assertNotIn(field, reply.text)
            self.assertEqual(reply.headers["cache-control"], "no-store")
            self.assertNotIn("set-cookie", reply.headers)
            changes = self.store.db.total_changes
            self.assert_error(self.page(kind, directory_version="0" * 64), 409, "directory_version_conflict")
            self.assertEqual(self.store.db.total_changes, changes)
        self.assertTrue(all(self.identity_snapshots))
        self.assertEqual(self.owner_calls, 0)
        self.assertEqual(self.manager.connections, {})

    def test_18_streaming_digest_enforces_actual_default_row_and_canonical_byte_admission(self):
        class Scan:
            def __init__(self, count, name):
                self.count, self.name, self.closed, self.seen = count, name, False, 0
            def __iter__(self):
                for value in range(1, self.count + 1):
                    self.seen += 1
                    yield {"directory_row_id": value, "user_id": "user-" + str(value), "role": "member", "status": "active", "version": 1, "display_name": self.name}
            def fetchall(self):
                raise AssertionError("directory scan must stream")
            def close(self):
                self.closed = True
        class DB:
            def __init__(self, scan):
                self.scan = scan
            def execute(self, sql, params):
                if "LIMIT" in sql:
                    raise AssertionError("over-bound scan must fail before page lookup")
                return self.scan
        self.assertEqual((pages.MAX_SCAN_ROWS, pages.MAX_SCAN_BYTES), (100000, 32 * 1024 * 1024))
        for count, name in ((100001, "x"), (9000, "𠮷" * 1000)):
            scan = Scan(count, name)
            with self.assertRaises(DirectoryError) as error:
                pages.read_directory_page(DB(scan), "members", "team", None, pages.DirectoryPageRequest(20, 0, None), DirectoryError)
            self.assertEqual((error.exception.status, error.exception.code), (413, "directory_too_large"))
            self.assertTrue(scan.closed)
            self.assertLessEqual(scan.seen, 100001)
            if len(name) == 1000:
                self.assertLess(scan.seen, 9000)
        # Exact canonical-byte boundary: header and each row have a counted LF.
        original = self.page().json()
        records = self.store.all("SELECT m.rowid AS directory_row_id,m.user_id,m.role,m.status,m.version,u.display_name FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.tenant_id='team' ORDER BY m.rowid")
        encode = lambda value: json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode() + b"\n"
        size = len(encode(["management-directory-v1", "members", "team", None]))
        for record in records:
            rowid = record.pop("directory_row_id")
            size += len(encode([rowid, record]))
        with patch.object(pages, "MAX_SCAN_BYTES", size):
            self.assertEqual(self.page().json(), original)
        with patch.object(pages, "MAX_SCAN_BYTES", size - 1):
            self.assert_error(self.page(), 413, "directory_too_large")

    def test_19_actual_json_page_bytes_are_measured_and_persisted_rows_fail_closed(self):
        self.store.execute("UPDATE users SET display_name=? WHERE id='peer'", ("𠮷\n\x00" * 200,))
        reply = self.page()
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(pages.MAX_PAGE_BYTES, 1024 * 1024)
        size = len(JSONResponse(reply.json()).body)
        self.assertEqual(size, len(reply.content))
        with patch.object(pages, "MAX_PAGE_BYTES", size):
            self.assertEqual(self.page().content, reply.content)
        with patch.object(pages, "MAX_PAGE_BYTES", size - 1):
            self.assert_error(self.page(), 413, "directory_too_large")
        # Pure row validator catches invalid migrated data anywhere in the scan.
        valid = {"directory_row_id": 1, "user_id": "safe-1", "role": "member", "status": "active", "version": 1, "display_name": "𠮷" * 1000}
        self.assertEqual(pages._public_row(valid, "members", DirectoryError)[1]["display_name"], valid["display_name"])
        invalid = [("version", value) for value in (True, 0, -1, 1.5, "1", pages.MAX_ROW_ID + 1)]
        invalid += [("directory_row_id", value) for value in (True, 0, -1, pages.MAX_ROW_ID + 1)]
        invalid += [("user_id", value) for value in ("", "x" * 129, "非ascii", "bad id", "bad\n", "bad/path")]
        invalid += [("display_name", value) for value in (True, "x" * 1001, "\ud800", "\udfff")]
        invalid += [("role", "removed"), ("status", "unknown")]
        for key, value in invalid:
            with self.subTest(key=key, value=repr(value)):
                with self.assertRaises(DirectoryError) as error:
                    pages._public_row({**valid, key: value}, "members", DirectoryError)
                self.assertEqual(error.exception.code, "directory_too_large")
        role = {"directory_row_id": 1, "user_id": "safe", "role": "viewer", "version": 1, "revoked": 0}
        for value in (True, False, -1, 2, 0.0, "0", None):
            with self.assertRaises(DirectoryError):
                pages._public_row({**role, "revoked": value}, "roles", DirectoryError)
        self.store.execute("UPDATE memberships SET version=1.5 WHERE tenant_id='team' AND user_id='peer'")
        self.assert_error(self.page(), 413, "directory_too_large")

    def test_20_canonical_sha_covers_all_public_rows_scope_and_maxsafe_integer_rowids(self):
        self.store.execute("UPDATE memberships SET rowid=? WHERE tenant_id='team' AND user_id='peer'", (pages.MAX_ROW_ID,))
        reply = self.page()
        self.assertEqual(reply.status_code, 200, reply.text)
        body = reply.json()
        self.assertEqual(body["directory_page"]["row_cursors"][-1], str(pages.MAX_ROW_ID))
        rows = self.store.all("SELECT m.rowid AS directory_row_id,m.user_id,m.role,m.status,m.version,u.display_name FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.tenant_id='team' ORDER BY m.rowid")
        digest_reference = hashlib.sha256()
        for value in [["management-directory-v1", "members", "team", None]] + [[row["directory_row_id"], {key: value for key, value in row.items() if key != "directory_row_id"}] for row in rows]:
            digest_reference.update(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode() + b"\n")
        self.assertEqual(body["directory_page"]["version"], digest_reference.hexdigest())
        with self.store.lock:
            self.store.db.execute("BEGIN")
            try:
                options = pages.DirectoryPageRequest(20, 0, None)
                one = pages.read_directory_page(self.store.db, "roles", "team", "session", options, DirectoryError)
                two = pages.read_directory_page(self.store.db, "roles", "other", "session", options, DirectoryError)
                self.assertNotEqual(one["directory_page"]["version"], two["directory_page"]["version"])
                for kind, tenant, sid in (("members", "unsafe tenant", None), ("roles", "team", "bad/session"), ("roles", "x" * 129, "session")):
                    with self.assertRaises(DirectoryError):
                        pages.read_directory_page(self.store.db, kind, tenant, sid, options, DirectoryError)
            finally:
                self.store.db.execute("ROLLBACK")


if __name__ == "__main__":
    unittest.main()
