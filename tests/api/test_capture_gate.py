"""24 source/mock T07 admission tests: temporary SQLite and no-socket ASGI only.

No lifespan, HTTP listener, physical source, provider health/network or inference.
Synthetic frames below exercise receipt idempotency, not microphone evidence.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
from pathlib import Path
import socket
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

import httpx
from pydantic import ValidationError

from services.api import create_app, Settings
from services.api.app import APIError
from services.api.audio import HEADER
from services.api.audio_profiles import (AUDIO_PROFILE_ID, audio_profile_descriptor,
                                         validate_authenticate_audio_profile)
from services.api.capture_gate import CaptureGateDocument, CaptureGateRequest, MAX_SAFE_INTEGER
from services.api.store import digest
from services.api.streaming import Connection

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("capture_gate_no_socket", ROOT / "tests/api/test_events.py")
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
ORIGIN = "http://127.0.0.1:18930"
CLIENT = "chrome-extension://capture-gate-fixture"
ABSENT = object()
KEY = "capture-fixture-operation-00000001"


class ForbiddenProvider:
    async def health(self):
        raise AssertionError("real provider health prohibited")

    async def transcribe(self, *args, **kwargs):
        raise AssertionError("inference prohibited")

    async def translate(self, *args, **kwargs):
        raise AssertionError("translation prohibited")

    async def open_online(self, *args, **kwargs):
        raise AssertionError("online model prohibited")


class FakeCapabilities:
    def __init__(self):
        self.calls = 0
        self.ready = True
        self.action = None

    async def health(self):
        self.calls += 1
        if self.action is not None:
            await self.action()
        return {"ready": self.ready, "profile": "source-mock-only"}


class CaptureGateTests(unittest.TestCase):
    def setUp(self):
        for name in ("bind", "listen", "connect", "connect_ex"):
            guard = patch.object(socket.socket, name, side_effect=AssertionError("no sockets allowed"))
            guard.start()
            self.addCleanup(guard.stop)
        self.loop = fixture.NoSocketLoop()
        self.addCleanup(self.loop.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = str(Path(self.tmp.name) / "capture-gate.db")
        self.settings = Settings(db_path=self.db_path, client_origins=(CLIENT,), allow_native_clients=True)
        self.app = create_app(self.settings, provider=ForbiddenProvider())
        self.store, self.access = self.app.state.store, self.app.state.access
        self.addCleanup(self.store.db.close)
        self.service = self.app.state.capture_gate
        self.capabilities = FakeCapabilities()
        self.app.state.readiness.health = self.capabilities.health
        now = time.time()
        self.store.execute("INSERT INTO tenants VALUES('tenant-a','Fixture A')")
        self.store.execute("INSERT INTO tenants VALUES('tenant-b','Fixture B')")
        for user, tenant in (("owner", "a"), ("controller", "a"), ("collector", "a"),
                             ("viewer", "a"), ("admin", "a"), ("foreign", "b")):
            self.store.execute("INSERT INTO users VALUES(?,?,?,?,?)",
                               ("user-" + user, "tenant-" + tenant, user + "@example.test", "Fixture", "not-a-password"))
            self.access.initialize_personal("user-" + user, "tenant-" + tenant)
            for kind in ("cookie", "bearer"):
                self.store.execute("INSERT INTO auth_tokens(hash,user_id,kind,csrf,expires,active_tenant_id) VALUES(?,?,?,?,?,?)",
                                   (digest(kind + "-" + user), "user-" + user, kind, "csrf-" + user, now + 600, "tenant-" + tenant))
        self.sid = self.session()
        for role in ("controller", "collector", "viewer"):
            self.store.execute("INSERT INTO session_roles VALUES(?,?,?,0,1,?)", (self.sid, "user-" + role, role, now))
        self.store.execute("INSERT INTO invites VALUES('invite',?,'private-invite-hash',?,0)", (self.sid, now + 600))
        self.store.execute("INSERT INTO viewer_grants VALUES(?,'invite',?)", (digest("invite-viewer"), now + 600))

    def session(self, sid="fixture-session", **changes):
        values = {"created": time.time(), "expires_at": time.time() + 600, "started_at": None,
                  "completed": 0, "state": "idle", "version": 7}
        values.update(changes)
        self.store.execute("INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,created,expires_at,started_at,completed,state,version) "
                           "VALUES(?,'user-owner','tenant-a','private fixture title','meeting','yue-zh-CN',?,?,?,?,?,?)",
                           (sid, *(values[k] for k in ("created", "expires_at", "started_at", "completed", "state", "version"))))
        self.store.execute("INSERT INTO usage VALUES(?,0)", (sid,))
        return sid

    def actor(self, user="owner", kind="cookie"):
        actor = self.store.one("SELECT a.*,u.tenant_id FROM auth_tokens a JOIN users u ON u.id=a.user_id WHERE a.hash=?",
                               (digest(kind + "-" + user),))
        actor["tenant_id"] = actor.get("active_tenant_id") or actor["tenant_id"]
        return actor

    def body(self, paused=True, version=0, **changes):
        result = {"expected_version": version, "paused": paused, "confirmed": True}
        result.update(changes)
        return result

    async def send(self, method="GET", path=None, *, user="owner", bearer=False,
                   body=ABSENT, headers=None, key=None, app=None):
        path = path or f"/v1/sessions/{self.sid}/capture-gate"
        values = {"Origin": CLIENT if bearer else ORIGIN, "X-CSRF-Token": "csrf-" + str(user)}
        cookies = {}
        if user == "invite":
            values["Authorization"] = "Bearer invite-viewer"
            values["Origin"] = ORIGIN
        elif user is not None:
            if bearer:
                values["Authorization"] = "Bearer bearer-" + user
            else:
                cookies["cav_session"] = "cookie-" + user
        if key is not None:
            values["Idempotency-Key"] = key
        values.update(headers or {})
        values = {key: value for key, value in values.items() if value is not None}
        payload = {} if body is ABSENT else {"json": body}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app or self.app), base_url=ORIGIN, cookies=cookies) as client:
            return await client.request(method, path, headers=values, **payload)

    def req(self, *args, **kwargs):
        return self.loop.run_until_complete(self.send(*args, **kwargs))

    def gate(self, paused=True, version=0, **kwargs):
        return self.req("POST", body=self.body(paused, version), **kwargs)

    def track(self, sid=None, key=None, **kwargs):
        return self.req("POST", f"/v1/sessions/{sid or self.sid}/tracks", key=key,
                        body={"source_type": "mic", "client_instance": "synthetic-client"}, **kwargs)

    def count(self, table):
        return self.store.one("SELECT COUNT(*) AS n FROM " + table)["n"]

    def error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.json()["error"]["code"], code, response.text)
        self.assertFalse(response.json()["error"]["retryable"])

    def document(self, response, paused, version, sid=None):
        self.assertEqual(response.status_code, 200, response.text)
        expected = {"session_id": sid or self.sid, "paused": paused, "version": version,
                    "scope": "new_tracks_only", "requires_explicit_start": True,
                    "applies_after_all_tracks_ended": True}
        self.assertEqual(response.json(), expected)
        self.assertIs(type(response.json()["paused"]), bool)
        self.assertIs(type(response.json()["version"]), int)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return expected

    def stop_fixture(self, sid=None):
        sid = sid or self.sid
        self.store.execute("UPDATE tracks SET state='ended' WHERE session_id=?", (sid,))
        self.store.execute("UPDATE sessions SET state='idle' WHERE id=?", (sid,))

    def test_01_legacy_default_read_exact_fields_never_inserts(self):
        before = self.store.one("SELECT * FROM sessions WHERE id=?", (self.sid,))
        for _ in range(2):
            self.document(self.req(), False, 0)
        self.assertEqual(self.count("session_capture_gates"), 0)
        self.assertEqual(self.count("capture_gate_audit"), 0)
        self.assertEqual(self.store.one("SELECT * FROM sessions WHERE id=?", (self.sid,)), before)
        self.assertEqual(self.capabilities.calls, 0)

    def test_02_pause_resume_independent_versions_lifetime_and_private_audit(self):
        self.store.execute("UPDATE sessions SET started_at=? WHERE id=?", (time.time() - 30, self.sid))
        before = self.store.one("SELECT * FROM sessions WHERE id=?", (self.sid,))
        self.document(self.gate(), True, 1)
        self.document(self.gate(False, 1), False, 2)
        self.assertEqual(self.store.one("SELECT * FROM sessions WHERE id=?", (self.sid,)), before)
        rows = self.store.all("SELECT * FROM capture_gate_audit")
        self.assertEqual(len(rows), 2)
        self.assertEqual(set(rows[0]), {"id", "session_id", "actor_id", "paused", "version", "created"})
        for private in ("private fixture title", "cookie-owner", digest("cookie-owner"), "not-a-password"):
            self.assertNotIn(private, json.dumps(rows))
        self.assertEqual(self.capabilities.calls, 0)
        self.assertEqual(self.count("tracks"), 0)

    def test_03_same_value_and_stale_version_are_distinct_nonmutating_conflicts(self):
        self.error(self.gate(False), 409, "capture_gate_already_set")
        self.assertEqual(self.count("session_capture_gates"), 0)
        self.document(self.gate(), True, 1)
        before = self.store.all("SELECT * FROM capture_gate_audit")
        self.error(self.gate(True, 1), 409, "capture_gate_already_set")
        self.error(self.gate(False, 0), 409, "capture_gate_version_conflict")
        self.assertEqual(self.store.all("SELECT * FROM capture_gate_audit"), before)
        self.document(self.req(), True, 1)

    def test_04_version_actual_integer_bounds_and_last_safe_generation(self):
        for value in (True, False, -1, 0.0, 1.0, "0", None, MAX_SAFE_INTEGER, MAX_SAFE_INTEGER + 1):
            with self.subTest(version=value):
                self.error(self.req("POST", body=self.body(version=value)), 422, "invalid_capture_gate_request")
        self.store.execute("INSERT INTO session_capture_gates VALUES(?,0,?)", (self.sid, MAX_SAFE_INTEGER - 1))
        self.document(self.gate(True, MAX_SAFE_INTEGER - 1), True, MAX_SAFE_INTEGER)
        self.error(self.gate(False, MAX_SAFE_INTEGER), 422, "invalid_capture_gate_request")
        self.document(self.req(), True, MAX_SAFE_INTEGER)
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.execute("UPDATE session_capture_gates SET version=?", (MAX_SAFE_INTEGER + 1,))
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.execute("UPDATE session_capture_gates SET paused=2")

    def test_05_exact_three_field_bool_confirmation_path_and_query_are_fixed_errors(self):
        bodies = [{}, None, [], {"expected_version": 0, "paused": True},
                  {"paused": True, "confirmed": True}, {"expected_version": 0, "confirmed": True}]
        for value in (None, 1, 0, "true", "false"):
            bodies.extend((self.body(paused=value), self.body(confirmed=value)))
        bodies.extend((self.body(confirmed=False), self.body(session_id="other"), self.body(password="private password")))
        for body in bodies:
            with self.subTest(body=body):
                response = self.req("POST", body=body)
                self.error(response, 422, "invalid_capture_gate_request")
                self.assertNotIn("private password", response.text)
                self.assertNotIn("input", response.text)
        for method in ("GET", "POST"):
            self.error(self.req(method, f"/v1/sessions/{self.sid}/capture-gate?unexpected=private", body=self.body() if method == "POST" else ABSENT),
                       422, "invalid_capture_gate_request")
        self.error(self.req("GET", "/v1/sessions/bad%20id/capture-gate"), 404, "session_not_found")
        with self.assertRaises(ValidationError):
            CaptureGateDocument.model_validate({"session_id": self.sid, "paused": "true", "version": 0})
        self.assertEqual(self.count("session_capture_gates"), 0)

    def test_06_owner_controller_only_never_viewer_collector_admin_or_foreign(self):
        self.document(self.req(user="controller"), False, 0)
        self.document(self.gate(user="controller"), True, 1)
        for user in ("viewer", "collector", "admin", "foreign", "invite"):
            for method in ("GET", "POST"):
                with self.subTest(user=user, method=method):
                    self.error(self.req(method, user=user, body=self.body(False, 1) if method == "POST" else ABSENT),
                               404, "session_not_found")
        self.assertEqual(self.count("capture_gate_audit"), 1)
        self.assertEqual(self.store.one("SELECT actor_id FROM capture_gate_audit")["actor_id"], "user-controller")

    def test_07_cookie_csrf_origin_native_bearer_and_credential_first(self):
        self.error(self.gate(headers={"X-CSRF-Token": "wrong"}), 403, "csrf_invalid")
        self.error(self.gate(headers={"Origin": "https://untrusted.example"}), 403, "origin_forbidden")
        self.document(self.gate(bearer=True, headers={"Origin": CLIENT}), True, 1)
        self.document(self.gate(False, 1, bearer=True, headers={"Origin": None}), False, 2)
        self.error(self.req("POST", user=None, body={"password": "private"}), 401, "authentication_required")
        self.store.execute("DELETE FROM auth_tokens WHERE hash=?", (digest("cookie-owner"),))
        self.error(self.req("POST", body={"password": "private"}), 401, "invalid_auth")
        self.assertEqual(self.count("capture_gate_audit"), 2)

    def test_08_retention_expiry_blocked_and_legacy_fallback_have_no_state_write(self):
        for mode in ("expired", "blocked", "legacy"):
            sid = self.session("expiry-" + mode)
            if mode == "expired":
                self.store.execute("UPDATE sessions SET expires_at=? WHERE id=?", (time.time() - 1, sid))
            elif mode == "blocked":
                self.store.execute("UPDATE sessions SET retention_blocked=1 WHERE id=?", (sid,))
            else:
                self.store.execute("UPDATE sessions SET expires_at=NULL,created=? WHERE id=?", (time.time() - 31 * 86400, sid))
            before = self.store.one("SELECT * FROM sessions WHERE id=?", (sid,))
            for method in ("GET", "POST"):
                self.error(self.req(method, f"/v1/sessions/{sid}/capture-gate", body=self.body() if method == "POST" else ABSENT),
                           410, "content_unavailable")
            self.assertEqual(self.store.one("SELECT * FROM sessions WHERE id=?", (sid,)), before)
        self.assertEqual(self.count("session_capture_gates"), 0)

    def test_09_completed_get_readonly_and_duration_cannot_resume_or_extend_lifetime(self):
        self.document(self.gate(), True, 1)
        self.store.execute("UPDATE sessions SET completed=1 WHERE id=?", (self.sid,))
        self.document(self.req(), True, 1)
        self.error(self.gate(False, 1), 409, "session_completed")
        self.store.execute("UPDATE sessions SET completed=0,started_at=? WHERE id=?",
                           (time.time() - self.settings.max_session_seconds - 1, self.sid))
        before = self.store.one("SELECT * FROM sessions WHERE id=?", (self.sid,))
        self.error(self.gate(False, 1), 409, "session_duration_exceeded")
        self.document(self.req(), True, 1)
        self.assertEqual(self.store.one("SELECT * FROM sessions WHERE id=?", (self.sid,)), before)
        self.assertEqual(self.count("capture_gate_audit"), 1)

    def test_10_created_active_draining_pause_denied_never_cancels_or_modifies_track(self):
        manager = self.app.state.streams
        for state in ("created", "active", "draining"):
            sid = self.session("track-" + state)
            response = self.track(sid)
            self.assertEqual(response.status_code, 201, response.text)
            tid = response.json()["track"]["id"]
            self.store.execute("UPDATE tracks SET state=? WHERE id=?", (state, tid))
            self.store.execute("UPDATE sessions SET state=? WHERE id=?", ("draining" if state == "draining" else "live", sid))
            track_before = self.store.one("SELECT * FROM tracks WHERE id=?", (tid,))
            session_before = self.store.one("SELECT * FROM sessions WHERE id=?", (sid,))
            context = Connection(None, track_before, track_before["lease_generation"])
            context.online_handle = Mock()
            manager.connections[tid] = context
            with patch.object(manager, "begin_drain", side_effect=AssertionError("no drain")), patch.object(manager, "end_session", side_effect=AssertionError("no end")):
                self.error(self.req("POST", f"/v1/sessions/{sid}/capture-gate", body=self.body()), 409, "capture_gate_stop_required")
            self.assertEqual(self.store.one("SELECT * FROM tracks WHERE id=?", (tid,)), track_before)
            self.assertEqual(self.store.one("SELECT * FROM sessions WHERE id=?", (sid,)), session_before)
            self.assertFalse(context.ending)
            context.online_handle.cancel.assert_not_called()
            self.stop_fixture(sid)
        self.assertEqual(self.count("capture_gate_audit"), 0)

    def test_11_idle_cannot_hide_live_track_and_empty_live_state_requires_stop(self):
        result = self.track()
        self.assertEqual(result.status_code, 201, result.text)
        self.store.execute("UPDATE sessions SET state='idle' WHERE id=?", (self.sid,))
        self.error(self.gate(), 409, "capture_gate_stop_required")
        self.stop_fixture()
        self.store.execute("UPDATE sessions SET state='live' WHERE id=?", (self.sid,))
        self.error(self.gate(), 409, "capture_gate_stop_required")
        self.assertEqual(self.count("session_capture_gates"), 0)

    def test_12_all_ended_allows_pause_but_never_changes_old_track_or_renew_state(self):
        old = self.track().json()["track"]["id"]
        self.stop_fixture()
        before = self.store.all("SELECT * FROM tracks")
        self.document(self.gate(), True, 1)
        self.assertEqual(self.store.all("SELECT * FROM tracks"), before)
        self.error(self.req("POST", f"/v1/sessions/{self.sid}/tracks/{old}/renew", body={}), 409, "stream_ending")
        self.assertEqual(self.store.all("SELECT * FROM tracks"), before)
        self.document(self.gate(False, 1), False, 2)
        self.error(self.req("POST", f"/v1/sessions/{self.sid}/tracks/{old}/renew", body={}), 409, "stream_ending")
        self.assertEqual(self.store.all("SELECT * FROM tracks"), before)

    def test_13_current_selected_tenant_membership_and_role_fenced_in_transaction(self):
        actor = self.actor("controller")
        self.store.execute("UPDATE session_roles SET revoked=1 WHERE user_id='user-controller'")
        with self.assertRaises(APIError) as caught:
            self.service.configure(self.sid, self.body(), actor)
        self.assertEqual((caught.exception.status, caught.exception.code), (404, "session_not_found"))
        self.store.execute("UPDATE session_roles SET revoked=0 WHERE user_id='user-controller'")
        self.store.execute("UPDATE auth_tokens SET active_tenant_id='tenant-b' WHERE hash=?", (actor["hash"],))
        with self.assertRaises(APIError) as caught:
            self.service.configure(self.sid, self.body(), actor)
        self.assertEqual((caught.exception.status, caught.exception.code), (403, "workspace_changed"))
        self.store.execute("UPDATE auth_tokens SET active_tenant_id='tenant-a' WHERE hash=?", (actor["hash"],))
        self.store.execute("UPDATE memberships SET status='removed' WHERE user_id='user-controller'")
        with self.assertRaises(APIError) as caught:
            self.service.read(self.sid, actor)
        self.assertEqual((caught.exception.status, caught.exception.code), (403, "workspace_changed"))
        self.assertEqual(self.count("session_capture_gates"), 0)

    def test_14_current_credential_revoke_and_expire_precede_resource_authority(self):
        for mode in ("revoke", "expire"):
            actor = self.actor(kind="bearer" if mode == "expire" else "cookie")
            if mode == "revoke":
                self.store.execute("DELETE FROM auth_tokens WHERE hash=?", (actor["hash"],))
            else:
                self.store.execute("UPDATE auth_tokens SET expires=? WHERE hash=?", (time.time() - 1, actor["hash"]))
            with self.assertRaises(APIError) as caught:
                self.service.configure(self.sid, self.body(), actor)
            self.assertEqual((caught.exception.status, caught.exception.code), (401, "invalid_auth"))
        self.assertEqual(self.count("session_capture_gates"), 0)

    def test_15_post_decoding_await_rechecks_auth_scope_expiry_and_all_tracks(self):
        real_configure = self.service.configure
        for mode in ("credential", "scope", "expiry", "track"):
            sid = self.session("late-" + mode)
            def change_then_configure(target, body, actor):
                self.assertFalse(self.store.db.in_transaction)
                if mode == "credential":
                    self.store.execute("UPDATE auth_tokens SET expires=? WHERE hash=?", (time.time() - 1, actor["hash"]))
                elif mode == "scope":
                    self.store.execute("UPDATE auth_tokens SET active_tenant_id='tenant-b' WHERE hash=?", (actor["hash"],))
                elif mode == "expiry":
                    self.store.execute("UPDATE sessions SET expires_at=? WHERE id=?", (time.time() - 1, target))
                else:
                    self.store.execute("INSERT INTO tracks(id,session_id,source_type,client_instance,state,epoch,last_seen,token_hash,token_expires,origin_scope) "
                                       "VALUES('racing-track',?,'mic','fixture','created',1,?,'mock',?,'web')", (target, time.time(), time.time() + 600))
                return real_configure(target, body, actor)
            with patch.object(self.service, "configure", side_effect=change_then_configure):
                result = self.req("POST", f"/v1/sessions/{sid}/capture-gate", body=self.body())
            status, code = {"credential": (401, "invalid_auth"), "scope": (403, "workspace_changed"),
                            "expiry": (410, "content_unavailable"), "track": (409, "capture_gate_stop_required")}[mode]
            self.error(result, status, code)
            self.store.execute("UPDATE auth_tokens SET expires=?,active_tenant_id='tenant-a' WHERE hash=?", (time.time() + 600, digest("cookie-owner")))
        self.assertEqual(self.count("capture_gate_audit"), 0)

    def test_16_paused_create_and_receipt_replay_reject_before_health_or_new_token(self):
        old = self.track(key=KEY).json()
        self.stop_fixture()
        self.document(self.gate(), True, 1)
        self.capabilities.calls = 0
        before = self.store.all("SELECT * FROM tracks")
        with patch("services.api.app.opaque", side_effect=AssertionError("no credential mint while paused")):
            self.error(self.track(key=KEY), 409, "session_capture_paused")
            self.error(self.track(key="new-operation-00000000000001"), 409, "session_capture_paused")
            self.error(self.track(), 409, "session_capture_paused")
        self.assertEqual(self.capabilities.calls, 0)
        self.assertEqual(self.store.all("SELECT * FROM tracks"), before)
        self.assertEqual(self.count("creation_receipts"), 1)
        self.assertEqual(before[0]["token_hash"], digest(old["stream_token"]))

    def test_17_pause_during_health_wait_fences_ready_and_not_ready_without_token(self):
        async def scenario(ready, sid):
            entered, release = asyncio.Event(), asyncio.Event()
            async def wait_health():
                entered.set()
                await release.wait()
            self.capabilities.ready, self.capabilities.action = ready, wait_health
            task = asyncio.create_task(self.send("POST", f"/v1/sessions/{sid}/tracks", key=KEY,
                                                 body={"source_type": "mic", "client_instance": "synthetic-client"}))
            await entered.wait()
            pause = await self.send("POST", f"/v1/sessions/{sid}/capture-gate", body=self.body())
            self.document(pause, True, 1, sid)
            with patch("services.api.app.opaque", side_effect=AssertionError("no raced token")):
                release.set()
                result = await task
            self.error(result, 409, "session_capture_paused")
        for ready in (True, False):
            self.loop.run_until_complete(scenario(ready, self.session("health-" + str(ready))))
        self.assertEqual(self.count("tracks"), 0)
        self.assertEqual(self.count("creation_receipts"), 0)

    def test_18_health_await_rechecks_revocation_scope_content_and_membership(self):
        for mode in ("credential", "scope", "content", "member"):
            sid = self.session("health-fence-" + mode)
            async def changed():
                if mode == "credential":
                    self.store.execute("UPDATE auth_tokens SET expires=? WHERE hash=?", (time.time() - 1, digest("cookie-owner")))
                elif mode == "scope":
                    self.store.execute("UPDATE auth_tokens SET active_tenant_id='tenant-b' WHERE hash=?", (digest("cookie-owner"),))
                elif mode == "content":
                    self.store.execute("UPDATE sessions SET expires_at=? WHERE id=?", (time.time() - 1, sid))
                else:
                    self.store.execute("UPDATE memberships SET status='removed' WHERE user_id='user-owner'")
            self.capabilities.action, self.capabilities.ready = changed, False
            result = self.track(sid)
            status, code = {"credential": (401, "invalid_auth"), "scope": (403, "workspace_changed"),
                            "content": (410, "content_unavailable"), "member": (403, "workspace_changed")}[mode]
            self.error(result, status, code)
            self.store.execute("UPDATE auth_tokens SET expires=?,active_tenant_id='tenant-a' WHERE hash=?", (time.time() + 600, digest("cookie-owner")))
            self.store.execute("UPDATE memberships SET status='active' WHERE user_id='user-owner'")
        self.assertEqual(self.count("tracks"), 0)
        self.assertEqual(self.count("creation_receipts"), 0)

    def test_19_all_authorized_snapshots_include_bool_and_only_capture_is_masked(self):
        initial = {}
        for user in ("owner", "controller", "collector", "viewer", "invite"):
            response = self.req("GET", f"/v1/sessions/{self.sid}", user=user)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertIs(response.json()["capture_paused"], False)
            initial[user] = response.json()["permissions"]
        self.document(self.gate(), True, 1)
        for user in initial:
            result = self.req("GET", f"/v1/sessions/{self.sid}", user=user).json()
            self.assertIs(result["capture_paused"], True)
            self.assertEqual(result["permissions"], {**initial[user], "capture": False})
            for private in ("capture_gate_audit", "expected_version", "requires_explicit_start"):
                self.assertNotIn(private, result)
        rows = self.req("GET", "/v1/sessions", user="collector").json()["sessions"]
        self.assertEqual(len(rows), 1)
        self.assertIs(rows[0]["capture_paused"], True)
        self.assertFalse(rows[0]["permissions"]["capture"])
        self.assertTrue(self.access.can("user-collector", "tenant-a", self.sid, "capture"))
        self.assertTrue(self.access.can("user-controller", "tenant-a", self.sid, "control"))

    def test_20_final_snapshot_and_directory_projection_observe_pause_after_await(self):
        second = self.session("second-session")
        calls = 0
        async def pause_during_health():
            nonlocal calls
            calls += 1
            if calls == 2:
                self.service.configure(self.sid, self.body(), self.actor())
        self.capabilities.action = pause_during_health
        result = self.req("GET", "/v1/sessions")
        self.assertEqual(result.status_code, 200, result.text)
        rows = {row["id"]: row for row in result.json()["sessions"]}
        self.assertIs(rows[self.sid]["capture_paused"], True)
        self.assertIs(rows[second]["capture_paused"], False)
        self.assertFalse(rows[self.sid]["permissions"]["capture"])
        self.capabilities.action = None
        self.document(self.gate(False, 1), False, 2)
        async def single_pause():
            self.service.configure(self.sid, self.body(True, 2), self.actor())
        self.capabilities.action = single_pause
        single = self.req("GET", f"/v1/sessions/{self.sid}")
        self.assertIs(single.json()["capture_paused"], True)
        self.assertFalse(single.json()["permissions"]["capture"])

    def test_21_resume_is_not_start_and_requires_new_explicit_track_and_keys(self):
        original = self.track(key=KEY).json()
        self.stop_fixture()
        self.document(self.gate(), True, 1)
        before = self.store.all("SELECT * FROM tracks")
        self.document(self.gate(False, 1), False, 2)
        self.assertEqual(self.store.all("SELECT * FROM tracks"), before)
        self.error(self.track(key=KEY), 409, "idempotency_result_unavailable")
        result = self.track(key="explicit-new-operation-0000001")
        self.assertEqual(result.status_code, 201, result.text)
        self.assertNotEqual(result.json()["track"]["id"], original["track"]["id"])
        self.assertNotEqual(result.json()["stream_token"], original["stream_token"])
        self.assertEqual(self.store.one("SELECT * FROM tracks WHERE id=?", (original["track"]["id"],)), before[0])

    def test_22_profile_legacy_and_idempotent_frame_protocol_are_unchanged(self):
        manager = self.app.state.streams
        for profile in (None, AUDIO_PROFILE_ID):
            sid = self.session("profile-" + str(profile))
            self.document(self.req("POST", f"/v1/sessions/{sid}/capture-gate", body=self.body()), True, 1, sid)
            self.document(self.req("POST", f"/v1/sessions/{sid}/capture-gate", body=self.body(False, 1)), False, 2, sid)
            response = self.track(sid)
            self.assertEqual(response.status_code, 201, response.text)
            track = response.json()["track"]
            auth = {"type": "authenticate", "protocol": 1, "token": response.json()["stream_token"]}
            if profile is not None:
                auth["audio_profile"] = profile
            self.assertEqual(validate_authenticate_audio_profile(auth), profile)
            self.store.execute("UPDATE tracks SET state='active',lease_generation=1 WHERE id=?", (track["id"],))
            row = self.store.one("SELECT * FROM tracks WHERE id=?", (track["id"],))
            context = Connection(None, row, 1, audio_profile=profile)
            manager.connections[row["id"]] = context
            packet = HEADER.pack(b"CAV1", 1, 0, 40, row["epoch"], 0, 0, 320, 640, 0) + bytes(640)
            self.assertFalse(manager.accept_frame(context, packet)[1])
            before = self.store.all("SELECT * FROM frames")
            self.error(self.req("POST", f"/v1/sessions/{sid}/capture-gate", body=self.body(True, 2)), 409, "capture_gate_stop_required")
            self.assertTrue(manager.accept_frame(context, packet)[1])
            self.assertEqual(self.store.all("SELECT * FROM frames"), before)
            self.assertEqual(self.store.one("SELECT sample_count FROM usage WHERE session_id=?", (sid,))["sample_count"], 320)
            self.assertEqual(context.queue.qsize(), 1)
            self.assertFalse(context.ending)
            self.stop_fixture(sid)
        self.assertEqual(audio_profile_descriptor()["id"], AUDIO_PROFILE_ID)
        self.assertEqual(self.count("frames"), 2)

    def test_23_audit_failure_rolls_back_gate_and_cascades_only_on_parent_delete(self):
        before = self.store.one("SELECT * FROM sessions WHERE id=?", (self.sid,))
        events = self.store.all("SELECT * FROM session_events")
        with patch.object(self.service, "_audit", side_effect=RuntimeError("synthetic storage failure")):
            result = self.gate()
        self.error(result, 500, "internal_error")
        self.assertEqual(self.count("session_capture_gates"), 0)
        self.assertEqual(self.count("capture_gate_audit"), 0)
        self.assertEqual(self.store.one("SELECT * FROM sessions WHERE id=?", (self.sid,)), before)
        self.assertEqual(self.store.all("SELECT * FROM session_events"), events)
        self.document(self.gate(), True, 1)
        self.assertEqual(self.store.all("SELECT * FROM session_events"), events)
        self.store.execute("DELETE FROM sessions WHERE id=?", (self.sid,))
        self.assertEqual(self.count("session_capture_gates"), 0)
        self.assertEqual(self.count("capture_gate_audit"), 0)
        self.assertEqual(self.req().status_code, 404)

    def test_24_concurrent_cas_one_commit_and_gate_survives_process_reopen(self):
        barrier = threading.Barrier(2)
        actor = self.actor()
        def race():
            barrier.wait(timeout=5)
            try:
                return self.service.configure(self.sid, self.body(), actor)
            except APIError as exc:
                return exc.code
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: race(), range(2)))
        self.assertEqual(sum(isinstance(result, dict) for result in results), 1)
        self.assertIn("capture_gate_version_conflict", results)
        self.assertEqual(self.count("capture_gate_audit"), 1)
        before = self.store.one("SELECT * FROM sessions WHERE id=?", (self.sid,))
        self.store.db.close()
        reopened = create_app(self.settings, provider=ForbiddenProvider())
        self.addCleanup(reopened.state.store.db.close)
        result = self.req(app=reopened)
        self.document(result, True, 1)
        self.assertEqual(reopened.state.store.one("SELECT * FROM sessions WHERE id=?", (self.sid,)), before)
        self.assertTrue(reopened.state.capture_gate.is_paused(self.sid))
        self.assertEqual(reopened.state.store.one("SELECT COUNT(*) AS n FROM capture_gate_audit")["n"], 1)


if __name__ == "__main__":
    unittest.main()
