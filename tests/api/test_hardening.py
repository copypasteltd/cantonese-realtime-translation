"""No-socket ASGI hardening regressions; fixture provider only, no model/network."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import os
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import test_api as fixture
from services.api import Settings, create_app
from services.api.audio import decode_frame, FrameError
from services.api.providers import ReadinessCache
from services.api.security import MAX_BINARY_BYTES, SecurityMiddleware
from services.api.store import digest, Store
from services.api.streaming import Connection, ProtocolError

ORIGIN, CLIENT, PASSWORD = fixture.ORIGIN, fixture.CLIENT, fixture.PASSWORD
WS_HEADERS = {"Origin": ORIGIN, "Host": "127.0.0.1:18930"}


def messages_until_close(ws):
    messages = []
    for _ in range(100):
        message = ws.receive()
        if message["type"] == "websocket.close":
            return messages, message
        if message.get("text"):
            messages.append(json.loads(message["text"]))
    raise AssertionError("stream never closed")


class HardeningTests(unittest.TestCase):
    setUp = fixture.APITests.setUp
    tearDown = fixture.APITests.tearDown
    register = fixture.APITests.register
    session = fixture.APITests.session
    track = fixture.APITests.track

    def renew(self, sid, tid, **kwargs):
        return self.client.post(f"/v1/sessions/{sid}/tracks/{tid}/renew", headers=kwargs.pop("headers", self.headers), json=kwargs.pop("json", {}), **kwargs)

    def test_renew_owner_csrf_origin_scope_and_same_generation(self):
        sid = self.session()["id"]
        tr = self.track(sid); tid = tr["track"]["id"]
        other = TestClient(self.app, base_url=ORIGIN)
        other_auth = self.register(other, "second@example.test")
        other_headers = {"Origin": ORIGIN, "X-CSRF-Token": other_auth["csrf"]}
        self.assertEqual(other.post(f"/v1/sessions/{sid}/tracks/{tid}/renew", headers=other_headers, json={}).status_code, 404)
        self.assertEqual(self.renew(sid, tid, headers={"Origin": ORIGIN}).status_code, 403)
        self.assertEqual(self.renew(sid, tid, headers={**self.headers, "Origin": CLIENT}).status_code, 403)
        self.assertEqual(self.renew(sid, tid, json={"token": "do-not-echo"}).status_code, 422)
        bearer = self.client.post("/v1/auth/client-login", headers={"Origin": CLIENT}, json={"email": "owner@example.test", "password": PASSWORD}).json()["access_token"]
        self.assertEqual(self.renew(sid, tid, headers={"Origin": CLIENT, "Authorization": "Bearer " + bearer}).status_code, 403)
        with self.client.websocket_connect("/v1/streams", headers=WS_HEADERS) as ws:
            ws.send_json({"type": "authenticate", "protocol": 1, "token": tr["stream_token"]})
            ready = fixture.event(ws, "stream.ready")
            self.assertGreater(ready["expires_in"], 0); self.assertLessEqual(ready["expires_in"], 300)
            value = self.renew(sid, tid)
            self.assertEqual(value.status_code, 200, value.text)
            renewal = value.json()
            self.assertEqual(set(renewal), {"track_id", "stream_token", "expires_in"})
            self.assertNotEqual(renewal["stream_token"], tr["stream_token"])
            ws.send_json({"type": "reauthenticate", "token": renewal["stream_token"]})
            ack = fixture.event(ws, "stream.reauthenticated")
            self.assertEqual(ack["track_id"], tid); self.assertEqual(ack["expires_in"], 300)
            track = self.app.state.store.one("SELECT * FROM tracks WHERE id=?", (tid,))
            self.assertEqual(track["lease_generation"], ready["lease_generation"])
            self.assertEqual(track["epoch"], ready["epoch"])
            self.assertEqual(track["token_hash"], digest(renewal["stream_token"]))
            self.assertIsNone(track["pending_token_hash"])
            ws.send_bytes(fixture.packet(track["epoch"]))
            fixture.event(ws, "audio.ack")
            # The same already-used token is not another renewal.
            ws.send_json({"type": "reauthenticate", "token": renewal["stream_token"]})
            events, closed = messages_until_close(ws)
            self.assertIn("reauthentication_failed", [e.get("code") for e in events])
            self.assertNotEqual(closed["code"], 1000)
        self.assertEqual(self.app.state.store.one("SELECT state FROM tracks WHERE id=?", (tid,))["state"], "ended")

    def test_expiry_drains_and_rejects_new_audio_even_with_pending_renewal(self):
        sid = self.session()["id"]; tr = self.track(sid); tid = tr["track"]["id"]
        with self.client.websocket_connect("/v1/streams", headers=WS_HEADERS) as ws:
            ws.send_json({"type": "authenticate", "protocol": 1, "token": tr["stream_token"]})
            fixture.event(ws, "stream.ready")
            ws.send_bytes(fixture.packet(tr["track"]["epoch"], count=3200, value=10000))
            fixture.event(ws, "audio.ack")
            self.assertEqual(self.renew(sid, tid).status_code, 200)
            self.app.state.store.execute("UPDATE tracks SET token_expires=? WHERE id=?", (time.time()-1, tid))
            ws.send_bytes(fixture.packet(tr["track"]["epoch"], 1, 3200))
            events, _ = messages_until_close(ws)
            self.assertIn("stream_token_expired", [e.get("code") for e in events])
            self.assertTrue(any(e["type"] == "stream.ended" for e in events))
            self.assertFalse(any(e["type"] == "audio.ack" for e in events))
        snapshot = self.client.get("/v1/sessions/"+sid).json()
        self.assertEqual(snapshot["usage"]["sample_count"], 3200)
        self.assertEqual(len(snapshot["segments"]), 1)
        self.assertEqual(self.renew(sid, tid).status_code, 409)

    def test_expiry_without_incoming_message_is_not_infinite_heartbeat(self):
        sid = self.session()["id"]; tr = self.track(sid)
        with self.client.websocket_connect("/v1/streams", headers=WS_HEADERS) as ws:
            ws.send_json({"type": "authenticate", "protocol": 1, "token": tr["stream_token"]})
            fixture.event(ws, "stream.ready")
            self.app.state.store.execute("UPDATE tracks SET token_expires=0 WHERE id=?", (tr["track"]["id"],))
            events, _ = messages_until_close(ws)
            self.assertIn("stream_token_expired", [e.get("code") for e in events])

    def test_logout_terminates_all_owner_tracks_not_other_tenant(self):
        sid = self.session()["id"]; tr = self.track(sid)
        bearer = self.client.post("/v1/auth/client-login", headers={"Origin": CLIENT}, json={"email": "owner@example.test", "password": PASSWORD}).json()["access_token"]
        client_track = self.client.post(f"/v1/sessions/{sid}/tracks", headers={"Origin": CLIENT, "Authorization": "Bearer "+bearer}, json={"source_type": "tab", "client_instance": "extension"}).json()
        other = TestClient(self.app, base_url=ORIGIN)
        auth = self.register(other, "other@example.test")
        headers = {"Origin": ORIGIN, "X-CSRF-Token": auth["csrf"]}
        other_sid = other.post("/v1/sessions", headers=headers, json={"title": "other"}).json()["session"]["id"]
        other_track = other.post(f"/v1/sessions/{other_sid}/tracks", headers=headers, json={"source_type": "mic", "client_instance": "other"}).json()
        with self.client.websocket_connect("/v1/streams", headers=WS_HEADERS) as ws:
            ws.send_json({"type": "authenticate", "protocol": 1, "token": tr["stream_token"]})
            fixture.event(ws, "stream.ready")
            ws.send_bytes(fixture.packet(tr["track"]["epoch"]))
            fixture.event(ws, "audio.ack")
            self.assertEqual(self.client.post("/v1/auth/logout", headers=self.headers).status_code, 200)
            ws.send_bytes(fixture.packet(tr["track"]["epoch"], 1, 320))
            events, _ = messages_until_close(ws)
            self.assertIn("auth_revoked", [e.get("code") for e in events])
            self.assertFalse(any(e["type"] == "audio.ack" for e in events))
        store = self.app.state.store
        self.assertTrue(all(x["state"] == "ended" for x in store.all("SELECT state FROM tracks WHERE session_id=?", (sid,))))
        self.assertEqual(store.one("SELECT state FROM tracks WHERE id=?", (other_track["track"]["id"],))["state"], "created")
        self.assertEqual(store.one("SELECT sample_count FROM usage WHERE session_id=?", (sid,))["sample_count"], 320)
        self.assertEqual(self.renew(sid, tr["track"]["id"]).status_code, 401)
        # The separately-issued client auth still exists, but its old track is ended.
        self.assertEqual(self.renew(sid, client_track["track"]["id"], headers={"Origin": CLIENT, "Authorization": "Bearer "+bearer}).status_code, 409)

    def test_direct_auth_revocation_checked_before_every_frame(self):
        sid = self.session()["id"]; tr = self.track(sid)
        with self.client.websocket_connect("/v1/streams", headers=WS_HEADERS) as ws:
            ws.send_json({"type": "authenticate", "protocol": 1, "token": tr["stream_token"]})
            fixture.event(ws, "stream.ready")
            self.app.state.store.execute("DELETE FROM auth_tokens")
            ws.send_bytes(fixture.packet(tr["track"]["epoch"]))
            events, _ = messages_until_close(ws)
            self.assertIn("auth_revoked", [e.get("code") for e in events])
            self.assertFalse(any(e["type"] == "audio.ack" for e in events))
        self.assertEqual(self.app.state.store.one("SELECT sample_count FROM usage WHERE session_id=?", (sid,))["sample_count"], 0)

    def test_bearer_renewal_uses_original_client_origin(self):
        token = self.client.post("/v1/auth/client-login", headers={"Origin": CLIENT}, json={"email": "owner@example.test", "password": PASSWORD}).json()["access_token"]
        h = {"Origin": CLIENT, "Authorization": "Bearer "+token}
        sid = self.client.post("/v1/sessions", headers=h, json={"title": "extension"}).json()["session"]["id"]
        tr = self.client.post(f"/v1/sessions/{sid}/tracks", headers=h, json={"source_type": "tab", "client_instance": "extension"}).json()
        with self.client.websocket_connect("/v1/streams", headers={**WS_HEADERS, "Origin": CLIENT}) as ws:
            ws.send_json({"type": "authenticate", "protocol": 1, "token": tr["stream_token"]})
            fixture.event(ws, "stream.ready")
            renewed = self.renew(sid, tr["track"]["id"], headers=h).json()
            ws.send_json({"type": "reauthenticate", "token": renewed["stream_token"]})
            fixture.event(ws, "stream.reauthenticated")
            ws.send_json({"type": "end"}); fixture.event(ws, "stream.ended")

    def test_exact_host_cors_and_self_csp(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        csp = response.headers["content-security-policy"]
        self.assertIn("worker-src 'self'", csp); self.assertIn("connect-src 'self'", csp)
        self.assertNotIn("unsafe-", csp)
        for host in ("evil.test:18930", "127.0.0.1.evil:18930", "localhost:18930", "127.0.0.1", "127.0.0.1:18931"):
            result = self.client.get("/health", headers={"Host": host})
            self.assertEqual(result.status_code, 400)
            self.assertIn("content-security-policy", result.headers)
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect("/v1/streams", headers={**WS_HEADERS, "Host": "evil.test:18930"}):
                pass
        for origin, allowed in ((ORIGIN, True), (CLIENT, True), (ORIGIN+".evil", False), ("null", False)):
            preflight = self.client.options("/v1/sessions", headers={"Origin": origin, "Access-Control-Request-Method": "POST"})
            self.assertEqual(preflight.headers.get("access-control-allow-origin"), origin if allowed else None)
        secret = "never-print-this-secret"
        response = self.client.get("/v1/sessions?token="+secret)
        self.assertNotIn(secret, response.text)
        self.assertEqual(response.headers["content-type"], "application/json; charset=utf-8")

    def test_json_strict_utf8_depth_duplicate_and_error_redaction(self):
        samples = [b'{"title":"x","title":"y"}', b'{"title":NaN}', br'{"title":"\ud800"}', b'{"title":"bad\xff"}', b'{"x":'+b'['*1500+b'0'+b']'*1500+b'}', '{"title":"x"}'.encode("utf-16")]
        for raw in samples:
            with self.subTest(size=len(raw)):
                response = self.client.post("/v1/sessions", headers={**self.headers, "Content-Type": "application/json"}, content=raw)
                self.assertEqual(response.status_code, 400, response.text)
                self.assertEqual(response.json()["error"]["code"], "invalid_json")
                self.assertNotIn("Traceback", response.text)
        response = self.client.post("/v1/sessions", headers=self.headers, json={"title": "粵語字幕"})
        self.assertIn("粵語字幕".encode("utf-8"), response.content)
        self.assertEqual(self.client.get("/v1/unknown").json()["error"]["code"], "not_found")

    def test_control_utf8_binary_bounds_and_recursion(self):
        for payload in (" "*2049, '{"type":"ping","text":"'+"粵"*800+'"}', "["*1500+"0"+"]"*1500, b"x"*(MAX_BINARY_BYTES+1)):
            sid = self.session()["id"]; tr = self.track(sid)
            with self.client.websocket_connect("/v1/streams", headers=WS_HEADERS) as ws:
                ws.send_json({"type": "authenticate", "protocol": 1, "token": tr["stream_token"]})
                fixture.event(ws, "stream.ready")
                ws.send_bytes(payload) if isinstance(payload, bytes) else ws.send_text(payload)
                events, closed = messages_until_close(ws)
                self.assertTrue(any(e["type"] == "error" for e in events)); self.assertNotEqual(closed["code"], 1000)

    def test_duration_seq_pts_overflow_are_atomic(self):
        sid = self.session()["id"]; tr = self.track(sid); tid = tr["track"]["id"]
        store, manager = self.app.state.store, self.app.state.streams
        store.execute("UPDATE tracks SET state='active',lease_generation=1 WHERE id=?", (tid,))
        ctx = Connection(None, store.one("SELECT * FROM tracks WHERE id=?", (tid,)), 1)
        maximum = 2**64-1
        store.execute("UPDATE tracks SET next_seq=? WHERE id=?", (str(maximum), tid))
        with self.assertRaisesRegex(ProtocolError, "sequence_exhausted"):
            manager.accept_frame(ctx, fixture.packet(ctx.track["epoch"], maximum, 0))
        with self.assertRaisesRegex(FrameError, "pts_overflow"):
            decode_frame(fixture.packet(ctx.track["epoch"], 0, maximum, 1))
        store.execute("UPDATE tracks SET next_seq='0',next_pts=? WHERE id=?", (str(7200*16000), tid))
        with self.assertRaisesRegex(ProtocolError, "session_duration_exceeded"):
            manager.accept_frame(ctx, fixture.packet(ctx.track["epoch"], 0, 7200*16000))
        store.execute("UPDATE sessions SET started_at=? WHERE id=?", (time.time()-7201, sid))
        self.assertEqual(self.renew(sid, tid).json()["error"]["code"], "session_duration_exceeded")
        with self.assertRaisesRegex(ProtocolError, "session_duration_exceeded"):
            manager.accept_frame(ctx, fixture.packet(ctx.track["epoch"], 0, 7200*16000))
        self.assertEqual(store.one("SELECT sample_count FROM usage WHERE session_id=?", (sid,))["sample_count"], 0)
        self.assertEqual(store.one("SELECT COUNT(*) AS n FROM usage_ledger")["n"], 0)

    def test_usage_ledger_survives_delete_without_transcript(self):
        sid = self.session()["id"]; tr = self.track(sid)
        with self.client.websocket_connect("/v1/streams", headers=WS_HEADERS) as ws:
            ws.send_json({"type": "authenticate", "protocol": 1, "token": tr["stream_token"]})
            fixture.event(ws, "stream.ready")
            frame = fixture.packet(tr["track"]["epoch"], count=3200, value=10000)
            for _ in range(2):
                ws.send_bytes(frame); fixture.event(ws, "audio.ack")
            ws.send_json({"type": "end"}); fixture.event(ws, "stream.ended")
        self.assertEqual(self.client.delete("/v1/sessions/"+sid, headers=self.headers).status_code, 200)
        rows = self.app.state.store.all("SELECT * FROM usage_ledger")
        self.assertEqual(len(rows), 1); self.assertEqual(rows[0]["sample_count"], 3200)
        self.assertEqual(set(rows[0]), {"meter_key", "period", "sample_count"})
        self.assertEqual(len(rows[0]["meter_key"]), 64)
        self.assertEqual(self.app.state.store.all("SELECT * FROM segments"), [])
        restarted = Store(self.settings.db_path)
        try:
            self.assertEqual(restarted.all("SELECT * FROM usage_ledger"), rows)
        finally:
            restarted.db.close()

    def test_owner_capacity_is_atomic_across_sessions_and_reclaim(self):
        sessions = [self.session()["id"] for _ in range(8)]
        def create(sid):
            return self.client.post(f"/v1/sessions/{sid}/tracks", headers=self.headers, json={"source_type": "mic", "client_instance": "race"})
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(create, sessions))
        self.assertEqual(sum(r.status_code == 201 for r in results), 2)
        self.assertEqual(sum(r.status_code == 429 for r in results), 6)
        self.assertTrue(all(r.json()["error"]["code"] == "owner_track_capacity" for r in results if r.status_code == 429))
        store = self.app.state.store
        self.assertEqual(store.one("SELECT COUNT(*) AS n FROM tracks WHERE state!='ended'")["n"], 2)
        store.execute("UPDATE tracks SET last_seen=0")
        self.assertEqual(create(sessions[-1]).status_code, 201)

    def test_global_capacity_is_atomic_between_tenants(self):
        app = create_app(replace(self.settings, db_path=":memory:", max_concurrent_tracks=1), provider=fixture.MockProvider())
        with TestClient(app, base_url=ORIGIN) as first:
            a = self.register(first, "a@example.test")
            second = TestClient(app, base_url=ORIGIN)
            b = self.register(second, "b@example.test")
            requests = []
            for client, auth in ((first, a), (second, b)):
                headers = {"Origin": ORIGIN, "X-CSRF-Token": auth["csrf"]}
                sid = client.post("/v1/sessions", headers=headers, json={"title": "race"}).json()["session"]["id"]
                requests.append((client, headers, sid))
            def create(item):
                client, headers, sid = item
                return client.post(f"/v1/sessions/{sid}/tracks", headers=headers, json={"source_type": "mic", "client_instance": "race"})
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(create, requests))
            self.assertEqual(sorted(r.status_code for r in results), [201, 429])
            self.assertEqual(next(r for r in results if r.status_code == 429).json()["error"]["code"], "global_track_capacity")

    def test_wrong_track_reauth_and_expired_handshake_fail_closed(self):
        sid = self.session()["id"]; first = self.track(sid); second = self.track(sid)
        renewed = self.renew(sid, second["track"]["id"]).json()
        with self.client.websocket_connect("/v1/streams", headers=WS_HEADERS) as ws:
            ws.send_json({"type": "authenticate", "protocol": 1, "token": first["stream_token"]})
            fixture.event(ws, "stream.ready")
            ws.send_json({"type": "reauthenticate", "token": renewed["stream_token"]})
            events, _ = messages_until_close(ws)
            self.assertIn("reauthentication_failed", [e.get("code") for e in events])
        self.app.state.store.execute("UPDATE tracks SET token_expires=0 WHERE id=?", (second["track"]["id"],))
        self.assertEqual(self.renew(sid, second["track"]["id"]).status_code, 401)
        with self.client.websocket_connect("/v1/streams", headers=WS_HEADERS) as ws:
            ws.send_json({"type": "authenticate", "protocol": 1, "token": second["stream_token"]})
            events, _ = messages_until_close(ws)
            self.assertFalse(any(e["type"] == "stream.ready" for e in events))
            self.assertIn("stream_token_expired", [e.get("code") for e in events])

    def test_ending_one_track_does_not_block_other_active_track(self):
        sid = self.session()["id"]; first = self.track(sid); second = self.track(sid)
        store, manager = self.app.state.store, self.app.state.streams
        for tr in (first, second):
            store.execute("UPDATE tracks SET state='active',lease_generation=1 WHERE id=?", (tr["track"]["id"],))
        a = Connection(None, store.one("SELECT * FROM tracks WHERE id=?", (first["track"]["id"],)), 1)
        b = Connection(None, store.one("SELECT * FROM tracks WHERE id=?", (second["track"]["id"],)), 1)
        manager.begin_drain(a)
        self.assertEqual(store.one("SELECT state FROM sessions WHERE id=?", (sid,))["state"], "live")
        manager.accept_frame(b, fixture.packet(second["track"]["epoch"]))
        self.assertEqual(store.one("SELECT sample_count FROM usage WHERE session_id=?", (sid,))["sample_count"], 320)

    def test_viewer_expiry_cannot_renew_or_create(self):
        sid = self.session()["id"]; tr = self.track(sid)
        invite = self.client.post(f"/v1/sessions/{sid}/invites", headers=self.headers, json={"ttl_seconds": 300}).json()
        grant = self.client.post("/v1/invites/redeem", headers={"Origin": ORIGIN}, json={"invite_secret": invite["invite_secret"]}).json()
        headers = {"Origin": ORIGIN, "Authorization": "Bearer "+grant["viewer_token"]}
        self.assertEqual(self.renew(sid, tr["track"]["id"], headers=headers).status_code, 401)
        self.app.state.store.execute("UPDATE viewer_grants SET expires=0")
        self.assertEqual(self.client.get("/v1/sessions/"+sid, headers=headers).status_code, 401)


class IndependentHardeningTests(unittest.TestCase):
    def test_readiness_cache_single_flight_expiry_and_fail_closed(self):
        class Provider:
            calls = 0
            ready = True
            fail = False
            async def health(self):
                self.calls += 1
                await asyncio.sleep(0)
                if self.fail:
                    raise RuntimeError("private-secret-never-echo")
                return {"ready": self.ready, "profile": "fixture"}
        async def exercise():
            provider = Provider(); cache = ReadinessCache(provider, 2)
            results = await asyncio.gather(*(cache.health() for _ in range(30)))
            self.assertEqual(provider.calls, 1); self.assertTrue(all(r["ready"] for r in results))
            provider.ready = False; cache.expires = 0
            self.assertFalse((await cache.health())["ready"])
            provider.fail = True; cache.expires = 0
            self.assertEqual(await cache.health(), {"ready": False, "profile": "unavailable"})
            provider.fail = False; provider.ready = True; cache.invalidate()
            self.assertEqual(cache.value["ready"], False)
            self.assertTrue((await cache.health())["ready"])
        asyncio.run(exercise())

    def test_chunked_and_malformed_length_are_bounded_before_routes(self):
        async def call(headers, chunks):
            visited, outgoing = [], []
            async def handler(scope, receive, send):
                visited.append(True)
                await send({"type": "http.response.start", "status": 204, "headers": []})
                await send({"type": "http.response.body", "body": b""})
            iterator = iter(chunks)
            async def receive():
                return next(iterator)
            async def send(message):
                outgoing.append(message)
            scope = {"type": "http", "method": "POST", "path": "/v1/test", "query_string": b"", "headers": [(b"host", b"127.0.0.1:18930"), (b"content-type", b"application/json")]+headers}
            await SecurityMiddleware(handler, Settings())(scope, receive, send)
            return outgoing[0]["status"], bool(visited)
        chunks = [{"type": "http.request", "body": b"{}", "more_body": False}]
        for raw in (b"-1", b"+2", b"2 ", b"1,1", b"bad", b"999999999999999"):
            self.assertEqual(asyncio.run(call([(b"content-length", raw)], chunks)), (400, False))
        for headers in ([(b"content-length", b"2"), (b"content-length", b"2")], [(b"content-length", b"2"), (b"transfer-encoding", b"chunked")], [(b"content-length", b"1")], [(b"content-length", b"3")]):
            self.assertEqual(asyncio.run(call(headers, chunks)), (400, False))
        large = [{"type": "http.request", "body": b"x"*40000, "more_body": True}, {"type": "http.request", "body": b"x"*30000, "more_body": False}]
        self.assertEqual(asyncio.run(call([(b"transfer-encoding", b"chunked")], large)), (413, False))
        self.assertEqual(asyncio.run(call([], large)), (413, False))
        self.assertEqual(asyncio.run(call([(b"transfer-encoding", b"chunked")], chunks)), (204, True))

    def test_settings_bounds_and_runtime_entry_guard(self):
        for kwargs in ({"max_concurrent_tracks": 0}, {"max_owner_tracks": 0}, {"max_session_seconds": 7201}, {"stream_token_ttl_seconds": 301}, {"readiness_cache_seconds": float("nan")}, {"allowed_hosts": ("*.test:18930",)}, {"allowed_hosts": ("evil.test",)}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                Settings(**kwargs)
        from services.api.__main__ import main
        with patch.dict(os.environ, {}, clear=True), patch("services.api.__main__.uvicorn.run") as run:
            with self.assertRaisesRegex(SystemExit, "CODE BUILD ONLY"):
                main()
            run.assert_not_called()
