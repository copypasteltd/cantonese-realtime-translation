"""Account-wide password/credential revocation; no app import or runtime startup.

Password work runs off-loop and outside Store.transaction(). A detached user
snapshot plus an account-wide epoch fences both password changes and revoke-all.
The separate epoch table preserves legacy five-column users INSERTs. Installers
and token issuers must use snapshot_user(), not cache an epoch across requests.

After the atomic database commit the installer awaits exactly
manager.revoke_credentials(credential_hashes). That hook must discard in-flight
work and buffers without re-bumping already invalidated track generations.
"""
import asyncio
import time
import unicodedata

from fastapi import APIRouter, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .store import uid


MAX_PASSWORD_CHARS = 1024
MAX_PASSWORD_BYTES = 4096
MAX_AUTH_EPOCH = 2**63 - 1


def _password(value, minimum):
    """No trimming or normalization: exact Unicode password identity is retained."""
    if (type(value) is not str or not minimum <= len(value) <= MAX_PASSWORD_CHARS
            or not value.strip()
            or any(unicodedata.category(char) in {"Cc", "Cs"} for char in value)):
        raise ValueError("invalid_password")
    if len(value.encode("utf-8", "strict")) > MAX_PASSWORD_BYTES:
        raise ValueError("invalid_password")
    return value


class RevokeAllCredentials(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    current_password: str = Field(min_length=1, max_length=MAX_PASSWORD_CHARS)

    @field_validator("current_password")
    @classmethod
    def current_password_valid(cls, value):
        return _password(value, 1)


class ChangePassword(RevokeAllCredentials):
    new_password: str = Field(min_length=12, max_length=MAX_PASSWORD_CHARS)

    @field_validator("new_password")
    @classmethod
    def new_password_valid(cls, value):
        return _password(value, 12)


class AccountSecurityResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    ok: bool
    requires_login: bool
    revoked_credentials: int = Field(ge=0)
    revoked_viewing_invites: int = Field(ge=0)


class AccountSecurity:
    def __init__(self, store, password_verify, password_hash, APIError):
        self.store = store
        self.password_verify = password_verify
        self.password_hash = password_hash
        self.APIError = APIError
        with store.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS account_auth_epochs(
                user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                epoch INTEGER NOT NULL DEFAULT 0 CHECK(epoch >= 0))""")
            db.execute("INSERT OR IGNORE INTO account_auth_epochs(user_id) SELECT id FROM users")
            db.execute("""CREATE TABLE IF NOT EXISTS account_security_audit(
                id TEXT PRIMARY KEY,actor_id TEXT NOT NULL,created REAL NOT NULL,
                action TEXT NOT NULL CHECK(action IN ('password.changed','credentials.revoked')),
                revoked_credentials INTEGER NOT NULL CHECK(revoked_credentials >= 0),
                revoked_viewing_invites INTEGER NOT NULL CHECK(revoked_viewing_invites >= 0))""")

    def _error(self, status, code):
        raise self.APIError(status, code)

    def snapshot_user(self, user_id):
        """Return a detached current user row, including the standard auth_epoch field."""
        return self.store.one(
            "SELECT u.*,COALESCE(e.epoch,0) AS auth_epoch FROM users u "
            "LEFT JOIN account_auth_epochs e ON e.user_id=u.id WHERE u.id=?", (user_id,))

    def _validate_password(self, value, minimum):
        try:
            return _password(value, minimum)
        except (ValueError, UnicodeError):
            self._error(422, "invalid_password")

    async def verify_current(self, user, password):
        """Verify the supplied snapshot, never a row re-fetched after an await."""
        self._validate_password(password, 1)
        encoded = user["password_hash"] if user else None
        if encoded is None or not await asyncio.to_thread(self.password_verify, password, encoded):
            self._error(403, "invalid_current_password")
        return True

    async def change_password(self, user, current_password, new_password, manager):
        self._validate_password(current_password, 1)
        self._validate_password(new_password, 12)
        return await self._mutate(user, current_password, new_password, manager)

    async def revoke_all(self, user, current_password, manager):
        self._validate_password(current_password, 1)
        return await self._mutate(user, current_password, None, manager)

    async def _mutate(self, user, current_password, new_password, manager):
        # Capture both the principal and password/epoch before ANY crypto await.
        actor = dict(user)
        if (not actor.get("user_id") or not actor.get("hash")
                or actor.get("kind") not in {"cookie", "bearer"}):
            self._error(401, "invalid_auth")
        snapshot = self.snapshot_user(actor["user_id"])
        if snapshot is None:
            self._error(409, "account_security_conflict")
        await self.verify_current(snapshot, current_password)
        if new_password is not None and new_password == current_password:
            self._error(422, "password_unchanged")
        encoded = (await asyncio.to_thread(self.password_hash, new_password)
                   if new_password is not None else snapshot["password_hash"])
        result, credential_hashes = self._commit(actor, snapshot, encoded, new_password is not None, manager)
        # No database transaction/lock spans this await; SQL already fences late results.
        await manager.revoke_credentials(credential_hashes)
        return result

    def _commit(self, actor, snapshot, encoded, password_changed, manager):
        with self.store.transaction() as db:
            current = db.execute(
                "SELECT u.password_hash,COALESCE(e.epoch,0) AS auth_epoch FROM users u "
                "LEFT JOIN account_auth_epochs e ON e.user_id=u.id WHERE u.id=?",
                (actor["user_id"],)).fetchone()
            if (current is None or current["password_hash"] != snapshot["password_hash"]
                    or current["auth_epoch"] != snapshot["auth_epoch"]
                    or current["auth_epoch"] >= MAX_AUTH_EPOCH):
                self._error(409, "account_security_conflict")
            credential = db.execute(
                "SELECT user_id,kind FROM auth_tokens WHERE hash=? AND expires>?",
                (actor["hash"], time.time())).fetchone()
            if (credential is None or credential["user_id"] != actor["user_id"]
                    or credential["kind"] != actor["kind"]):
                self._error(401, "invalid_auth")

            db.execute("INSERT OR IGNORE INTO account_auth_epochs(user_id) VALUES(?)", (actor["user_id"],))
            changed = db.execute(
                "UPDATE account_auth_epochs SET epoch=epoch+1 WHERE user_id=? AND epoch=?",
                (actor["user_id"], snapshot["auth_epoch"])).rowcount
            changed_user = db.execute(
                "UPDATE users SET password_hash=? WHERE id=? AND password_hash=?",
                (encoded, actor["user_id"], snapshot["password_hash"])).rowcount
            if changed != 1 or changed_user != 1:
                self._error(409, "account_security_conflict")

            credential_hashes = tuple(row["hash"] for row in db.execute(
                "SELECT hash FROM auth_tokens WHERE user_id=? ORDER BY hash",
                (actor["user_id"],)).fetchall())
            # Use a subquery rather than one SQL parameter per credential: accounts
            # with many tokens must revoke fully, not exceed SQLite variable limits.
            sessions = db.execute(
                "SELECT DISTINCT session_id FROM tracks WHERE auth_hash IN "
                "(SELECT hash FROM auth_tokens WHERE user_id=?)", (actor["user_id"],)).fetchall()
            db.execute(
                "UPDATE tracks SET state='ended',lease_generation=lease_generation+1,"
                "pending_token_hash=NULL,pending_token_expires=NULL WHERE auth_hash IN "
                "(SELECT hash FROM auth_tokens WHERE user_id=?)", (actor["user_id"],))
            for session in sessions:
                manager.refresh_session(db, session["session_id"])
            db.execute("DELETE FROM auth_tokens WHERE user_id=?", (actor["user_id"],))

            revoked_invites = db.execute(
                "UPDATE invites SET revoked=1 WHERE revoked=0 AND session_id IN "
                "(SELECT id FROM sessions WHERE owner_id=?)", (actor["user_id"],)).rowcount
            db.execute(
                "DELETE FROM viewer_grants WHERE invite_id IN "
                "(SELECT i.id FROM invites i JOIN sessions s ON s.id=i.session_id WHERE s.owner_id=?)",
                (actor["user_id"],))
            result = {"ok": True, "requires_login": True,
                      "revoked_credentials": len(credential_hashes),
                      "revoked_viewing_invites": revoked_invites}
            db.execute(
                "INSERT INTO account_security_audit(id,actor_id,created,action,revoked_credentials,"
                "revoked_viewing_invites) VALUES(?,?,?,?,?,?)",
                (uid("asec"), actor["user_id"], time.time(),
                 "password.changed" if password_changed else "credentials.revoked",
                 len(credential_hashes), revoked_invites))
        return result, credential_hashes


def install_account_security(app, store, identity, manager, APIError, password_verify, password_hash, limit, settings):
    """Install two strict account-self-service POSTs, reusing normal identity/CSRF."""
    installed = getattr(app.state, "account_security", None)
    if installed is not None:
        return installed
    service = AccountSecurity(store, password_verify, password_hash, APIError)

    class RedactedAccountRoute(APIRoute):
        def get_route_handler(self):
            handler = super().get_route_handler()

            async def redacted(request):
                try:
                    return await handler(request)
                except RequestValidationError:
                    # Pydantic error details contain password inputs; never echo them.
                    raise APIError(422, "invalid_password") from None
            return redacted

    router = APIRouter(route_class=RedactedAccountRoute)

    @router.post("/v1/auth/password", response_model=AccountSecurityResult)
    async def change_password(body: ChangePassword, request: Request, response: Response):
        user = identity(request, mutation=True)
        limit(request, "account-security", 5)
        result = await service.change_password(user, body.current_password, body.new_password, manager)
        # Revocation is server-side. A late Set-Cookie deletion could erase a newer
        # shared-browser login; the current page clears its memory and requests login.
        return result

    @router.post("/v1/auth/revoke-all", response_model=AccountSecurityResult)
    async def revoke_all(body: RevokeAllCredentials, request: Request, response: Response):
        user = identity(request, mutation=True)
        limit(request, "account-security", 5)
        result = await service.revoke_all(user, body.current_password, manager)
        # Revocation is server-side. A late Set-Cookie deletion could erase a newer
        # shared-browser login; the current page clears its memory and requests login.
        return result

    app.include_router(router)
    app.state.account_security = service
    return service
