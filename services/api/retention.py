"""Local SQLite content retention; no audio objects, network, workers or log reads.

Integration is explicit: initialize_session after creation, complete after the
existing completion CAS, check_session before snapshots/exports/stream admission,
and sweep from an existing maintenance hook (never a new periodic process).
Expired live sessions are blocked, not deleted. The lead must call manager
begin_drain for their contexts, then sweep again after every track has ended.

Deletion receipts attest only to an atomic logical deletion in this SQLite DB.
Backups, WAL/free-page secure erasure, downloaded exports and any future object
storage need separate retention/deletion contracts. Zero days means a session-
lifetime TTL, not a claim that SQLite transcripts become RAM-only. Original
audio is not persisted here and no recording object is implemented.
"""
import hashlib
import hmac
import json
import math
import secrets
import time

from fastapi import Request, Response
from pydantic import BaseModel, ConfigDict, Field


DAY = 86400
DEFAULT_RETENTION_DAYS = 30
COMPLETION_GRACE_SECONDS = 60
MAX_SWEEP_BUDGET = 50
NEEDS_CONTRACT = (
    "database_backups", "exported_files", "object_storage", "physical_sqlite_erasure",
)
# Never select a title, transcript, frame or other content into policy metadata.
_INTERNAL_OWNER = object()
_COLUMNS = (
    "id,owner_id,tenant_id,version,state,completed,created,retention_days,"
    "expires_at,retention_blocked,retention_completed_at"
)


class RetentionError(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code
        super().__init__(code)


def _days(value):
    if type(value) is not int or not 0 <= value <= 365:
        raise RetentionError(422, "invalid_retention_days")
    return value


def _now(value):
    value = time.time() if value is None else value
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise RetentionError(422, "invalid_retention_time")
    return float(value)


def _scope(kind, *parts):
    encoded = json.dumps(["retention-v1", kind, *parts], separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _identity(owner):
    if not hasattr(owner, "get"):
        raise RetentionError(404, "session_not_found")
    user_id, tenant_id = owner.get("user_id"), owner.get("tenant_id")
    if not isinstance(user_id, str) or not user_id or not isinstance(tenant_id, str) or not tenant_id:
        raise RetentionError(404, "session_not_found")
    return user_id, tenant_id


class ConfigureRetention(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    retention_days: int = Field(ge=0, le=365)
    expected_version: int = Field(ge=1)


class RetentionPolicy:
    """Additive Store migration and synchronous, transaction-locked deletion.

    All public owner operations require the authenticated identity mapping with
    both user_id and tenant_id. Internal lifecycle hooks are not HTTP authority.
    Mutation hooks own a transaction: call them outside Store.transaction().
    check_session alone can reuse the caller's locked stream transaction.
    """

    def __init__(self, store):
        self.store = store
        self._sweep_cursor = None
        with store.transaction() as db:
            columns = {row[1] for row in db.execute("PRAGMA table_info(sessions)")}
            for name, definition in (
                ("retention_days", "INTEGER NOT NULL DEFAULT 30 CHECK(retention_days BETWEEN 0 AND 365)"),
                ("expires_at", "REAL"),
                ("retention_blocked", "INTEGER NOT NULL DEFAULT 0"),
                ("retention_completed_at", "REAL"),
            ):
                if name not in columns:
                    db.execute(f"ALTER TABLE sessions ADD COLUMN {name} {definition}")
            db.execute("UPDATE sessions SET expires_at=created+retention_days*? WHERE expires_at IS NULL AND retention_days>0", (DAY,))
            # Unknown historical completion time cannot be reconstructed. Give
            # existing completed zero-day rows one grace period, only once.
            db.execute("UPDATE sessions SET retention_completed_at=? WHERE retention_days=0 AND completed=1 AND retention_completed_at IS NULL", (time.time(),))
            db.execute("UPDATE sessions SET expires_at=retention_completed_at+? WHERE retention_days=0 AND completed=1 AND expires_at IS NULL", (COMPLETION_GRACE_SECONDS,))
            db.execute("CREATE INDEX IF NOT EXISTS sessions_retention_due ON sessions(expires_at,id)")
            db.execute("""CREATE TABLE IF NOT EXISTS deletion_receipts(
                id TEXT PRIMARY KEY, job_id TEXT UNIQUE NOT NULL,
                owner_scope TEXT NOT NULL, tenant_scope TEXT NOT NULL,
                requested_at REAL NOT NULL, completed_at REAL NOT NULL,
                reason TEXT NOT NULL CHECK(reason IN ('owner_requested','retention_expired'))
            )""")

    @staticmethod
    def _row(db, sid, owner=_INTERNAL_OWNER):
        if owner is _INTERNAL_OWNER:
            row = db.execute(f"SELECT {_COLUMNS} FROM sessions WHERE id=?", (sid,)).fetchone()
        else:
            user_id, tenant_id = _identity(owner)
            row = db.execute(f"SELECT {_COLUMNS} FROM sessions WHERE id=? AND owner_id=? AND tenant_id=?", (sid, user_id, tenant_id)).fetchone()
        return dict(row) if row else None

    @staticmethod
    def _prepare(db, row, now):
        # Also covers fresh rows inserted after the additive migration, even if
        # a caller has not yet wired initialize_session. Never expire idle 0d.
        expires, completed_at = row["expires_at"], row["retention_completed_at"]
        if row["retention_days"] > 0 and expires is None:
            expires = row["created"] + row["retention_days"] * DAY
        elif row["retention_days"] == 0 and row["completed"]:
            completed_at = now if completed_at is None else completed_at
            expires = completed_at + COMPLETION_GRACE_SECONDS if expires is None else expires
        if (expires, completed_at) != (row["expires_at"], row["retention_completed_at"]):
            db.execute("UPDATE sessions SET expires_at=?,retention_completed_at=? WHERE id=?", (expires, completed_at, row["id"]))
            row.update(expires_at=expires, retention_completed_at=completed_at)
        return row

    @staticmethod
    def _status(row, now):
        if not row:
            return {"exists": False, "expired": False, "expires_at": None, "blocked": False, "accessible": False}
        expires = row["expires_at"]
        expired = expires is not None and now >= expires
        blocked = bool(row["retention_blocked"])
        return {"exists": True, "expired": expired, "expires_at": expires,
                "blocked": blocked, "accessible": not (expired or blocked)}

    @staticmethod
    def _idle(db, row):
        return row["state"] == "idle" and not db.execute(
            "SELECT 1 FROM tracks WHERE session_id=? AND state!='ended' LIMIT 1", (row["id"],)
        ).fetchone()

    @staticmethod
    def _block(db, row):
        # Existing frame admission already rejects draining state. Integration
        # must still check expiry at *every* admission, including retry frames.
        changed = db.execute(
            "UPDATE sessions SET retention_blocked=1,state='draining',version=version+1 WHERE id=? AND (retention_blocked=0 OR state!='draining')",
            (row["id"],),
        ).rowcount
        row.update(retention_blocked=1, state="draining", version=row["version"] + changed)

    def initialize_session(self, sid, days=DEFAULT_RETENTION_DAYS):
        """Creation hook; call immediately after insert, before any exposure."""
        days = _days(days)
        now = time.time()
        with self.store.transaction() as db:
            row = self._row(db, sid)
            if not row:
                raise RetentionError(404, "session_not_found")
            if row["expires_at"] is not None or row["retention_days"] != DEFAULT_RETENTION_DAYS:
                return self._metadata(row, now)  # idempotent; never extend TTL
            if not self._idle(db, row) or row["completed"] or row["retention_blocked"]:
                raise RetentionError(409, "session_not_idle")
            expires = row["created"] + days * DAY if days else None
            db.execute("UPDATE sessions SET retention_days=?,expires_at=? WHERE id=?", (days, expires, sid))
            row.update(retention_days=days, expires_at=expires)
            return self._metadata(row, now)

    def _check_locked(self, db, sid, now):
        row = self._row(db, sid)
        if row:
            self._prepare(db, row, now)
            if self._status(row, now)["expired"] and not self._idle(db, row):
                self._block(db, row)
        return self._status(row, now)

    def check_session(self, sid, now=None):
        """Internal content/admission guard. No auth bypass: authorize first.

        Unlike mutation hooks, this guard also works inside the stream manager's
        existing Store transaction. The same Store RLock protects both cases.
        """
        now = _now(now)
        with self.store.lock:
            if self.store.db.in_transaction:
                return self._check_locked(self.store.db, sid, now)
            with self.store.transaction() as db:
                return self._check_locked(db, sid, now)

    @staticmethod
    def _metadata(row, now):
        return {"session_id": row["id"], "retention_days": row["retention_days"],
                "expires_at": row["expires_at"], "version": row["version"],
                "completed": bool(row["completed"]), **RetentionPolicy._status(row, now),
                "original_audio_stored": False, "deletion_scope": "local_sqlite_content",
                "needs_contract": list(NEEDS_CONTRACT)}

    def metadata(self, sid, owner, now=None):
        """Owner-only policy metadata, intentionally readable after expiry."""
        now = _now(now)
        with self.store.transaction() as db:
            row = self._row(db, sid, owner)
            if not row:
                raise RetentionError(404, "session_not_found")
            return self._metadata(self._prepare(db, row, now), now)

    def configure(self, sid, days, expected_version, owner, now=None):
        days, now = _days(days), _now(now)
        if type(expected_version) is not int or expected_version < 1:
            raise RetentionError(422, "invalid_expected_version")
        with self.store.transaction() as db:
            row = self._row(db, sid, owner)
            if not row:
                raise RetentionError(404, "session_not_found")
            self._prepare(db, row, now)
            if self._status(row, now)["expired"] or row["retention_blocked"]:
                raise RetentionError(410, "content_unavailable")
            if not self._idle(db, row):
                raise RetentionError(409, "session_not_idle")
            if row["version"] != expected_version:
                raise RetentionError(409, "version_conflict")
            completed_at = row["retention_completed_at"]
            if row["completed"] and completed_at is None:
                completed_at = now
            expires = row["created"] + days * DAY if days else (
                completed_at + COMPLETION_GRACE_SECONDS if row["completed"] else None
            )
            changed = db.execute(
                "UPDATE sessions SET retention_days=?,expires_at=?,retention_completed_at=?,version=version+1 WHERE id=? AND owner_id=? AND tenant_id=? AND version=? AND state='idle'",
                (days, expires, completed_at, sid, row["owner_id"], row["tenant_id"], expected_version),
            ).rowcount
            if changed != 1:
                raise RetentionError(409, "version_conflict")
            row.update(retention_days=days, expires_at=expires, retention_completed_at=completed_at, version=expected_version + 1)
            return self._metadata(row, now)

    def complete(self, sid, now=None):
        """Hook after the existing completion CAS; repeated calls never renew 0d."""
        now = _now(now)
        with self.store.transaction() as db:
            row = self._row(db, sid)
            if not row:
                raise RetentionError(404, "session_not_found")
            if not row["completed"]:
                raise RetentionError(409, "session_not_completed")
            completed_at = row["retention_completed_at"]
            if completed_at is None:
                completed_at = now
                expires = completed_at + COMPLETION_GRACE_SECONDS if row["retention_days"] == 0 else row["expires_at"]
                db.execute("UPDATE sessions SET retention_completed_at=?,expires_at=? WHERE id=?", (completed_at, expires, sid))
                row.update(retention_completed_at=completed_at, expires_at=expires)
            return self._metadata(self._prepare(db, row, now), now)

    @staticmethod
    def _public_receipt(row):
        return {key: row[key] for key in ("id", "job_id", "requested_at", "completed_at", "reason")} | {
            "status": "completed", "deletion_scope": "local_sqlite_content", "needs_contract": list(NEEDS_CONTRACT),
        }

    def _delete_locked(self, db, row, now, reason):
        if not self._idle(db, row):
            raise RetentionError(409, "session_not_idle")
        # Explicit revocation precedes content deletion, in the same DB commit.
        db.execute("UPDATE invites SET revoked=1 WHERE session_id=?", (row["id"],))
        db.execute("DELETE FROM viewer_grants WHERE invite_id IN (SELECT id FROM invites WHERE session_id=?)", (row["id"],))
        db.execute("DELETE FROM invites WHERE session_id=?", (row["id"],))
        receipt = {"id": "del_" + secrets.token_hex(16), "job_id": "deljob_" + secrets.token_hex(16),
                   "requested_at": now, "completed_at": now, "reason": reason}
        db.execute(
            "INSERT INTO deletion_receipts(id,job_id,owner_scope,tenant_scope,requested_at,completed_at,reason) VALUES(?,?,?,?,?,?,?)",
            (receipt["id"], receipt["job_id"], _scope("owner", row["tenant_id"], row["owner_id"]),
             _scope("tenant", row["tenant_id"]), now, now, reason),
        )
        # Cascades tracks, hash-only frame receipts, segments and per-session
        # usage. Deliberately leave the no-FK aggregate usage_ledger untouched.
        db.execute("DELETE FROM sessions WHERE id=?", (row["id"],))
        return self._public_receipt(receipt)

    def delete(self, sid, owner, now=None):
        now = _now(now)
        with self.store.transaction() as db:
            row = self._row(db, sid, owner)
            if not row:
                raise RetentionError(404, "session_not_found")
            return self._delete_locked(db, row, now, "owner_requested")

    def receipt(self, receipt_id, owner):
        user_id, tenant_id = _identity(owner)
        row = self.store.one("SELECT * FROM deletion_receipts WHERE id=?", (receipt_id,))
        if not row or not (
            hmac.compare_digest(row["owner_scope"], _scope("owner", tenant_id, user_id))
            and hmac.compare_digest(row["tenant_scope"], _scope("tenant", tenant_id))
        ):
            raise RetentionError(404, "deletion_not_found")
        return self._public_receipt(row)

    def sweep(self, now=None, budget=MAX_SWEEP_BUDGET):
        """Lazy bounded reaper; return blocked IDs for the lead's drain hook.

        Cursor rotation prevents long-lived blocked rows starving later rows.
        No background task is installed, started, scheduled or implied.
        """
        now = _now(now)
        if type(budget) is not int or not 0 <= budget <= MAX_SWEEP_BUDGET:
            raise RetentionError(422, "invalid_sweep_budget")
        result = {"examined": 0, "deleted": [], "blocked": [], "receipts": []}
        if not budget:
            return result
        with self.store.transaction() as db:
            query = f"SELECT {_COLUMNS} FROM sessions WHERE expires_at<=?"
            args = [now]
            if self._sweep_cursor is not None:
                query += " AND (expires_at>? OR (expires_at=? AND id>?))"
                expires, sid = self._sweep_cursor
                args.extend((expires, expires, sid))
            rows = db.execute(query + " ORDER BY expires_at,id LIMIT ?", (*args, budget)).fetchall()
            if not rows and self._sweep_cursor is not None:
                rows = db.execute(f"SELECT {_COLUMNS} FROM sessions WHERE expires_at<=? ORDER BY expires_at,id LIMIT ?", (now, budget)).fetchall()
            for source in rows:
                row = dict(source)
                result["examined"] += 1
                if self._idle(db, row):
                    result["receipts"].append(self._delete_locked(db, row, now, "retention_expired"))
                    result["deleted"].append(row["id"])
                else:
                    self._block(db, row)
                    result["blocked"].append(row["id"])
            if rows:
                self._sweep_cursor = (rows[-1]["expires_at"], rows[-1]["id"])
            else:
                self._sweep_cursor = None
        return result


def install_retention(app, store, identity, owner, APIError):
    """Install owner-only metadata/deletion routes, without endpoint tasks.

    ``owner`` is accepted for the app integration contract, but is intentionally
    not used as an expiry bypass or read-only-auth flag. Policy metadata alone
    uses normal identity authentication then a strict owner+tenant DB lookup.
    Content routes must independently authorize, check expiry, and return a
    generic 410 content_unavailable before reading a snapshot/export.
    """
    policy = RetentionPolicy(store)
    app.state.retention = policy

    def invoke(method, *args, **kwargs):
        try:
            return method(*args, **kwargs)
        except RetentionError as exc:
            raise APIError(exc.status, exc.code) from None

    def headers(response):
        response.headers["Cache-Control"] = "no-store"

    @app.get("/v1/sessions/{sid}/retention")
    async def get_retention(sid: str, request: Request, response: Response):
        user = identity(request)
        headers(response)
        return invoke(policy.metadata, sid, user)

    @app.post("/v1/sessions/{sid}/retention")
    async def configure_retention(sid: str, body: ConfigureRetention, request: Request, response: Response):
        user = identity(request, mutation=True)
        headers(response)
        return invoke(policy.configure, sid, body.retention_days, body.expected_version, user)

    @app.delete("/v1/sessions/{sid}/content")
    async def delete_content(sid: str, request: Request, response: Response):
        user = identity(request, mutation=True)
        headers(response)
        return {"receipt": invoke(policy.delete, sid, user)}

    @app.get("/v1/deletions/{receipt}")
    async def get_deletion(receipt: str, request: Request, response: Response):
        user = identity(request)
        headers(response)
        return invoke(policy.receipt, receipt, user)

    return policy
