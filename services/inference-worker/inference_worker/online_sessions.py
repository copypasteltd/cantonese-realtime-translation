"""Bounded private online-ASR leases, with no timers, listeners, or model loading.

Logical cancellation is immediate; a native holder retains capacity and closes
only after actual create/feed/finish work, not after an HTTP waiter times out.
"""
from __future__ import annotations

import asyncio
import copy
import hashlib
import hmac
import math
import re
import secrets
import struct
import threading
import time
from dataclasses import dataclass, field

from .config import MODEL_PROFILE

_HEADER = struct.Struct("!4sBBHIQQIII")
_ID = re.compile(r"[A-Za-z0-9_-]{1,128}", re.ASCII)
_LEASE = re.compile(r"[A-Za-z0-9_-]{43}", re.ASCII)
_U64_MAX = (1 << 64) - 1
_SAMPLE_RATE = 16000
_MAX_FRAME_BYTES = 6440
_EVENT_KEYS = frozenset(("type", "segment_id", "revision", "source_revision",
                         "start_ms", "end_ms", "source_text", "is_final",
                         "model_profile_version"))
_DUMMY_HASH = hashlib.sha256(b"no-online-stream").digest()


class OnlineSessionError(Exception):
    """Only fixed public codes cross the private HTTP boundary."""

    def __init__(self, status: int, code: str):
        self.status, self.code = status, code
        super().__init__(code)


class _NativeCancelled(Exception):
    pass


class _NativeHolder:
    """Reserve before submission; never hold the state lock during native work."""

    def __init__(self):
        self.cancelled = threading.Event()
        self._lock = threading.Lock()
        self._native = None
        self._pending = False
        self._closing = False

    def reserve(self):
        with self._lock:
            if self.cancelled.is_set() or self._pending or self._closing:
                raise _NativeCancelled()
            self._pending = True

    def state(self):
        with self._lock:
            return self._pending, self._closing, self._native is not None

    @staticmethod
    def _close(native):
        if native is not None:
            try:
                native.close()
            except Exception:
                pass  # Never log provider errors, paths, tokens, or content.

    def _close_owned(self, native):
        try:
            self._close(native)
        finally:
            with self._lock:
                self._closing = False

    def retire(self):
        with self._lock:
            self.cancelled.set()
            if self._pending or self._closing:
                return
            native, self._native = self._native, None
            self._closing = native is not None
        self._close_owned(native)

    def abandon_submission(self):
        """WorkerBusy means the reserved wrapper was never submitted."""
        with self._lock:
            self._pending = False
            native = None
            if self.cancelled.is_set():
                native, self._native = self._native, None
                self._closing = native is not None
        if native is not None:
            self._close_owned(native)

    def invoke(self, operation, ready, factory, args):
        success = False
        try:
            if self.cancelled.is_set():
                raise _NativeCancelled()
            if not ready():
                raise OnlineSessionError(503, "not_ready")
            if operation == "create":
                native = factory()
                with self._lock:
                    self._native = native
                if not all(callable(getattr(native, name, None)) for name in ("feed", "finish", "close")):
                    raise OnlineSessionError(502, "provider_invalid")
                result = None
            else:
                with self._lock:
                    native = self._native
                if native is None:
                    raise _NativeCancelled()
                result = getattr(native, operation)(*args)
            success = True
            return result
        finally:
            # Failed decoding may already have changed native state. Never retry
            # it against the unchanged logical sequence/PTS.
            with self._lock:
                closing = None
                if not success or operation == "finish" or self.cancelled.is_set():
                    closing, self._native = self._native, None
                    self._closing = closing is not None
                if not self._closing:
                    self._pending = False
            if closing is not None:
                try:
                    self._close_owned(closing)
                finally:
                    with self._lock:
                        self._pending = False


@dataclass(eq=False, repr=False)
class _Context:
    stream_id: str
    session_id: str
    track_id: str
    epoch: int
    lease_hash: bytes
    created: float
    touched: float
    holder: _NativeHolder = field(default_factory=_NativeHolder)
    busy: bool = False
    retired: bool = False
    ended: bool = False
    next_seq: int = 0
    pts_end: int = 0
    last_fingerprint: bytes | None = None
    last_ack: dict | None = None
    ended_ack: dict | None = None


class OnlineSessionManager:
    def __init__(self, runtime, *, max_streams=8, idle_seconds=15,
                 max_audio_seconds=7200, operation_timeout=30):
        if type(max_streams) is not int or not 1 <= max_streams <= 8:
            raise ValueError("invalid_online_limits")
        for value, maximum in ((idle_seconds, 15), (max_audio_seconds, 7200),
                               (operation_timeout, 30)):
            if (type(value) not in (int, float) or not math.isfinite(value)
                    or not 0 < value <= maximum):
                raise ValueError("invalid_online_limits")
        self.runtime = runtime
        self.max_streams = max_streams
        self.idle_seconds = idle_seconds
        self.max_audio_seconds = max_audio_seconds
        self.operation_timeout = operation_timeout
        self._contexts: dict[str, _Context] = {}
        self._quarantine: set[_Context] = set()
        self._closed = False

    @property
    def profile(self):
        return getattr(self.runtime, "asr_profile", MODEL_PROFILE)

    def _ready(self):
        # Runtime includes private-key/provider/model-policy admission here.
        return not self._closed and getattr(self.runtime, "online_asr_ready", False) is True

    def _retire(self, context):
        if self._contexts.get(context.stream_id) is context:
            del self._contexts[context.stream_id]
        context.retired = True
        context.last_ack = context.ended_ack = context.last_fingerprint = None
        context.holder.retire()
        if any(context.holder.state()):
            self._quarantine.add(context)
        else:
            self._quarantine.discard(context)

    def _sweep(self):
        now = time.monotonic()
        ready = self._ready()
        for context in list(self._contexts.values()):
            if (not ready or now - context.touched >= self.idle_seconds
                    or (not context.ended and now - context.created >= self.max_audio_seconds)):
                self._retire(context)
        for context in tuple(self._quarantine):
            if not any(context.holder.state()):
                self._quarantine.discard(context)

    def _authenticate(self, stream_id, lease_token):
        context = self._contexts.get(stream_id) if type(stream_id) is str and _ID.fullmatch(stream_id) else None
        valid = type(lease_token) is str and _LEASE.fullmatch(lease_token) is not None
        supplied = hashlib.sha256(lease_token.encode("ascii") if valid else b"").digest()
        equal = hmac.compare_digest(supplied, context.lease_hash if context else _DUMMY_HASH)
        if context is None or not valid or not equal:
            raise OnlineSessionError(404, "stream_not_found")
        return context

    def _ensure_live(self, context):
        self._sweep()
        if context.retired or self._contexts.get(context.stream_id) is not context:
            if not self._ready():
                raise OnlineSessionError(503, "not_ready")
            raise OnlineSessionError(404, "stream_not_found")
        if not self._ready():
            self._retire(context)
            raise OnlineSessionError(503, "not_ready")

    @staticmethod
    def _frame(data):
        if type(data) is not bytes or not _HEADER.size <= len(data) <= _MAX_FRAME_BYTES:
            raise OnlineSessionError(400, "invalid_frame")
        magic, version, flags, size, epoch, seq, pts, count, length, reserved = _HEADER.unpack_from(data)
        if ((magic, version, flags, size, reserved) != (b"CAV1", 1, 0, 40, 0)
                or not 1 <= count <= 3200 or length != count * 2 or len(data) != 40 + length
                or pts + count > _U64_MAX or seq == _U64_MAX):
            raise OnlineSessionError(400, "invalid_frame")
        return epoch, seq, pts, count, data[40:]

    def _events(self, context, result, pts_end):
        if type(result) is not list or len(result) > 4:
            raise OnlineSessionError(502, "provider_invalid")
        events = []
        for value in result:
            if type(value) is not dict or value.keys() != _EVENT_KEYS:
                raise OnlineSessionError(502, "provider_invalid")
            text = value["source_text"]
            if (type(text) is not str or not 1 <= len(text) <= 2000 or not text.strip()
                    or any(ord(c) < 32 or 127 <= ord(c) <= 159 or 0xD800 <= ord(c) <= 0xDFFF
                           or 0x202A <= ord(c) <= 0x202E or 0x2066 <= ord(c) <= 0x2069 for c in text)):
                raise OnlineSessionError(502, "provider_invalid")
            kind, final = value["type"], value["is_final"]
            if (type(kind) is not str or type(final) is not bool
                    or (kind, final) not in (("asr.partial", False), ("asr.final", True))
                    or type(value["segment_id"]) is not str or not _ID.fullmatch(value["segment_id"])
                    or type(value["revision"]) is not int or not 1 <= value["revision"] <= _U64_MAX
                    or type(value["source_revision"]) is not int or value["source_revision"] != value["revision"]
                    or type(value["start_ms"]) is not int or type(value["end_ms"]) is not int
                    or not 0 <= value["start_ms"] <= value["end_ms"] <= pts_end * 1000 // _SAMPLE_RATE
                    or type(value["model_profile_version"]) is not str or value["model_profile_version"] != self.profile):
                raise OnlineSessionError(502, "provider_invalid")
            events.append({**value, "session_id": context.session_id, "track_id": context.track_id,
                           "epoch": context.epoch, "model_profile_version": self.profile})
        return events

    async def _operate(self, context, operation, *args):
        # Runtime constructs this manager; defer exception imports to avoid a cycle.
        from .runtime import WorkerBusy, WorkerTimeout

        if context.busy:
            raise OnlineSessionError(429, "stream_busy")
        if self.runtime.asr_worker.busy:
            raise OnlineSessionError(429, "worker_busy")
        context.busy = True
        context.holder.reserve()
        try:
            try:
                result = await self.runtime.asr_worker.run(
                    context.holder.invoke, operation, self._ready,
                    self.runtime.asr.create_stream, args, timeout=self.operation_timeout)
            except WorkerBusy:
                context.holder.abandon_submission()
                raise OnlineSessionError(429, "worker_busy") from None
            except WorkerTimeout:
                self._retire(context)
                raise OnlineSessionError(504, "inference_timeout") from None
            except asyncio.CancelledError:
                self._retire(context)
                raise
            except OnlineSessionError:
                self._retire(context)
                raise
            except _NativeCancelled:
                self._retire(context)
                raise OnlineSessionError(404, "stream_not_found") from None
            except Exception:
                context.holder.abandon_submission()
                self._retire(context)
                raise OnlineSessionError(502, "inference_failed") from None
            self._ensure_live(context)
            return result
        finally:
            context.busy = False
            self._sweep()

    async def open(self, session_id, track_id, epoch):
        self._sweep()
        if any(type(value) is not str or not _ID.fullmatch(value) for value in (session_id, track_id)):
            raise OnlineSessionError(422, "invalid_identifiers")
        if type(epoch) is not int or not 0 <= epoch <= (1 << 32) - 1:
            raise OnlineSessionError(422, "invalid_epoch")
        if not self._ready():
            raise OnlineSessionError(503, "not_ready")
        if any((c.session_id, c.track_id) == (session_id, track_id)
               for c in (*self._contexts.values(), *self._quarantine)):
            raise OnlineSessionError(409, "stream_exists")
        if len(self._contexts) + len(self._quarantine) >= self.max_streams:
            raise OnlineSessionError(429, "stream_capacity")
        if self.runtime.asr_worker.busy:
            raise OnlineSessionError(429, "worker_busy")
        stream_id = secrets.token_hex(16)
        while stream_id in self._contexts or any(c.stream_id == stream_id for c in self._quarantine):
            stream_id = secrets.token_hex(16)
        lease_token = secrets.token_urlsafe(32)
        now = time.monotonic()
        context = _Context(stream_id, session_id, track_id, epoch,
                           hashlib.sha256(lease_token.encode("ascii")).digest(), now, now)
        self._contexts[stream_id] = context
        try:
            await self._operate(context, "create")
        except BaseException:
            self._retire(context)
            raise
        context.touched = time.monotonic()
        return {"stream_id": stream_id, "lease_token": lease_token, "epoch": epoch,
                "sample_rate": _SAMPLE_RATE, "next_seq": "0", "accepted_pts_end": "0",
                "idle_timeout_seconds": self.idle_seconds, "model_profile_version": self.profile}

    async def accept(self, streamid, lease_token, data):
        self._sweep()
        context = self._authenticate(streamid, lease_token)
        if context.busy:
            raise OnlineSessionError(429, "stream_busy")
        if context.ended:
            raise OnlineSessionError(409, "stream_ended")
        epoch, seq, pts, count, pcm = self._frame(data)
        if epoch != context.epoch:
            raise OnlineSessionError(409, "epoch_mismatch")
        fingerprint = hashlib.sha256(data).digest()
        if context.last_ack is not None and seq == context.next_seq - 1:
            if not hmac.compare_digest(fingerprint, context.last_fingerprint):
                raise OnlineSessionError(409, "replay_conflict")
            context.touched = time.monotonic()
            return {**copy.deepcopy(context.last_ack), "duplicate": True}
        if seq != context.next_seq:
            raise OnlineSessionError(409, "sequence_gap")
        if pts != context.pts_end:
            raise OnlineSessionError(409, "pts_gap")
        if pts + count > self.max_audio_seconds * _SAMPLE_RATE:
            self._retire(context)
            raise OnlineSessionError(409, "audio_limit")
        context.touched = time.monotonic()
        result = await self._operate(context, "feed", pcm, pts)
        try:
            events = self._events(context, result, pts + count)
        except OnlineSessionError:
            self._retire(context)
            raise
        self._ensure_live(context)
        context.next_seq, context.pts_end = seq + 1, pts + count
        context.touched = time.monotonic()
        ack = {"events": events, "next_seq": str(context.next_seq),
               "accepted_pts_end": str(context.pts_end), "duplicate": False}
        context.last_fingerprint, context.last_ack = fingerprint, copy.deepcopy(ack)
        return ack

    async def finish(self, streamid, lease_token):
        self._sweep()
        context = self._authenticate(streamid, lease_token)
        if context.busy:
            raise OnlineSessionError(429, "stream_busy")
        if context.ended:
            context.touched = time.monotonic()
            return copy.deepcopy(context.ended_ack)
        context.touched = time.monotonic()
        result = await self._operate(context, "finish")
        try:
            events = self._events(context, result, context.pts_end)
        except OnlineSessionError:
            self._retire(context)
            raise
        self._ensure_live(context)
        context.ended, context.touched = True, time.monotonic()
        context.last_fingerprint = context.last_ack = None
        ack = {"events": events, "next_seq": str(context.next_seq),
               "accepted_pts_end": str(context.pts_end), "duplicate": False, "ended": True}
        context.ended_ack = copy.deepcopy(ack)
        return ack

    async def cancel(self, streamid, lease_token):
        self._sweep()
        context = self._authenticate(streamid, lease_token)
        self._retire(context)
        self._sweep()
        return {"cancelled": True}

    async def reap(self):
        self._sweep()

    def close(self):
        self._closed = True
        self._sweep()

    def stats(self):
        self._sweep()
        contexts = tuple(self._contexts.values())
        held = (*contexts, *self._quarantine)
        return {"active": sum(not c.ended for c in contexts),
                "ended": sum(c.ended for c in contexts), "quarantined": len(self._quarantine),
                "inflight": sum(c.holder.state()[0] for c in held),
                "total": len(held), "max_streams": self.max_streams}
