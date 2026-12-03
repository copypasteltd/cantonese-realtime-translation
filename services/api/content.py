"""Optional owner-only transcript history/review routes; no application import or startup.

The installer returns content_for_session(sid), a trusted internal snapshot decorator.
It never replaces machine fields. Call only after the caller has authorized the session.
"""
import hashlib
import html
import json
import unicodedata
from contextlib import contextmanager
from typing import Literal

from fastapi import Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from .history_pages import parse_history_request, read_history_page

MAX_TEXT_CHARS = 20000
MAX_EXPORT_SEGMENTS = 10000
MAX_TIMESTAMP_MS = 359999999  # 99:59:59.999, segment-relative timestamps only.


class HumanEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_edit_version: int = Field(ge=0, le=2147483646)
    source_text: str | None = Field(default=None, max_length=MAX_TEXT_CHARS)
    translated_text: str | None = Field(default=None, max_length=MAX_TEXT_CHARS)
    reason: str | None = Field(default=None, max_length=1000)

    @field_validator("source_text", "translated_text", "reason")
    @classmethod
    def valid_text(cls, value):
        if value is None:
            raise ValueError("text must be a nonblank Unicode string")
        value.encode("utf-8", "strict")
        if (any(unicodedata.category(c) == "Cc" and c not in "\t\r\n" for c in value)
                or not any(not c.isspace() and unicodedata.category(c)[0] not in "CZ" for c in value)):
            raise ValueError("text must be a nonblank Unicode string")
        return value

    @model_validator(mode="after")
    def has_text(self):
        if not self.model_fields_set.intersection({"source_text", "translated_text"}):
            raise ValueError("at least one text field is required")
        return self


_SCHEMA = """
CREATE TABLE IF NOT EXISTS transcript_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    segment_id TEXT NOT NULL REFERENCES segments(id) ON DELETE CASCADE,
    track_id TEXT NOT NULL,
    start_ms INTEGER NOT NULL,
    end_ms INTEGER NOT NULL,
    source_text TEXT NOT NULL,
    translated_text TEXT,
    revision INTEGER NOT NULL,
    source_revision INTEGER NOT NULL,
    model_profile_version TEXT NOT NULL,
    is_final INTEGER NOT NULL,
    translation_state TEXT NOT NULL,
    operation TEXT NOT NULL CHECK(operation IN ('insert','update','baseline')),
    captured_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS content_history_segment
    ON transcript_history(session_id, segment_id, id);
CREATE TABLE IF NOT EXISTS human_edits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    segment_id TEXT NOT NULL REFERENCES segments(id) ON DELETE CASCADE,
    edit_version INTEGER NOT NULL CHECK(edit_version > 0),
    machine_revision INTEGER NOT NULL,
    source_revision INTEGER NOT NULL,
    source_text TEXT,
    translated_text TEXT,
    author_id TEXT NOT NULL,
    reason TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK(source_text IS NOT NULL OR translated_text IS NOT NULL),
    UNIQUE(session_id, segment_id, edit_version)
);
CREATE INDEX IF NOT EXISTS content_edit_latest
    ON human_edits(session_id, segment_id, edit_version DESC);
CREATE INDEX IF NOT EXISTS content_edit_page
    ON human_edits(session_id, segment_id, id);
CREATE TRIGGER IF NOT EXISTS content_history_immutable
BEFORE UPDATE ON transcript_history BEGIN
    SELECT RAISE(ABORT, 'machine history is immutable');
END;
CREATE TRIGGER IF NOT EXISTS content_edits_immutable
BEFORE UPDATE ON human_edits BEGIN
    SELECT RAISE(ABORT, 'human edit history is immutable');
END;
CREATE TRIGGER IF NOT EXISTS content_segments_insert
AFTER INSERT ON segments BEGIN
    INSERT INTO transcript_history(session_id,segment_id,track_id,start_ms,end_ms,
        source_text,translated_text,revision,source_revision,model_profile_version,
        is_final,translation_state,operation,captured_at)
    VALUES(NEW.session_id,NEW.id,NEW.track_id,NEW.start_ms,NEW.end_ms,NEW.source_text,
        NEW.translated_text,NEW.revision,NEW.source_revision,NEW.model_profile_version,
        NEW.is_final,NEW.translation_state,'insert',CURRENT_TIMESTAMP);
END;
CREATE TRIGGER IF NOT EXISTS content_segments_update
AFTER UPDATE ON segments
WHEN OLD.source_text IS NOT NEW.source_text OR OLD.translated_text IS NOT NEW.translated_text
    OR OLD.revision IS NOT NEW.revision OR OLD.source_revision IS NOT NEW.source_revision
    OR OLD.model_profile_version IS NOT NEW.model_profile_version
    OR OLD.is_final IS NOT NEW.is_final OR OLD.translation_state IS NOT NEW.translation_state
    OR OLD.start_ms IS NOT NEW.start_ms OR OLD.end_ms IS NOT NEW.end_ms
BEGIN
    INSERT INTO transcript_history(session_id,segment_id,track_id,start_ms,end_ms,
        source_text,translated_text,revision,source_revision,model_profile_version,
        is_final,translation_state,operation,captured_at)
    VALUES(NEW.session_id,NEW.id,NEW.track_id,NEW.start_ms,NEW.end_ms,NEW.source_text,
        NEW.translated_text,NEW.revision,NEW.source_revision,NEW.model_profile_version,
        NEW.is_final,NEW.translation_state,'update',CURRENT_TIMESTAMP);
END;
"""

_LATEST = """
SELECT e.* FROM human_edits e
WHERE e.session_id=? AND e.edit_version=(
    SELECT MAX(newer.edit_version) FROM human_edits newer
    WHERE newer.session_id=e.session_id AND newer.segment_id=e.segment_id)
"""


def _machine(row):
    value = dict(row)
    value["segment_id"] = value.get("segment_id", value["id"])
    value["is_final"] = bool(value["is_final"])
    return value


def _decorated(machine, edit):
    source = edit["source_text"] if edit and edit["source_text"] is not None else machine["source_text"]
    translated = edit["translated_text"] if edit and edit["translated_text"] is not None else machine["translated_text"]
    version = edit["edit_version"] if edit else 0
    return {"human_edit": edit, "edit_version": version, "human_edit_version": version,
            "effective_source_text": source, "effective_translated_text": translated,
            "reviewed_source_text": source, "reviewed_translated_text": translated}


def _stamp(ms, separator):
    hours, remainder = divmod(ms, 3600000)
    minutes, remainder = divmod(remainder, 60000)
    seconds, millis = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02}{separator}{millis:03}"


def _cue_text(value):
    # One physical cue line per field. Escape markup/entities/arrow, rather than
    # guessing which HTML-like input is safe for a WebVTT or SRT consumer.
    return html.escape(" ".join(str(value or "").split()), quote=True)


def install_content(app, store, identity, owner, APIError):
    """Install once; owner must use identity(request, mutation, viewer=False).

    Return a synchronous authorized-caller-only decorator indexed by segment ID.
    No imports from app/store/streaming and no settings or provider access.
    """
    installed = getattr(app.state, "content_for_session", None)
    if installed is not None:
        return installed
    # An additive, atomic schema migration; legacy machine rows are untouched.
    with store.lock:
        try:
            store.db.executescript("BEGIN IMMEDIATE;\n" + _SCHEMA)
            store.db.execute("""
                INSERT INTO transcript_history(session_id,segment_id,track_id,start_ms,end_ms,
                    source_text,translated_text,revision,source_revision,model_profile_version,
                    is_final,translation_state,operation,captured_at)
                SELECT s.session_id,s.id,s.track_id,s.start_ms,s.end_ms,s.source_text,
                    s.translated_text,s.revision,s.source_revision,s.model_profile_version,
                    s.is_final,s.translation_state,'baseline',CURRENT_TIMESTAMP FROM segments s
                WHERE NOT EXISTS(SELECT 1 FROM transcript_history h WHERE h.segment_id=s.id)
            """)
            store.db.execute("COMMIT")
        except BaseException:
            if store.db.in_transaction:
                store.db.execute("ROLLBACK")
            raise

    @contextmanager
    def read_snapshot():
        # Same connection + lock as ingestion. BEGIN, not a second connection or
        # independently fetched rows: machine and human data have one DB snapshot.
        with store.lock:
            store.db.execute("BEGIN")
            try:
                yield store.db
                store.db.execute("COMMIT")
            except BaseException:
                store.db.execute("ROLLBACK")
                raise

    def segment(db, sid, seg):
        row = db.execute("SELECT * FROM segments WHERE id=? AND session_id=?", (seg, sid)).fetchone()
        if row is None:
            raise APIError(404, "segment_not_found")
        return dict(row)

    def content_for_session(sid):
        with read_snapshot() as db:
            edits = {r["segment_id"]: dict(r) for r in db.execute(_LATEST, (sid,))}
            return {r["id"]: _decorated(r, edits.get(r["id"])) for r in db.execute(
                "SELECT * FROM segments WHERE session_id=? ORDER BY start_ms,id", (sid,))}

    @app.get("/v1/sessions/{sid}/segments/{seg}/history")
    async def history(sid: str, seg: str, request: Request,
                      page_size: str | None = Query(default=None), machine_after: str | None = Query(default=None),
                      human_after: str | None = Query(default=None), history_version: str | None = Query(default=None)):
        owner(request, sid)  # Prepare lazy retention before the read-only snapshot begins.
        options = parse_history_request(page_size, machine_after, human_after, history_version, APIError)
        with read_snapshot() as db:
            owner(request, sid)
            current = segment(db, sid, seg)
            if options is not None:
                return read_history_page(db, current, sid, seg, options, APIError)
            rows = [_machine(r) for r in db.execute(
                "SELECT * FROM transcript_history WHERE session_id=? AND segment_id=? ORDER BY id", (sid, seg))]
            edits = [dict(r) for r in db.execute(
                "SELECT * FROM human_edits WHERE session_id=? AND segment_id=? ORDER BY edit_version", (sid, seg))]
        return {"session_id": sid, "segment_id": seg, "machine": _machine(current),
                "history": rows, "human_edits": edits,
                "edit_version": edits[-1]["edit_version"] if edits else 0}

    @app.get("/v1/sessions/{sid}/segments/{seg}/edits")
    async def get_edits(sid: str, seg: str, request: Request):
        owner(request, sid)
        with read_snapshot() as db:
            owner(request, sid)
            segment(db, sid, seg)
            rows = [dict(r) for r in db.execute(
                "SELECT * FROM human_edits WHERE session_id=? AND segment_id=? ORDER BY edit_version", (sid, seg))]
        return {"session_id": sid, "segment_id": seg, "human_edits": rows,
                "edit_version": rows[-1]["edit_version"] if rows else 0}

    @app.post("/v1/sessions/{sid}/segments/{seg}/edits", status_code=201)
    async def edit(sid: str, seg: str, body: HumanEdit, request: Request):
        with store.transaction() as db:
            # Recheck owner, credential, CSRF and current segment inside CAS txn.
            user, _ = owner(request, sid, mutation=True)
            machine = segment(db, sid, seg)
            latest = db.execute("SELECT * FROM human_edits WHERE session_id=? AND segment_id=? ORDER BY edit_version DESC LIMIT 1", (sid, seg)).fetchone()
            actual = latest["edit_version"] if latest else 0
            if actual != body.expected_edit_version:
                raise APIError(409, "edit_version_conflict")
            # Persist overrides, not a copy of every machine field. A partial edit
            # retains earlier human overrides while untouched fields follow machine.
            source = body.source_text if "source_text" in body.model_fields_set else (latest["source_text"] if latest else None)
            translated = body.translated_text if "translated_text" in body.model_fields_set else (latest["translated_text"] if latest else None)
            cursor = db.execute("""INSERT INTO human_edits(session_id,segment_id,edit_version,
                machine_revision,source_revision,source_text,translated_text,author_id,reason)
                SELECT ?,?,?,?,?,?,?,?,? WHERE
                COALESCE((SELECT MAX(edit_version) FROM human_edits WHERE session_id=? AND segment_id=?),0)=?
                """, (sid, seg, actual + 1, machine["revision"], machine["source_revision"],
                       source, translated, user["user_id"], body.reason, sid, seg, body.expected_edit_version))
            if cursor.rowcount != 1:
                raise APIError(409, "edit_version_conflict")
            saved = dict(db.execute("SELECT * FROM human_edits WHERE id=?", (cursor.lastrowid,)).fetchone())
        return {"session_id": sid, "segment_id": seg, "edit_version": saved["edit_version"], "human_edit": saved}

    @app.get("/v1/sessions/{sid}/search")
    async def search(sid: str, request: Request, q: str = Query(min_length=1, max_length=500),
                     limit: int = Query(default=50, ge=1, le=100), offset: int = Query(default=0, ge=0, le=1000000)):
        try:
            q.encode("utf-8", "strict")
        except UnicodeError:
            raise APIError(422, "invalid_query")
        if not q.strip():
            raise APIError(422, "invalid_query")
        pattern = "%" + q.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
        owner(request, sid)
        with read_snapshot() as db:
            owner(request, sid)
            rows = db.execute("""SELECT s.* FROM segments s LEFT JOIN human_edits e
                ON e.session_id=s.session_id AND e.segment_id=s.id AND e.edit_version=(
                    SELECT MAX(h.edit_version) FROM human_edits h WHERE h.session_id=s.session_id AND h.segment_id=s.id)
                WHERE s.session_id=? AND (s.source_text LIKE ? ESCAPE '!' OR s.translated_text LIKE ? ESCAPE '!'
                    OR e.source_text LIKE ? ESCAPE '!' OR e.translated_text LIKE ? ESCAPE '!')
                ORDER BY s.start_ms,s.id LIMIT ? OFFSET ?""", (sid, pattern, pattern, pattern, pattern, limit, offset)).fetchall()
            edits = {r["segment_id"]: dict(r) for r in db.execute(_LATEST, (sid,))}
            matches = [{**_machine(r), **_decorated(r, edits.get(r["id"]))} for r in rows]
        return {"session_id": sid, "q": q, "limit": limit, "offset": offset, "segments": matches}

    @app.get("/v1/sessions/{sid}/transcript/export")
    async def export(sid: str, request: Request, format: Literal["txt", "json", "srt", "vtt"] = "txt",
                     edition: Literal["machine", "reviewed"] = "machine"):
        owner(request, sid)
        with read_snapshot() as db:
            _, session = owner(request, sid)
            rows = db.execute("SELECT * FROM segments WHERE session_id=? ORDER BY start_ms,id LIMIT ?",
                              (sid, MAX_EXPORT_SEGMENTS + 1)).fetchall()
            if len(rows) > MAX_EXPORT_SEGMENTS:
                raise APIError(413, "transcript_too_large")
            edits = {r["segment_id"]: dict(r) for r in db.execute(_LATEST, (sid,))}
            segments = []
            for row in rows:
                machine = _machine(row)
                human = edits.get(row["id"])
                decoration = _decorated(machine, human if edition == "reviewed" else None)
                segments.append({"segment_id": row["id"], "track_id": row["track_id"],
                    "start_ms": row["start_ms"], "end_ms": row["end_ms"],
                    "source_text": decoration["effective_source_text"],
                    "translated_text": decoration["effective_translated_text"],
                    "origin": "human" if human and edition == "reviewed" else "machine",
                    "machine": machine, "human_edit": human})
            snapshot = {"session_id": sid, "title": session["title"], "edition": edition,
                        "segments": segments}
            canonical = json.dumps(snapshot, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            version = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        headers = {"X-Result-Version": version, "Cache-Control": "no-store",
                   "X-Content-Type-Options": "nosniff",
                   "Content-Disposition": 'attachment; filename="transcript.' + format + '"'}
        if format == "json":
            return JSONResponse({**snapshot, "result_version": version}, headers=headers)
        if format == "txt":
            lines = [snapshot["title"]]
            for item in segments:
                lines.append(f"[{item['start_ms']}-{item['end_ms']}] [{item['origin']}] " + item["source_text"])
                if item["translated_text"]:
                    lines.append(item["translated_text"])
            return Response("\n".join(lines) + "\n", media_type="text/plain", headers=headers)
        cues = []
        separator = "," if format == "srt" else "."
        for item in segments:
            start, end = item["start_ms"], item["end_ms"]
            if type(start) is not int or type(end) is not int or not 0 <= start < end <= MAX_TIMESTAMP_MS:
                raise APIError(422, "invalid_segment_time")
            texts = [_cue_text(item["source_text"]), _cue_text(item["translated_text"])]
            texts = [text for text in texts if text]
            if not texts:
                continue
            cues.append(str(len(cues) + 1) + "\n" + _stamp(start, separator) + " --> " + _stamp(end, separator)
                        + "\n[" + item["origin"] + "] " + "\n".join(texts))
        body = ("WEBVTT\n\n" if format == "vtt" else "") + "\n\n".join(cues) + ("\n" if cues else "")
        return Response(body, media_type="text/vtt" if format == "vtt" else "application/x-subrip", headers=headers)

    app.state.content_for_session = content_for_session
    return content_for_session
