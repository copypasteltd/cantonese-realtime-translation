"""Account credential inventory and selected revocation; no listeners or startup work.

Opaque inventory IDs are independent random metadata, never authentication secrets.
Password verification reuses the installed account-security service outside the DB
transaction, followed by a current password/epoch/caller/scope fence at commit.
"""
import math
import re
import time
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .account_security import MAX_PASSWORD_CHARS, _password
from .store import opaque, uid

MAX_PAGE_SIZE = 50
MAX_LEGACY_BACKFILL = 1000
MAX_UNIX_SECONDS = 253402300799
MAX_SAFE_INTEGER = 9007199254740991
_LOGIN_ID = re.compile(r"[A-Za-z0-9_-]{1,128}", re.ASCII)
_LIMIT = re.compile(r"[1-9][0-9]?", re.ASCII)


def _login_id(value):
    if type(value) is not str or _LOGIN_ID.fullmatch(value) is None:
        raise ValueError("invalid_login_id")
    return value


def _timestamp(value):
    return type(value) in (int, float) and math.isfinite(value) and 0 < value <= MAX_UNIX_SECONDS


class LoginInventoryRow(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    login_id: str
    kind: Literal["cookie", "bearer"]
    created_at: float | None = Field(ge=0, le=MAX_UNIX_SECONDS, allow_inf_nan=False)
    expires_at: float = Field(gt=0, le=MAX_UNIX_SECONDS, allow_inf_nan=False)
    is_current: bool

    @field_validator("login_id")
    @classmethod
    def valid_id(cls, value):
        return _login_id(value)

    @model_validator(mode="after")
    def chronological(self):
        if self.created_at is not None and self.created_at > self.expires_at:
            raise ValueError("invalid_login_timestamp")
        return self


class LoginInventoryPage(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    logins: list[LoginInventoryRow] = Field(max_length=MAX_PAGE_SIZE)
    limit: int = Field(ge=1, le=MAX_PAGE_SIZE)
    next_after: str | None
    scope: Literal["account_credentials"]
    device_identity: Literal["not_attested"]


class RevokeLogin(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    login_id: str
    current_password: str = Field(min_length=1, max_length=MAX_PASSWORD_CHARS)
    confirmed: bool

    @field_validator("login_id")
    @classmethod
    def valid_id(cls, value):
        return _login_id(value)

    @field_validator("current_password")
    @classmethod
    def valid_password(cls, value):
        return _password(value, 1)

    @field_validator("confirmed")
    @classmethod
    def confirmed_true(cls, value):
        if value is not True:
            raise ValueError("login_confirmation_required")
        return value


class LoginRevocationResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    ok: Literal[True]
    revoked_login_id: str
    requires_login: bool
    revoked_tracks: int = Field(ge=0, le=MAX_SAFE_INTEGER)
    scope: Literal["selected_credential_only"]


class LoginInventory:
    def __init__(self, store, account_security, APIError):
        self.store, self.account_security, self.APIError = store, account_security, APIError
        with store.transaction() as db:
            # Preserve auth_tokens/users column layouts and raw legacy INSERTs.
            db.execute("""CREATE TABLE IF NOT EXISTS login_inventory(
                login_id TEXT PRIMARY KEY,
                auth_hash TEXT NOT NULL UNIQUE REFERENCES auth_tokens(hash) ON DELETE CASCADE,
                created_at REAL CHECK(created_at IS NULL OR
                    (created_at >= 0 AND created_at <= 253402300799)))""")
            db.execute("""CREATE TABLE IF NOT EXISTS login_inventory_audit(
                id TEXT PRIMARY KEY,actor_id TEXT NOT NULL,login_id TEXT NOT NULL,
                revoked_tracks INTEGER NOT NULL CHECK(revoked_tracks >= 0),created REAL NOT NULL)""")

    def _error(self, status, code):
        raise self.APIError(status, code)

    def record(self, db, auth_hash, created_at):
        """Called by the issuer inside the same credential INSERT transaction."""
        if not db.in_transaction:
            raise RuntimeError("login metadata requires credential transaction")
        credential = db.execute("SELECT expires FROM auth_tokens WHERE hash=?", (auth_hash,)).fetchone()
        if (credential is None or not _timestamp(credential["expires"])
                or type(created_at) not in (int, float) or not math.isfinite(created_at)
                or not 0 <= created_at <= credential["expires"]):
            self._error(500, "invalid_login_inventory")
        login_id = opaque()
        db.execute("INSERT INTO login_inventory(login_id,auth_hash,created_at) VALUES(?,?,?)",
                   (login_id, auth_hash, created_at))
        return login_id

    def _snapshot(self, actor):
        if (not actor.get("user_id") or not actor.get("hash")
                or actor.get("kind") not in {"cookie", "bearer"}):
            self._error(401, "invalid_auth")
        snapshot = self.account_security.snapshot_user(actor["user_id"])
        if snapshot is None:
            self._error(409, "account_security_conflict")
        return snapshot

    def _fence(self, db, actor, snapshot):
        current = db.execute(
            "SELECT u.password_hash,COALESCE(e.epoch,0) AS auth_epoch FROM users u "
            "LEFT JOIN account_auth_epochs e ON e.user_id=u.id WHERE u.id=?",
            (actor["user_id"],)).fetchone()
        if (current is None or current["password_hash"] != snapshot["password_hash"]
                or current["auth_epoch"] != snapshot["auth_epoch"]):
            self._error(409, "account_security_conflict")
        credential = db.execute(
            "SELECT a.user_id,a.kind,a.active_tenant_id,u.tenant_id FROM auth_tokens a "
            "JOIN users u ON u.id=a.user_id WHERE a.hash=? AND a.expires>?",
            (actor["hash"], time.time())).fetchone()
        if (credential is None or credential["user_id"] != actor["user_id"]
                or credential["kind"] != actor["kind"]):
            self._error(401, "invalid_auth")
        active = credential["active_tenant_id"] or credential["tenant_id"]
        member = db.execute("SELECT 1 FROM memberships WHERE user_id=? AND tenant_id=? AND status='active'",
                            (actor["user_id"], active)).fetchone()
        if member is None:
            active = credential["tenant_id"]
            if db.execute("SELECT 1 FROM memberships WHERE user_id=? AND tenant_id=? AND status='active'",
                          (actor["user_id"], active)).fetchone() is None:
                self._error(403, "membership_required")
        if active != actor.get("tenant_id", active):
            self._error(403, "workspace_changed")

    def _backfill(self, db, user_id):
        # Detect overflow before writing anything; never publish a truncated inventory.
        missing = db.execute(
            "SELECT a.hash FROM auth_tokens a LEFT JOIN login_inventory l ON l.auth_hash=a.hash "
            "WHERE a.user_id=? AND l.auth_hash IS NULL ORDER BY a.hash LIMIT ?",
            (user_id, MAX_LEGACY_BACKFILL + 1)).fetchall()
        if len(missing) > MAX_LEGACY_BACKFILL:
            self._error(413, "inventory_limit")
        for row in missing:
            db.execute("INSERT INTO login_inventory(login_id,auth_hash,created_at) VALUES(?,?,NULL)",
                       (opaque(), row["hash"]))

    def _public_row(self, row, actor):
        created, expires = row["created_at"], row["expires"]
        if (not _timestamp(expires) or created is not None and
                (type(created) not in (int, float) or not math.isfinite(created)
                 or not 0 <= created <= expires)):
            self._error(500, "invalid_login_inventory")
        try:
            _login_id(row["login_id"])
        except ValueError:
            self._error(500, "invalid_login_inventory")
        return {"login_id": row["login_id"], "kind": row["kind"], "created_at": created,
                "expires_at": expires, "is_current": row["auth_hash"] == actor["hash"]}

    def list_logins(self, actor, limit=MAX_PAGE_SIZE, after=None):
        actor = dict(actor)
        if type(limit) is not int or not 1 <= limit <= MAX_PAGE_SIZE:
            self._error(422, "invalid_login_query")
        if after is not None:
            try:
                _login_id(after)
            except ValueError:
                self._error(422, "invalid_login_query")
        snapshot = self._snapshot(actor)
        with self.store.transaction() as db:
            self._fence(db, actor, snapshot)
            self._backfill(db, actor["user_id"])
            rows = db.execute(
                "SELECT l.login_id,l.auth_hash,l.created_at,a.kind,a.expires FROM login_inventory l "
                "JOIN auth_tokens a ON a.hash=l.auth_hash WHERE a.user_id=? AND a.expires>? "
                "AND a.kind IN ('cookie','bearer') AND l.login_id>? ORDER BY l.login_id LIMIT ?",
                (actor["user_id"], time.time(), after or "", limit + 1)).fetchall()
            logins = [self._public_row(row, actor) for row in rows[:limit]]
            result = {"logins": logins, "limit": limit,
                      "next_after": logins[-1]["login_id"] if len(rows) > limit else None,
                      "scope": "account_credentials", "device_identity": "not_attested"}
            # Final authority check before publishing even a lazily backfilled page.
            self._fence(db, actor, snapshot)
        return result

    async def revoke(self, actor, login_id, current_password, manager):
        try:
            _login_id(login_id)
        except ValueError:
            self._error(422, "invalid_login_request")
        actor = dict(actor)
        snapshot = self._snapshot(actor)
        await self.account_security.verify_current(snapshot, current_password)
        with self.store.transaction() as db:
            self._fence(db, actor, snapshot)
            target = db.execute(
                "SELECT a.hash FROM login_inventory l JOIN auth_tokens a ON a.hash=l.auth_hash "
                "WHERE l.login_id=? AND a.user_id=? AND a.expires>? AND a.kind IN ('cookie','bearer')",
                (login_id, actor["user_id"], time.time())).fetchone()
            if target is None:
                self._error(404, "login_not_found")
            target_hash = target["hash"]
            sessions = db.execute(
                "SELECT DISTINCT session_id FROM tracks WHERE auth_hash=? AND state!='ended'",
                (target_hash,)).fetchall()
            count = db.execute(
                "UPDATE tracks SET state='ended',lease_generation=lease_generation+1,"
                "pending_token_hash=NULL,pending_token_expires=NULL WHERE auth_hash=? AND state!='ended'",
                (target_hash,)).rowcount
            if not 0 <= count <= MAX_SAFE_INTEGER:
                self._error(413, "inventory_limit")
            for session in sessions:
                manager.refresh_session(db, session["session_id"])
            db.execute("DELETE FROM auth_tokens WHERE hash=? AND user_id=?", (target_hash, actor["user_id"]))
            db.execute("INSERT INTO login_inventory_audit(id,actor_id,login_id,revoked_tracks,created) "
                       "VALUES(?,?,?,?,?)", (uid("lga"), actor["user_id"], login_id, count, time.time()))
            result = {"ok": True, "revoked_login_id": login_id,
                      "requires_login": target_hash == actor["hash"], "revoked_tracks": count,
                      "scope": "selected_credential_only"}
        # SQL fences late results; cancellation/buffer cleanup runs after commit only.
        await manager.revoke_credentials((target_hash,))
        return result


def install_login_inventory(app, store, identity, manager, APIError, limit):
    installed = getattr(app.state, "login_inventory", None)
    if installed is not None:
        return installed
    service = LoginInventory(store, app.state.account_security, APIError)

    class RedactedLoginRoute(APIRoute):
        def get_route_handler(self):
            handler = super().get_route_handler()

            async def redacted(request):
                try:
                    return await handler(request)
                except RequestValidationError:
                    raise APIError(422, "invalid_login_request") from None
            return redacted

    router = APIRouter(route_class=RedactedLoginRoute)

    @router.get("/v1/auth/logins", response_model=LoginInventoryPage)
    async def list_logins(request: Request):
        actor = identity(request)
        query = request.query_params
        if (any(key not in {"limit", "after"} for key in query)
                or any(len(query.getlist(key)) != 1 for key in query)):
            raise APIError(422, "invalid_login_query")
        raw_limit = query.get("limit", "50")
        if _LIMIT.fullmatch(raw_limit) is None or not 1 <= int(raw_limit) <= MAX_PAGE_SIZE:
            raise APIError(422, "invalid_login_query")
        return service.list_logins(actor, int(raw_limit), query.get("after"))

    @router.post("/v1/auth/logins/revoke", response_model=LoginRevocationResult)
    async def revoke_login(body: RevokeLogin, request: Request):
        actor = identity(request, mutation=True)
        limit(request, "account-security", 5)
        return await service.revoke(actor, body.login_id, body.current_password, manager)

    app.include_router(router)
    app.state.login_inventory = service
    return service
