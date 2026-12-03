"""Independent Python oracle for native caption contracts, NOT native execution."""
from __future__ import annotations

import copy
import re
import unicodedata

SAFE_INTEGER = (1 << 53) - 1
MAX_DURABLE = 10000
MAX_PARTIALS = 64
MAX_TRACKS = 100
IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,128}", re.ASCII)


class ProjectionRejected(ValueError):
    pass


def reject():
    raise ProjectionRejected("invalid_caption_projection")


def identifier(value):
    return type(value) is str and IDENTIFIER.fullmatch(value) is not None


def integer(value, minimum=0):
    return type(value) is int and minimum <= value <= SAFE_INTEGER


def text(value, maximum, *, nonblank=False):
    return (type(value) is str and len(value) <= maximum
            and (not nonblank or bool(value.strip()))
            and not any(unicodedata.category(char) in {"Cc", "Cf", "Cs"} for char in value))


def key(row):
    return row["track_id"], row["segment_id"]


def project(snapshot, expected_session):
    """Validate all rows before producing independent durable and live copies."""
    if (not identifier(expected_session) or type(snapshot) is not dict
            or snapshot.get("id") != expected_session):
        reject()
    tracks = snapshot.get("tracks")
    rows = snapshot.get("segments")
    partials = snapshot.get("partial_segments", [])
    if (type(tracks) is not list or len(tracks) > MAX_TRACKS
            or type(rows) is not list or len(rows) > MAX_DURABLE
            or type(partials) is not list or len(partials) > MAX_PARTIALS):
        reject()
    known = set()
    for track in tracks:
        if type(track) is not dict or not identifier(track.get("id")) or track["id"] in known:
            reject()
        known.add(track["id"])

    def row(value, final):
        if type(value) is not dict:
            reject()
        segment = value.get("segment_id", value.get("id"))
        if (not identifier(segment) or not identifier(value.get("track_id"))
                or value["track_id"] not in known
                or value.get("id", segment) != segment
                or value.get("session_id", expected_session) != expected_session
                or value.get("is_final") is not final
                or not integer(value.get("revision"), 1)
                or not integer(value.get("source_revision"), 1)
                or not integer(value.get("start_ms")) or not integer(value.get("end_ms"))
                or value["end_ms"] < value["start_ms"]
                or not text(value.get("source_text"), 2000, nonblank=True)):
            reject()
        translated = value.get("translated_text")
        if translated is not None and not text(translated, 4000):
            reject()
        if not final:
            if (translated is not None or value["revision"] != value["source_revision"]
                    or "cursor" in value or "event_id" in value
                    or value.get("type", "asr.partial") != "asr.partial"):
                reject()
        profile = value.get("model_profile_version")
        if profile is not None and not identifier(profile):
            reject()
        return {**copy.deepcopy(value), "id": segment, "segment_id": segment,
                "session_id": expected_session}

    durable, live, seen_keys, seen_tracks = [], [], set(), set()
    for value in rows:
        parsed = row(value, True)
        if key(parsed) in seen_keys:
            reject()
        seen_keys.add(key(parsed))
        durable.append(parsed)
    for value in partials:
        parsed = row(value, False)
        if parsed["track_id"] in seen_tracks:
            reject()
        seen_tracks.add(parsed["track_id"])
        if key(parsed) not in seen_keys:
            live.append(parsed)
    sort_key = lambda value: (value["start_ms"], value["track_id"], value["segment_id"])
    return {"segments": sorted(durable, key=sort_key), "partial_segments": sorted(live, key=sort_key)}


class ScopedProjection:
    """A finite request-order oracle; a model of requirements, not a client port."""
    def __init__(self):
        self.generation = 0
        self.serial = 0
        self.owner = None
        self.session = None
        self.value = {"segments": [], "partial_segments": []}

    def reset(self, owner=None, session=None):
        self.generation += 1
        self.serial += 1
        self.owner, self.session = owner, session
        self.value = {"segments": [], "partial_segments": []}

    def begin(self):
        self.serial += 1
        return self.generation, self.serial, self.owner, self.session

    def current(self, ticket):
        return ticket == (self.generation, self.serial, self.owner, self.session)

    def accept(self, ticket, snapshot):
        if not self.current(ticket) or self.owner is None or self.session is None:
            return False
        next_value = project(snapshot, self.session)
        if not self.current(ticket):
            return False
        self.value = next_value
        return True

    def authoritative_revocation(self, ticket):
        """Actor/transport-confirmed current credential loss, not a stale generic HTTP error.

        A Stop/new read may change rendering serial, but cannot revive a credential
        already invalidated inside the same API identity. Different identities still win.
        """
        generation, _, owner, session = ticket
        if (generation, owner, session) != (self.generation, self.owner, self.session):
            return False
        self.reset()
        return True

    def failed(self, ticket, status=None):
        if not self.current(ticket):
            return False
        if status in {401, 403, 404, 410}:
            self.value = {"segments": [], "partial_segments": []}
            self.session = None
            self.generation += 1
            if status == 401:
                self.owner = None
        else:
            self.value = {"segments": copy.deepcopy(self.value["segments"]), "partial_segments": []}
        return True
