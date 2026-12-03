"""Versioned personal/session terminology data; no ASR rewriting or model calls.

Integration: ``glossary = install_glossary(app, store, identity, owner, APIError)``.
Capture ``glossary.effective_terms(session_id)`` once before dispatching a segment
and pass that exact JSON object to translation. Later edits never mutate it.
"""
from __future__ import annotations

import hashlib
import json
import time
import unicodedata
from typing import Any

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field

MAX_TERMS = 50
MAX_TERM_CHARS = 80
MAX_TOTAL_CHARS = 4000
MAX_VERSION = 2**63 - 1

__all__ = ["GlossaryStore", "GlossaryError", "GlossaryEntry", "GlossaryUpdate",
           "SessionGlossaryUpdate", "install_glossary", "validate_terms",
           "content_hash", "MAX_TERMS", "MAX_TERM_CHARS", "MAX_TOTAL_CHARS"]


class GlossaryError(Exception):
    def __init__(self, status, code, message=None, retryable=False):
        super().__init__(code)
        self.status, self.code = status, code
        self.message, self.retryable = message or code, retryable


def _text(value: Any) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= MAX_TERM_CHARS:
        raise ValueError("invalid_glossary_term")
    normal = unicodedata.normalize("NFKC", value)
    if not normal.strip() or len(normal) > MAX_TERM_CHARS:
        raise ValueError("invalid_glossary_term")
    if any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in value):
        raise ValueError("invalid_glossary_term")
    return value


def validate_terms(entries: Any) -> list[dict[str, str]]:
    """Validate strict JSON term entries, preserving literal spelling as data.

    NFKC, surrounding whitespace and casefold are used ONLY for collision
    detection. Neither transcript text nor saved spelling is rewritten.
    """
    if not isinstance(entries, list) or len(entries) > MAX_TERMS:
        raise ValueError("invalid_glossary_terms")
    result, seen, total = [], set(), 0
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"source", "target"}:
            raise ValueError("invalid_glossary_term")
        source, target = _text(entry["source"]), _text(entry["target"])
        key = unicodedata.normalize("NFKC", source).strip().casefold()
        if key in seen:
            raise ValueError("duplicate_glossary_source")
        seen.add(key)
        total += len(source) + len(target)
        if total > MAX_TOTAL_CHARS:
            raise ValueError("glossary_too_large")
        result.append({"source": source, "target": target})
    return result


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def content_hash(entries) -> str:
    """SHA-256 of canonical entries JSON; no version/tenant identifiers in digest."""
    return hashlib.sha256(_json(entries).encode("utf-8")).hexdigest()


class GlossaryEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source: str = Field(min_length=1, max_length=MAX_TERM_CHARS)
    target: str = Field(min_length=1, max_length=MAX_TERM_CHARS)


class GlossaryUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_version: int = Field(ge=0, le=MAX_VERSION - 1)
    entries: list[GlossaryEntry] = Field(max_length=MAX_TERMS)


class SessionGlossaryUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_version: int = Field(ge=0, le=MAX_VERSION - 1)
    # null restores tenant inheritance; [] explicitly overrides with no terms.
    entries: list[GlossaryEntry] | None = Field(max_length=MAX_TERMS)
    allow_active: bool = False


class GlossaryStore:
    """Additive SQLite tables sharing Store.transaction and its process-wide lock.

    Current rows are CAS pointers; glossary_versions is an append-only history.
    Revisions start at zero with empty defaults and every successful write adds
    one immutable revision, including identical-content writes or override reset.
    The runtime only receives detached snapshots, never mutable current rows.
    """

    def __init__(self, store, error_class=GlossaryError):
        self.store, self.error_class = store, error_class
        statements = (
            """CREATE TABLE IF NOT EXISTS tenant_term_sets(
                tenant_id TEXT PRIMARY KEY REFERENCES tenants(id) ON DELETE CASCADE,
                version INTEGER NOT NULL CHECK(version>0), entries_json TEXT NOT NULL,
                content_hash TEXT NOT NULL)""",
            """CREATE TABLE IF NOT EXISTS session_term_sets(
                session_id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
                version INTEGER NOT NULL CHECK(version>0), entries_json TEXT,
                content_hash TEXT NOT NULL)""",
            """CREATE TABLE IF NOT EXISTS glossary_versions(
                scope TEXT NOT NULL CHECK(scope IN ('tenant','session')),
                scope_id TEXT NOT NULL, tenant_id TEXT NOT NULL,
                version INTEGER NOT NULL CHECK(version>0), entries_json TEXT,
                content_hash TEXT NOT NULL, actor_id TEXT, created REAL NOT NULL,
                PRIMARY KEY(scope,scope_id,version))""",
            """CREATE TRIGGER IF NOT EXISTS glossary_versions_no_replace
                BEFORE INSERT ON glossary_versions
                WHEN EXISTS(SELECT 1 FROM glossary_versions
                    WHERE scope=NEW.scope AND scope_id=NEW.scope_id AND version=NEW.version)
                BEGIN SELECT RAISE(ABORT,'glossary_versions_immutable'); END""",
            """CREATE TRIGGER IF NOT EXISTS glossary_versions_no_update
                BEFORE UPDATE ON glossary_versions BEGIN
                SELECT RAISE(ABORT,'glossary_versions_immutable'); END""",
            "DROP TRIGGER IF EXISTS glossary_versions_no_delete",
            """CREATE TRIGGER glossary_versions_no_delete BEFORE DELETE ON glossary_versions
                WHEN NOT ((OLD.scope='session' AND NOT EXISTS(SELECT 1 FROM sessions WHERE id=OLD.scope_id))
                       OR (OLD.scope='tenant' AND NOT EXISTS(SELECT 1 FROM tenants WHERE id=OLD.scope_id)))
                BEGIN SELECT RAISE(ABORT,'glossary_versions_immutable'); END""",
            """CREATE TRIGGER IF NOT EXISTS glossary_session_content_deleted AFTER DELETE ON sessions
                BEGIN DELETE FROM glossary_versions WHERE scope='session' AND scope_id=OLD.id; END""",
            """CREATE TRIGGER IF NOT EXISTS glossary_tenant_content_deleted AFTER DELETE ON tenants
                BEGIN DELETE FROM glossary_versions WHERE scope='tenant' AND scope_id=OLD.id; END""",
            """CREATE TABLE IF NOT EXISTS segment_term_context(
                segment_id TEXT PRIMARY KEY REFERENCES segments(id) ON DELETE CASCADE,
                session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                version TEXT NOT NULL,content_hash TEXT NOT NULL)""",
        )
        # Do not use executescript: it implicitly commits an open transaction.
        with store.transaction() as db:
            for statement in statements:
                db.execute(statement)

    def _error(self, status, code):
        raise self.error_class(status, code)

    def _validated(self, entries):
        try:
            return validate_terms(entries)
        except ValueError:
            self._error(422, "invalid_glossary")

    def _version(self, version):
        if type(version) is not int or not 0 <= version < MAX_VERSION:
            self._error(422, "invalid_glossary_version")

    def _principal(self, db, tenant_id, actor, *, tenant_glossary=False, mutation=False):
        if actor is not None:
            if not isinstance(actor, dict) or not actor.get("user_id") or actor.get("tenant_id") != tenant_id:
                self._error(403, "glossary_forbidden")
            user = db.execute("SELECT id,tenant_id FROM users WHERE id=?",
                              (actor["user_id"],)).fetchone()
            if not user:
                self._error(403, "glossary_forbidden")
            memberships = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='memberships'").fetchone()
            if memberships:
                member = db.execute("SELECT role FROM memberships WHERE tenant_id=? AND user_id=? AND status='active'",
                                    (tenant_id, actor["user_id"])).fetchone()
                if not member:
                    self._error(403, "membership_required")
                if tenant_glossary and mutation and member["role"] != "org_admin":
                    self._error(403, "workspace_admin_required")
            elif user["tenant_id"] != tenant_id:
                self._error(403, "glossary_forbidden")
            # Recheck revocation AND selected workspace within the transaction.
            # Identity owns cookie/bearer verification, CSRF and origin policy.
            if actor.get("hash") is not None:
                auth = db.execute("SELECT * FROM auth_tokens WHERE hash=? AND user_id=? AND expires>?",
                                  (actor["hash"], actor["user_id"], time.time())).fetchone()
                if not auth:
                    self._error(401, "invalid_auth")
                selected = auth["active_tenant_id"] if "active_tenant_id" in auth.keys() else None
                if (selected or user["tenant_id"]) != tenant_id:
                    self._error(403, "glossary_workspace_changed")
            # Without the membership migration only single-user personal tenants
            # are authorized. Merely sharing a users.tenant_id is not membership.
            if not memberships and tenant_glossary and db.execute(
                "SELECT 1 FROM users WHERE tenant_id=? AND id!=? LIMIT 1",
                (tenant_id, actor["user_id"])
            ).fetchone():
                self._error(403, "tenant_not_personal")
        if not db.execute("SELECT 1 FROM tenants WHERE id=?", (tenant_id,)).fetchone():
            self._error(404, "tenant_not_found")

    def _session(self, db, session_id, actor):
        row = db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
        if not row or (actor is not None and (actor.get("user_id") != row["owner_id"]
                                             or actor.get("tenant_id") != row["tenant_id"])):
            self._error(404, "session_not_found")
        self._principal(db, row["tenant_id"], actor)
        return row

    @staticmethod
    def _tenant(db, tenant_id):
        row = db.execute("SELECT version,entries_json,content_hash FROM tenant_term_sets WHERE tenant_id=?",
                         (tenant_id,)).fetchone()
        if row is None:
            return {"version": 0, "entries": [], "content_hash": content_hash([])}
        return {"version": row["version"], "entries": json.loads(row["entries_json"]),
                "content_hash": row["content_hash"]}

    @staticmethod
    def _override(db, session_id):
        row = db.execute("SELECT version,entries_json,content_hash FROM session_term_sets WHERE session_id=?",
                         (session_id,)).fetchone()
        if row is None:
            return {"version": 0, "entries": None, "content_hash": content_hash(None)}
        return {"version": row["version"],
                "entries": json.loads(row["entries_json"]) if row["entries_json"] is not None else None,
                "content_hash": row["content_hash"]}

    def _effective(self, db, session):
        tenant = self._tenant(db, session["tenant_id"])
        override = self._override(db, session["id"])
        entries = override["entries"] if override["entries"] is not None else tenant["entries"]
        return {"version": f"tenant{tenant['version']}/session{override['version']}",
                "entries": entries, "content_hash": content_hash(entries)}

    def effective_terms(self, session_id):
        """Internal translation hook: one consistent, detached JSON snapshot.

        This is not an authorization endpoint. Only call after upstream session
        authorization; the public routes below always require its owner.
        """
        with self.store.transaction() as db:
            return self._effective(db, self._session(db, session_id, None))

    def get_tenant(self, tenant_id, *, actor=None):
        with self.store.transaction() as db:
            self._principal(db, tenant_id, actor, tenant_glossary=True)
            return self._tenant(db, tenant_id)

    def _append(self, db, scope, scope_id, tenant_id, version, entries, actor):
        encoded, sha = _json(entries), content_hash(entries)
        db.execute("INSERT INTO glossary_versions(scope,scope_id,tenant_id,version,entries_json,content_hash,actor_id,created) VALUES(?,?,?,?,?,?,?,?)",
                   (scope, scope_id, tenant_id, version, encoded, sha,
                    actor.get("user_id") if actor else None, time.time()))
        return encoded, sha

    def set_tenant(self, tenant_id, entries, expected_version, *, actor=None):
        entries = self._validated(entries)
        self._version(expected_version)
        with self.store.transaction() as db:
            self._principal(db, tenant_id, actor, tenant_glossary=True, mutation=True)
            current = self._tenant(db, tenant_id)
            if current["version"] != expected_version:
                self._error(409, "glossary_version_conflict")
            version = expected_version + 1
            encoded, sha = self._append(db, "tenant", tenant_id, tenant_id, version, entries, actor)
            db.execute("INSERT INTO tenant_term_sets(tenant_id,version,entries_json,content_hash) VALUES(?,?,?,?) ON CONFLICT(tenant_id) DO UPDATE SET version=excluded.version,entries_json=excluded.entries_json,content_hash=excluded.content_hash",
                       (tenant_id, version, encoded, sha))
            return self._tenant(db, tenant_id)

    def _session_result(self, db, session):
        result = self._override(db, session["id"])
        result.update({"override": result["entries"] is not None,
                       "effective": self._effective(db, session), "applies_to": "future_segments"})
        return result

    def get_session(self, session_id, *, actor=None):
        with self.store.transaction() as db:
            return self._session_result(db, self._session(db, session_id, actor))

    def set_session(self, session_id, entries, expected_version, *, actor=None, allow_active=False):
        if entries is not None:
            entries = self._validated(entries)
        self._version(expected_version)
        if type(allow_active) is not bool:
            self._error(422, "invalid_glossary")
        with self.store.transaction() as db:
            session = self._session(db, session_id, actor)
            if session["completed"] or session["state"] == "draining":
                self._error(409, "session_completed_or_draining")
            if session["state"] != "idle" and not (allow_active and session["state"] in {"live", "active"}):
                self._error(409, "glossary_active_confirmation_required")
            if self._override(db, session_id)["version"] != expected_version:
                self._error(409, "glossary_version_conflict")
            version = expected_version + 1
            encoded, sha = self._append(db, "session", session_id, session["tenant_id"], version, entries, actor)
            db.execute("INSERT INTO session_term_sets(session_id,version,entries_json,content_hash) VALUES(?,?,?,?) ON CONFLICT(session_id) DO UPDATE SET version=excluded.version,entries_json=excluded.entries_json,content_hash=excluded.content_hash",
                       (session_id, version, encoded if entries is not None else None, sha))
            return self._session_result(db, session)


def install_glossary(app, store, identity, owner, APIError):
    """Register four routes; reuse existing cookie/bearer + CSRF/origin policy.

    Callback signatures match create_app: identity(request, mutation=False),
    owner(request, session_id, mutation=False) -> (identity, session row).
    With memberships: active members read tenant data, org_admin writes it.
    Without that migration only personal tenants are allowed. Session data
    requires its owner, never a viewer invite or a nonowner organization admin.
    No IDs supplied in a body select tenancy.
    """
    glossary = GlossaryStore(store, APIError)
    app.state.glossary = glossary

    @app.get("/v1/glossary")
    async def get_tenant_glossary(request: Request):
        user = identity(request)
        return glossary.get_tenant(user.get("tenant_id"), actor=user)

    @app.post("/v1/glossary")
    async def update_tenant_glossary(body: GlossaryUpdate, request: Request):
        user = identity(request, mutation=True)
        return glossary.set_tenant(user.get("tenant_id"), [entry.model_dump() for entry in body.entries],
                                   body.expected_version, actor=user)

    @app.get("/v1/sessions/{session_id}/glossary")
    async def get_session_glossary(session_id: str, request: Request):
        user, _ = owner(request, session_id)
        return glossary.get_session(session_id, actor=user)

    @app.post("/v1/sessions/{session_id}/glossary")
    async def update_session_glossary(session_id: str, body: SessionGlossaryUpdate, request: Request):
        user, _ = owner(request, session_id, mutation=True)
        entries = [entry.model_dump() for entry in body.entries] if body.entries is not None else None
        return glossary.set_session(session_id, entries, body.expected_version, actor=user,
                                    allow_active=body.allow_active)

    return glossary
