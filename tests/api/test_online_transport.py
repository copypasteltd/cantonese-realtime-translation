"""Private transport fixtures only: MockTransport/fake bytes, no sockets or models."""
import asyncio
from dataclasses import FrozenInstanceError
import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import httpx

from services.api.audio import Frame
from services.api.online_transport import ONLINE_MODEL_PROFILE, OnlineHandle, OnlineTransport, OnlineTransportError

KEY = "fixture-private-key"
LEASE = "L" * 43
SID, TID, EPOCH = "session_1", "track-1", 7


def settings(**changes):
    return SimpleNamespace(**{**dict(inference_enabled=True, inference_key=KEY,
                                     inference_url="http://127.0.0.1:18931",
                                     inference_timeout_seconds=60), **changes})


def opened(**changes):
    return {**dict(stream_id="stream_1", lease_token=LEASE, epoch=EPOCH,
                   sample_rate=16000, next_seq="0", accepted_pts_end="0",
                   idle_timeout_seconds=15, model_profile_version=ONLINE_MODEL_PROFILE), **changes}


def event(**changes):
    return {**dict(type="asr.partial", segment_id="segment_1", revision=1, source_revision=1,
                   start_ms=0, end_ms=10, source_text="fixture text", is_final=False,
                   model_profile_version=ONLINE_MODEL_PROFILE, session_id=SID, track_id=TID,
                   epoch=EPOCH), **changes}


def ack(*events, seq=1, pts=160, **changes):
    return {**dict(events=list(events), next_seq=str(seq), accepted_pts_end=str(pts), duplicate=False), **changes}


def frame(**changes):
    return Frame(**{**dict(epoch=EPOCH, seq=0, pts=0, sample_count=160, pcm=b"\x00\x00" * 160), **changes})


def response(value, status=200):
    return httpx.Response(status, content=json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode("utf-8"))


class BytesStream(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks, self.reads, self.closed = chunks, 0, False

    async def __aiter__(self):
        for chunk in self.chunks:
            self.reads += 1
            yield chunk

    async def aclose(self):
        self.closed = True


class Worker:
    def __init__(self, *, opening=None, audio=None, finish=None, delete=None):
        self.opening, self.audio, self.finish, self.delete = opening, audio, finish, delete
        self.calls = []

    async def __call__(self, request):
        self.calls.append(request)
        if request.method == "DELETE":
            value = self.delete
            default = {"cancelled": True}
        elif request.url.path == "/v1/asr-streams":
            value, default = self.opening, opened()
        elif request.url.path.endswith("/audio"):
            value, default = self.audio, ack()
        elif request.url.path.endswith("/finish"):
            value, default = self.finish, ack(seq=0, pts=0, ended=True)
        else:
            raise AssertionError("unexpected fixture path")
        if callable(value):
            return await value(request)
        return value if isinstance(value, httpx.Response) else response(default if value is None else value,
                         201 if request.url.path == "/v1/asr-streams" and request.method == "POST" else 200)

    def client(self, **changes):
        return OnlineTransport(settings(**changes), transport=httpx.MockTransport(self))

    @property
    def methods(self):
        return [r.method for r in self.calls]


class OnlineTransportTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        guard = patch.object(httpx.AsyncHTTPTransport, "handle_async_request", side_effect=AssertionError("no real HTTP in fixtures"))
        guard.start()
        self.addCleanup(guard.stop)

    async def error(self, awaitable, code):
        with self.assertRaises(OnlineTransportError) as caught:
            await awaitable
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(str(caught.exception), code)
        self.assertNotIn(KEY, repr(caught.exception))
        self.assertNotIn(LEASE, repr(caught.exception))

    async def test_constructor_is_pure_and_requires_explicit_enable_key_timeout(self):
        with patch("services.api.online_transport.httpx.AsyncClient", side_effect=AssertionError("constructor I/O")):
            for enabled in (False, None, 1, "true"):
                with self.subTest(enabled=enabled), self.assertRaisesRegex(OnlineTransportError, "inference_disabled"):
                    OnlineTransport(settings(inference_enabled=enabled))
            for changes in ({"inference_key": ""}, {"inference_key": "key\nheader"},
                            {"inference_key": " "}, {"inference_timeout_seconds": True},
                            {"inference_timeout_seconds": 0}, {"inference_timeout_seconds": float("nan")},
                            {"inference_timeout_seconds": float("inf")}):
                with self.subTest(changes=changes), self.assertRaisesRegex(OnlineTransportError, "invalid_settings"):
                    OnlineTransport(settings(**changes))
            value = OnlineTransport(settings())
            self.assertEqual(value._timeout, 30)
            self.assertNotIn(KEY, repr(value))
        self.assertEqual(OnlineTransportError("arbitrary secret").code, "transport_error")

    async def test_origin_validated_independently_without_path_query_or_userinfo(self):
        for origin in ("http://127.0.0.1:1", "https://localhost", "http://[::1]:18931"):
            with self.subTest(origin=origin):
                OnlineTransport(settings(inference_url=origin))
        for origin in ("http://example.test", "http://127.0.0.1.evil", "http://127.1",
                       "http://2130706433", "http://127.0.0.2", "ftp://localhost",
                       "http://localhost/", "http://localhost/v1", "http://localhost?",
                       "http://localhost?q=secret", "http://localhost#", "http://localhost#secret",
                       "http://@localhost", "http://user:secret@localhost", "http://localhost:",
                       "http://localhost:0", "http://localhost:65536", "http://localhost:bad",
                       "http://[::1", "http://localhost.", "http://LOCALHOST\\evil",
                       "http://localhost\n", " http://localhost", "http://localhost/%2e"):
            with self.subTest(origin=origin), self.assertRaisesRegex(OnlineTransportError, "invalid_settings"):
                OnlineTransport(settings(inference_url=origin))

    async def test_open_exact_request_public_fields_headers_and_private_repr(self):
        worker = Worker()
        original = httpx.AsyncClient
        with patch("services.api.online_transport.httpx.AsyncClient", wraps=original) as client:
            handle = await worker.client().open(SID, TID, EPOCH)
        options = client.call_args.kwargs
        self.assertIs(options["trust_env"], False)
        self.assertIs(options["follow_redirects"], False)
        self.assertEqual(options["timeout"], 30)
        self.assertIsInstance(handle, OnlineHandle)
        self.assertEqual((handle.session_id, handle.track_id, handle.epoch, handle.profile),
                         (SID, TID, EPOCH, ONLINE_MODEL_PROFILE))
        with self.assertRaises(FrozenInstanceError):
            handle.epoch = 8
        self.assertNotIn(LEASE, repr(handle))
        self.assertNotIn(KEY, repr(handle))
        request = worker.calls[0]
        self.assertEqual(json.loads(request.content), {"session_id": SID, "track_id": TID, "epoch": EPOCH})
        self.assertEqual(request.headers["x-inference-key"], KEY)
        self.assertNotIn("x-stream-lease", request.headers)
        self.assertFalse(request.url.query)
        self.assertEqual(request.extensions["timeout"], dict(connect=30, read=30, write=30, pool=30))
        await handle.cancel()

    async def test_invalid_scope_rejected_before_http(self):
        worker = Worker()
        for sid, tid, epoch in (("../x", TID, EPOCH), (SID, "x?lease", EPOCH),
                                ("", TID, EPOCH), ("x" * 129, TID, EPOCH),
                                (SID, TID, True), (SID, TID, -1), (SID, TID, 1 << 32),
                                (SID, TID, "7")):
            await self.error(worker.client().open(sid, tid, epoch), "invalid_scope")
        self.assertFalse(worker.calls)

    async def test_open_response_exact_fields_and_fixed_profile(self):
        cases = [opened(epoch=True), opened(epoch=8), opened(sample_rate=16000.0), opened(sample_rate=8000),
                 opened(next_seq=0), opened(next_seq="00"), opened(accepted_pts_end="1"),
                 opened(idle_timeout_seconds=True), opened(idle_timeout_seconds=0),
                 opened(idle_timeout_seconds=15.01), opened(model_profile_version="other"),
                 opened(cursor="secret"), {k: v for k, v in opened().items() if k != "epoch"}]
        for value in cases:
            with self.subTest(value=value):
                worker = Worker(opening=value)
                await self.error(worker.client().open(SID, TID, EPOCH), "invalid_response")
                self.assertEqual(worker.methods, ["POST", "DELETE"])

    async def test_hostile_stream_or_lease_cannot_become_url_or_header(self):
        for changes in ({"stream_id": "../escape"}, {"stream_id": "s?lease=secret"},
                        {"stream_id": "s/other"}, {"stream_id": "s#fragment"},
                        {"stream_id": "s%2Fother"}, {"lease_token": "x" * 42},
                        {"lease_token": "x" * 44}, {"lease_token": "x" * 42 + "/"},
                        {"lease_token": "x" * 42 + "\n"}):
            with self.subTest(changes=changes):
                worker = Worker(opening=opened(**changes))
                await self.error(worker.client().open(SID, TID, EPOCH), "invalid_response")
                self.assertEqual(worker.methods, ["POST"])

    async def test_strict_json_utf8_duplicates_nonfinite_and_nested_depth(self):
        valid = json.dumps(opened()).encode()
        bad = [b"\xff", b"\xef\xbb\xbf" + valid, valid + b"junk",
               valid[:-1] + b',"epoch":7}',
               valid.replace(b'"idle_timeout_seconds": 15', b'"idle_timeout_seconds": NaN'),
               valid.replace(b'"idle_timeout_seconds": 15', b'"idle_timeout_seconds": Infinity'),
               valid.replace(b'"idle_timeout_seconds": 15', b'"idle_timeout_seconds": 1e9999'),
               b"[" * 2000 + b"0" + b"]" * 2000]
        for value in bad:
            with self.subTest(value=value[:50]):
                worker = Worker(opening=httpx.Response(201, content=value))
                await self.error(worker.client().open(SID, TID, EPOCH), "invalid_response")
                self.assertEqual(worker.methods, ["POST"])
        duplicate = json.dumps(ack(event())).replace('"revision": 1', '"revision": 1, "revision": 1').encode()
        worker = Worker(audio=httpx.Response(200, content=duplicate))
        handle = await worker.client().open(SID, TID, EPOCH)
        await self.error(handle.feed(frame()), "invalid_response")
        self.assertEqual(worker.methods, ["POST", "POST", "DELETE"])

    async def test_feed_rebuilds_canonical_frame_and_copies_scoped_ack(self):
        async def audio(request):
            values = struct.unpack("!4sBBHIQQIII", request.content[:40])
            seq, pts, count = values[5:8]
            # Deliberately reuse a segment revision across calls; no history ledger here.
            return response(ack(event(), seq=seq + 1, pts=pts + count, duplicate=seq == 1))
        worker = Worker(audio=audio)
        handle = await worker.client().open(SID, TID, EPOCH)
        first = await handle.feed(frame())
        first["events"][0]["source_text"] = "caller mutation"
        second = await handle.feed(frame(seq=1, pts=160))
        self.assertEqual(second["events"][0]["source_text"], "fixture text")
        self.assertIs(second["duplicate"], True)
        request = worker.calls[1]
        self.assertEqual(request.content, struct.pack("!4sBBHIQQIII", b"CAV1", 1, 0, 40, EPOCH, 0, 0, 160, 320, 0) + frame().pcm)
        self.assertEqual(request.headers["content-type"], "application/octet-stream")
        self.assertEqual(request.headers["x-stream-lease"], LEASE)
        self.assertEqual(request.headers["x-inference-key"], KEY)
        self.assertNotIn(LEASE, str(request.url))
        self.assertNotIn(KEY, str(request.url))
        self.assertFalse(request.url.query)
        await handle.cancel()

    async def test_invalid_frames_rejected_locally_without_poisoning_or_http(self):
        worker = Worker()
        handle = await worker.client().open(SID, TID, EPOCH)
        invalid = [frame(epoch=8), frame(epoch=True), frame(seq=True), frame(seq=1), frame(seq=-1),
                   frame(seq=(1 << 64) - 1), frame(pts=1), frame(pts=True), frame(pts=-1),
                   frame(sample_count=0), frame(sample_count=3201), frame(sample_count=True),
                   frame(pcm=b"short"), frame(pcm=bytearray(320)), object()]
        for value in invalid:
            await self.error(handle.feed(value), "invalid_frame")
        self.assertEqual(worker.methods, ["POST"])
        await handle.feed(frame())
        await self.error(handle.feed(frame()), "invalid_frame")
        self.assertEqual(worker.methods, ["POST", "POST"])
        await handle.cancel()

    async def test_hostile_ack_counters_keys_or_types_retire_and_delete(self):
        values = [ack(next_seq="2"), ack(next_seq=1), ack(next_seq="01"), ack(accepted_pts_end="159"),
                  ack(accepted_pts_end=160), ack(duplicate=0), ack(duplicate="false"), ack(cursor="x"),
                  ack(translated_text="x"), ack(secret="x"), ack(ended=True), ack(events={}),
                  ack(*[event()] * 5), {k: v for k, v in ack().items() if k != "duplicate"}]
        for value in values:
            with self.subTest(value=value):
                worker = Worker(audio=value)
                handle = await worker.client().open(SID, TID, EPOCH)
                await self.error(handle.feed(frame()), "invalid_response")
                self.assertEqual((handle._state.next_seq, handle._state.pts_end), (0, 0))
                await self.error(handle.feed(frame()), "terminal")
                await self.error(handle.finish(), "terminal")
                await handle.cancel()
                self.assertEqual(worker.methods, ["POST", "POST", "DELETE"])

    async def test_entire_event_list_strict_scope_shape_times_text_and_revision(self):
        changes = [{"session_id": "other"}, {"track_id": "other"}, {"epoch": True}, {"epoch": 8},
                   {"model_profile_version": "other"}, {"cursor": "x"}, {"translated_text": "x"},
                   {"lease_token": LEASE}, {"type": "other"}, {"is_final": 0}, {"is_final": True},
                   {"segment_id": "../bad"}, {"segment_id": "x" * 129}, {"revision": True},
                   {"revision": 0, "source_revision": 0}, {"revision": 1 << 53, "source_revision": 1 << 53},
                   {"source_revision": 2}, {"source_revision": True}, {"start_ms": -1},
                   {"start_ms": True}, {"start_ms": 11}, {"end_ms": 11}, {"end_ms": 10.0},
                   {"source_text": " "}, {"source_text": "x" * 2001}, {"source_text": "x\n"},
                   {"source_text": "x\x85"}, {"source_text": "x\ud800"}, {"source_text": "x\u200b"}]
        for change in changes:
            with self.subTest(change=change):
                # Validate the whole list, not only its first valid event.
                worker = Worker(audio=ack(event(), event(**change)))
                handle = await worker.client().open(SID, TID, EPOCH)
                await self.error(handle.feed(frame()), "invalid_response")
                self.assertEqual(worker.methods, ["POST", "POST", "DELETE"])
        worker = Worker(audio=ack(event(revision=(1 << 53) - 2, source_revision=(1 << 53) - 2)))
        handle = await worker.client().open(SID, TID, EPOCH)
        await handle.feed(frame())
        await handle.cancel()

    async def test_finish_exact_cached_copy_only_once_then_cancel_tombstone(self):
        final = event(type="asr.final", is_final=True, revision=2, source_revision=2)
        worker = Worker(finish=ack(final, ended=True))
        handle = await worker.client().open(SID, TID, EPOCH)
        await handle.feed(frame())
        result = await handle.finish()
        result["events"][0]["source_text"] = "changed"
        again = await handle.finish()
        self.assertEqual(again["events"][0]["source_text"], "fixture text")
        self.assertIsNot(result, again)
        self.assertEqual(worker.methods, ["POST", "POST", "POST"])
        self.assertEqual(json.loads(worker.calls[2].content), {})
        self.assertEqual(worker.calls[2].url.path, "/v1/asr-streams/stream_1/finish")
        await self.error(handle.feed(frame(seq=1, pts=160)), "terminal")
        await handle.cancel()
        await handle.cancel()
        self.assertEqual(worker.methods, ["POST", "POST", "POST", "DELETE"])
        self.assertEqual(worker.calls[-1].content, b"")
        await self.error(handle.finish(), "cancelled")

    async def test_finish_rejects_nonfinal_events_and_changed_counters(self):
        for value in (ack(event(), ended=True), ack(ended=1), ack(ended=False), ack(),
                      ack(seq=2, ended=True), ack(pts=161, ended=True)):
            worker = Worker(finish=value)
            handle = await worker.client().open(SID, TID, EPOCH)
            await handle.feed(frame())
            await self.error(handle.finish(), "invalid_response")
            self.assertEqual(worker.methods, ["POST", "POST", "POST", "DELETE"])

    async def test_redirect_error_and_transport_exceptions_never_follow_echo_or_retry(self):
        for status in (301, 302, 307, 308, 401, 404, 409, 429, 500):
            stream = BytesStream([b"secret body " + LEASE.encode()])
            worker = Worker(audio=httpx.Response(status, headers={"location": "http://example.test/steal"}, stream=stream))
            handle = await worker.client().open(SID, TID, EPOCH)
            await self.error(handle.feed(frame()), "transport_error")
            self.assertEqual(stream.reads, 0)
            self.assertTrue(stream.closed)
            self.assertEqual(worker.methods, ["POST", "POST", "DELETE"])
        async def broken(_request):
            raise httpx.ConnectError("secret " + KEY + LEASE)
        worker = Worker(audio=broken)
        handle = await worker.client().open(SID, TID, EPOCH)
        await self.error(handle.feed(frame()), "transport_error")
        self.assertEqual(worker.methods, ["POST", "POST", "DELETE"])

    async def test_streamed_byte_limit_stops_at_first_excess_without_full_read(self):
        for chunks, reads in (([b" " * 65537, b"never"], 1),
                              ([b" " * 32768, b" " * 32768, b"x", b"never"], 3)):
            stream = BytesStream(chunks)
            worker = Worker(audio=httpx.Response(200, stream=stream))
            handle = await worker.client().open(SID, TID, EPOCH)
            await self.error(handle.feed(frame()), "invalid_response")
            self.assertEqual(stream.reads, reads)
            self.assertTrue(stream.closed)
            self.assertEqual(worker.methods, ["POST", "POST", "DELETE"])
        body = json.dumps(ack()).encode()
        body += b" " * (65536 - len(body))
        stream = BytesStream([body[:30000], body[30000:]])
        worker = Worker(audio=httpx.Response(200, stream=stream))
        handle = await worker.client().open(SID, TID, EPOCH)
        self.assertEqual((await handle.feed(frame()))["accepted_pts_end"], "160")
        await handle.cancel()

    async def test_compressed_response_rejected_without_decompressing_or_reading(self):
        stream = BytesStream([b"not read compressed data"])
        worker = Worker(audio=httpx.Response(200, headers={"content-encoding": "gzip"}, stream=stream))
        handle = await worker.client().open(SID, TID, EPOCH)
        await self.error(handle.feed(frame()), "invalid_response")
        self.assertEqual(stream.reads, 0)
        self.assertTrue(stream.closed)

    async def test_whole_response_deadline_httpx_timeout_and_bounded_delete(self):
        class StalledStream(BytesStream):
            async def __aiter__(self):
                yield b"{"
                await asyncio.Event().wait()
        stream = StalledStream([])
        worker = Worker(audio=httpx.Response(200, stream=stream))
        handle = await worker.client(inference_timeout_seconds=0.02).open(SID, TID, EPOCH)
        await self.error(asyncio.wait_for(handle.feed(frame()), 0.5), "timeout")
        self.assertTrue(stream.closed)
        self.assertEqual(worker.methods, ["POST", "POST", "DELETE"])
        self.assertEqual(worker.calls[-1].extensions["timeout"], dict(connect=2, read=2, write=2, pool=2))
        async def timeout(_request):
            raise httpx.ReadTimeout(KEY + LEASE)
        worker = Worker(audio=timeout)
        handle = await worker.client().open(SID, TID, EPOCH)
        await self.error(handle.feed(frame()), "timeout")
        # Use a scaled timeout only for the fixture; assert production asks for 2s.
        worker = Worker(delete=lambda request: asyncio.Event().wait())
        handle = await worker.client().open(SID, TID, EPOCH)
        original, budgets = asyncio.timeout, []
        def short_timeout(seconds):
            budgets.append(seconds)
            return original(0.02 if seconds == 2.0 else seconds)
        with patch("services.api.online_transport.asyncio.timeout", side_effect=short_timeout):
            await asyncio.wait_for(handle.cancel(), 0.5)
        self.assertIn(2.0, budgets)
        self.assertEqual(worker.methods, ["POST", "DELETE"])

    async def test_busy_rejects_feed_finish_without_queue_then_cancel_suppresses_late_ack(self):
        for kind in ("feed", "finish"):
            entered, release = asyncio.Event(), asyncio.Event()
            async def gated(_request):
                entered.set()
                await release.wait()
                return response(ack() if kind == "feed" else ack(seq=0, pts=0, ended=True))
            worker = Worker(audio=gated, finish=gated)
            handle = await worker.client().open(SID, TID, EPOCH)
            task = asyncio.create_task(handle.feed(frame()) if kind == "feed" else handle.finish())
            try:
                await asyncio.wait_for(entered.wait(), 0.5)
                await self.error(handle.feed(frame()), "busy")
                await self.error(handle.finish(), "busy")
                self.assertEqual(worker.methods, ["POST", "POST"])
                await handle.cancel()
                release.set()
                await self.error(task, "cancelled")
                self.assertEqual((handle._state.next_seq, handle._state.pts_end), (0, 0))
                self.assertIsNone(handle._state.finished)
                self.assertEqual(worker.methods, ["POST", "POST", "DELETE"])
            finally:
                release.set()
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

    async def test_task_cancellation_awaits_known_lease_delete_without_background_work(self):
        entered, delete_entered, delete_release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        async def audio(_request):
            entered.set()
            await asyncio.Event().wait()
        async def delete(_request):
            delete_entered.set()
            await delete_release.wait()
            return response({"cancelled": True})
        worker = Worker(audio=audio, delete=delete)
        handle = await worker.client().open(SID, TID, EPOCH)
        task = asyncio.create_task(handle.feed(frame()))
        try:
            await asyncio.wait_for(entered.wait(), 0.5)
            task.cancel()
            await asyncio.wait_for(delete_entered.wait(), 0.5)
            self.assertFalse(task.done())
            delete_release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
            await handle.cancel()
            self.assertEqual(worker.methods, ["POST", "POST", "DELETE"])
            self.assertEqual((handle._state.next_seq, handle._state.pts_end), (0, 0))
        finally:
            delete_release.set()
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def test_open_cancellation_cleans_received_lease_but_cannot_recover_unknown_lease(self):
        class ClosingStream(BytesStream):
            def __init__(self):
                super().__init__([json.dumps(opened()).encode()])
                self.closing = asyncio.Event()
            async def aclose(self):
                self.closed = True
                self.closing.set()
                await asyncio.Event().wait()
        stream = ClosingStream()
        worker = Worker(opening=httpx.Response(201, stream=stream))
        task = asyncio.create_task(worker.client().open(SID, TID, EPOCH))
        await asyncio.wait_for(stream.closing.wait(), 0.5)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(worker.methods, ["POST", "DELETE"])
        self.assertEqual(worker.calls[-1].headers["x-stream-lease"], LEASE)
        entered = asyncio.Event()
        async def unknown(_request):
            entered.set()
            await asyncio.Event().wait()
        worker = Worker(opening=unknown)
        task = asyncio.create_task(worker.client().open(SID, TID, EPOCH))
        await asyncio.wait_for(entered.wait(), 0.5)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(worker.methods, ["POST"])


if __name__ == "__main__":
    unittest.main()
