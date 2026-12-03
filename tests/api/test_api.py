"""unittest ASGI fixtures only: no real microphone or real-model claims."""
import asyncio
from dataclasses import replace
from pathlib import Path
import tempfile
import time
import unittest

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from services.api import create_app, Settings
from services.api.audio import HEADER, Frame, FrameError, Segmenter, decode_frame
from services.api.streaming import Connection, ProtocolError
from services.api.store import digest

ORIGIN = "http://127.0.0.1:18930"
CLIENT = "chrome-extension://trusted-client"
PASSWORD = "long-test-password-42"


class MockProvider:
    def __init__(self, fail_translation=False):
        self.fail_translation = fail_translation
        self.store = None
        self.saw_source_before_translation = False

    async def health(self):
        return {"ready": True, "profile": "test-fixture-only"}

    async def transcribe(self, pcm, start_ms, end_ms):
        return {"source_text": "fixture source", "model_profile_version": "test-fixture-only"}

    async def translate(self, source_text):
        if self.store:
            self.saw_source_before_translation = bool(self.store.one("SELECT id FROM segments WHERE source_text=? AND translated_text IS NULL", (source_text,)))
        if self.fail_translation:
            raise RuntimeError("fixture failure")
        return {"translated_text": "fixture translation", "model_profile_version": "test-fixture-only"}


def packet(epoch, seq=0, pts=0, count=320, value=0):
    import struct
    return HEADER.pack(b"CAV1", 1, 0, 40, epoch, seq, pts, count, count*2, 0) + struct.pack("<h", value)*count


def event(ws, kind):
    for _ in range(300):
        value = ws.receive_json()
        if value["type"] == kind:
            return value
    raise AssertionError("Expected event " + kind)


class APITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.settings = Settings(db_path=str(Path(self.temp.name)/"test.sqlite3"), client_origins=(CLIENT,))
        self.provider = MockProvider()
        self.app = create_app(self.settings, provider=self.provider)
        self.provider.store = self.app.state.store
        self.client = TestClient(self.app, base_url=ORIGIN)
        self.client.__enter__()
        self.auth = self.register(self.client, "owner@example.test")
        self.headers = {"Origin": ORIGIN, "X-CSRF-Token": self.auth["csrf"]}

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp.cleanup()

    def register(self, client, email):
        r = client.post("/v1/auth/register", headers={"Origin": ORIGIN}, json={"email": email, "password": PASSWORD, "display_name": "Pilot"})
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    def session(self):
        r = self.client.post("/v1/sessions", headers=self.headers, json={"title": "Fixture session", "scenario": "conversation", "language_pair": "yue-zh-CN"})
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["session"]

    def track(self, sid):
        r = self.client.post("/v1/sessions/"+sid+"/tracks", headers=self.headers, json={"source_type": "mic", "client_instance": "fixture"})
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    def test_auth_origin_csrf_and_password(self):
        self.assertEqual(self.client.get("/v1/auth/me").status_code, 200)
        self.assertEqual(self.client.post("/v1/sessions", json={"title":"bad"}).status_code, 403)
        self.assertEqual(self.client.post("/v1/sessions", headers={"Origin": ORIGIN}, json={"title":"bad"}).status_code, 403)
        for evil in (ORIGIN+".evil", "null", "http://localhost:18930"):
            self.assertEqual(self.client.post("/v1/sessions", headers={**self.headers,"Origin":evil},json={"title":"bad"}).status_code,403)
        r = self.client.post("/v1/auth/register", headers={"Origin":ORIGIN},json={"email":"b@c.test","password":"short","display_name":"x"})
        self.assertEqual(r.status_code,422)
        row = self.app.state.store.one("SELECT password_hash FROM users")
        self.assertTrue(row["password_hash"].startswith("scrypt$"))
        self.assertNotIn(PASSWORD,row["password_hash"])
        r = self.client.post("/v1/auth/login",headers={"Origin":ORIGIN},json={"email":"owner@example.test","password":"wrong"})
        self.assertEqual(r.status_code,401)
        self.assertEqual(self.client.get("/v1/auth/me?token=forbidden").status_code,400)

    def test_cross_tenant_and_viewer_revocation(self):
        sid = self.session()["id"]
        other = TestClient(self.app,base_url=ORIGIN)
        other_auth = self.register(other,"other@example.test")
        h={"Origin":ORIGIN,"X-CSRF-Token":other_auth["csrf"]}
        self.assertEqual(other.get("/v1/sessions/"+sid).status_code,404)
        self.assertEqual(other.delete("/v1/sessions/"+sid,headers=h).status_code,404)
        self.assertEqual(other.get("/v1/sessions").json()["sessions"],[])
        inv=self.client.post("/v1/sessions/"+sid+"/invites",headers=self.headers,json={"ttl_seconds":300}).json()
        token=other.post("/v1/invites/redeem",headers={"Origin":ORIGIN},json={"invite_secret":inv["invite_secret"]}).json()["viewer_token"]
        v={"Authorization":"Bearer "+token,"Origin":ORIGIN}
        self.assertEqual(other.get("/v1/sessions/"+sid,headers=v).status_code,200)
        self.assertEqual(other.get("/v1/sessions/"+sid+"/export",headers=v).status_code,401)
        self.assertEqual(other.post("/v1/sessions/"+sid+"/tracks",headers=v,json={"source_type":"mic","client_instance":"x"}).status_code,401)
        self.assertNotEqual(self.app.state.store.one("SELECT secret_hash FROM invites")["secret_hash"],inv["invite_secret"])
        self.assertEqual(self.client.delete("/v1/sessions/"+sid+"/invites/"+inv["invite_id"],headers=self.headers).status_code,200)
        self.assertEqual(other.get("/v1/sessions/"+sid,headers=v).status_code,401)

    def test_client_origins_bearer_only(self):
        login={"email":"owner@example.test","password":PASSWORD}
        self.assertEqual(self.client.post("/v1/auth/client-login",headers={"Origin":ORIGIN},json=login).status_code,403)
        self.assertEqual(self.client.post("/v1/auth/client-login",json=login).status_code,403)
        token=self.client.post("/v1/auth/client-login",headers={"Origin":CLIENT},json=login).json()["access_token"]
        for headers in ({"Authorization":"Bearer "+token},{"Authorization":"Bearer "+token,"Origin":ORIGIN}):
            self.assertEqual(self.client.get("/v1/sessions",headers=headers).status_code,403)
        self.assertEqual(self.client.post("/v1/sessions",headers={"Authorization":"Bearer "+token,"Origin":CLIENT},json={"title":"native"}).status_code,201)

    def test_limits_completion_export_delete(self):
        s=self.session(); sid=s["id"]
        self.track(sid); self.track(sid)
        self.assertEqual(self.client.post("/v1/sessions/"+sid+"/tracks",headers=self.headers,json={"source_type":"tab","client_instance":"third"}).status_code,409)
        self.assertEqual(self.client.delete("/v1/sessions/"+sid,headers=self.headers).status_code,409)
        current=self.client.get("/v1/sessions/"+sid).json()
        done=self.client.post("/v1/sessions/"+sid+"/complete",headers=self.headers,json={"expected_version":current["version"]})
        self.assertEqual(done.status_code,200,done.text)
        self.assertTrue(done.json()["session"]["completed"])
        self.assertEqual(self.client.post("/v1/sessions/"+sid+"/complete",headers=self.headers,json={"expected_version":1}).status_code,200)
        self.assertEqual(self.client.post("/v1/sessions/"+sid+"/tracks",headers=self.headers,json={"source_type":"mic","client_instance":"new"}).status_code,409)
        for fmt in ("txt","json"):
            self.assertEqual(self.client.get("/v1/sessions/"+sid+"/export?format="+fmt).status_code,200)
        self.assertEqual(self.client.delete("/v1/sessions/"+sid,headers=self.headers).status_code,200)

    def test_stream_dedup_phase_order_and_mt_failure(self):
        self.provider.fail_translation=True
        sid=self.session()["id"]; tr=self.track(sid); epoch=tr["track"]["epoch"]
        with self.client.websocket_connect("/v1/streams",headers={"Origin":ORIGIN,"Host":"127.0.0.1:18930"}) as ws:
            ws.send_json({"type":"authenticate","token":tr["stream_token"],"protocol":1})
            self.assertEqual(ws.receive_json()["type"],"stream.ready")
            first=packet(epoch,value=10000)
            ws.send_bytes(first); self.assertEqual(event(ws,"audio.ack")["accepted_pts_end"],"320")
            ws.send_bytes(first); self.assertTrue(event(ws,"audio.ack")["duplicate"])
            for seq in range(1,10):
                ws.send_bytes(packet(epoch,seq,seq*320,value=10000)); event(ws,"audio.ack")
            ws.send_json({"type":"end"})
            source=event(ws,"asr.final"); self.assertEqual(source["source_text"],"fixture source")
            self.assertEqual(event(ws,"warning")["code"],"translation_failed")
            event(ws,"stream.ended")
        snapshot=self.client.get("/v1/sessions/"+sid).json()
        self.assertEqual(snapshot["usage"]["sample_count"],3200)
        self.assertEqual(snapshot["segments"][0]["translation_state"],"failed")
        self.assertEqual(snapshot["segments"][0]["source_text"],"fixture source")
        self.assertTrue(self.provider.saw_source_before_translation)

    def test_slow_mt_does_not_block_audio_or_asr_and_ending_ping(self):
        import threading
        started = threading.Event()
        gate = {}
        provider = self.provider
        original = provider.translate
        async def delayed(text):
            if "release" not in gate:
                gate["release"] = asyncio.Event()
            started.set()
            await gate["release"].wait()
            return await original(text)
        provider.translate = delayed
        sid = self.session()["id"]; tr = self.track(sid); epoch = tr["track"]["epoch"]
        with self.client.websocket_connect("/v1/streams", headers={"Origin": ORIGIN,"Host":"127.0.0.1:18930"}) as ws:
            ws.send_json({"type": "authenticate", "token": tr["stream_token"], "protocol": 1})
            event(ws, "stream.ready")
            for seq in range(45):
                ws.send_bytes(packet(epoch, seq, seq*320, value=10000 if seq < 10 else 0))
                event(ws, "audio.ack")
            event(ws, "asr.final")
            self.assertTrue(started.wait(2))
            for seq in range(45, 55):
                ws.send_bytes(packet(epoch, seq, seq*320, value=10000))
                event(ws, "audio.ack")
            flow = event(ws, "flow.credit")
            self.assertIn("highest_contiguous_seq", flow)
            self.assertIn("accepted_pts_end", flow)
            ws.send_json({"type": "end"})
            event(ws, "asr.final")
            # MT remains held, yet both ASR snapshots and control responsiveness exist.
            snapshot = self.client.get("/v1/sessions/" + sid).json()
            self.assertEqual(len(snapshot["segments"]), 2)
            self.assertTrue(all(x["translated_text"] is None for x in snapshot["segments"]))
            self.app.state.store.execute("UPDATE tracks SET last_seen=? WHERE id=?", (time.time()-30, tr["track"]["id"]))
            self.app.state.store.reap(15)
            self.assertEqual(self.app.state.store.one("SELECT state FROM tracks WHERE id=?", (tr["track"]["id"],))["state"], "draining")
            ws.send_json({"type": "ping"}); event(ws, "pong")
            self.client.portal.call(gate["release"].set)
            event(ws, "stream.ended")
        self.assertEqual(self.client.get("/v1/sessions/"+sid).json()["usage"]["sample_count"], 55*320)

    def test_stream_first_auth_and_origin(self):
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect("/v1/streams",headers={"Origin":"https://evil.test"}):
                pass
        with self.client.websocket_connect("/v1/streams",headers={"Origin":ORIGIN,"Host":"127.0.0.1:18930"}) as ws:
            ws.send_json({"type":"ping"})
            self.assertEqual(ws.receive_json()["type"],"error")
            self.assertEqual(ws.receive()["type"],"websocket.close")

    def test_content_length_and_auth_deadline(self):
        self.assertEqual(self.client.get("/health", headers={"Content-Length": "bad"}).status_code, 400)
        self.assertEqual(self.client.get("/health", headers={"Content-Length": "99999999"}).status_code, 413)
        app = create_app(Settings(db_path=":memory:", stream_auth_timeout_seconds=0.05))
        with TestClient(app, base_url=ORIGIN) as client:
            with client.websocket_connect("/v1/streams", headers={"Origin": ORIGIN,"Host":"127.0.0.1:18930"}) as ws:
                self.assertEqual(ws.receive_json()["type"], "error")
                closed = ws.receive()
                self.assertEqual(closed["type"], "websocket.close")
                self.assertEqual(closed["code"], 4408)

    def test_atomic_queue_gap_conflict_stale_and_reap(self):
        sid=self.session()["id"]; tr=self.track(sid); store=self.app.state.store
        store.execute("UPDATE tracks SET state='active',lease_generation=1 WHERE id=?",(tr["track"]["id"],))
        track=store.one("SELECT * FROM tracks WHERE id=?",(tr["track"]["id"],))
        ctx=Connection(None,track,1)
        manager=self.app.state.streams
        async def exercise():
            for seq in range(10):
                manager.accept_frame(ctx,packet(track["epoch"],seq,seq*3200,3200))
            with self.assertRaisesRegex(ProtocolError,"queue_full"):
                manager.accept_frame(ctx,packet(track["epoch"],10,32000,3200))
            self.assertEqual(store.one("SELECT sample_count FROM usage WHERE session_id=?",(sid,))["sample_count"],32000)
            manager.accept_frame(ctx,packet(track["epoch"],0,0,3200))
            with self.assertRaisesRegex(ProtocolError,"frame_conflict"):
                manager.accept_frame(ctx,packet(track["epoch"],0,0,3200,value=42))
            with self.assertRaisesRegex(ProtocolError,"continuity_gap"):
                manager.accept_frame(ctx,packet(track["epoch"],11,32000,3200))
            store.execute("UPDATE tracks SET lease_generation=2 WHERE id=?",(track["id"],))
            with self.assertRaisesRegex(ProtocolError,"stale_lease"):
                manager.accept_frame(ctx,packet(track["epoch"],10,32000,3200))
        asyncio.run(exercise())
        store.execute("UPDATE tracks SET last_seen=? WHERE id=?",(time.time()-16,track["id"]))
        store.reap(15)
        self.assertEqual(store.one("SELECT state FROM tracks WHERE id=?",(track["id"],))["state"],"ended")

    def test_persist_restart_auth_session_usage(self):
        sid=self.session()["id"]
        cookie=self.client.cookies.get("cav_session")
        second=create_app(self.settings,provider=MockProvider())
        with TestClient(second,base_url=ORIGIN) as client:
            client.cookies.set("cav_session",cookie)
            self.assertEqual(client.get("/v1/sessions/"+sid).json()["id"],sid)


class AudioTests(unittest.TestCase):
    def test_header_and_strict_lengths(self):
        self.assertEqual(HEADER.size,40)
        self.assertEqual(decode_frame(packet(1)).sample_count,320)
        for raw in (b"x", packet(1)[:-1],packet(1,count=3201),b"BAD!"+packet(1)[4:]):
            with self.assertRaises(FrameError):
                decode_frame(raw)

    def test_segmentation_minimum_silence_and_maximum(self):
        seg=Segmenter()
        self.assertEqual(seg.feed(Frame(1,0,0,1600,b"\x10\x27"*1600)),[])
        self.assertEqual(seg.flush(),[])
        seg=Segmenter(); out=[]
        out+=seg.feed(Frame(1,0,0,3200,b"\x10\x27"*3200))
        out+=seg.feed(Frame(1,1,3200,11200,b"\x00\x00"*11200))
        self.assertEqual(len(out),1); self.assertEqual(out[0][1:],(0,900))
        seg=Segmenter(); out=seg.feed(Frame(1,0,0,192000,b"\x10\x27"*192000))
        self.assertEqual(len(out),1); self.assertEqual(len(out[0][0]),384000)

    def test_disabled_no_fake_and_settings_boundaries(self):
        with TestClient(create_app(Settings(db_path=":memory:")),base_url=ORIGIN) as client:
            cap=client.get("/v1/capabilities").json()
            self.assertFalse(cap["ready"]); self.assertFalse(cap["streaming_asr"])
            auth=client.post("/v1/auth/register",headers={"Origin":ORIGIN},json={"email":"n@x.test","password":PASSWORD,"display_name":"n"}).json()
            h={"Origin":ORIGIN,"X-CSRF-Token":auth["csrf"]}
            sid=client.post("/v1/sessions",headers=h,json={"title":"disabled"}).json()["session"]["id"]
            self.assertEqual(client.post("/v1/sessions/"+sid+"/tracks",headers=h,json={"source_type":"mic","client_instance":"x"}).status_code,503)
        for kwargs in ({"host":"0.0.0.0"},{"inference_url":"https://remote.test"},{"inference_enabled":True},{"allowed_origins":("http://example.test/",)}):
            with self.assertRaises(ValueError): Settings(**kwargs)


if __name__ == "__main__":
    unittest.main()
