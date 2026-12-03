"""Local SQLite + in-process ASGI fixtures; no socket/service/model/audio runtime."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
import httpx

from services.api.retention import DAY, RetentionError, RetentionPolicy, install_retention
from services.api.store import Store


class MockAPIError(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code


class RetentionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(str(Path(self.temp.name) / "fixture.sqlite3"))
        self.now = time.time()
        self.owner = {"user_id": "usr_owner_private", "tenant_id": "ten_private"}
        self.peer = {"user_id": "usr_peer_private", "tenant_id": "ten_private"}
        self.other = {"user_id": "usr_other_private", "tenant_id": "ten_other"}
        for tenant in ("ten_private", "ten_other"):
            self.store.execute("INSERT INTO tenants VALUES(?,?)", (tenant, "fixture tenant"))
        for identity in (self.owner, self.peer, self.other):
            self.store.execute("INSERT INTO users VALUES(?,?,?,?,?)", (identity["user_id"], identity["tenant_id"], identity["user_id"] + "@fixture.test", "fixture user", "not-a-login"))
        self.policy = RetentionPolicy(self.store)

    def tearDown(self):
        self.store.db.close()
        self.temp.cleanup()

    def session(self, sid="ses_private", days=30, created=None, owner=None):
        identity = owner or self.owner
        created = self.now if created is None else created
        self.store.execute("INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,created) VALUES(?,?,?,?,?,?,?)",
                           (sid, identity["user_id"], identity["tenant_id"], "CONFIDENTIAL TITLE", "conversation", "yue-zh-CN", created))
        self.store.execute("INSERT INTO usage(session_id) VALUES(?)", (sid,))
        self.policy.initialize_session(sid, days)
        return sid

    def track(self, sid, state="ended"):
        tid = "trk_" + sid
        self.store.execute("INSERT INTO tracks(id,session_id,source_type,client_instance,state,epoch,last_seen,token_hash,token_expires,origin_scope) VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (tid, sid, "mic", "fixture", state, 1, self.now, "hash-only", self.now + 60, "web"))
        return tid

    def content(self, sid):
        tid = self.track(sid)
        self.store.execute("INSERT INTO frames VALUES(?,?,?,?,?,?)", (tid, 1, "0", "0", 320, "not-audio-only-hash"))
        self.store.execute("INSERT INTO segments VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                           ("seg_" + sid, sid, tid, 0, 20, "CONFIDENTIAL SOURCE", "CONFIDENTIAL TRANSLATION", 1, 1, 1, "fixture", "complete"))
        self.store.execute("INSERT INTO invites VALUES(?,?,?,?,?)", ("inv_" + sid, sid, "invite-secret-hash", self.now + 600, 0))
        self.store.execute("INSERT INTO viewer_grants VALUES(?,?,?)", ("viewer-grant-hash", "inv_" + sid, self.now + 600))
        self.store.execute("UPDATE usage SET sample_count=320 WHERE session_id=?", (sid,))
        self.store.execute("INSERT INTO usage_ledger VALUES(?,?,?)", (self.store.meter_key(self.owner["tenant_id"], self.owner["user_id"]), "2026-12-01", 320))

    def assert_error(self, status, code, method, *args, **kwargs):
        with self.assertRaises(RetentionError) as caught:
            method(*args, **kwargs)
        self.assertEqual((caught.exception.status, caught.exception.code), (status, code))

    def test_default_migration_and_fresh_initialization_are_idempotent(self):
        sid = self.session()
        value = self.policy.metadata(sid, self.owner, now=self.now)
        self.assertEqual(value["retention_days"], 30)
        self.assertEqual(value["expires_at"], self.now + 30 * DAY)
        self.assertFalse(value["original_audio_stored"])
        RetentionPolicy(self.store)
        self.assertEqual(self.policy.initialize_session(sid, 365)["expires_at"], value["expires_at"])
        self.store.execute("INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,created) VALUES(?,?,?,?,?,?,?)",
                           ("ses_legacy", self.owner["user_id"], self.owner["tenant_id"], "legacy", "meeting", "yue-zh-CN", self.now - DAY))
        RetentionPolicy(self.store)
        self.assertEqual(self.policy.metadata("ses_legacy", self.owner)["expires_at"], self.now + 29 * DAY)

    def test_configure_owner_tenant_scope_strict_days_and_no_null_owner_bypass(self):
        sid = self.session()
        for wrong in (self.peer, self.other, {**self.owner, "tenant_id": "ten_other"}, {"viewer_session": sid}, None):
            self.assert_error(404, "session_not_found", self.policy.metadata, sid, wrong)
            self.assert_error(404, "session_not_found", self.policy.configure, sid, 3, 1, wrong)
            self.assert_error(404, "session_not_found", self.policy.delete, sid, wrong)
        for days in (-1, 366, True, 1.0, "30", None):
            self.assert_error(422, "invalid_retention_days", self.policy.configure, sid, days, 1, self.owner)
        for version in (0, True, 1.0, "1"):
            self.assert_error(422, "invalid_expected_version", self.policy.configure, sid, 1, version, self.owner)
        value = self.policy.configure(sid, 365, 1, self.owner, now=self.now)
        self.assertEqual((value["version"], value["expires_at"]), (2, self.now + 365 * DAY))

    def test_configure_concurrent_compare_and_swap_uses_session_version(self):
        sid = self.session()
        def attempt(days):
            try:
                return self.policy.configure(sid, days, 1, self.owner, now=self.now)["version"]
            except RetentionError as exc:
                return exc.code
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, (2, 3)))
        self.assertCountEqual(results, [2, "version_conflict"])
        self.assertEqual(self.store.one("SELECT version FROM sessions WHERE id=?", (sid,))["version"], 2)

    def test_idle_requires_no_unfinished_tracks_for_configure_and_delete(self):
        sid = self.session()
        tid = self.track(sid, "active")  # inconsistent idle must fail closed
        self.assert_error(409, "session_not_idle", self.policy.configure, sid, 2, 1, self.owner)
        self.assert_error(409, "session_not_idle", self.policy.delete, sid, self.owner)
        self.store.execute("UPDATE tracks SET state='ended' WHERE id=?", (tid,))
        self.store.execute("UPDATE sessions SET state='draining' WHERE id=?", (sid,))
        self.assert_error(409, "session_not_idle", self.policy.delete, sid, self.owner)

    def test_expiry_boundary_prevents_access_and_cannot_be_resurrected(self):
        sid = self.session(days=1)
        expiry = self.now + DAY
        self.assertTrue(self.policy.check_session(sid, expiry - 0.001)["accessible"])
        value = self.policy.check_session(sid, expiry)
        self.assertEqual((value["exists"], value["expired"], value["accessible"]), (True, True, False))
        self.assert_error(410, "content_unavailable", self.policy.configure, sid, 365, 1, self.owner, now=expiry)
        self.assertTrue(self.policy.metadata(sid, self.owner, now=expiry)["expired"])
        self.assertFalse(self.policy.check_session("missing")["exists"])
        self.assertIn(sid, self.policy.sweep(expiry)["deleted"])

    def test_zero_days_survives_new_idle_then_completes_with_fixed_60s_grace(self):
        sid = self.session(days=0)
        self.assertIsNone(self.policy.check_session(sid, self.now + 10 * DAY)["expires_at"])
        self.assertEqual(self.policy.sweep(self.now + 10 * DAY)["deleted"], [])
        self.assert_error(409, "session_not_completed", self.policy.complete, sid, self.now)
        self.store.execute("UPDATE sessions SET completed=1,version=version+1 WHERE id=?", (sid,))
        first = self.policy.complete(sid, self.now)
        self.assertEqual(first["expires_at"], self.now + 60)
        self.assertEqual(self.policy.complete(sid, self.now + 50)["expires_at"], self.now + 60)
        RetentionPolicy(self.store)
        self.assertTrue(self.policy.check_session(sid, self.now + 59.999)["accessible"])
        self.assertFalse(self.policy.check_session(sid, self.now + 60)["accessible"])
        self.assertEqual(self.policy.sweep(self.now + 60)["deleted"], [sid])

    def test_switch_completed_session_to_zero_uses_original_completion(self):
        sid = self.session()
        self.store.execute("UPDATE sessions SET completed=1 WHERE id=?", (sid,))
        self.policy.complete(sid, self.now)
        value = self.policy.configure(sid, 0, 1, self.owner, now=self.now + 120)
        self.assertEqual(value["expires_at"], self.now + 60)
        self.assertTrue(value["expired"])

    def test_live_expired_blocks_before_drain_and_only_reaps_after_idle(self):
        sid = self.session(days=1)
        tid = self.track(sid, "active")
        self.store.execute("UPDATE sessions SET state='live' WHERE id=?", (sid,))
        value = self.policy.check_session(sid, self.now + DAY)
        self.assertTrue(value["blocked"])
        self.assertFalse(value["accessible"])
        self.assertEqual(self.store.one("SELECT state FROM sessions WHERE id=?", (sid,))["state"], "draining")
        self.assertEqual(self.policy.sweep(self.now + DAY)["blocked"], [sid])
        self.assertIsNotNone(self.store.one("SELECT id FROM tracks WHERE id=?", (tid,)))
        self.store.execute("UPDATE tracks SET state='ended' WHERE id=?", (tid,))
        self.store.execute("UPDATE sessions SET state='idle' WHERE id=?", (sid,))
        self.assertEqual(self.policy.sweep(self.now + DAY)["deleted"], [sid])

    def test_guard_can_run_inside_existing_stream_transaction(self):
        sid = self.session(days=1)
        self.track(sid, "active")
        with self.store.transaction():
            self.assertTrue(self.policy.check_session(sid, self.now + DAY)["blocked"])
        self.assertTrue(self.policy.check_session(sid, self.now + DAY)["blocked"])

    def test_sweep_limit_and_rotation_past_blocked_sessions(self):
        for index in range(53):
            sid = self.session("ses_%03d" % index, days=1)
            if index < 50:
                self.track(sid, "active")
        first = self.policy.sweep(self.now + DAY)
        self.assertEqual((first["examined"], len(first["blocked"]), first["deleted"]), (50, 50, []))
        second = self.policy.sweep(self.now + DAY)
        self.assertEqual((second["examined"], len(second["deleted"])), (3, 3))
        self.assertEqual(self.policy.sweep(self.now + DAY, budget=0)["examined"], 0)
        for budget in (51, -1, True, 1.5):
            self.assert_error(422, "invalid_sweep_budget", self.policy.sweep, self.now, budget)

    def test_delete_revokes_then_cascades_preserving_private_aggregate_ledger(self):
        sid = self.session()
        self.content(sid)
        statements = []
        self.store.db.set_trace_callback(statements.append)
        receipt = self.policy.delete(sid, self.owner, self.now)
        self.store.db.set_trace_callback(None)
        for table in ("sessions", "tracks", "frames", "segments", "usage", "invites", "viewer_grants"):
            self.assertEqual(self.store.one(f"SELECT COUNT(*) AS n FROM {table}")["n"], 0)
        self.assertEqual(self.store.one("SELECT sample_count FROM usage_ledger")["sample_count"], 320)
        revoke = next(i for i, sql in enumerate(statements) if sql.startswith("UPDATE invites SET revoked"))
        deletion = next(i for i, sql in enumerate(statements) if sql.startswith("DELETE FROM sessions"))
        self.assertLess(revoke, deletion)
        self.assertEqual(receipt["reason"], "owner_requested")
        self.assertEqual(receipt["deletion_scope"], "local_sqlite_content")
        self.assertIn("database_backups", receipt["needs_contract"])
        self.assertEqual(self.store.all("PRAGMA foreign_key_list(deletion_receipts)"), [])

    def test_receipts_have_no_content_identifiers_or_plain_owner_and_no_cross_owner_read(self):
        sid = self.session()
        self.content(sid)
        receipt = self.policy.delete(sid, self.owner, self.now)
        raw = self.store.one("SELECT * FROM deletion_receipts")
        serialized = json.dumps(raw) + json.dumps(receipt)
        for sensitive in (sid, self.owner["user_id"], self.owner["tenant_id"], "CONFIDENTIAL", "invite-secret", "viewer-grant", "source_text", "translated_text"):
            self.assertNotIn(sensitive, serialized)
        self.assertEqual(len(raw["owner_scope"]), 64)
        self.assertEqual(len(raw["tenant_scope"]), 64)
        self.assertEqual(self.policy.receipt(receipt["id"], self.owner), receipt)
        for wrong in (self.peer, self.other, {**self.owner, "tenant_id": "ten_other"}):
            self.assert_error(404, "deletion_not_found", self.policy.receipt, receipt["id"], wrong)

    def test_deletion_failure_rolls_back_revocation_receipt_and_content(self):
        sid = self.session()
        self.content(sid)
        self.store.execute("CREATE TRIGGER refuse_delete BEFORE DELETE ON segments BEGIN SELECT RAISE(ABORT,'fixture failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.policy.delete(sid, self.owner, self.now)
        self.assertEqual(self.store.one("SELECT revoked FROM invites")["revoked"], 0)
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM deletion_receipts")["n"], 0)
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM segments")["n"], 1)


class RetentionEndpointTests(RetentionTests):
    # Inherited local policy tests also run with the actual route installer.
    def setUp(self):
        super().setUp()
        self.app = FastAPI()
        self.identities = {"owner": self.owner, "peer": self.peer, "other": self.other}

        def identity(request, mutation=False, viewer=False):
            self.assertFalse(viewer)  # never grant viewer metadata authority
            token = request.headers.get("authorization", "").removeprefix("Bearer ")
            if token not in self.identities:
                raise MockAPIError(401, "invalid_auth")
            if mutation and request.headers.get("x-fixture-csrf") != "valid":
                raise MockAPIError(403, "csrf_invalid")
            return self.identities[token]

        def raw_owner(*args, **kwargs):
            raise AssertionError("metadata must not use an expiry-bypass owner wrapper")

        @self.app.exception_handler(MockAPIError)
        async def api_error(request, exc):
            return JSONResponse(status_code=exc.status, content={"error": {"code": exc.code}})

        self.policy = install_retention(self.app, self.store, identity, raw_owner, MockAPIError)

        @self.app.get("/fixture-content/{sid}")
        async def fixture_content(sid: str, request: Request):
            user = identity(request)
            try:
                self.policy.metadata(sid, user)
                state = self.policy.check_session(sid)
            except RetentionError as exc:
                raise MockAPIError(exc.status, exc.code) from None
            if not state["accessible"]:
                raise MockAPIError(410, "content_unavailable")
            return {"fixture": True}

    def request(self, method, url, token="owner", mutation=True, **kwargs):
        async def call():
            before = set(asyncio.all_tasks())
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://fixture.test") as client:
                headers = {"Authorization": "Bearer " + token}
                if mutation:
                    headers["X-Fixture-CSRF"] = "valid"
                # Windows creates its event-loop wakeup socketpair before this
                # point; prohibit network connects throughout the ASGI request.
                with patch("socket.socket.connect", side_effect=AssertionError("no network sockets permitted")):
                    response = await client.request(method, url, headers=headers, **kwargs)
            self.assertEqual(set(asyncio.all_tasks()), before, "endpoint leaked background tasks")
            return response
        return asyncio.run(call())

    def test_routes_owner_only_and_no_endpoint_background_tasks(self):
        sid = self.session()
        url = f"/v1/sessions/{sid}/retention"
        got = self.request("GET", url)
        self.assertEqual(got.status_code, 200, got.text)
        self.assertEqual(got.headers.get("cache-control"), "no-store")
        for token, expected in (("peer", 404), ("other", 404), ("viewer-grant-hash", 401), ("missing", 401)):
            self.assertEqual(self.request("GET", url, token).status_code, expected)
            self.assertEqual(self.request("POST", url, token, json={"retention_days": 1, "expected_version": 1}).status_code, expected)
            self.assertEqual(self.request("DELETE", f"/v1/sessions/{sid}/content", token).status_code, expected)
        self.assertEqual(self.request("POST", url, mutation=False, json={"retention_days": 1, "expected_version": 1}).status_code, 403)
        self.assertEqual(self.request("DELETE", f"/v1/sessions/{sid}/content", mutation=False).status_code, 403)

    def test_routes_strict_cas_invalid_bodies_and_receipt_authorization(self):
        sid = self.session()
        url = f"/v1/sessions/{sid}/retention"
        for invalid in (True, "3", -1, 366):
            value = self.request("POST", url, json={"retention_days": invalid, "expected_version": 1})
            self.assertEqual(value.status_code, 422, value.text)
        self.assertEqual(self.request("POST", url, json={"retention_days": 3, "expected_version": 1, "owner": "other"}).status_code, 422)
        self.assertEqual(self.request("POST", url, json={"retention_days": 3, "expected_version": 1}).status_code, 200)
        self.assertEqual(self.request("POST", url, json={"retention_days": 3, "expected_version": 1}).status_code, 409)
        result = self.request("DELETE", f"/v1/sessions/{sid}/content")
        self.assertEqual(result.status_code, 200, result.text)
        receipt = result.json()["receipt"]
        for token, status in (("owner", 200), ("peer", 404), ("other", 404), ("viewer-grant-hash", 401)):
            value = self.request("GET", "/v1/deletions/" + receipt["id"], token)
            self.assertEqual(value.status_code, status, value.text)
        self.assertEqual(self.request("GET", url).status_code, 404)

    def test_expired_metadata_owner_only_but_content_generic_410(self):
        sid = self.session(days=1, created=self.now - 2 * DAY)
        value = self.request("GET", f"/v1/sessions/{sid}/retention")
        self.assertEqual(value.status_code, 200)
        self.assertTrue(value.json()["expired"])
        self.assertNotIn("CONFIDENTIAL", value.text)
        self.assertEqual(self.request("GET", f"/v1/sessions/{sid}/retention", "peer").status_code, 404)
        content = self.request("GET", f"/fixture-content/{sid}")
        self.assertEqual((content.status_code, content.json()), (410, {"error": {"code": "content_unavailable"}}))
        self.assertEqual(self.request("GET", f"/fixture-content/{sid}", "other").status_code, 404)


if __name__ == "__main__":
    unittest.main()
