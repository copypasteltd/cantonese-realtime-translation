"""Pure, bounded draft-source heuristics for already-authorized pipeline partials.

This module does not translate, claim semantic/model stability, or own a timer.
Callers supply logical milliseconds and invalidate on final/stop/revocation.
Unknown pipeline metadata is ignored, never retained or copied into candidates.
"""
from __future__ import annotations

from collections import deque
import re
import unicodedata


MAX_ATTEMPTS = 4
MIN_INTERVAL_MS = 1000
MAX_WAIT_MS = 1500
MIN_UNITS = 8
OBSERVATIONS = 3
STABILITY_MS = 500

__all__ = [
    "DraftCandidateGate", "MAX_ATTEMPTS", "MIN_INTERVAL_MS", "MAX_WAIT_MS",
    "MIN_UNITS", "OBSERVATIONS", "STABILITY_MS",
]

_MAX_SAFE_INT = (1 << 53) - 1
_MAX_TIMESTAMP_MS = 7_200_000
_MAX_TEXT_UNITS = 2000
_MIN_GROWTH_UNITS = 4
_SAFE_ID = re.compile(r"[A-Za-z0-9_-]{1,128}", re.ASCII)
_SCOPE_FIELDS = ("session_id", "track_id", "segment_id")
_SOURCE_FIELDS = (*_SCOPE_FIELDS, "source_revision", "start_ms", "end_ms", "source_text")
_BOUNDARIES = frozenset(".!?，。！？；;")
_BASES = frozenset(("observed-prefix", "max-wait"))


def _integer(value: object, minimum: int, maximum: int) -> bool:
    # bool, integral floats and int subclasses are not wire-format integers.
    return type(value) is int and minimum <= value <= maximum


def _units(text: str) -> int:
    # Count code points, not bytes/graphemes. Never strip or normalize the text.
    return sum(not char.isspace() for char in text)


def _partial_snapshot(event: object) -> dict[str, str | int] | None:
    if type(event) is not dict or event.get("is_final") is not False:
        return None
    for field in _SCOPE_FIELDS:
        value = event.get(field)
        if type(value) is not str or _SAFE_ID.fullmatch(value) is None:
            return None
    if not _integer(event.get("source_revision"), 1, _MAX_SAFE_INT):
        return None
    start, end = event.get("start_ms"), event.get("end_ms")
    if (not _integer(start, 0, _MAX_TIMESTAMP_MS)
            or not _integer(end, 0, _MAX_TIMESTAMP_MS) or end < start):
        return None
    text = event.get("source_text")
    if type(text) is not str or len(text) > _MAX_TEXT_UNITS or not text.strip():
        return None
    for char in text:
        category = unicodedata.category(char)
        if category in ("Cs", "Cf") or (category == "Cc" and not char.isspace()):
            return None
    # Cs was rejected above; the explicit check also documents the UTF-8 contract.
    try:
        text.encode("utf-8", errors="strict")
    except UnicodeError:
        return None
    return {field: event[field] for field in _SOURCE_FIELDS}


class DraftCandidateGate:
    """One current scope, three observations, and at most four emitted attempts.

    Public API: update(event, now_ms) -> bool; poll(now_ms) -> dict | None;
    invalidate() -> None; is_current(candidate) -> bool; read-only attempts: int
    and exhausted: bool properties. No implicit clock is read.
    Malformed, final, duplicate, regressive or backward-time updates return False
    atomically. Invalid/backward poll times return None. Valid poll calls advance
    the clock even if nothing is emitted; accepted update times cannot regress.
    A new (session_id, track_id, segment_id) resets all per-segment state after
    validating its time. invalidate() also clears the clock and allows a new run.

    Observed prefixes require three accepted revisions spanning at least 500 ms
    between their observation timestamps (waiting after a same-time burst does
    not make it stable). Prefixes prefer the last listed punctuation boundary,
    contain at least eight non-whitespace code points, and extend the previous
    candidate by at least four such points. Max-wait offers the full current
    text after 1500 ms from the first observation or last emission, including
    rewrites; it still requires eight units and must differ from the last offer.
    Every emission is at least 1000 ms after the preceding emission.

    poll consumes an attempt when it returns a candidate, before scheduling.
    A busy scheduler discarding that offer does not refund it: capacity-skipped
    attempts are deliberately bounded too. There is no retry/refund queue and no
    max-wait guarantee for short/unchanged text or an exhausted segment budget.
    Returned dictionaries are detached snapshots containing only known fields.
    This helper is not an authorization boundary or a linguistic-stability claim.
    """

    def __init__(self) -> None:
        self._history: deque[tuple[str, int]] = deque(maxlen=OBSERVATIONS)
        self.invalidate()

    def invalidate(self) -> None:
        """Forget the current scope, observations, clock and all attempt state."""
        self._current: dict[str, str | int] | None = None
        self._history.clear()
        self._first_observed_ms: int | None = None
        self._last_attempt_ms: int | None = None
        self._last_candidate: str | None = None
        self._attempts = 0
        self._last_now_ms: int | None = None

    @property
    def attempts(self) -> int:
        """Number of offers emitted for this scope, including capacity skips."""
        return self._attempts

    @property
    def exhausted(self) -> bool:
        """Whether this scope has spent its complete candidate-attempt budget."""
        return self._attempts >= MAX_ATTEMPTS

    def _valid_time(self, now_ms: object) -> bool:
        return (_integer(now_ms, 0, _MAX_SAFE_INT)
                and (self._last_now_ms is None or now_ms >= self._last_now_ms))

    def update(self, event: object, now_ms: int) -> bool:
        """Accept a validated partial; reject without changing any state otherwise.

        A final is not a partial. Its caller must call invalidate() before handling
        that final, rather than feeding it into this heuristic gate.
        """
        if not self._valid_time(now_ms):
            return False
        snapshot = _partial_snapshot(event)
        if snapshot is None:
            return False
        current = self._current
        same_scope = current is not None and all(
            snapshot[field] == current[field] for field in _SCOPE_FIELDS
        )
        if same_scope:
            if (snapshot["source_revision"] <= current["source_revision"]
                    or snapshot["start_ms"] != current["start_ms"]
                    or snapshot["end_ms"] < current["end_ms"]):
                return False
        else:
            self.invalidate()
            self._first_observed_ms = now_ms
        self._current = snapshot
        self._history.append((snapshot["source_text"], now_ms))
        self._last_now_ms = now_ms
        return True

    def _observed_prefix(self) -> str | None:
        if (len(self._history) != OBSERVATIONS
                or self._history[-1][1] - self._history[0][1] < STABILITY_MS):
            return None
        prefix = self._history[0][0]
        for text, _ in self._history:
            limit = min(len(prefix), len(text))
            shared = 0
            while shared < limit and prefix[shared] == text[shared]:
                shared += 1
            prefix = prefix[:shared]
        boundary = max((index for index, char in enumerate(prefix)
                        if char in _BOUNDARIES), default=-1)
        if boundary >= 0:
            prefix = prefix[:boundary + 1]
        if _units(prefix) < MIN_UNITS or prefix == self._last_candidate:
            return None
        previous = self._last_candidate
        if previous is not None and (not prefix.startswith(previous)
                or _units(prefix[len(previous):]) < _MIN_GROWTH_UNITS):
            return None
        return prefix

    def poll(self, now_ms: int) -> dict[str, str | int] | None:
        """Return a new candidate snapshot, spending one bounded attempt, or None."""
        if not self._valid_time(now_ms):
            return None
        self._last_now_ms = now_ms
        current = self._current
        if current is None or self._attempts >= MAX_ATTEMPTS:
            return None
        if (self._last_attempt_ms is not None
                and now_ms - self._last_attempt_ms < MIN_INTERVAL_MS):
            return None
        text = self._observed_prefix()
        basis = "observed-prefix"
        if text is None:
            since = (self._first_observed_ms if self._last_attempt_ms is None
                     else self._last_attempt_ms)
            if now_ms - since < MAX_WAIT_MS:
                return None
            text = current["source_text"]
            if _units(text) < MIN_UNITS or text == self._last_candidate:
                return None
            basis = "max-wait"
        self._attempts += 1
        self._last_attempt_ms = now_ms
        self._last_candidate = text
        return {**current, "source_text": text, "source_basis": basis}

    def is_current(self, candidate: object) -> bool:
        """Reject late results unless revision, scope and full time range still match.

        Merely retaining a matching prefix after a newer revision is insufficient.
        Scheduler-added fields are ignored, just as unknown pipeline fields are.
        """
        current = self._current
        if current is None or type(candidate) is not dict:
            return False
        for field in _SCOPE_FIELDS:
            if type(candidate.get(field)) is not str or candidate[field] != current[field]:
                return False
        for field in ("source_revision", "start_ms", "end_ms"):
            if type(candidate.get(field)) is not int or candidate[field] != current[field]:
                return False
        text, basis = candidate.get("source_text"), candidate.get("source_basis")
        return (type(text) is str and len(text) <= _MAX_TEXT_UNITS
                and current["source_text"].startswith(text) and _units(text) >= MIN_UNITS
                and type(basis) is str and basis in _BASES)
