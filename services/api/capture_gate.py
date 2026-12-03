"""Stop-first NEW-TRACK admission policy; no stream, provider or session-state writes.

Gate generations are independent of sessions.version. Reads never materialize an
absent row. This is not live pause, audio resume, force-stop or recognizer reuse.
"""
import re
import time

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .retention import COMPLETION_GRACE_SECONDS, DAY
from .store import uid

MAX_SAFE_INTEGER = 9007199254740991
_SESSION_ID = re.compile(r"[A-Za-z0-9_-]{1,128}", re.ASCII)


class CaptureGateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_version: int = Field(ge=0, le=MAX_SAFE_INTEGER - 1)
    paused: bool
    confirmed: bool

    @field_validator("confirmed")
    @classmethod
    def confirmed_true(cls, value):
        if value is not True:
            raise ValueError("confirmation_required")
        return value


class CaptureGateDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    session_id: str
    paused: bool
    version: int = Field(ge=0, le=MAX_SAFE_INTEGER)
    scope: str = "new_tracks_only"
    requires_explicit_start: bool = True
    applies_after_all_tracks_ended: bool = True

    @field_validator("session_id")
    @classmethod
    def valid_id(cls, value):
        if _SESSION_ID.fullmatch(value) is None:
            raise ValueError("invalid_session_id")
        return value

    @field_validator("scope")
    @classmethod
    def exact_scope(cls, value):
        if value != "new_tracks_only":
            raise ValueError("invalid_scope")
        return value

    @field_validator("requires_explicit_start", "applies_after_all_tracks_ended")
    @classmethod
    def true_only(cls, value):
        if value is not True:
            raise ValueError("invalid_gate_boundary")
        return value


class CaptureGate:
    """Synchronous SQLite policy. Auth and every mutation fence share one lock.

    ``read``/``configure`` own their transactions. ``assert_admission`` and
    ``is_paused`` can reuse the track-insertion transaction. No callback here
    drains workers, reaps tracks, prepares retention rows or updates sessions.
    """

    def __init__(self, store, access, require_current_credential, APIError, max_session_seconds):
        self.store, self.access = store, access
        self.require_current_credential, self.APIError = require_current_credential, APIError
        self.max_session_seconds = max_session_seconds
        with store.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS session_capture_gates(
                session_id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
                paused INTEGER NOT NULL CHECK(typeof(paused)='integer' AND paused IN (0,1)),
                version INTEGER NOT NULL CHECK(typeof(version)='integer' AND
                    version BETWEEN 0 AND 9007199254740991))""")
            db.execute("""CREATE TABLE IF NOT EXISTS capture_gate_audit(
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                actor_id TEXT NOT NULL,
                paused INTEGER NOT NULL CHECK(paused IN (0,1)),
                version INTEGER NOT NULL CHECK(version BETWEEN 1 AND 9007199254740991),
                created REAL NOT NULL)""")

    def _error(self, status, code):
        raise self.APIError(status, code)

    def _authorized(self, db, sid, actor):
        # Invite viewers are not account credentials, even for their own session.
        if not actor.get("user_id") or not actor.get("hash"):
            self._error(404, "session_not_found")
        self.require_current_credential(actor, db)
        if (type(sid) is not str or _SESSION_ID.fullmatch(sid) is None
                or not all(self.access.can(actor["user_id"], actor["tenant_id"], sid, scope)
                           for scope in ("read", "control"))):
            self._error(404, "session_not_found")
        row = db.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
        if row is None:
            self._error(404, "session_not_found")
        # Pure expiry check: gate commands never trigger retention's live drain or
        # write session metadata. Retention was installed before this service.
        expires = row["expires_at"]
        if expires is None and row["retention_days"] > 0:
            expires = row["created"] + row["retention_days"] * DAY
        elif expires is None and row["completed"] and row["retention_completed_at"] is not None:
            expires = row["retention_completed_at"] + COMPLETION_GRACE_SECONDS
        if row["retention_blocked"] or (expires is not None and time.time() >= expires):
            self._error(410, "content_unavailable")
        return row

    @staticmethod
    def _current(db, sid):
        row = db.execute("SELECT paused,version FROM session_capture_gates WHERE session_id=?", (sid,)).fetchone()
        return (bool(row["paused"]), row["version"]) if row is not None else (False, 0)

    @staticmethod
    def _document(sid, paused, version):
        return CaptureGateDocument(session_id=sid, paused=paused, version=version).model_dump()

    def is_paused(self, sid, db=None):
        """Internal projection/admission hint only; never an authorization grant."""
        if db is not None:
            return self._current(db, sid)[0]
        with self.store.lock:
            return self._current(self.store.db, sid)[0]

    def assert_admission(self, sid, db=None):
        if self.is_paused(sid, db):
            self._error(409, "session_capture_paused")

    def read(self, sid, actor):
        with self.store.transaction() as db:
            self._authorized(db, sid, actor)
            return self._document(sid, *self._current(db, sid))

    def _audit(self, db, sid, actor, paused, version):
        # Only identity IDs, policy generation and time; no credential or content.
        db.execute("INSERT INTO capture_gate_audit(id,session_id,actor_id,paused,version,created) VALUES(?,?,?,?,?,?)",
                   (uid("cga"), sid, actor["user_id"], int(paused), version, time.time()))

    def configure(self, sid, body, actor):
        try:
            body = CaptureGateRequest.model_validate(body)
        except ValidationError:
            self._error(422, "invalid_capture_gate_request")
        with self.store.transaction() as db:
            row = self._authorized(db, sid, actor)
            if row["completed"]:
                self._error(409, "session_completed")
            if (row["state"] != "idle" or db.execute(
                    "SELECT 1 FROM tracks WHERE session_id=? AND state!='ended' LIMIT 1", (sid,)).fetchone()):
                self._error(409, "capture_gate_stop_required")
            if row["started_at"] is not None and time.time() >= row["started_at"] + self.max_session_seconds:
                self._error(409, "session_duration_exceeded")
            paused, version = self._current(db, sid)
            if version != body.expected_version:
                self._error(409, "capture_gate_version_conflict")
            if paused == body.paused:
                self._error(409, "capture_gate_already_set")
            next_version = version + 1
            db.execute("INSERT INTO session_capture_gates(session_id,paused,version) VALUES(?,?,?) "
                       "ON CONFLICT(session_id) DO UPDATE SET paused=excluded.paused,version=excluded.version",
                       (sid, int(body.paused), next_version))
            self._audit(db, sid, actor, body.paused, next_version)
            return self._document(sid, body.paused, next_version)


def install_capture_gate(app, store, access, identity, require_current_credential, APIError, settings):
    service = CaptureGate(store, access, require_current_credential, APIError, settings.max_session_seconds)
    router = APIRouter()

    def fixed_path(request):
        if request.query_params:
            raise APIError(422, "invalid_capture_gate_request")

    @router.get("/v1/sessions/{sid}/capture-gate", response_model=CaptureGateDocument)
    async def read_gate(sid: str, request: Request):
        actor = identity(request, viewer=True)
        fixed_path(request)
        return service.read(sid, actor)

    @router.post("/v1/sessions/{sid}/capture-gate", response_model=CaptureGateDocument)
    async def configure_gate(sid: str, request: Request):
        actor = identity(request, mutation=True, viewer=True)
        fixed_path(request)
        try:
            body = CaptureGateRequest.model_validate(await request.json())
        except (ValidationError, ValueError, UnicodeError):
            raise APIError(422, "invalid_capture_gate_request") from None
        # Request decoding awaited after initial authentication. The service
        # rechecks the presenting credential and selected scope inside the CAS.
        return service.configure(sid, body, actor)

    app.include_router(router)
    app.state.capture_gate = service
    return service
