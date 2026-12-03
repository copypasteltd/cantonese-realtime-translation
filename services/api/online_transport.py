"""Bounded private online-ASR HTTP transport; no providers, models, or listeners.

There is deliberately no retry, background cleanup, or lease-recovery protocol.
If an open response is lost before its lease is received, the unknown context
can only expire at the worker; do not retry creation with a token or replay audio.
Event history/revision ordering belongs to the public pipeline, not this client.
"""
from __future__ import annotations

import asyncio
import copy
import json
import math
import re
import struct
import unicodedata
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx

from .audio import Frame

ONLINE_MODEL_PROFILE = "canto-online-transducer-cpu4-hymt2-stream-terms-v1"
ACK = dict[str, Any]
_ID = re.compile(r"[A-Za-z0-9_-]{1,128}", re.ASCII)
_LEASE = re.compile(r"[A-Za-z0-9_-]{43}", re.ASCII)
_HEADER = struct.Struct("!4sBBHIQQIII")
_MAX_RESPONSE_BYTES = 65536
_U64_MAX = (1 << 64) - 1
_OPEN_KEYS = frozenset(("stream_id", "lease_token", "epoch", "sample_rate",
                        "next_seq", "accepted_pts_end", "idle_timeout_seconds",
                        "model_profile_version"))
_ACK_KEYS = frozenset(("events", "next_seq", "accepted_pts_end", "duplicate"))
_EVENT_KEYS = frozenset(("type", "segment_id", "revision", "source_revision",
                         "start_ms", "end_ms", "source_text", "is_final",
                         "model_profile_version", "session_id", "track_id", "epoch"))
_ERROR_CODES = frozenset(("inference_disabled", "invalid_settings", "invalid_scope",
                          "invalid_frame", "transport_error", "timeout",
                          "invalid_response", "busy", "terminal", "cancelled"))


class OnlineTransportError(Exception):
    """Only fixed, redacted codes may cross the private-service boundary."""

    def __init__(self, code: str):
        self.code = code if type(code) is str and code in _ERROR_CODES else "transport_error"
        super().__init__(self.code)


def _safe_id(value):
    return type(value) is str and _ID.fullmatch(value) is not None


def _known_lease(value):
    return (type(value) is dict and _safe_id(value.get("stream_id"))
            and type(value.get("lease_token")) is str
            and _LEASE.fullmatch(value["lease_token"]) is not None)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_json_key")
        result[key] = value
    return result


def _reject_constant(_value):
    raise ValueError("invalid_json_number")


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("invalid_json_number")
    return number


def _json_body(data):
    try:
        return json.loads(data.decode("utf-8", errors="strict"),
                          object_pairs_hook=_unique_object,
                          parse_constant=_reject_constant, parse_float=_finite_float)
    except (UnicodeError, ValueError, TypeError, RecursionError):
        raise OnlineTransportError("invalid_response") from None


def _origin(value):
    # urlsplit silently discards some controls; reject them before parsing.
    try:
        if (type(value) is not str or not value or not value.isascii()
                or any(ord(c) <= 32 or ord(c) == 127 for c in value)
                or any(c in value for c in "?#@\\%")):
            raise ValueError
        url = urlsplit(value)
        if (url.scheme not in ("http", "https")
                or url.hostname not in ("127.0.0.1", "localhost", "::1")
                or url.username is not None or url.password is not None
                or url.path or url.query or url.fragment or not url.netloc
                or (url.port is not None and not 1 <= url.port <= 65535)
                or url.netloc.endswith(":")):
            raise ValueError
        # Keep the HTTP parser and URL parser on the same literal loopback origin.
        host = "[::1]" if url.hostname == "::1" else url.hostname
        authority = url.netloc.lower()
        if authority != host and not re.fullmatch(re.escape(host) + r":[0-9]{1,5}", authority):
            raise ValueError
        return value
    except (ValueError, TypeError, AttributeError):
        raise OnlineTransportError("invalid_settings") from None


class OnlineTransport:
    """Construct without I/O; every operation uses explicit, isolated HTTP settings."""

    def __init__(self, settings, *, transport=None):
        if getattr(settings, "inference_enabled", False) is not True:
            raise OnlineTransportError("inference_disabled")
        self._origin = _origin(getattr(settings, "inference_url", None))
        key = getattr(settings, "inference_key", None)
        timeout = getattr(settings, "inference_timeout_seconds", None)
        if (type(key) is not str or not key or not key.isascii()
                or any(not 33 <= ord(c) <= 126 for c in key)
                or type(timeout) not in (int, float) or not math.isfinite(timeout)
                or timeout <= 0):
            raise OnlineTransportError("invalid_settings")
        self._key, self._timeout = key, min(timeout, 30.0)
        self._transport = transport

    async def _request(self, method, path, *, lease=None, payload=None, pcm=None,
                       status=(200,), timeout=None, decode=True, receipt=None):
        deadline = self._timeout if timeout is None else timeout
        headers = {"X-Inference-Key": self._key, "Accept-Encoding": "identity"}
        if lease is not None:
            headers["X-Stream-Lease"] = lease
        body = {}
        if payload is not None:
            body["json"] = payload
        if pcm is not None:
            headers["Content-Type"] = "application/octet-stream"
            body["content"] = pcm
        data = bytearray()
        try:
            # Unlike HTTPX per-read timeouts, this bounds the entire response.
            async with asyncio.timeout(deadline):
                async with httpx.AsyncClient(transport=self._transport, trust_env=False,
                                             follow_redirects=False, timeout=deadline) as client:
                    async with client.stream(method, self._origin + path, headers=headers, **body) as response:
                        if response.status_code not in status:
                            raise OnlineTransportError("transport_error")
                        # No unbounded decompression, including a compressed JSON bomb.
                        if response.headers.get("content-encoding", "identity").lower() != "identity":
                            raise OnlineTransportError("invalid_response")
                        async for chunk in response.aiter_bytes():
                            if len(chunk) > _MAX_RESPONSE_BYTES - len(data):
                                raise OnlineTransportError("invalid_response")
                            data.extend(chunk)
                        value = _json_body(bytes(data)) if decode else None
                        if receipt is not None:
                            receipt.append(value)  # Retain a received lease even if response close is cancelled.
                        return value
        except asyncio.CancelledError:
            raise
        except OnlineTransportError:
            raise
        except (TimeoutError, httpx.TimeoutException):
            raise OnlineTransportError("timeout") from None
        except Exception:
            # Never include HTTP errors, request headers, response bodies, or URLs.
            raise OnlineTransportError("transport_error") from None
        finally:
            # HTTPX closes its byte stream at EOF, before the iteration returns.
            # If that await is cancelled, preserve only an already received, valid
            # bounded lease object for open() to delete; never inspect late data.
            if receipt is not None and not receipt and data:
                try:
                    value = _json_body(bytes(data))
                    if _known_lease(value):
                        receipt.append(value)
                except OnlineTransportError:
                    pass

    async def _delete(self, stream_id, lease):
        try:
            await self._request("DELETE", "/v1/asr-streams/" + stream_id, lease=lease,
                                status=(200, 404), timeout=2.0, decode=False)
        except Exception:
            pass  # Bounded best effort, with no logging or background task.

    async def open(self, session_id, track_id, epoch) -> OnlineHandle:
        if (not _safe_id(session_id) or not _safe_id(track_id)
                or type(epoch) is not int or not 0 <= epoch <= (1 << 32) - 1):
            raise OnlineTransportError("invalid_scope")
        # A lost/unparseable response leaves no known lease and cannot be retried.
        receipt = []
        try:
            value = await self._request("POST", "/v1/asr-streams", status=(201,), receipt=receipt,
                                        payload={"session_id": session_id, "track_id": track_id, "epoch": epoch})
        except (asyncio.CancelledError, OnlineTransportError):
            if receipt and _known_lease(receipt[0]):
                await self._delete(receipt[0]["stream_id"], receipt[0]["lease_token"])
            raise
        known = _known_lease(value)
        idle = value.get("idle_timeout_seconds") if type(value) is dict else None
        if (not known or value.keys() != _OPEN_KEYS
                or type(value["epoch"]) is not int or value["epoch"] != epoch
                or type(value["sample_rate"]) is not int or value["sample_rate"] != 16000
                or value["next_seq"] != "0" or value["accepted_pts_end"] != "0"
                or type(idle) not in (int, float) or not math.isfinite(idle) or not 0 < idle <= 15
                or value["model_profile_version"] != ONLINE_MODEL_PROFILE):
            if known:
                await self._delete(value["stream_id"], value["lease_token"])
            raise OnlineTransportError("invalid_response")
        return OnlineHandle(session_id, track_id, epoch, ONLINE_MODEL_PROFILE,
                            self, value["stream_id"], value["lease_token"])


@dataclass
class _HandleState:
    next_seq: int = 0
    pts_end: int = 0
    busy: bool = False
    terminal: bool = False
    cancelled: bool = False
    finished: ACK | None = None
    delete_started: bool = False
    delete_done: asyncio.Event = field(default_factory=asyncio.Event)


@dataclass(frozen=True, slots=True)
class OnlineHandle:
    session_id: str
    track_id: str
    epoch: int
    profile: str
    _owner: OnlineTransport = field(repr=False, compare=False)
    _stream_id: str = field(repr=False)
    _lease_token: str = field(repr=False)
    _state: _HandleState = field(default_factory=_HandleState, init=False, repr=False, compare=False)

    def _available(self):
        if self._state.cancelled:
            raise OnlineTransportError("cancelled")
        if self._state.terminal:
            raise OnlineTransportError("terminal")
        if self._state.busy:
            raise OnlineTransportError("busy")

    async def _delete_once(self):
        state = self._state
        if state.delete_started:
            if not state.delete_done.is_set():
                try:
                    async with asyncio.timeout(2.0):
                        await state.delete_done.wait()
                except TimeoutError:
                    pass
            return
        state.delete_started = True
        try:
            await self._owner._delete(self._stream_id, self._lease_token)
        finally:
            state.delete_done.set()

    def _frame(self, frame):
        if (type(frame) is not Frame or type(frame.epoch) is not int or frame.epoch != self.epoch
                or type(frame.seq) is not int or not 0 <= frame.seq < _U64_MAX
                or frame.seq != self._state.next_seq
                or type(frame.pts) is not int or not 0 <= frame.pts <= _U64_MAX
                or frame.pts != self._state.pts_end
                or type(frame.sample_count) is not int or not 1 <= frame.sample_count <= 3200
                or frame.pts + frame.sample_count > _U64_MAX
                or type(frame.pcm) is not bytes or len(frame.pcm) != frame.sample_count * 2):
            raise OnlineTransportError("invalid_frame")
        return _HEADER.pack(b"CAV1", 1, 0, 40, frame.epoch, frame.seq, frame.pts,
                            frame.sample_count, len(frame.pcm), 0) + frame.pcm

    def _ack(self, value, next_seq, pts_end, *, finish):
        keys = _ACK_KEYS | {"ended"} if finish else _ACK_KEYS
        if (type(value) is not dict or value.keys() != keys
                or value["next_seq"] != str(next_seq) or value["accepted_pts_end"] != str(pts_end)
                or type(value["duplicate"]) is not bool or (finish and value["ended"] is not True)
                or type(value["events"]) is not list or len(value["events"]) > 4):
            raise OnlineTransportError("invalid_response")
        for event in value["events"]:
            if type(event) is not dict or event.keys() != _EVENT_KEYS:
                raise OnlineTransportError("invalid_response")
            text, kind = event["source_text"], event["type"]
            if (kind not in ("asr.partial", "asr.final") or (finish and kind != "asr.final")
                    or type(event["is_final"]) is not bool or event["is_final"] != (kind == "asr.final")
                    or not _safe_id(event["segment_id"])
                    or type(event["revision"]) is not int or not 1 <= event["revision"] <= (1 << 53) - 2
                    or type(event["source_revision"]) is not int or event["source_revision"] != event["revision"]
                    or type(event["start_ms"]) is not int or type(event["end_ms"]) is not int
                    or not 0 <= event["start_ms"] <= event["end_ms"] <= pts_end // 16
                    or type(text) is not str or not text.strip() or len(text) > 2000
                    or any(unicodedata.category(c) in ("Cc", "Cs", "Cf") for c in text)
                    or event["session_id"] != self.session_id or event["track_id"] != self.track_id
                    or type(event["epoch"]) is not int or event["epoch"] != self.epoch
                    or event["model_profile_version"] != self.profile):
                raise OnlineTransportError("invalid_response")
        return copy.deepcopy(value)

    async def _operation(self, path, *, next_seq, pts_end, pcm=None, finish=False):
        state = self._state
        state.busy = True
        try:
            value = await self._owner._request("POST", "/v1/asr-streams/" + self._stream_id + path,
                                                lease=self._lease_token, pcm=pcm,
                                                payload={} if finish else None)
            if state.cancelled:
                raise OnlineTransportError("cancelled")
            result = self._ack(value, next_seq, pts_end, finish=finish)
            # No await between cancellation check, validation, and commit/return.
            state.next_seq, state.pts_end = next_seq, pts_end
            if finish:
                state.finished = copy.deepcopy(result)
            return result
        except asyncio.CancelledError:
            state.cancelled = state.terminal = True
            state.finished = None
            await self._delete_once()
            raise
        except OnlineTransportError:
            state.terminal = True
            await self._delete_once()
            if state.cancelled:
                raise OnlineTransportError("cancelled") from None
            raise
        finally:
            state.busy = False

    async def feed(self, frame: Frame) -> ACK:
        self._available()
        if self._state.finished is not None:
            raise OnlineTransportError("terminal")
        pcm = self._frame(frame)
        return await self._operation("/audio", pcm=pcm, next_seq=frame.seq + 1,
                                     pts_end=frame.pts + frame.sample_count)

    async def finish(self) -> ACK:
        self._available()
        if self._state.finished is not None:
            return copy.deepcopy(self._state.finished)
        return await self._operation("/finish", finish=True, next_seq=self._state.next_seq,
                                     pts_end=self._state.pts_end)

    async def cancel(self) -> None:
        self._state.cancelled = self._state.terminal = True
        self._state.finished = None
        await self._delete_once()
