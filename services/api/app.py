"""FastAPI entry point. All resources are owner+tenant or scoped viewer authorized."""
import asyncio
import hashlib
import hmac
import math
import secrets
import sqlite3
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request, Response, WebSocket
from starlette.exceptions import HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, FileResponse, PlainTextResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .providers import InferenceProvider, ReadinessCache
from .security import SecurityMiddleware, error_response
from .settings import Settings
from .store import Store, digest, opaque, uid
from .streaming import StreamManager
from .audio_profiles import audio_profile_descriptor
from .access import WorkspaceAccess, AccessDenied
from .workspaces import install_workspaces
from .retention import install_retention, RetentionError
from .content import install_content
from .glossary import install_glossary
from .events import install_events
from .idempotency import CreationReceipts, derive_stream_token
from .account_security import install_account_security
from .login_inventory import install_login_inventory
from .capture_gate import install_capture_gate


class APIError(Exception):
    def __init__(self, status, code, message=None, retryable=False):
        self.status, self.code, self.message, self.retryable = status, code, message or code, retryable


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Register(StrictBody):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=1024)
    display_name: str = Field(min_length=1, max_length=100)


class Login(StrictBody):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=1024)


class SessionCreate(StrictBody):
    title: str = Field(min_length=1, max_length=200)
    scenario: Literal["conversation", "meeting"] = "conversation"
    language_pair: Literal["yue-zh-CN"] = "yue-zh-CN"


class TrackCreate(StrictBody):
    source_type: Literal["mic", "tab", "system"]
    client_instance: str = Field(min_length=1, max_length=128)


class Renew(StrictBody):
    pass


class Complete(StrictBody):
    expected_version: int = Field(ge=1)


class InviteCreate(StrictBody):
    ttl_seconds: int = Field(default=900, ge=60, le=86400)


class Redeem(StrictBody):
    invite_secret: str = Field(min_length=20, max_length=200)


def password_hash(password):
    salt = secrets.token_bytes(16)
    value = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1, dklen=32)
    return "scrypt$16384$8$1$" + salt.hex() + "$" + value.hex()


def password_verify(password, encoded):
    try:
        _, n, r, p, salt, expected = encoded.split("$")
        actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(actual.hex(), expected)
    except (ValueError, TypeError):
        return False


def mount_web(app, webdist):
    """Mount only lead-built distribution; shared assets stay inside webdist/shared."""
    root = Path(webdist).resolve()
    if not root.is_dir() or not (root / "index.html").is_file():
        raise ValueError("webdist must contain a built index.html")
    if (root / "shared").is_dir():
        app.mount("/shared", StaticFiles(directory=root / "shared"), name="shared")

    @app.get("/view", include_in_schema=False)
    async def view_shell():
        return FileResponse(root / "index.html")

    app.mount("/", StaticFiles(directory=root, html=True), name="web")


def create_app(settings=None, *, provider=None):
    settings = settings or Settings.from_env()
    if isinstance(settings, dict):
        settings = Settings(**settings)
    store = Store(settings.db_path)
    access = WorkspaceAccess(store)
    receipts = CreationReceipts(store, APIError)
    inference = provider if provider is not None else InferenceProvider(settings)
    readiness = ReadinessCache(inference, settings.readiness_cache_seconds)
    manager = StreamManager(store, settings, inference, readiness=readiness)
    manager.access = access

    @asynccontextmanager
    async def lifespan(app):
        manager.start()
        try:
            yield
        finally:
            await manager.close()
            store.db.close()

    app = FastAPI(title="Cantonese Caption Pilot API", version="0.1", lifespan=lifespan)
    app.state.settings, app.state.store, app.state.provider, app.state.streams = settings, store, inference, manager
    app.state.readiness = readiness
    app.state.access = access
    app.state.creation_receipts = receipts
    app.mount_web = lambda path: mount_web(app, path)
    app.mountweb = app.mount_web
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.allowed_origins + settings.client_origins), allow_credentials=True, allow_methods=["GET", "POST", "DELETE", "OPTIONS"], allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "Idempotency-Key"], expose_headers=["Idempotency-Replayed", "X-Result-Version"])
    buckets = defaultdict(deque)

    @app.exception_handler(APIError)
    async def api_error(request, exc):
        return error_response(exc.status, exc.code, exc.message, exc.retryable)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return JSONResponse(status_code=422, content={"error": {"code": "invalid_request", "message": "Request fields failed validation", "retryable": False}})

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return error_response(exc.status_code, "not_found" if exc.status_code == 404 else "http_error")

    # Added last to guard HTTP/WS and preflight before CORS or resource handlers.
    app.add_middleware(SecurityMiddleware, settings=settings)

    def limit(request, category, maximum=10):
        key = (request.client.host if request.client else "local", category)
        now = time.monotonic()
        bucket = buckets[key]
        while bucket and bucket[0] < now - 60:
            bucket.popleft()
        if len(bucket) >= maximum:
            raise APIError(429, "rate_limited", retryable=True)
        bucket.append(now)

    def origin(request, scope="web", required=True):
        value = request.headers.get("origin")
        allowed = settings.allowed_origins if scope == "web" else settings.client_origins
        if value is None and not required:
            return
        if scope == "client" and value is None and settings.allow_native_clients:
            return
        if value not in allowed:
            raise APIError(403, "origin_forbidden")

    def identity(request, mutation=False, viewer=False):
        authorization = request.headers.get("authorization", "")
        token = None
        kind = "cookie"
        if authorization:
            if not authorization.startswith("Bearer ") or len(authorization) > 512:
                raise APIError(401, "invalid_auth")
            token, kind = authorization[7:], "bearer"
        else:
            token = request.cookies.get(settings.cookie_name)
        if not isinstance(token, str) or not token or len(token) > 512:
            raise APIError(401, "authentication_required")
        row = store.one("SELECT a.*,u.tenant_id,u.email,u.display_name FROM auth_tokens a JOIN users u ON u.id=a.user_id WHERE a.hash=? AND a.expires>? AND a.kind=?", (digest(token), time.time(), kind))
        if row:
            if kind == "bearer":
                origin(request, "client")
            else:
                origin(request, required=mutation)
                if mutation and not hmac.compare_digest(request.headers.get("x-csrf-token", ""), row["csrf"]):
                    raise APIError(403, "csrf_invalid")
            active_tenant = row.get("active_tenant_id") or row["tenant_id"]
            if not access.active_member(row["user_id"], active_tenant):
                recovery = request.url.path in {"/v1/workspaces", "/v1/auth/me", "/v1/auth/logout", "/v1/auth/password", "/v1/auth/revoke-all", "/v1/auth/logins", "/v1/auth/logins/revoke"} or (request.url.path.startswith("/v1/workspaces/") and request.url.path.endswith("/select"))
                if not recovery or not access.active_member(row["user_id"], row["tenant_id"]):
                    raise APIError(403, "membership_required")
                active_tenant = row["tenant_id"]
            return {**row, "home_tenant_id": row["tenant_id"], "tenant_id": active_tenant}
        if viewer and kind == "bearer":
            grant = store.one("SELECT i.session_id,i.id AS invite_id FROM viewer_grants g JOIN invites i ON i.id=g.invite_id WHERE g.hash=? AND g.expires>? AND i.expires>? AND i.revoked=0", (digest(token), time.time(), time.time()))
            if grant:
                origin(request, required=False)
                return {"viewer_session": grant["session_id"]}
        raise APIError(401, "invalid_auth")

    def assert_content_available(session_id):
        policy = getattr(app.state, "retention", None)
        if policy is None:
            if not store.one("SELECT id FROM sessions WHERE id=?", (session_id,)):
                raise APIError(404, "session_not_found")
            return
        value = policy.check_session(session_id)
        if not value["exists"]:
            raise APIError(404, "session_not_found")
        if not value["accessible"]:
            raise APIError(410, "content_unavailable")

    app.state.assert_content_available = assert_content_available

    def authorize_read(request, session_id):
        user = identity(request, viewer=True)
        row = store.one("SELECT * FROM sessions WHERE id=?", (session_id,))
        if not row:
            raise APIError(404, "session_not_found")
        if user.get("viewer_session") != session_id and (not user.get("user_id") or not access.can(user["user_id"], user["tenant_id"], session_id, "read")):
            raise APIError(404, "session_not_found")
        assert_content_available(session_id)
        return user, row

    app.state.authorize_session_read = authorize_read

    def require_current_credential(user, db):
        auth = db.execute("SELECT a.user_id,a.active_tenant_id,u.tenant_id FROM auth_tokens a JOIN users u ON u.id=a.user_id WHERE a.hash=? AND a.expires>?", (user["hash"], time.time())).fetchone()
        if not auth or auth["user_id"] != user["user_id"]:
            raise APIError(401, "invalid_auth")
        if (auth["active_tenant_id"] or auth["tenant_id"]) != user["tenant_id"] or not access.active_member(user["user_id"], user["tenant_id"]):
            raise APIError(403, "workspace_changed")

    def owner(request, session_id, mutation=False):
        user = identity(request, mutation)
        row = store.one("SELECT * FROM sessions WHERE id=? AND owner_id=? AND tenant_id=?", (session_id, user["user_id"], user["tenant_id"]))
        if not row:
            raise APIError(404, "session_not_found")
        assert_content_available(session_id)
        return user, row

    def project_snapshot(user, result):
        # Final projection follows every snapshot/provider await. Never use a
        # previously collected flag: a late pause must be reflected in this row.
        paused = app.state.capture_gate.is_paused(result["id"])
        result = {**result, "capture_paused": paused}
        scopes = {scope: bool(user.get("user_id") and access.can(user["user_id"], user["tenant_id"], result["id"], scope)) for scope in ("read", "capture", "control")}
        if paused:
            scopes["capture"] = False
        is_owner = bool(user.get("user_id") == result["owner_id"] and user.get("tenant_id") == result["tenant_id"])
        scopes.update(owner=is_owner, export=is_owner, edit=is_owner)
        if user.get("viewer_session") == result["id"]:
            scopes["read"] = True
        if is_owner:
            return {**result, "permissions": scopes}
        keep = ("id", "title", "scenario", "language_pair", "version", "state", "completed", "created", "capabilities", "retention_days", "expires_at", "capture_paused")
        segment_fields = ("id", "segment_id", "track_id", "start_ms", "end_ms", "source_text", "translated_text", "revision", "source_revision", "is_final", "model_profile_version", "translation_state", "human_edit_version", "reviewed_source_text", "reviewed_translated_text")
        drafts = {"translation_drafts": manager.translation_drafts(result["id"])} if settings.online_draft_translation else {}
        return {**{k: result[k] for k in keep if k in result}, **drafts, "permissions": scopes, "tracks": [{k: t[k] for k in ("id", "source_type", "state") if k in t} for t in result["tracks"]], "segments": [{k: s[k] for k in segment_fields if k in s} for s in result["segments"]], "partial_segments": [{k: p[k] for k in segment_fields + ("type", "session_id") if k in p} for p in result.get("partial_segments", [])]}

    app.state.project_session_snapshot = project_snapshot
    app.state.live_partial_segments = manager.partial_segments
    if settings.online_draft_translation:
        app.state.live_translation_drafts = manager.translation_drafts

    async def capabilities():
        health = await readiness.health()
        ready = health.get("ready") is True
        if settings.inference_asr_mode == "online":
            ready = ready and health.get("streaming_asr") is True
        online = ready and settings.inference_asr_mode == "online"
        return {"ready": ready, "provider_ready": ready, "status": "ready" if ready else "not_ready", "profile": health.get("profile", "unknown"), "streaming_asr": online, "phrase_based_asr": settings.inference_asr_mode == "phrase", "partial_captions": online, "draft_translation": online and settings.online_draft_translation, "audio_gap_replay": settings.audio_gap_replay, "audio_profile_negotiation": True, "audio_profiles": [audio_profile_descriptor()], "audio_replay_protocol": "same-lease-v1" if settings.audio_gap_replay else None, "translation": ready, "phase": "online-pilot-not-quality-validated" if online else "phrase-based-pilot" if settings.inference_asr_mode == "phrase" else "online-not-ready", "sample_rate": 16000, "max_tracks": 2, "queue_ms": 2000, "poll_interval_ms": 1000, "max_concurrent_tracks": settings.max_concurrent_tracks, "max_owner_tracks": settings.max_owner_tracks, "max_session_seconds": settings.max_session_seconds, "stream_token_ttl_seconds": settings.stream_token_ttl_seconds, "max_binary_bytes": 6440, "max_control_bytes": 2048, "readiness_cache_seconds": settings.readiness_cache_seconds}

    async def snapshot(session_id):
        assert_content_available(session_id)
        store.reap(settings.lease_timeout_seconds)
        row = store.one("SELECT * FROM sessions WHERE id=?", (session_id,))
        tracks = store.all("SELECT id,source_type,client_instance,state,epoch,lease_generation,next_seq,next_pts FROM tracks WHERE session_id=? ORDER BY rowid", (session_id,))
        segments = store.all("SELECT * FROM segments WHERE session_id=? ORDER BY start_ms,rowid", (session_id,))
        content = getattr(app.state, "content_for_session", None)
        decorated = content(session_id) if content else {}
        term_contexts = {r["segment_id"]: r for r in store.all("SELECT segment_id,version,content_hash FROM segment_term_context WHERE session_id=?", (session_id,))}
        for segment in segments:
            segment.update(decorated.get(segment["id"], {}))
            terms = term_contexts.get(segment["id"])
            if terms:
                segment.update(term_profile_version=terms["version"], term_profile_hash=terms["content_hash"])
            segment["is_final"] = bool(segment["is_final"])
            segment["segment_id"] = segment["id"]
        usage = store.one("SELECT sample_count FROM usage WHERE session_id=?", (session_id,)) or {"sample_count": 0}
        usage.update({"audio_seconds": usage["sample_count"] / 16000, "billing_basis": "unique_accepted_samples"})
        caps = await capabilities()
        assert_content_available(session_id)
        drafts = {"translation_drafts": manager.translation_drafts(session_id)} if settings.online_draft_translation else {}
        return {**row, **drafts, "completed": bool(row["completed"]), "tracks": tracks, "segments": segments, "partial_segments": manager.partial_segments(session_id), "usage": usage, "capabilities": caps}

    def auth_result(user, csrf):
        tenant = store.one("SELECT id,name FROM tenants WHERE id=?", (user["tenant_id"],))
        return {"user": {"id": user["id"], "email": user["email"], "display_name": user["display_name"]}, "tenant": tenant, "csrf": csrf}

    def issue(user, response, kind):
        token, csrf = opaque(), opaque()
        ttl = settings.auth_ttl_seconds if kind == "cookie" else settings.client_ttl_seconds
        with store.transaction() as db:
            current = db.execute("SELECT u.password_hash,COALESCE(e.epoch,0) AS auth_epoch FROM users u LEFT JOIN account_auth_epochs e ON e.user_id=u.id WHERE u.id=?", (user["id"],)).fetchone()
            # Password verification ran outside this transaction. A revoke-all or password
            # mutation committed during that await must prevent issuing a new old-epoch login.
            if not current or current["auth_epoch"] != user.get("auth_epoch", 0) or not hmac.compare_digest(current["password_hash"], user["password_hash"]):
                raise APIError(401, "invalid_credentials")
            created_at, auth_hash = time.time(), digest(token)
            db.execute("INSERT INTO auth_tokens(hash,user_id,kind,csrf,expires,active_tenant_id) VALUES(?,?,?,?,?,?)", (auth_hash, user["id"], kind, csrf, created_at + ttl, user["tenant_id"]))
            app.state.login_inventory.record(db, auth_hash, created_at)
        result = auth_result(user, csrf)
        if kind == "cookie":
            response.set_cookie(settings.cookie_name, token, httponly=True, secure=settings.cookie_secure, samesite="strict", max_age=ttl, path="/")
        else:
            result.pop("csrf")
            result.update(access_token=token, expires_in=ttl)
        return result

    @app.get("/health")
    async def health():
        value = await capabilities()
        return {"ok": True, "status": value["status"], "provider_ready": value["provider_ready"]}

    @app.get("/v1/capabilities")
    async def get_capabilities():
        return await capabilities()

    @app.post("/v1/auth/register", status_code=201)
    async def register(body: Register, request: Request, response: Response):
        origin(request)
        limit(request, "auth")
        if not settings.local_pilot_registration:
            raise APIError(403, "registration_disabled")
        email = body.email.strip().lower()
        if "@" not in email or any(c.isspace() for c in email) or not body.display_name.strip():
            raise APIError(422, "invalid_identity")
        user_id, tenant_id = uid("usr"), uid("ten")
        encoded = await asyncio.to_thread(password_hash, body.password)
        try:
            with store.transaction() as db:
                db.execute("INSERT INTO tenants VALUES(?,?)", (tenant_id, body.display_name.strip() + " personal"))
                db.execute("INSERT INTO users VALUES(?,?,?,?,?)", (user_id, tenant_id, email, body.display_name.strip(), encoded))
        except sqlite3.IntegrityError:
            raise APIError(409, "registration_unavailable")
        access.initialize_personal(user_id, tenant_id)
        user = app.state.account_security.snapshot_user(user_id)
        return issue(user, response, "cookie")

    async def authenticate(body, request, response, kind):
        origin(request, "web" if kind == "cookie" else "client")
        limit(request, "auth")
        user = store.one("SELECT u.*,COALESCE(e.epoch,0) AS auth_epoch FROM users u LEFT JOIN account_auth_epochs e ON e.user_id=u.id WHERE u.email=?", (body.email.strip().lower(),))
        # A fixed dummy scrypt derivation keeps nonexistent-account paths expensive.
        encoded = user["password_hash"] if user else "scrypt$16384$8$1$" + "00"*16 + "$" + "00"*32
        valid = await asyncio.to_thread(password_verify, body.password, encoded)
        if not user or not valid:
            raise APIError(401, "invalid_credentials")
        return issue(user, response, kind)

    @app.post("/v1/auth/login")
    async def login(body: Login, request: Request, response: Response):
        return await authenticate(body, request, response, "cookie")

    @app.post("/v1/auth/client-login")
    async def client_login(body: Login, request: Request, response: Response):
        return await authenticate(body, request, response, "bearer")

    @app.get("/v1/auth/me")
    async def me(request: Request):
        user = identity(request)
        return auth_result({**user, "id": user["user_id"]}, user["csrf"])

    @app.post("/v1/auth/logout")
    async def logout(request: Request, response: Response):
        user = identity(request, True)
        with store.transaction() as db:
            writer_credentials = [r["hash"] for r in db.execute("SELECT hash FROM auth_tokens WHERE user_id=?", (user["user_id"],))]
            db.execute("DELETE FROM auth_tokens WHERE hash=?", (user["hash"],))
        # Stop this person's writers, not other collectors in the same team session.
        # Other independent login credentials remain valid but their existing streams stop.
        await manager.end_owner(user["user_id"], writer_credentials)
        # Do not clear a later login cookie through a delayed logout response.
        # The presented credential is revoked in SQL and the caller tears down local state.
        return {"ok": True}

    @app.post("/v1/sessions", status_code=201)
    async def create_session(body: SessionCreate, request: Request, response: Response):
        user = identity(request, True)
        key, payload = receipts.parse_key(request.headers), body.model_dump()
        replayed = False
        with store.transaction() as db:
            require_current_credential(user, db)
            receipt = receipts.lookup(db, user, "sessions.create", key, payload)
            if receipt is not None:
                if receipt["session_id"] is None:
                    raise APIError(410, "idempotency_resource_deleted")
                session_id = receipt["session_id"]
                owner(request, session_id, True)
                replayed = True
            else:
                limit(request, "create_session", 30)
                session_id, now = uid("ses"), time.time()
                db.execute("INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,created,expires_at) VALUES(?,?,?,?,?,?,?,?)", (session_id, user["user_id"], user["tenant_id"], body.title, body.scenario, body.language_pair, now, now + 30 * 86400))
                db.execute("INSERT INTO usage(session_id) VALUES(?)", (session_id,))
                receipts.record(db, user, "sessions.create", key, payload, session_id=session_id)
        result = await snapshot(session_id)
        # Replays are current authorized resources, never a stale cached private response.
        current, _ = owner(request, session_id)
        response.headers["Idempotency-Replayed"] = "true" if replayed else "false"
        return {"session": project_snapshot(current, result)}

    @app.get("/v1/sessions")
    async def list_sessions(request: Request):
        user = identity(request)
        rows = access.visible_sessions(user["user_id"], user["tenant_id"])
        values = []
        for row in rows:
            try:
                result = await snapshot(row["id"])
                current, _ = authorize_read(request, row["id"])
                values.append(result)
            except APIError as exc:
                if exc.status not in (404, 410):
                    raise
        # Later snapshot awaits can revoke an earlier row or change this credential
        # workspace. Recheck the whole response, not just the last collected item.
        projected = []
        with store.transaction() as db:
            require_current_credential(user, db)
            for result in values:
                try:
                    current, _ = authorize_read(request, result["id"])
                    if current.get("hash") != user["hash"] or current["tenant_id"] != user["tenant_id"]:
                        raise APIError(403, "workspace_changed")
                    result["partial_segments"] = manager.partial_segments(result["id"])
                    if settings.online_draft_translation:
                        result["translation_drafts"] = manager.translation_drafts(result["id"])
                    projected.append(project_snapshot(current, result))
                except APIError as exc:
                    if exc.status not in (404, 410):
                        raise
        return {"sessions": projected}

    @app.get("/v1/sessions/{session_id}")
    async def get_session(session_id: str, request: Request):
        authorize_read(request, session_id)
        result = await snapshot(session_id)
        user, _ = authorize_read(request, session_id)
        return project_snapshot(user, result)

    def creation_credential(request, user):
        authorization = request.headers.get("authorization", "")
        credential = authorization[7:] if authorization.startswith("Bearer ") else request.cookies.get(settings.cookie_name)
        if not isinstance(credential, str) or not hmac.compare_digest(digest(credential), user["hash"]):
            raise APIError(401, "invalid_auth")
        return credential

    def replay_created_track(db, user, request, session_id, operation, key, payload):
        require_current_credential(user, db)
        # Only this authenticated user/tenant/route/key/body can see their own tombstone.
        receipt = receipts.lookup(db, user, operation, key, payload)
        if receipt is not None and (receipt["session_id"] is None or receipt["track_id"] is None):
            raise APIError(410, "idempotency_resource_deleted")
        if not access.can(user["user_id"], user["tenant_id"], session_id, "capture"):
            raise APIError(404, "session_not_found")
        assert_content_available(session_id)
        # Also applies to creation-idempotency replay, before health and again
        # inside the final insertion transaction. Existing streams are untouched.
        app.state.capture_gate.assert_admission(session_id, db)
        if receipt is None:
            return None
        track = db.execute("SELECT * FROM tracks WHERE id=? AND session_id=?", (receipt["track_id"], session_id)).fetchone()
        session_row = db.execute("SELECT completed,state FROM sessions WHERE id=?", (session_id,)).fetchone()
        if not track or receipt["auth_hash"] != user["hash"] or track["auth_hash"] != user["hash"] or track["origin_value"] != request.headers.get("origin", ""):
            raise APIError(403, "stream_scope_mismatch")
        if track["state"] != "created" or track["lease_generation"] != 0 or track["next_seq"] != "0" or track["next_pts"] != "0" or track["pending_token_hash"] is not None or session_row["completed"] or session_row["state"] == "draining" or manager.authorization_problem(track):
            raise APIError(409, "idempotency_result_unavailable")
        token = derive_stream_token(creation_credential(request, user), receipt["key_hash"], track["id"], track["epoch"])
        if not hmac.compare_digest(track["token_hash"], digest(token)):
            raise APIError(409, "idempotency_result_unavailable")
        remaining = min(settings.stream_token_ttl_seconds, math.ceil(track["token_expires"] - time.time()))
        if remaining <= 0:
            raise APIError(409, "idempotency_result_unavailable")
        return {"track": {"id": track["id"], "epoch": track["epoch"], "lease_generation": 0, "sample_rate": 16000}, "stream_token": token, "expires_in": remaining, "ws_url": "/v1/streams"}

    @app.post("/v1/sessions/{session_id}/tracks", status_code=201)
    async def start_track(session_id: str, body: TrackCreate, request: Request, response: Response):
        user = identity(request, True)
        key, payload = receipts.parse_key(request.headers), body.model_dump()
        operation = "tracks.create:" + digest(session_id)
        store.reap(settings.lease_timeout_seconds)
        with store.transaction() as db:
            replay = replay_created_track(db, user, request, session_id, operation, key, payload)
        if replay is not None:
            response.headers["Idempotency-Replayed"] = "true"
            return replay
        caps = await capabilities()
        with store.transaction() as db:
            replay = replay_created_track(db, user, request, session_id, operation, key, payload)
            if replay is not None:
                response.headers["Idempotency-Replayed"] = "true"
                return replay
            if not caps["provider_ready"]:
                raise APIError(503, "inference_not_ready", retryable=True)
            # Allocate no new stream credential until the current gate/auth fence.
            token, track_id, epoch = opaque(), uid("trk"), secrets.randbelow(2**32-1)+1
            now = time.time()
            row = db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
            if not row or not access.can(user["user_id"], user["tenant_id"], session_id, "capture"):
                raise APIError(404, "session_not_found")
            assert_content_available(session_id)
            require_current_credential(user, db)
            if row["started_at"] is not None and now >= row["started_at"] + settings.max_session_seconds:
                raise APIError(409, "session_duration_exceeded")
            if row["state"] == "draining" or row["completed"]:
                raise APIError(409, "session_completed_or_draining")
            live = db.execute("SELECT COUNT(*) FROM tracks WHERE session_id=? AND state!='ended'", (session_id,)).fetchone()[0]
            if live >= 2:
                raise APIError(409, "track_limit")
            global_count = db.execute("SELECT COUNT(*) FROM tracks WHERE state!='ended'").fetchone()[0]
            owner_count = db.execute("SELECT COUNT(*) FROM tracks t JOIN auth_tokens a ON a.hash=t.auth_hash WHERE t.state!='ended' AND a.user_id=?", (user["user_id"],)).fetchone()[0]
            if owner_count >= settings.max_owner_tracks:
                raise APIError(429, "owner_track_capacity", retryable=True)
            if global_count >= settings.max_concurrent_tracks:
                raise APIError(429, "global_track_capacity", retryable=True)
            if key is not None:
                token = derive_stream_token(creation_credential(request, user), receipts.key_hash(key), track_id, epoch)
            db.execute("INSERT INTO tracks(id,session_id,source_type,client_instance,state,epoch,last_seen,token_hash,token_expires,origin_scope,auth_hash,origin_value) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (track_id, session_id, body.source_type, body.client_instance, "created", epoch, now, digest(token), now+settings.stream_token_ttl_seconds, "web" if user["kind"] == "cookie" else "client", user["hash"], request.headers.get("origin", "")))
            db.execute("UPDATE sessions SET state='live',version=version+1,started_at=COALESCE(started_at,?) WHERE id=?", (now, session_id))
            receipts.record(db, user, operation, key, payload, session_id=session_id, track_id=track_id, auth_hash=user["hash"], now=now)
        response.headers["Idempotency-Replayed"] = "false"
        return {"track": {"id": track_id, "epoch": epoch, "lease_generation": 0, "sample_rate": 16000}, "stream_token": token, "expires_in": settings.stream_token_ttl_seconds, "ws_url": "/v1/streams"}

    @app.post("/v1/sessions/{session_id}/tracks/{track_id}/renew")
    async def renew_track(session_id: str, track_id: str, body: Renew, request: Request):
        user = identity(request, True)
        if not access.can(user["user_id"], user["tenant_id"], session_id, "capture"):
            raise APIError(404, "session_not_found")
        assert_content_available(session_id)
        token, now = opaque(), time.time()
        with store.transaction() as db:
            track = db.execute("SELECT t.*,s.owner_id,s.tenant_id,s.completed,s.started_at FROM tracks t JOIN sessions s ON s.id=t.session_id WHERE t.id=? AND t.session_id=?", (track_id, session_id)).fetchone()
            if not track or not access.can(user["user_id"], user["tenant_id"], session_id, "capture"):
                raise APIError(404, "track_not_found")
            require_current_credential(user, db)
            assert_content_available(session_id)
            if track["auth_hash"] != user["hash"] or track["origin_value"] != request.headers.get("origin", ""):
                raise APIError(403, "stream_scope_mismatch")
            require_current_credential(user, db)
            if track["state"] not in ("created", "active") or track["completed"]:
                raise APIError(409, "stream_ending")
            if track["token_expires"] <= now:
                raise APIError(401, "stream_token_expired")
            if track["started_at"] is None or now >= track["started_at"] + settings.max_session_seconds:
                raise APIError(409, "session_duration_exceeded")
            # Issuing alone cannot extend the already-authenticated connection. Only
            # a matching in-band reauthenticate promotes this single pending token.
            db.execute("UPDATE tracks SET pending_token_hash=?,pending_token_expires=? WHERE id=?", (digest(token), now+settings.stream_token_ttl_seconds, track_id))
        return {"stream_token": token, "expires_in": settings.stream_token_ttl_seconds, "track_id": track_id}

    @app.post("/v1/sessions/{session_id}/complete")
    async def complete(session_id: str, body: Complete, request: Request):
        user = identity(request, True)
        if not access.can(user["user_id"], user["tenant_id"], session_id, "control"):
            raise APIError(404, "session_not_found")
        assert_content_available(session_id)
        store.reap(settings.lease_timeout_seconds)
        with store.transaction() as db:
            require_current_credential(user, db)
            if not access.can(user["user_id"], user["tenant_id"], session_id, "control"):
                raise APIError(404, "session_not_found")
            assert_content_available(session_id)
            row = db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
            if not row["completed"]:
                if row["version"] != body.expected_version:
                    raise APIError(409, "version_conflict")
                db.execute("UPDATE sessions SET completed=1,state='draining',version=version+1 WHERE id=?", (session_id,))
        app.state.retention.complete(session_id)
        await manager.end_session(session_id)
        result = await snapshot(session_id)
        current, _ = authorize_read(request, session_id)
        return {"session": project_snapshot(current, result)}

    @app.delete("/v1/sessions/{session_id}")
    async def delete(session_id: str, request: Request):
        user = identity(request, True)
        store.reap(settings.lease_timeout_seconds)
        try:
            receipt = app.state.retention.delete(session_id, user)
        except RetentionError as exc:
            raise APIError(exc.status, exc.code) from None
        return {"ok": True, "receipt": receipt}

    @app.get("/v1/sessions/{session_id}/export")
    async def export(session_id: str, request: Request, format: Literal["txt", "json"] = "txt"):
        owner(request, session_id)
        result = await snapshot(session_id)
        owner(request, session_id)
        headers = {"Content-Disposition": 'attachment; filename="captions.' + format + '"'}
        if format == "json":
            # Legacy export is durable-only just like the versioned transcript exports.
            durable = {key: value for key, value in result.items() if key not in {"partial_segments", "translation_drafts"}}
            return JSONResponse(durable, headers=headers)
        lines = [result["title"]]
        for s in result["segments"]:
            lines.append("[" + str(s["start_ms"]) + "-" + str(s["end_ms"]) + "] " + s["source_text"])
            if s["translated_text"]:
                lines.append(s["translated_text"])
        return PlainTextResponse("\n".join(lines), headers=headers)

    @app.post("/v1/sessions/{session_id}/invites", status_code=201)
    async def invite(session_id: str, body: InviteCreate, request: Request):
        owner(request, session_id, True)
        limit(request, "invite", 30)
        invite_id, secret = uid("inv"), opaque()
        store.execute("INSERT INTO invites VALUES(?,?,?,?,0)", (invite_id, session_id, digest(secret), time.time()+body.ttl_seconds))
        return {"invite_id": invite_id, "invite_secret": secret, "viewer_path": "/view#invite=" + secret, "expires_in": body.ttl_seconds}

    @app.post("/v1/invites/redeem")
    async def redeem(body: Redeem, request: Request):
        origin(request)
        limit(request, "redeem", 30)
        now = time.time()
        with store.transaction() as db:
            row = db.execute("SELECT * FROM invites WHERE secret_hash=? AND revoked=0 AND expires>?", (digest(body.invite_secret), now)).fetchone()
            if not row:
                raise APIError(401, "invite_invalid")
            assert_content_available(row["session_id"])
            token = opaque()
            ttl = min(settings.viewer_ttl_seconds, int(row["expires"] - now))
            db.execute("INSERT INTO viewer_grants VALUES(?,?,?)", (digest(token), row["id"], now+ttl))
        return {"viewer_token": token, "session_id": row["session_id"], "expires_in": ttl}

    @app.delete("/v1/sessions/{session_id}/invites/{invite_id}")
    async def revoke(session_id: str, invite_id: str, request: Request):
        owner(request, session_id, True)
        with store.transaction() as db:
            row = db.execute("SELECT id FROM invites WHERE id=? AND session_id=?", (invite_id, session_id)).fetchone()
            if not row:
                raise APIError(404, "invite_not_found")
            db.execute("UPDATE invites SET revoked=1 WHERE id=?", (invite_id,))
            db.execute("DELETE FROM viewer_grants WHERE invite_id=?", (invite_id,))
        return {"ok": True}

    @app.websocket("/v1/streams")
    async def streams(websocket: WebSocket):
        await manager.serve(websocket)

    retention = install_retention(app, store, identity, owner, APIError)
    manager.retention = retention
    install_capture_gate(app, store, access, identity, require_current_credential, APIError, settings)
    content_for_session = install_content(app, store, identity, owner, APIError)
    glossary = install_glossary(app, store, identity, owner, APIError)
    manager.glossary = glossary
    install_events(app, store, identity, owner, APIError, snapshot)
    install_workspaces(app, store, access, identity, owner, APIError, auth_result, manager)
    install_account_security(app, store, identity, manager, APIError, password_verify, password_hash, limit, settings)
    install_login_inventory(app, store, identity, manager, APIError, limit)

    if settings.webdist:
        mount_web(app, settings.webdist)
    return app
