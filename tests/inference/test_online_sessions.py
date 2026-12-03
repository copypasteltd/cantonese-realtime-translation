"""Actual BoundedThread + fake native objects only: no SDK, models, or services."""
from __future__ import annotations

import asyncio
import copy
import hashlib
import random
import struct
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

WORKER = Path(__file__).resolve().parents[2] / "services" / "inference-worker"
if str(WORKER) not in sys.path:
    sys.path.insert(0, str(WORKER))

from inference_worker.config import MODEL_PROFILE
from inference_worker.online_sessions import OnlineSessionError, OnlineSessionManager
from inference_worker.runtime import BoundedThread, WorkerBusy

PROFILE = "fixture-online-profile"
HEADER = struct.Struct("!4sBBHIQQIII")
DEFAULT = object()


def frame(*, epoch=7, seq=0, pts=0, count=320, pcm=None, **changes):
    fields = dict(magic=b"CAV1", version=1, flags=0, size=40, epoch=epoch,
                  seq=seq, pts=pts, count=count, length=count * 2, reserved=0)
    fields.update(changes)
    return HEADER.pack(*fields.values()) + (bytes(count * 2) if pcm is None else pcm)


def event(*, final=False, pts=320, profile=PROFILE, **changes):
    value = dict(type="asr.final" if final else "asr.partial", segment_id="fixture_segment_1",
                 revision=2 if final else 1, source_revision=2 if final else 1,
                 start_ms=0, end_ms=pts * 1000 // 16000, source_text="fixture speech",
                 is_final=final, model_profile_version=profile)
    value.update(changes)
    return value


class Gate:
    def __init__(self):
        self.entered = threading.Event()
        self.release = threading.Event()
        self.done = threading.Event()

    def wait(self):
        self.entered.set()
        if not self.release.wait(3):
            raise AssertionError("fixture gate not released")


class FakeNative:
    def __init__(self, provider):
        self.provider = provider
        self.pts = 0
        self.feeds = []
        self.finishes = 0
        self.closes = 0
        self.closed = threading.Event()
        self.active = False
        self.close_races = []
        self.feed_gate = None
        self.finish_gate = None
        self.feed_result = DEFAULT
        self.finish_result = DEFAULT
        self.feed_error = None
        self.finish_error = None

    def feed(self, pcm, pts):
        self.active = True
        try:
            self.feeds.append((pcm, pts))
            if self.feed_gate:
                self.feed_gate.wait()
            if self.feed_error:
                raise self.feed_error
            self.pts = pts + len(pcm) // 2
            return ([event(pts=self.pts, profile=self.provider.profile)]
                    if self.feed_result is DEFAULT else copy.deepcopy(self.feed_result))
        finally:
            self.active = False
            if self.feed_gate:
                self.feed_gate.done.set()

    def finish(self):
        self.active = True
        try:
            self.finishes += 1
            if self.finish_gate:
                self.finish_gate.wait()
            if self.finish_error:
                raise self.finish_error
            if self.finish_result is not DEFAULT:
                return copy.deepcopy(self.finish_result)
            return [event(final=True, pts=self.pts, profile=self.provider.profile)] if self.pts else []
        finally:
            self.active = False
            if self.finish_gate:
                self.finish_gate.done.set()

    def close(self):
        self.close_races.append(self.active)
        self.closes += 1
        self.closed.set()


class FakeProvider:
    def __init__(self):
        self.profile = PROFILE
        self.streams = []
        self.create_gate = None
        self.create_error = None

    def create_stream(self):
        try:
            if self.create_gate:
                self.create_gate.wait()
            if self.create_error:
                raise self.create_error
            native = FakeNative(self)
            self.streams.append(native)
            return native
        finally:
            if self.create_gate:
                self.create_gate.done.set()


class OnlineSessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.provider = FakeProvider()
        self.worker = BoundedThread()
        self.runtime = SimpleNamespace(online_asr_ready=True, asr_worker=self.worker,
                                       asr=self.provider, asr_profile=PROFILE)
        self.manager = OnlineSessionManager(self.runtime)
        self.gates = []
        self.tasks = []

    async def asyncTearDown(self):
        for gate in self.gates:
            gate.release.set()
        self.manager.close()
        if self.tasks:
            await asyncio.gather(*self.tasks, return_exceptions=True)
        deadline = time.monotonic() + 3
        while self.worker.busy and time.monotonic() < deadline:
            await asyncio.sleep(0.001)
        self.assertFalse(self.worker.busy, "fixture worker must be drained")
        self.worker.close()
        self.assertTrue(all(not any(s.close_races) for s in self.provider.streams))

    def gate(self):
        value = Gate()
        self.gates.append(value)
        return value

    def spawn(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.tasks.append(task)
        return task

    async def entered(self, gate):
        self.assertTrue(await asyncio.to_thread(gate.entered.wait, 2))

    async def drained(self):
        deadline = time.monotonic() + 2
        while self.worker.busy and time.monotonic() < deadline:
            await asyncio.sleep(0.001)
        self.assertFalse(self.worker.busy)

    async def error(self, awaitable, status, code):
        with self.assertRaises(OnlineSessionError) as caught:
            await awaitable
        self.assertEqual((caught.exception.status, caught.exception.code), (status, code))
        self.assertEqual(str(caught.exception), code)

    async def open(self, session="Session_Exact", track="Track-Exact", epoch=7):
        return await self.manager.open(session, track, epoch)

    async def accept(self, lease, data=None):
        return await self.manager.accept(lease["stream_id"], lease["lease_token"], frame() if data is None else data)

    async def finish(self, lease):
        return await self.manager.finish(lease["stream_id"], lease["lease_token"])

    async def test_open_exact_scope_private_lease_dynamic_profile_and_sanitized_stats(self):
        lease = await self.open()
        self.assertEqual(set(lease), {"stream_id", "lease_token", "epoch", "sample_rate", "next_seq",
                                     "accepted_pts_end", "idle_timeout_seconds", "model_profile_version"})
        self.assertRegex(lease["lease_token"], r"^[A-Za-z0-9_-]{43}$")
        self.assertEqual((lease["sample_rate"], lease["next_seq"], lease["accepted_pts_end"]), (16000, "0", "0"))
        context = self.manager._contexts[lease["stream_id"]]
        self.assertEqual(context.lease_hash, hashlib.sha256(lease["lease_token"].encode()).digest())
        self.assertNotIn(lease["lease_token"], repr(vars(context)))
        ack = await self.accept(lease)
        self.assertEqual((ack["events"][0]["session_id"], ack["events"][0]["track_id"]),
                         ("Session_Exact", "Track-Exact"))
        self.assertFalse(ack["events"][0]["is_final"])
        self.assertEqual(ack["events"][0]["epoch"], 7)
        self.assertEqual(ack["events"][0]["model_profile_version"], PROFILE)
        counts = self.manager.stats()
        self.assertEqual(counts, dict(active=1, ended=0, quarantined=0, inflight=0, total=1, max_streams=8))
        self.assertTrue(all(type(value) is int for value in counts.values()))

    async def test_canonical_ids_epoch_and_constructor_bounds(self):
        invalid = (None, 7, True, "", "x" * 129, " leading", "trailing ", "a/b", "a.b", "a:b",
                   "全角", "Ａ", "a\n", "a\x00", "a\\b")
        for bad in invalid:
            for session, track in ((bad, "track"), ("session", bad)):
                await self.error(self.manager.open(session, track, 7), 422, "invalid_identifiers")
        for epoch in (True, False, -1, 1 << 32, 7.0, "7", None):
            await self.error(self.manager.open("s", "t", epoch), 422, "invalid_epoch")
        for options in ({"max_streams": True}, {"max_streams": 9}, {"max_streams": 0},
                        {"idle_seconds": float("nan")}, {"idle_seconds": 16}, {"idle_seconds": 0},
                        {"max_audio_seconds": 7201}, {"operation_timeout": float("inf")},
                        {"operation_timeout": True}, {"operation_timeout": 31}):
            with self.assertRaises(ValueError):
                OnlineSessionManager(self.runtime, **options)
        await self.open("x" * 128, "_", 0xffffffff)
        self.assertEqual(len(self.provider.streams), 1)

    async def test_pairs_unique_no_replacement_and_eight_context_cap(self):
        first = await self.open()
        await self.error(self.open(epoch=8), 409, "stream_exists")
        self.assertFalse(self.provider.streams[0].closed.is_set())
        for i in range(7):
            await self.open("session_" + str(i), "track_" + str(i))
        self.assertEqual(self.manager.stats()["total"], 8)
        await self.error(self.open("ninth", "track"), 429, "stream_capacity")
        await self.finish(first)
        self.assertEqual(self.manager.stats()["ended"], 1)
        await self.error(self.open("ninth", "track"), 429, "stream_capacity")
        await self.error(self.open(), 409, "stream_exists")
        await self.manager.cancel(first["stream_id"], first["lease_token"])
        await self.open("ninth", "track")

    async def test_bad_lease_and_cross_stream_are_generic_and_never_decode(self):
        a, b = await self.open(), await self.open("other", "track")
        bad_leases = (None, 3, True, "", "x" * 43, "x" * 44, "全" * 43, b["lease_token"])
        for token in bad_leases:
            for method in (self.manager.finish, self.manager.cancel):
                await self.error(method(a["stream_id"], token), 404, "stream_not_found")
            await self.error(self.manager.accept(a["stream_id"], token, frame()), 404, "stream_not_found")
        for identifier in (None, [], "", "missing", "bad/stream", "全角"):
            await self.error(self.manager.accept(identifier, a["lease_token"], frame()), 404, "stream_not_found")
        self.assertTrue(all(not stream.feeds and not stream.finishes for stream in self.provider.streams))

    async def test_last_ack_only_exact_fingerprint_and_deep_copy_without_decode(self):
        lease = await self.open()
        ack = await self.accept(lease)
        ack["events"][0]["source_text"] = "caller mutation"
        replay = await self.accept(lease)
        self.assertTrue(replay["duplicate"])
        self.assertEqual(replay["events"][0]["source_text"], "fixture speech")
        replay["events"].clear()
        self.assertEqual(len((await self.accept(lease))["events"]), 1)
        for changed in (frame(pcm=b"\x01\x00" * 320), frame(count=321), frame(pts=1)):
            await self.error(self.accept(lease, changed), 409, "replay_conflict")
        await self.accept(lease, frame(seq=1, pts=320))
        await self.error(self.accept(lease), 409, "sequence_gap")
        self.assertEqual(len(self.provider.streams[0].feeds), 2)

    async def test_sequence_epoch_pts_and_invalid_frame_never_advance(self):
        lease = await self.open()
        for value, code in ((frame(epoch=8), "epoch_mismatch"), (frame(seq=1), "sequence_gap"),
                            (frame(pts=1), "pts_gap"), (frame(pts=(1 << 64) - 1), "invalid_frame"),
                            (frame(seq=(1 << 64) - 1), "invalid_frame")):
            await self.error(self.accept(lease, value), 400 if code == "invalid_frame" else 409, code)
        invalid = [b"", frame()[:39], frame()[:-1], frame() + b"x", bytearray(frame()), memoryview(frame()),
                   frame(magic=b"WAVE"), frame(version=2), frame(flags=1), frame(size=41), frame(reserved=1),
                   frame(count=0), frame(count=3201), frame(length=1), frame(count=1, pcm=b"x")]
        for value in invalid:
            await self.error(self.accept(lease, value), 400, "invalid_frame")
        self.assertFalse(self.provider.streams[0].feeds)
        ack = await self.accept(lease)
        self.assertEqual((ack["next_seq"], ack["accepted_pts_end"]), ("1", "320"))

    async def test_generated_legal_frames_preserve_sample_timeline_and_replay_invariant(self):
        # Seeded stdlib generation avoids adding a new PBT dependency.
        rng, pts = random.Random(4711), 0
        lease = await self.open()
        for seq in range(40):
            count = rng.randint(1, 3200)
            pcm = rng.randbytes(count * 2)
            data = frame(seq=seq, pts=pts, count=count, pcm=pcm)
            ack = await self.accept(lease, data)
            pts += count
            self.assertEqual((ack["next_seq"], ack["accepted_pts_end"]), (str(seq + 1), str(pts)))
            replay = await self.accept(lease, data)
            self.assertEqual(replay, {**ack, "duplicate": True})
            self.assertEqual(len(self.provider.streams[0].feeds), seq + 1)
        self.assertEqual(sum(len(pcm) // 2 for pcm, _ in self.provider.streams[0].feeds), pts)

    async def test_busy_context_and_global_single_asr_slot_reject_without_queue(self):
        a, b = await self.open(), await self.open("second", "track")
        native, gate = self.provider.streams[0], self.gate()
        native.feed_gate = gate
        pending = self.spawn(self.accept(a))
        await self.entered(gate)
        await self.error(self.accept(a), 429, "stream_busy")
        await self.error(self.finish(a), 429, "stream_busy")
        await self.error(self.accept(b), 429, "worker_busy")
        await self.error(self.open("third", "track"), 429, "worker_busy")
        self.assertFalse(self.provider.streams[1].feeds)
        self.assertEqual(self.manager.stats()["inflight"], 1)
        context = self.manager._contexts[a["stream_id"]]
        self.assertEqual((context.next_seq, context.pts_end), (0, 0))
        gate.release.set()
        self.assertEqual((await pending)["next_seq"], "1")
        await self.accept(b)

    async def test_feed_timeout_quarantines_until_real_completion_and_late_close(self):
        self.manager = OnlineSessionManager(self.runtime, max_streams=1)
        lease = await self.open()
        self.manager.operation_timeout = 0.05
        context = self.manager._contexts[lease["stream_id"]]
        native, gate = self.provider.streams[0], self.gate()
        native.feed_gate = gate
        pending = self.spawn(self.accept(lease))
        await self.entered(gate)
        await self.error(pending, 504, "inference_timeout")
        self.assertEqual((context.next_seq, context.pts_end, context.last_ack), (0, 0, None))
        self.assertTrue(self.worker.busy)
        self.assertFalse(native.closed.is_set())
        self.assertEqual(self.manager.stats()["quarantined"], 1)
        await self.error(self.open("other", "track"), 429, "stream_capacity")
        await self.error(self.open(), 409, "stream_exists")
        await self.error(self.accept(lease), 404, "stream_not_found")
        gate.release.set()
        await self.drained()
        self.assertTrue(native.closed.is_set())
        self.assertEqual(native.closes, 1)
        self.assertEqual(self.manager.stats()["total"], 0)
        self.manager.operation_timeout = 30
        await self.open("other", "track")

    async def test_create_timeout_late_native_is_closed_and_retains_capacity(self):
        self.manager = OnlineSessionManager(self.runtime, max_streams=1, operation_timeout=0.03)
        gate = self.provider.create_gate = self.gate()
        pending = self.spawn(self.open())
        await self.entered(gate)
        await self.error(pending, 504, "inference_timeout")
        self.assertFalse(self.provider.streams)
        self.assertEqual(self.manager.stats()["quarantined"], 1)
        await self.error(self.open("other", "track"), 429, "stream_capacity")
        gate.release.set()
        await self.drained()
        self.assertEqual(len(self.provider.streams), 1)
        self.assertTrue(self.provider.streams[0].closed.is_set())
        self.assertEqual(self.manager.stats()["total"], 0)

    async def test_cancel_inflight_discards_output_and_defers_native_close(self):
        lease = await self.open()
        context = self.manager._contexts[lease["stream_id"]]
        native, gate = self.provider.streams[0], self.gate()
        native.feed_gate = gate
        pending = self.spawn(self.accept(lease))
        await self.entered(gate)
        self.assertEqual(await self.manager.cancel(lease["stream_id"], lease["lease_token"]), {"cancelled": True})
        self.assertFalse(native.closed.is_set())
        self.assertEqual(self.manager.stats()["quarantined"], 1)
        gate.release.set()
        await self.error(pending, 404, "stream_not_found")
        self.assertTrue(native.closed.is_set())
        self.assertEqual((context.next_seq, context.pts_end, context.last_ack), (0, 0, None))
        self.assertEqual(self.manager.stats()["total"], 0)

    async def test_cancel_waiter_during_feed_or_create_never_leaks_late_native(self):
        lease = await self.open()
        native, gate = self.provider.streams[0], self.gate()
        native.feed_gate = gate
        pending = self.spawn(self.accept(lease))
        await self.entered(gate)
        pending.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await pending
        self.assertEqual(self.manager.stats()["quarantined"], 1)
        self.assertFalse(native.closed.is_set())
        gate.release.set()
        await self.drained()
        self.assertTrue(native.closed.is_set())
        gate = self.provider.create_gate = self.gate()
        pending = self.spawn(self.open("create", "track"))
        await self.entered(gate)
        pending.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await pending
        self.assertEqual(self.manager.stats()["quarantined"], 1)
        gate.release.set()
        await self.drained()
        self.assertTrue(self.provider.streams[-1].closed.is_set())
        self.assertEqual(self.manager.stats()["total"], 0)

    async def test_close_sync_cancels_inflight_and_create_without_native_race(self):
        lease = await self.open()
        native, gate = self.provider.streams[0], self.gate()
        native.feed_gate = gate
        pending = self.spawn(self.accept(lease))
        await self.entered(gate)
        self.assertIsNone(self.manager.close())
        self.assertFalse(native.closed.is_set())
        gate.release.set()
        await self.error(pending, 503, "not_ready")
        self.assertTrue(native.closed.is_set())
        self.manager = OnlineSessionManager(self.runtime)
        gate = self.provider.create_gate = self.gate()
        pending = self.spawn(self.open("new", "track"))
        await self.entered(gate)
        self.manager.close()
        gate.release.set()
        await self.error(pending, 503, "not_ready")
        self.assertTrue(self.provider.streams[-1].closed.is_set())
        self.assertEqual(self.manager.stats()["total"], 0)

    async def test_expiry_checked_by_every_entry_and_stats_without_timer(self):
        for entry in ("open", "accept", "finish", "reap", "stats"):
            lease = await self.open("expiry_" + entry, "track")
            native = self.provider.streams[-1]
            context = self.manager._contexts[lease["stream_id"]]
            context.touched -= 16
            if entry == "open":
                await self.open("expiry_" + entry, "track")
            elif entry in ("accept", "finish"):
                await self.error(getattr(self, entry)(lease), 404, "stream_not_found")
            elif entry == "reap":
                await self.manager.reap()
            else:
                self.manager.stats()
            self.assertTrue(native.closed.is_set(), entry)
        self.assertFalse(hasattr(self.manager, "reaper"))

    async def test_idle_expiry_during_work_quarantines_without_freeing_native(self):
        lease = await self.open()
        context = self.manager._contexts[lease["stream_id"]]
        native, gate = self.provider.streams[0], self.gate()
        native.feed_gate = gate
        pending = self.spawn(self.accept(lease))
        await self.entered(gate)
        context.touched -= 16
        await self.manager.reap()
        self.assertFalse(native.closed.is_set())
        self.assertEqual(self.manager.stats()["quarantined"], 1)
        gate.release.set()
        await self.error(pending, 404, "stream_not_found")
        self.assertEqual((context.next_seq, context.pts_end), (0, 0))
        self.assertTrue(native.closed.is_set())

    async def test_wall_and_audio_budget_and_replay_does_not_extend_wall(self):
        lease = await self.open()
        await self.accept(lease)
        context = self.manager._contexts[lease["stream_id"]]
        context.created -= 7201
        await self.error(self.accept(lease), 404, "stream_not_found")
        self.assertTrue(self.provider.streams[0].closed.is_set())
        self.manager.close()
        self.manager = OnlineSessionManager(self.runtime, max_audio_seconds=2)
        lease = await self.open("audio", "track")
        for seq in range(10):
            await self.accept(lease, frame(seq=seq, pts=seq * 3200, count=3200))
        await self.error(self.accept(lease, frame(seq=10, pts=32000, count=1)), 409, "audio_limit")
        self.assertEqual(self.manager.stats()["total"], 0)

    async def test_finish_once_repeat_copy_no_synthetic_final_and_native_released(self):
        lease = await self.open()
        await self.accept(lease)
        native = self.provider.streams[0]
        ack = await self.finish(lease)
        self.assertTrue(ack["ended"])
        self.assertTrue(ack["events"][0]["is_final"])
        self.assertEqual(native.finishes, 1)
        self.assertEqual(native.closes, 1)
        ack["events"].clear()
        self.assertEqual(len((await self.finish(lease))["events"]), 1)
        self.assertEqual(native.finishes, 1)
        await self.error(self.accept(lease), 409, "stream_ended")
        context = self.manager._contexts[lease["stream_id"]]
        context.touched -= 16
        await self.error(self.finish(lease), 404, "stream_not_found")
        empty = await self.open("empty", "track")
        self.assertEqual((await self.finish(empty))["events"], [])

    async def test_finish_timeout_and_cancel_are_terminal_no_late_final(self):
        lease = await self.open()
        await self.accept(lease)
        self.manager.operation_timeout = 0.05
        native, gate = self.provider.streams[0], self.gate()
        native.finish_gate = gate
        pending = self.spawn(self.finish(lease))
        await self.entered(gate)
        await self.error(pending, 504, "inference_timeout")
        self.assertFalse(native.closed.is_set())
        await self.error(self.finish(lease), 404, "stream_not_found")
        gate.release.set()
        await self.drained()
        self.assertEqual(native.finishes, 1)
        self.assertTrue(native.closed.is_set())
        self.assertEqual(self.manager.stats()["total"], 0)

    async def test_result_validation_rejects_mixed_and_untrusted_fields(self):
        bad = [None, {}, (), [event()] * 5, [None], [event(type="warning")],
               [event(is_final=True)], [event(is_final=0)], [event(source_text="")],
               [event(source_text="x" * 2001)], [event(source_text="line\nfeed")],
               [event(source_text="bad\u202e")], [event(source_text="bad\ud800")],
               [event(segment_id="../escape")], [event(segment_id="全角")], [event(revision=True)],
               [event(source_revision=8)], [event(start_ms=-1)], [event(start_ms=True)],
               [event(end_ms=21)], [event(end_ms="20")], [event(model_profile_version="other")],
               [event(session_id="attacker")], [event(track_id="attacker")],
               [event(epoch=99)], [event(translated_text="forged")],
               [event(), event(type="untrusted")]]
        for index, result in enumerate(bad):
            lease = await self.open("invalid_" + str(index), "track")
            native = self.provider.streams[-1]
            native.feed_result = result
            context = self.manager._contexts[lease["stream_id"]]
            await self.error(self.accept(lease), 502, "provider_invalid")
            self.assertEqual((context.next_seq, context.pts_end), (0, 0))
            self.assertTrue(native.closed.is_set())
            self.assertEqual(self.manager.stats()["total"], 0)

    async def test_actual_partial_and_final_preserved_and_profile_fallback(self):
        del self.runtime.asr_profile
        self.provider.profile = MODEL_PROFILE
        lease = await self.open()
        self.assertEqual(lease["model_profile_version"], MODEL_PROFILE)
        native = self.provider.streams[-1]
        native.feed_result = [event(profile=MODEL_PROFILE), event(final=True, profile=MODEL_PROFILE)]
        self.assertEqual([value["is_final"] for value in (await self.accept(lease))["events"]], [False, True])
        self.assertEqual(self.manager.profile, MODEL_PROFILE)

    async def test_ready_admission_before_and_after_native_and_expiry_cleans_all(self):
        self.runtime.online_asr_ready = False
        await self.error(self.open(), 503, "not_ready")
        self.assertFalse(self.provider.streams)
        self.runtime.online_asr_ready = True
        lease = await self.open()
        native, gate = self.provider.streams[0], self.gate()
        native.feed_gate = gate
        pending = self.spawn(self.accept(lease))
        await self.entered(gate)
        self.runtime.online_asr_ready = False
        gate.release.set()
        await self.error(pending, 503, "not_ready")
        self.assertTrue(native.closed.is_set())
        self.assertEqual(self.manager.stats()["total"], 0)

    async def test_provider_failures_are_sanitized_terminal_and_close_native(self):
        self.provider.create_error = RuntimeError("C:/private/path secret-key")
        await self.error(self.open(), 502, "inference_failed")
        self.assertEqual(self.manager.stats()["total"], 0)
        self.provider.create_error = None
        lease = await self.open()
        native = self.provider.streams[-1]
        native.feed_error = RuntimeError("native secret body")
        await self.error(self.accept(lease), 502, "inference_failed")
        self.assertTrue(native.closed.is_set())
        self.assertEqual(self.manager.stats()["total"], 0)

    async def test_worker_busy_submission_race_keeps_context_retryable(self):
        lease = await self.open()
        async def refuses(*args, **kwargs):
            raise WorkerBusy()
        with patch.object(self.worker, "run", side_effect=refuses):
            await self.error(self.accept(lease), 429, "worker_busy")
        self.assertEqual((await self.accept(lease))["next_seq"], "1")
        self.assertEqual(len(self.provider.streams[-1].feeds), 1)


if __name__ == "__main__":
    unittest.main()
