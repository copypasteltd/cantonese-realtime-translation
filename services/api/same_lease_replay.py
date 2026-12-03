"""Metadata-only same-lease-v1 replay gate; no transport, database or PCM cache.

The caller authorizes/checksums frames before offer(), validates immediately
before committing, then calls admitted() after commit and sends ACK before any
completion event. Errors are terminal for the caller. clear() discards only an
episode, never the connection-lifetime attempt budget.
"""

from dataclasses import dataclass
import math
import re
import secrets
import time


MAX_FRAMES = 100
MAX_SAMPLES = 32000
TIMEOUT_MS = 2000
MAX_ATTEMPTS = 3
_U64_MAX = (1 << 64) - 1
_U32_MAX = (1 << 32) - 1
_SAFE_INT_MAX = (1 << 53) - 1
_ID = re.compile(r"[A-Za-z0-9_-]{1,128}", re.ASCII)
_DECIMAL = re.compile(r"(?:0|[1-9][0-9]{0,19})", re.ASCII)
_BEGIN_KEYS = frozenset(("type", "repair_id", "through_seq", "through_pts_end"))
_ERROR_CODES = frozenset((
    "audio_replay_timeout", "audio_replay_window", "audio_replay_attempts",
    "audio_replay_order", "audio_replay_invalid", "audio_replay_incomplete",
))

__all__ = ["ReplayWindow", "ReplayError", "ReplayDeferred"]


class ReplayError(ValueError):
    """Only fixed redacted codes may cross the public protocol boundary."""

    def __init__(self, code):
        self.code = code if type(code) is str and code in _ERROR_CODES else "audio_replay_invalid"
        super().__init__(self.code)


class ReplayDeferred(Exception):
    """The offered frame must not be admitted, queued, billed or ACKed."""

    def __init__(self, event=None):
        self.event = event
        super().__init__("audio_replay_deferred")


def _integer(value, minimum=0, maximum=_U64_MAX):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ReplayError("audio_replay_invalid")
    return value


def _decimal(value):
    if type(value) is not str or _DECIMAL.fullmatch(value) is None:
        raise ReplayError("audio_replay_invalid")
    number = int(value)
    if number > _U64_MAX:
        raise ReplayError("audio_replay_invalid")
    return number


def _safe_id(value):
    return type(value) is str and _ID.fullmatch(value) is not None


@dataclass(slots=True)
class _Episode:
    repair_id: str
    expected_seq: int
    expected_pts: int
    observed_seq: int
    observed_pts: int
    observed_end: int
    deadline: float
    through_seq: int | None = None
    through_pts_end: int | None = None


class ReplayWindow:
    """One bounded metadata episode at a time, at most three per connection.

    active includes both waiting and replaying so end cannot bypass a pending
    begin. waiting means a request exists but replay_begin has not been accepted.
    All decoded metadata must be actual ints, not bools or coercible values; wire
    sequence/sample positions in begin are canonical ASCII unsigned-u64 strings.
    Lease generation is a positive JavaScript-safe integer, epoch is a u32.
    """

    __slots__ = ("_track_id", "_epoch", "_lease_generation", "_clock",
                 "_attempts", "_episode", "_prepared", "_id_prefix")

    def __init__(self, track_id, epoch, lease_generation, clock=time.monotonic):
        if not _safe_id(track_id) or not callable(clock):
            raise ReplayError("audio_replay_invalid")
        self._track_id = track_id
        self._epoch = _integer(epoch, maximum=_U32_MAX)
        self._lease_generation = _integer(lease_generation, 1, _SAFE_INT_MAX)
        self._clock = clock
        self._attempts = 0
        self._episode = None
        self._prepared = None
        # A connection nonce plus monotonic attempt is unique even after clear().
        self._id_prefix = secrets.token_hex(16)

    @property
    def active(self):
        return self._episode is not None

    @property
    def waiting(self):
        return self._episode is not None and self._episode.through_seq is None

    @property
    def attempts(self):
        return self._attempts

    def _now(self):
        value = self._clock()
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ReplayError("audio_replay_invalid")
        return value

    def check(self):
        """Check the original monotonic deadline without extending/resetting it."""
        if self._episode is not None and self._now() >= self._episode.deadline:
            raise ReplayError("audio_replay_timeout")

    def clear(self):
        """Discard episode metadata on drain/revoke/close; preserve attempts."""
        self._episode = None
        self._prepared = None

    def _frame(self, frame):
        try:
            epoch, seq, pts, count = frame.epoch, frame.seq, frame.pts, frame.sample_count
        except AttributeError:
            raise ReplayError("audio_replay_invalid") from None
        _integer(epoch, maximum=_U32_MAX)
        # seq+1 must also fit the completion/DB unsigned-u64 watermark.
        _integer(seq, maximum=_U64_MAX - 1)
        _integer(pts)
        _integer(count, 1, 3200)
        if epoch != self._epoch or pts + count > _U64_MAX:
            raise ReplayError("audio_replay_invalid")
        return epoch, seq, pts, count

    @staticmethod
    def _expected(expected_seq, expected_pts):
        _integer(expected_seq)
        _integer(expected_pts)

    @staticmethod
    def _bounds(seq, pts, count, expected_seq, expected_pts):
        if (seq - expected_seq >= MAX_FRAMES
                or pts + count - expected_pts > MAX_SAMPLES):
            raise ReplayError("audio_replay_window")

    def offer(self, frame, expected_seq, expected_pts, credit_ms):
        """Return None for admission, or defer without retaining the frame."""
        self.check()
        _, seq, pts, count = self._frame(frame)
        self._expected(expected_seq, expected_pts)
        _integer(credit_ms, maximum=TIMEOUT_MS)
        episode = self._episode
        if episode is not None:
            if self.waiting:
                if (expected_seq, expected_pts) != (episode.expected_seq, episode.expected_pts):
                    raise ReplayError("audio_replay_order")
                self._bounds(seq, pts, count, episode.expected_seq, episode.expected_pts)
                if seq >= expected_seq and (pts < expected_pts or (seq > expected_seq and pts <= expected_pts)):
                    raise ReplayError("audio_replay_order")
                raise ReplayDeferred(None)
            self.validate_frame(frame, expected_seq, expected_pts)
            return None
        if seq <= expected_seq:
            return None
        if pts <= expected_pts:
            raise ReplayError("audio_replay_order")
        self._bounds(seq, pts, count, expected_seq, expected_pts)
        if self._attempts >= MAX_ATTEMPTS:
            raise ReplayError("audio_replay_attempts")
        now = self._now()
        self._attempts += 1
        repair_id = f"{self._id_prefix}_{self._attempts}"
        self._episode = _Episode(repair_id, expected_seq, expected_pts, seq, pts,
                                 pts + count, now + TIMEOUT_MS / 1000)
        event = {
            "type": "audio.replay_request", "track_id": self._track_id,
            "epoch": self._epoch, "lease_generation": self._lease_generation,
            "repair_id": repair_id, "expected_seq": str(expected_seq),
            "expected_pts": str(expected_pts), "observed_seq": str(seq),
            "observed_pts": str(pts), "credit_ms": credit_ms,
            "max_frames": MAX_FRAMES, "max_samples": MAX_SAMPLES,
            "timeout_ms": TIMEOUT_MS, "attempt": self._attempts,
        }
        raise ReplayDeferred(event)

    def begin(self, control):
        """Accept exactly one strict begin for the currently waiting request."""
        self.check()
        if (type(control) is not dict or control.keys() != _BEGIN_KEYS
                or type(control.get("type")) is not str
                or control["type"] != "audio.replay_begin"
                or not _safe_id(control.get("repair_id"))):
            raise ReplayError("audio_replay_invalid")
        through_seq = _decimal(control["through_seq"])
        through_pts_end = _decimal(control["through_pts_end"])
        episode = self._episode
        if episode is None or not self.waiting or control["repair_id"] != episode.repair_id:
            raise ReplayError("audio_replay_invalid")
        if (not episode.observed_seq <= through_seq <= min(_U64_MAX - 1, episode.expected_seq + MAX_FRAMES - 1)
                or not episode.observed_end <= through_pts_end <= min(_U64_MAX, episode.expected_pts + MAX_SAMPLES)):
            raise ReplayError("audio_replay_window")
        episode.through_seq = through_seq
        episode.through_pts_end = through_pts_end

    def validate_frame(self, frame, expected_seq, expected_pts):
        """Check order and final end PTS before the caller's DB commit."""
        self._prepared = None
        self.check()
        metadata = self._frame(frame)
        _, seq, pts, count = metadata
        self._expected(expected_seq, expected_pts)
        episode = self._episode
        if episode is None:
            return
        if self.waiting:
            raise ReplayDeferred(None)
        if (expected_seq, expected_pts) != (episode.expected_seq, episode.expected_pts) or seq != expected_seq or pts != expected_pts:
            raise ReplayError("audio_replay_order")
        end = pts + count
        if (seq > episode.through_seq or end > episode.through_pts_end
                or (seq == episode.through_seq and end != episode.through_pts_end)
                or (seq < episode.through_seq and end >= episode.through_pts_end)
                or (seq < episode.observed_seq and end > episode.observed_pts)
                or (seq == episode.observed_seq and (pts != episode.observed_pts or end != episode.observed_end))):
            raise ReplayError("audio_replay_order")
        self._prepared = metadata

    def admitted(self, frame):
        """Advance a prevalidated frame after commit, without a new clock check.

        Calling without a matching validation is a programmer error, not a wire
        validation path. In particular a commit begun before deadline may finish
        after it, so completion never fails a post-commit timeout check.
        """
        episode = self._episode
        if episode is None:
            return None
        try:
            metadata = frame.epoch, frame.seq, frame.pts, frame.sample_count
        except AttributeError:
            raise RuntimeError("replay_frame_not_validated") from None
        if (self.waiting or self._prepared is None
                or any(type(value) is not int for value in metadata)
                or metadata != self._prepared):
            raise RuntimeError("replay_frame_not_validated")
        _, seq, pts, count = self._prepared
        self._prepared = None
        if seq != episode.through_seq:
            episode.expected_seq = seq + 1
            episode.expected_pts = pts + count
            return None
        complete = {
            "type": "audio.replay_complete", "track_id": self._track_id,
            "epoch": self._epoch, "lease_generation": self._lease_generation,
            "repair_id": episode.repair_id, "next_seq": str(seq + 1),
            "accepted_pts_end": str(pts + count),
        }
        self.clear()
        return complete
