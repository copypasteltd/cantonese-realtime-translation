"""Authorized bounded incremental polling, not SSE/WS or durable fanout.

Install with the session GET's identity and snapshot callbacks. Fixed-field SQLite
JSON1 revision snapshots commit inside writer transactions. No inference, audio,
listener, background task, SDK, or network is started here. Transient warnings
with no persisted segment row cannot be reconstructed by these triggers.
"""
import json
import re
import sqlite3

from fastapi import Request
from fastapi.responses import JSONResponse

MAX_EVENTS = 1000
RETENTION_SECONDS = 60
MAX_CURSOR = 9223372036854775807
_DECIMAL = re.compile(r"(?:0|[1-9][0-9]{0,18})\Z", re.ASCII)

# All identifiers, keys and branches below are literal application schema.
# User text is supplied only as NEW.column values to json_object, never SQL.
_SCHEMA = """
CREATE TABLE IF NOT EXISTS session_events(
    event_cursor INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    track_id TEXT REFERENCES tracks(id) ON DELETE CASCADE,
    segment_id TEXT REFERENCES segments(id) ON DELETE CASCADE,
    type TEXT NOT NULL CHECK(type IN ('asr.final','translation.final','warning','session.state')),
    payload JSON NOT NULL CHECK(json_valid(payload) AND json_type(payload)='object'),
    created REAL NOT NULL DEFAULT ((julianday('now')-2440587.5)*86400.0)
);
CREATE INDEX IF NOT EXISTS session_events_session_cursor
    ON session_events(session_id,event_cursor);
CREATE TABLE IF NOT EXISTS session_event_heads(
    session_id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
    latest_cursor INTEGER NOT NULL DEFAULT 0,
    trimmed_cursor INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO session_event_heads(session_id) SELECT id FROM sessions;
CREATE TRIGGER IF NOT EXISTS session_events_session_insert
AFTER INSERT ON sessions BEGIN
    INSERT INTO session_event_heads(session_id) VALUES(NEW.id);
END;
CREATE TRIGGER IF NOT EXISTS session_events_immutable
BEFORE UPDATE ON session_events BEGIN
    SELECT RAISE(ABORT,'session_events_are_immutable');
END;
CREATE TRIGGER IF NOT EXISTS session_events_deleted
AFTER DELETE ON session_events BEGIN
    UPDATE session_event_heads
    SET trimmed_cursor=MAX(trimmed_cursor,OLD.event_cursor)
    WHERE session_id=OLD.session_id;
END;
CREATE TRIGGER IF NOT EXISTS session_events_inserted
AFTER INSERT ON session_events BEGIN
    INSERT INTO session_event_heads(session_id,latest_cursor)
        VALUES(NEW.session_id,NEW.event_cursor)
        ON CONFLICT(session_id) DO UPDATE
        SET latest_cursor=MAX(latest_cursor,NEW.event_cursor);
    DELETE FROM session_events
    WHERE session_id=NEW.session_id
      AND created <= (julianday('now')-2440587.5)*86400.0-60;
    DELETE FROM session_events
    WHERE session_id=NEW.session_id AND event_cursor IN (
        SELECT event_cursor FROM session_events
        WHERE session_id=NEW.session_id ORDER BY event_cursor DESC LIMIT -1 OFFSET 1000
    );
END;
CREATE TRIGGER IF NOT EXISTS session_events_state_update
AFTER UPDATE OF state,completed ON sessions
WHEN NEW.state IS NOT OLD.state OR NEW.completed IS NOT OLD.completed
BEGIN
    INSERT INTO session_events(session_id,type,payload)
    VALUES(NEW.id,'session.state',json_object(
        'session_id',NEW.id,'state',NEW.state,'version',NEW.version,
        'completed',json(CASE WHEN NEW.completed THEN 'true' ELSE 'false' END)
    ));
END;
"""

# No SELECT from segments at replay time: old revisions never acquire new text.
_SEGMENT_PAYLOAD = """json_object(
    'session_id',NEW.session_id,'track_id',NEW.track_id,'segment_id',NEW.id,
    'revision',NEW.revision,'source_revision',NEW.source_revision,
    'start_ms',NEW.start_ms,'end_ms',NEW.end_ms,
    'source_text',NEW.source_text,'translated_text',NEW.translated_text,
    'is_final',json(CASE WHEN NEW.is_final THEN 'true' ELSE 'false' END),
    'model_profile_version',NEW.model_profile_version,
    'translation_state',NEW.translation_state
)"""
_WARNING_PAYLOAD = """json_set(""" + _SEGMENT_PAYLOAD + """,
    '$.code',CASE NEW.translation_state
        WHEN 'failed' THEN 'translation_failed'
        WHEN 'skipped_backpressure' THEN 'translation_queue_full' END,
    '$.retryable',json('true')
)"""
# Completed MT inserts yield ASR then MT snapshots; failed/backpressure inserts
# yield ASR then warning. Unknown translation states produce no guessed type.
_INSERT_TRIGGER = """
CREATE TRIGGER IF NOT EXISTS session_events_segment_insert
AFTER INSERT ON segments WHEN NEW.is_final=1 BEGIN
    INSERT INTO session_events(session_id,track_id,segment_id,type,payload)
    SELECT NEW.session_id,NEW.track_id,NEW.id,'asr.final',""" + _SEGMENT_PAYLOAD + """
    WHERE NEW.translation_state IN ('pending','complete','failed','skipped_backpressure');
    INSERT INTO session_events(session_id,track_id,segment_id,type,payload)
    SELECT NEW.session_id,NEW.track_id,NEW.id,'translation.final',""" + _SEGMENT_PAYLOAD + """
    WHERE NEW.translation_state='complete' AND NEW.translated_text IS NOT NULL;
    INSERT INTO session_events(session_id,track_id,segment_id,type,payload)
    SELECT NEW.session_id,NEW.track_id,NEW.id,'warning',""" + _WARNING_PAYLOAD + """
    WHERE NEW.translation_state IN ('failed','skipped_backpressure');
END;
"""
_UPDATE_TRIGGER = """
CREATE TRIGGER IF NOT EXISTS session_events_segment_update
AFTER UPDATE ON segments
WHEN NEW.is_final=1 AND (
    NEW.revision IS NOT OLD.revision OR NEW.source_revision IS NOT OLD.source_revision
    OR NEW.start_ms IS NOT OLD.start_ms OR NEW.end_ms IS NOT OLD.end_ms
    OR NEW.source_text IS NOT OLD.source_text OR NEW.translated_text IS NOT OLD.translated_text
    OR NEW.is_final IS NOT OLD.is_final
    OR NEW.model_profile_version IS NOT OLD.model_profile_version
    OR NEW.translation_state IS NOT OLD.translation_state
) BEGIN
    INSERT INTO session_events(session_id,track_id,segment_id,type,payload)
    SELECT NEW.session_id,NEW.track_id,NEW.id,'asr.final',""" + _SEGMENT_PAYLOAD + """
    WHERE NEW.translation_state='pending';
    INSERT INTO session_events(session_id,track_id,segment_id,type,payload)
    SELECT NEW.session_id,NEW.track_id,NEW.id,'translation.final',""" + _SEGMENT_PAYLOAD + """
    WHERE NEW.translation_state='complete' AND NEW.translated_text IS NOT NULL;
    INSERT INTO session_events(session_id,track_id,segment_id,type,payload)
    SELECT NEW.session_id,NEW.track_id,NEW.id,'warning',""" + _WARNING_PAYLOAD + """
    WHERE NEW.translation_state IN ('failed','skipped_backpressure');
END;
"""
_TRIM = """
DELETE FROM session_events
WHERE session_id=? AND (
    created <= (julianday('now')-2440587.5)*86400.0-60
    OR event_cursor IN (
        SELECT event_cursor FROM session_events WHERE session_id=?
        ORDER BY event_cursor DESC LIMIT -1 OFFSET 1000
    )
)
"""


def _install_schema(store):
    with store.lock:
        if store.db.in_transaction:
            raise RuntimeError("install_events requires an idle SQLite connection")
        if store.db.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise RuntimeError("install_events requires SQLite foreign_keys=ON")
        try:
            store.db.execute("SELECT json_object('json1',1)").fetchone()
            store.db.executescript("BEGIN IMMEDIATE;" + _SCHEMA + _INSERT_TRIGGER + _UPDATE_TRIGGER + "COMMIT;")
        except sqlite3.Error:
            if store.db.in_transaction:
                store.db.rollback()
            raise


def _query(request, APIError):
    items = request.query_params.multi_items()
    if any(key not in ("after", "limit") for key, _ in items) or len({key for key, _ in items}) != len(items):
        raise APIError(400, "invalid_event_query")
    after = request.query_params.get("after", "0")
    limit = request.query_params.get("limit", "100")
    if not _DECIMAL.fullmatch(after) or int(after) > MAX_CURSOR:
        raise APIError(400, "invalid_event_cursor")
    if not _DECIMAL.fullmatch(limit) or not 1 <= int(limit) <= 100:
        raise APIError(400, "invalid_event_limit")
    return int(after), int(limit)


def install_events(app, store, identity, owner, APIError, snapshot):
    """Install triggers and GET polling with create_app-compatible callbacks.

    Prefer app.state.authorize_session_read(request,sid) for membership-aware
    owner/viewer reads, else use the existing owner/limited-viewer identity path.
    app.state.assert_content_available(sid), when supplied, is synchronous and
    must reject expired/deleted content. With no gate, every read uses snapshot
    so the existing session GET retention policy cannot be bypassed. Always
    reauthorize after awaiting snapshot; never await under a SQLite lock.
    """
    _install_schema(store)

    def authorize(request, session_id):
        user = identity(request, viewer=True)
        helper = getattr(app.state, "authorize_session_read", None)
        if callable(helper):
            helper(request, session_id)
        else:
            row = store.one("SELECT id,owner_id,tenant_id FROM sessions WHERE id=?", (session_id,))
            if not row:
                raise APIError(404, "session_not_found")
            if user.get("viewer_session") is not None:
                if user["viewer_session"] != session_id:
                    raise APIError(404, "session_not_found")
            elif user.get("user_id") == row["owner_id"] and user.get("tenant_id") == row["tenant_id"]:
                owner(request, session_id)
            else:
                raise APIError(404, "session_not_found")
        gate = getattr(app.state, "assert_content_available", None)
        if callable(gate):
            gate(session_id)
        if not store.one("SELECT id FROM sessions WHERE id=?", (session_id,)):
            raise APIError(404, "session_not_found")
        return user

    @app.get("/v1/sessions/{session_id}/events")
    async def get_events(session_id: str, request: Request):
        authorize(request, session_id)
        after, limit = _query(request, APIError)
        with store.transaction() as db:
            # Scope first; never ask for global MAX or another session's cursor.
            if not db.execute("SELECT 1 FROM sessions WHERE id=?", (session_id,)).fetchone():
                raise APIError(404, "session_not_found")
            db.execute(_TRIM, (session_id, session_id))
            head = db.execute(
                "SELECT latest_cursor,trimmed_cursor FROM session_event_heads WHERE session_id=?", (session_id,)
            ).fetchone()
            latest, trimmed = (head[0], head[1]) if head else (0, 0)
            known = after == latest or bool(db.execute(
                "SELECT 1 FROM session_events WHERE session_id=? AND event_cursor=?", (session_id, after)
            ).fetchone())
            resync = after != 0 and (after < trimmed or after > latest or not known)
            rows = [] if after == 0 or resync else db.execute(
                "SELECT event_cursor,type,payload,created FROM session_events "
                "WHERE session_id=? AND event_cursor>? AND event_cursor<=? ORDER BY event_cursor LIMIT ?",
                (session_id, after, latest, limit),
            ).fetchall()

        # Capture cursor BEFORE callback yields (it may read data before awaiting
        # readiness). Moving to a later cursor could skip concurrent revisions.
        # A newer snapshot may repeat a revision on next poll; it cannot lose one.
        gate = getattr(app.state, "assert_content_available", None)
        result = None
        if after == 0 or resync or not callable(gate):
            result = await snapshot(session_id)
        user = authorize(request, session_id)  # expiry, revoke, deletion, tenant/role
        events = []
        for row in rows:
            cursor = str(row["event_cursor"])
            events.append({**json.loads(row["payload"]), "type": row["type"],
                           "event_id": "evt_" + cursor, "cursor": cursor, "created": row["created"]})
        response = {"events": events, "cursor": str(rows[-1]["event_cursor"] if rows else latest),
                    "resync_required": resync}
        live = getattr(app.state, "live_partial_segments", None)
        if callable(live):
            # Projection is current volatile source only; it never consumes a durable cursor.
            response["partial_segments"] = live(session_id)
        drafts = getattr(app.state, "live_translation_drafts", None)
        if callable(drafts):
            response["translation_drafts"] = drafts(session_id)
        if after == 0 or resync:
            project = getattr(app.state, "project_session_snapshot", None)
            response["snapshot"] = project(user, result) if callable(project) else result
        return JSONResponse(response, headers={"Cache-Control": "no-store"})

    return get_events
