"""Output-format source/mock tests only: memory SQLite, no sockets or real providers.

Negotiation does not prove the source, actual hardware sampling, or audio quality.
"""
import asyncio
import copy
from dataclasses import replace
import importlib.util
import json
from pathlib import Path
import socket
import time
import unittest
from unittest.mock import Mock, patch

from services.api import create_app, Settings
from services.api.audio_profiles import (AUDIO_PROFILE_ID, AudioProfileError,
                                         audio_profile_descriptor,
                                         validate_authenticate_audio_profile)
from services.api.streaming import Connection
from services.api.store import digest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("profile_no_socket_fixture", ROOT / "tests/api/test_events.py")
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
ORIGIN = "http://127.0.0.1:18930"
TOKEN = "fixture-profile-stream-secret-0000000000"
NEW_TOKEN = "fixture-profile-renew-secret-00000000000"
EXPECTED = {
    "id": "cav1-pcm16le-mono16k-v1",
    "schema_version": 1,
    "sample_rate": 16000,
    "channels": 1,
    "sample_format": "s16le",
    "max_frame_samples": 3200,
    "scope": "output_format_only_not_capture_attestation",
}
LEGACY_READY_KEYS = {"type", "track_id", "epoch", "lease_generation", "sample_rate",
                     "credit_ms", "max_batch_ms", "next_seq", "accepted_pts_end", "expires_in"}


class Socket:
    """Queue-only WebSocket double. No ASGI server, lifespan, or descriptors."""
    def __init__(self, origin=ORIGIN):
        self.query_params = {}
        self.headers = {"origin": origin} if origin is not None else {}
        self.inbox = asyncio.Queue()
        self.outbox = asyncio.Queue()
        self.events, self.closed = [], []
        self.accepted = False
        self.receive_count = 0

    async def accept(self):
        self.accepted = True

    async def receive(self):
        self.receive_count += 1
        return await self.inbox.get()

    async def send_json(self, value):
        value = copy.deepcopy(value)
        self.events.append(value)
        await self.outbox.put(value)

    async def close(self, **kwargs):
        self.closed.append(kwargs)
        await self.inbox.put({"type": "websocket.disconnect"})

    async def text(self, value):
        await self.inbox.put({"type": "websocket.receive", "text": json.dumps(value)})

    async def until(self, kind):
        for _ in range(20):
            value = await asyncio.wait_for(self.outbox.get(), 1)
            if value["type"] == kind:
                return value
        raise AssertionError("Missing mock event " + kind)


class Handle:
    def __init__(self):
        self.feeds, self.finishes, self.cancels = 0, 0, 0

    async def feed(self, frame):
        self.feeds += 1
        raise AssertionError("profile tests never deliver PCM to a provider")

    async def finish(self):
        self.finishes += 1
        return {"events": []}

    async def cancel(self):
        self.cancels += 1


class Provider:
    """Not-ready toy health; never imports or calls a real provider."""
    def __init__(self):
        self.opens = []
        self.handle = Handle()
        self.health_calls = 0

    async def health(self):
        self.health_calls += 1
        return {"ready": False, "profile": "fixture-not-ready", "streaming_asr": False}

    async def open_online(self, *args):
        self.opens.append(args)
        return self.handle

    async def transcribe(self, *args):
        raise AssertionError("profile negotiation must not transcribe")

    async def translate(self, *args, **kwargs):
        raise AssertionError("profile negotiation must not translate")


class AudioProfileTests(unittest.TestCase):
    def setUp(self):
        for method in ("bind", "listen", "connect", "connect_ex"):
            guard = patch.object(socket.socket, method, side_effect=AssertionError("socket I/O forbidden"))
            guard.start()
            self.addCleanup(guard.stop)
        self.loop = fixture.NoSocketLoop()
        self.addCleanup(self.loop.close)
        self.provider = Provider()
        self.app = create_app(Settings(db_path=":memory:"), provider=self.provider)
        self.store, self.manager = self.app.state.store, self.app.state.streams
        self.addCleanup(self.store.db.close)
        self.addCleanup(lambda: self.loop.run_until_complete(self.manager.close()))
        now = time.time()
        with self.store.transaction() as db:
            db.execute("INSERT INTO tenants VALUES(?,?)", ("t", "fixture"))
            db.execute("INSERT INTO users VALUES(?,?,?,?,?)", ("u", "t", "fixture@example.test", "fixture", "not-a-login-hash"))
            db.execute("INSERT INTO auth_tokens(hash,user_id,kind,csrf,expires,active_tenant_id) VALUES(?,?,?,?,?,?)",
                       (digest("fixture-auth"), "u", "cookie", "fixture-csrf", now + 600, "t"))
            db.execute("INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,created,started_at,expires_at) VALUES(?,?,?,?,?,?,?,?,?)",
                       ("s", "u", "t", "fixture", "conversation", "yue-zh-CN", now, now, now + 600))
            db.execute("INSERT INTO usage VALUES(?,0)", ("s",))
            db.execute("INSERT INTO tracks(id,session_id,source_type,client_instance,state,epoch,lease_generation,last_seen,token_hash,token_expires,origin_scope,auth_hash,origin_value) VALUES(?,?,?,?,'created',3,0,?,?,?,'web',?,?)",
                       ("tr", "s", "mic", "fixture", now, digest(TOKEN), now + 300, digest("fixture-auth"), ORIGIN))
        self.manager.access.initialize_personal("u", "t")

    def run_async(self, fn):
        return self.loop.run_until_complete(asyncio.wait_for(fn(), 5))

    def auth(self, **extra):
        return {"type": "authenticate", "protocol": 1, "token": TOKEN, **extra}

    def snapshot(self):
        return {table: self.store.all("SELECT * FROM " + table)
                for table in ("tracks", "sessions", "frames", "usage", "usage_ledger")}

    def no_pcm(self):
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM frames")["n"], 0)
        self.assertEqual(self.store.one("SELECT sample_count FROM usage WHERE session_id='s'")["sample_count"], 0)
        self.assertEqual(self.provider.handle.feeds, 0)
        self.assertFalse(any("audio_profile" in row for row in self.store.all("SELECT * FROM tracks")))

    async def reject(self, auth, code, *, origin=ORIGIN, raw=None):
        prior = Connection(Socket(), self.store.one("SELECT * FROM tracks WHERE id='tr'"), 0)
        prior.worker = Mock()
        self.manager.connections["tr"] = prior
        before = self.snapshot()
        wire = Socket(origin)
        if raw is None:
            await wire.text(auth)
        else:
            await wire.inbox.put({"type": "websocket.receive", "text": raw})
        # A queued binary must never be admitted after a rejected authenticate.
        await wire.inbox.put({"type": "websocket.receive", "bytes": b"not-admitted-fixture"})
        with patch.object(self.manager, "start") as start, patch.object(self.store, "reap") as reap, patch.object(self.manager, "consume") as consume:
            await self.manager.serve(wire)
            start.assert_not_called()
            reap.assert_not_called()
            consume.assert_not_called()
        self.assertEqual(wire.events, [{"type": "error", "code": code, "message": code, "retryable": False}])
        self.assertEqual(wire.closed[-1]["reason"], code)
        self.assertEqual(wire.receive_count, 1)
        self.assertEqual(self.snapshot(), before)
        self.assertIs(self.manager.connections["tr"], prior)
        self.assertFalse(prior.superseded)
        prior.worker.cancel.assert_not_called()
        self.assertEqual(prior.websocket.closed, [])
        self.assertEqual(self.provider.opens, [])
        self.assertEqual(self.provider.health_calls, 0)
        self.no_pcm()
        return wire

    async def start(self, **extra):
        wire = Socket()
        task = self.manager.spawn(self.manager.serve(wire))
        await wire.text(self.auth(**extra))
        ready = await wire.until("stream.ready")
        return wire, task, ready, self.manager.connections["tr"]

    async def end(self, wire, task):
        await wire.text({"type": "end"})
        await wire.until("stream.ended")
        await task
        self.no_pcm()

    async def capabilities(self):
        # Invoke the existing route in-process, without an HTTP transport/lifespan.
        route = next(r for r in self.app.routes if getattr(r, "path", None) == "/v1/capabilities")
        return await route.endpoint()

    def test_01_descriptor_is_exact_frozen_seven_key_output_contract(self):
        self.assertEqual(AUDIO_PROFILE_ID, EXPECTED["id"])
        self.assertEqual(audio_profile_descriptor(), EXPECTED)
        self.assertEqual(len(audio_profile_descriptor()), 7)
        self.assertEqual(audio_profile_descriptor()["scope"], "output_format_only_not_capture_attestation")

    def test_02_numeric_descriptor_fields_are_actual_ints_not_bool_or_float(self):
        descriptor = audio_profile_descriptor()
        for key in ("schema_version", "sample_rate", "channels", "max_frame_samples"):
            self.assertIs(type(descriptor[key]), int, key)
        self.assertEqual(json.loads(json.dumps(descriptor)), EXPECTED)

    def test_03_factory_returns_fresh_detached_copies(self):
        first, second = audio_profile_descriptor(), audio_profile_descriptor()
        self.assertIsNot(first, second)
        first["sample_rate"] = False
        first["extra"] = {"untrusted": True}
        second.clear()
        self.assertEqual(audio_profile_descriptor(), EXPECTED)

    def test_04_pure_auth_option_distinguishes_omitted_known_and_shape_only_unknown(self):
        self.assertIsNone(validate_authenticate_audio_profile({}))
        auth = self.auth(audio_profile=AUDIO_PROFILE_ID)
        before = copy.deepcopy(auth)
        self.assertEqual(validate_authenticate_audio_profile(auth), AUDIO_PROFILE_ID)
        self.assertEqual(auth, before)
        self.assertEqual(validate_authenticate_audio_profile({"audio_profile": "future-v2"}, require_supported=False), "future-v2")
        with self.assertRaises(AudioProfileError) as captured:
            validate_authenticate_audio_profile({"audio_profile": "future-v2"})
        self.assertEqual(captured.exception.code, "audio_profile_unsupported")
        self.assertEqual(str(captured.exception), "audio_profile_unsupported")

    def test_05_pure_option_rejects_nonstring_types_without_coercion(self):
        for value in (None, True, False, 1, 1.0, {}, [], EXPECTED):
            with self.subTest(value=value), self.assertRaises(AudioProfileError) as captured:
                validate_authenticate_audio_profile({"audio_profile": value})
            self.assertEqual(captured.exception.code, "authentication_required")

    def test_06_pure_option_is_bounded_ascii_fullmatch_not_prefix_or_trim(self):
        for value in ("", " " + AUDIO_PROFILE_ID, AUDIO_PROFILE_ID + "\n", AUDIO_PROFILE_ID + " ", "粤语-v1", "a" * 65, "x/y", "a\x00"):
            with self.subTest(value=repr(value)), self.assertRaises(AudioProfileError) as captured:
                validate_authenticate_audio_profile({"audio_profile": value})
            self.assertEqual(captured.exception.code, "authentication_required")

    def test_07_legacy_auth_preserves_exact_ready_shape(self):
        async def exercise():
            wire, task, ready, context = await self.start()
            self.assertEqual(set(ready), LEGACY_READY_KEYS)
            self.assertIsNone(context.audio_profile)
            self.assertEqual(ready["max_batch_ms"], 100)
            await self.end(wire, task)
        self.run_async(exercise)

    def test_08_replay_only_auth_preserves_original_replay_option_and_ready(self):
        self.manager.settings = replace(self.manager.settings, audio_gap_replay=True)
        async def exercise():
            wire, task, ready, context = await self.start(audio_replay="same-lease-v1")
            self.assertEqual(set(ready), LEGACY_READY_KEYS | {"audio_replay"})
            self.assertEqual(ready["audio_replay"], {"protocol": "same-lease-v1", "max_frames": 100, "max_samples": 32000, "timeout_ms": 2000, "max_attempts": 3})
            self.assertIsNotNone(context.gap_replay)
            self.assertIsNone(context.audio_profile)
            await self.end(wire, task)
        self.run_async(exercise)

    def test_09_profile_only_auth_returns_exact_descriptor_and_output_limits(self):
        async def exercise():
            wire, task, ready, context = await self.start(audio_profile=AUDIO_PROFILE_ID)
            self.assertEqual(set(ready), LEGACY_READY_KEYS | {"audio_profile"})
            self.assertEqual(ready["audio_profile"], EXPECTED)
            self.assertEqual(context.audio_profile, AUDIO_PROFILE_ID)
            self.assertEqual(ready["max_batch_ms"], 100)
            self.assertEqual(ready["credit_ms"], 2000)
            self.assertEqual(ready["audio_profile"]["max_frame_samples"], 3200)
            self.assertEqual((ready["next_seq"], ready["accepted_pts_end"]), ("0", "0"))
            await self.end(wire, task)
        self.run_async(exercise)

    def test_10_both_options_negotiate_independently_without_new_epoch(self):
        self.manager.settings = replace(self.manager.settings, audio_gap_replay=True)
        async def exercise():
            wire, task, ready, context = await self.start(audio_profile=AUDIO_PROFILE_ID, audio_replay="same-lease-v1")
            self.assertEqual(set(ready), LEGACY_READY_KEYS | {"audio_profile", "audio_replay"})
            self.assertEqual(ready["audio_profile"], EXPECTED)
            self.assertEqual((context.generation, ready["lease_generation"], ready["epoch"]), (1, 1, 3))
            self.assertIsNotNone(context.gap_replay)
            await self.end(wire, task)
        self.run_async(exercise)

    def test_11_profile_always_available_when_replay_flag_disabled(self):
        self.assertFalse(self.manager.settings.audio_gap_replay)
        async def exercise():
            wire, task, ready, context = await self.start(audio_profile=AUDIO_PROFILE_ID, audio_replay="same-lease-v1")
            self.assertEqual(ready["audio_profile"], EXPECTED)
            self.assertNotIn("audio_replay", ready)
            self.assertIsNone(context.gap_replay)
            await self.end(wire, task)
        self.run_async(exercise)

    def test_12_unknown_profile_fails_before_reap_state_lease_provider_or_supersede(self):
        self.manager.settings = replace(self.manager.settings, inference_asr_mode="online")
        self.run_async(lambda: self.reject(self.auth(audio_profile="future-v2"), "audio_profile_unsupported"))

    def test_13_malformed_profile_fails_before_any_admission_or_pcm(self):
        async def exercise():
            for value in (None, True, 1, 1.0, [], {}, "", "a" * 65, AUDIO_PROFILE_ID + "\n", "粤语"):
                with self.subTest(value=repr(value)):
                    await self.reject(self.auth(audio_profile=value), "authentication_required")
        self.run_async(exercise)

    def test_14_bad_or_reaped_token_cannot_replace_prior_or_open_provider(self):
        async def exercise():
            await self.reject(self.auth(token="unknown-fixture-token-000000000", audio_profile="future-v2"), "invalid_stream_token")
            prior = self.manager.connections["tr"]
            self.store.execute("UPDATE tracks SET last_seen=0 WHERE id='tr'")
            wire = Socket()
            await wire.text(self.auth(audio_profile=AUDIO_PROFILE_ID))
            await self.manager.serve(wire)
            self.assertEqual(wire.events[0]["code"], "invalid_stream_token")
            self.assertFalse(prior.superseded)
            prior.worker.cancel.assert_not_called()
            self.assertEqual(prior.websocket.closed, [])
            self.assertEqual(self.provider.opens, [])
            self.assertEqual(self.store.one("SELECT state FROM tracks WHERE id='tr'")["state"], "ended")
            self.no_pcm()
            # Preserve the authorization gate as well as token/state after reap.
            self.store.execute("UPDATE tracks SET state='created',last_seen=? WHERE id='tr'", (time.time(),))
            original_reap = self.store.reap
            def revoke_during_reap(timeout):
                original_reap(timeout)
                self.store.execute("DELETE FROM auth_tokens")
            revoked = Socket()
            await revoked.text(self.auth(audio_profile=AUDIO_PROFILE_ID))
            with patch.object(self.store, "reap", side_effect=revoke_during_reap):
                await self.manager.serve(revoked)
            self.assertEqual(revoked.events[0]["code"], "auth_revoked")
            self.assertFalse(prior.superseded)
            prior.worker.cancel.assert_not_called()
            self.assertEqual(prior.websocket.closed, [])
            self.assertEqual(self.provider.opens, [])
            self.no_pcm()
        self.run_async(exercise)

    def test_15_revoked_auth_is_checked_before_unsupported_response(self):
        self.store.execute("DELETE FROM auth_tokens")
        self.run_async(lambda: self.reject(self.auth(audio_profile="future-v2"), "auth_revoked"))

    def test_16_origin_scope_is_checked_before_unsupported_response(self):
        self.store.execute("UPDATE tracks SET origin_value='http://different-fixture.invalid' WHERE id='tr'")
        self.run_async(lambda: self.reject(self.auth(audio_profile="future-v2"), "origin_forbidden"))

    def test_17_only_four_exact_auth_key_sets_are_accepted(self):
        async def exercise():
            for extra in ({"other": "extra"}, {"audio_profile": AUDIO_PROFILE_ID, "other": None},
                          {"audio_replay": "same-lease-v1", "other": False},
                          {"audio_replay": "same-lease-v1", "audio_profile": AUDIO_PROFILE_ID, "other": {}},
                          {"audio_profile": AUDIO_PROFILE_ID, "audio_replay": True},
                          {"audio_profile": AUDIO_PROFILE_ID, "audio_replay": "future-v2"}):
                with self.subTest(extra=extra):
                    await self.reject(self.auth(**extra), "authentication_required")
            for auth in ({"type": "authenticate", "protocol": 1, "audio_profile": AUDIO_PROFILE_ID},
                         self.auth(protocol=True, audio_profile=AUDIO_PROFILE_ID),
                         self.auth(protocol=1.0, audio_profile=AUDIO_PROFILE_ID),
                         self.auth(type="reauthenticate", audio_profile=AUDIO_PROFILE_ID)):
                await self.reject(auth, "authentication_required")
        self.run_async(exercise)

    def test_18_duplicate_auth_keys_and_nonobject_json_fail_without_reflecting_input(self):
        async def exercise():
            raw = json.dumps(self.auth(audio_profile=AUDIO_PROFILE_ID))[:-1] + ',"audio_profile":"secret-future-v2"}'
            await self.reject(None, "authentication_required", raw=raw)
            for raw in ("[]", "null", "true", '"secret-future-v2"'):
                await self.reject(None, "authentication_required", raw=raw)
        self.run_async(exercise)

    def test_19_capabilities_advertise_profile_without_changing_provider_not_ready(self):
        async def exercise():
            caps = await self.capabilities()
            self.assertTrue(caps["audio_profile_negotiation"])
            self.assertEqual(caps["audio_profiles"], [EXPECTED])
            self.assertIs(caps["ready"], False)
            self.assertIs(caps["provider_ready"], False)
            self.assertIs(caps["translation"], False)
            self.assertEqual(caps["status"], "not_ready")
            self.assertEqual(self.provider.opens, [])
        self.run_async(exercise)

    def test_20_capability_and_ready_descriptor_copies_cannot_mutate_future_descriptors(self):
        async def exercise():
            first = await self.capabilities()
            first["audio_profiles"][0]["sample_rate"] = True
            first["audio_profiles"].append({"id": "untrusted"})
            second = await self.capabilities()
            self.assertEqual(second["audio_profiles"], [EXPECTED])
            wire, task, ready, context = await self.start(audio_profile=AUDIO_PROFILE_ID)
            ready["audio_profile"]["extra"] = "untrusted"
            self.assertEqual(audio_profile_descriptor(), EXPECTED)
            self.assertEqual(context.audio_profile, AUDIO_PROFILE_ID)
            self.assertEqual((await self.capabilities())["audio_profiles"], [EXPECTED])
            await self.end(wire, task)
        self.run_async(exercise)

    def test_21_profile_is_connection_only_cleared_on_disconnect_never_in_track_rows(self):
        async def exercise():
            wire, task, ready, context = await self.start(audio_profile=AUDIO_PROFILE_ID)
            self.no_pcm()
            self.assertNotIn("audio_profile", context.track)
            await self.end(wire, task)
            self.assertIsNone(context.audio_profile)
            self.assertTrue(context.disconnected)
            self.assertNotIn("tr", self.manager.connections)
        self.run_async(exercise)

    def test_22_renew_ack_does_not_renegotiate_profile_epoch_or_generation(self):
        async def exercise():
            wire, task, ready, context = await self.start(audio_profile=AUDIO_PROFILE_ID)
            self.store.execute("UPDATE tracks SET pending_token_hash=?,pending_token_expires=? WHERE id='tr'", (digest(NEW_TOKEN), time.time() + 300))
            await wire.text({"type": "reauthenticate", "token": NEW_TOKEN})
            ack = await wire.until("stream.reauthenticated")
            self.assertEqual(set(ack), {"type", "track_id", "expires_in"})
            self.assertEqual(context.audio_profile, AUDIO_PROFILE_ID)
            self.assertEqual((context.track["epoch"], context.generation), (3, 1))
            self.assertEqual(len([e for e in wire.events if e["type"] == "stream.ready"]), 1)
            await self.end(wire, task)
        self.run_async(exercise)

    def test_23_midconnection_profile_change_rejected_without_fallback_or_renegotiation(self):
        async def exercise():
            wire, task, ready, context = await self.start(audio_profile=AUDIO_PROFILE_ID)
            await wire.text({"type": "reauthenticate", "token": NEW_TOKEN, "audio_profile": "future-v2"})
            error = await wire.until("error")
            await task
            self.assertEqual(error["code"], "unknown_control")
            self.assertEqual(len([e for e in wire.events if e["type"] == "stream.ready"]), 1)
            self.assertEqual(ready["audio_profile"], EXPECTED)
            self.assertIsNone(context.audio_profile)
            self.no_pcm()
        self.run_async(exercise)

    def test_24_online_authorized_profile_does_not_override_auth_revocation_or_deliver_pcm(self):
        self.manager.settings = replace(self.manager.settings, inference_asr_mode="online")
        async def exercise():
            wire, task, ready, context = await self.start(audio_profile=AUDIO_PROFILE_ID)
            self.assertEqual(self.provider.opens, [("s", "tr", 3)])
            self.store.execute("DELETE FROM auth_tokens")
            await wire.inbox.put({"type": "websocket.receive", "bytes": b"not-admitted-fixture"})
            error = await wire.until("error")
            await task
            self.assertEqual(error["code"], "auth_revoked")
            self.assertTrue(context.superseded)
            self.assertIsNone(context.audio_profile)
            self.assertFalse(any(e["type"] == "audio.ack" for e in wire.events))
            self.no_pcm()
        self.run_async(exercise)


if __name__ == "__main__":
    unittest.main(verbosity=2)
