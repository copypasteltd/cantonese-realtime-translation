"""Hash-only, bounded receipts for session/track creation (not authorization).

Use lookup, resource INSERTs and record in the *same* Store.transaction()
(BEGIN IMMEDIATE), allowing any exception to roll back the whole operation.
These helpers never begin, commit or roll back a caller's transaction. The
stdlib SQLite API exposes in_transaction, not a transaction's BEGIN mode; the
caller is responsible for using BEGIN IMMEDIATE rather than BEGIN DEFERRED.

The operation is a caller-provided route namespace. For track creation use a
SHA-256 of the session ID in that namespace, never a raw session route. Always
authorize independently before replaying: scope/key/request hashes are metadata,
not credentials. A receipt with a NULL parent ID is a tombstone; the caller must
return 410, not recreate that resource, until the original 24-hour TTL expires.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import re
import time
from collections.abc import Mapping


RECEIPT_TTL_SECONDS = 24 * 60 * 60
MAX_LIVE_RECEIPTS_PER_SCOPE = 1000
EXPIRED_CLEANUP_LIMIT = 100
_KEY = re.compile(r"[A-Za-z0-9_-]{16,128}\Z", re.ASCII)
_SHA256 = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_TOKEN_DOMAIN = b"caption-creation-receipt:track-create:stream-token:v1\x00"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS creation_receipts(
    scope_hash TEXT NOT NULL,
    operation TEXT NOT NULL,
    key_hash TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    session_id TEXT REFERENCES sessions(id) ON DELETE SET NULL,
    track_id TEXT REFERENCES tracks(id) ON DELETE SET NULL,
    auth_hash TEXT,
    created REAL NOT NULL,
    expires REAL NOT NULL,
    PRIMARY KEY(scope_hash,operation,key_hash)
)
"""


def _json_bytes(value):
    """Canonical JSON for JSON-native payloads; reject NaN and non-string keys."""
    def validate(item):
        if type(item) is dict:
            if any(type(key) is not str for key in item):
                raise ValueError("JSON object keys must be strings")
            for nested in item.values():
                validate(nested)
        elif type(item) is list:
            for nested in item:
                validate(nested)
        elif item is not None and type(item) not in (str, int, float, bool):
            raise ValueError("payload must contain only JSON values")

    validate(value)
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def _identifier(value):
    return type(value) is str and bool(value) and len(value) <= 512 and "\x00" not in value


def derive_stream_token(credential, key_hash, track_id, epoch):
    """Reconstruct a keyed track-creation token without persisting the secret.

    credential is the original current login credential from the authenticated
    header/cookie, NOT its stored digest or the Idempotency-Key. The operation
    domain is fixed to track creation. key_hash must come from a present, valid
    idempotency key. Changing any supplied field changes the HMAC input/key.
    Non-idempotent creation must continue to use an independently random token.
    """
    if type(credential) is str:
        secret = credential.encode("utf-8")
    elif type(credential) is bytes:
        secret = credential
    else:
        raise ValueError("a current login credential is required")
    if not secret:
        raise ValueError("a current login credential is required")
    if type(key_hash) is not str or not _SHA256.fullmatch(key_hash):
        raise ValueError("a SHA-256 of a present idempotency key is required")
    if not _identifier(track_id):
        raise ValueError("a track identifier is required")
    if type(epoch) is not int or not 0 <= epoch <= 2**63 - 1:
        raise ValueError("epoch must be a nonnegative SQLite integer")
    message = _TOKEN_DOMAIN + _json_bytes([key_hash, track_id, epoch])
    return base64.urlsafe_b64encode(hmac.new(secret, message, hashlib.sha256).digest()).rstrip(b"=").decode("ascii")


class CreationReceipts:
    """Additive SQLite metadata only; error_class accepts (status, code)."""

    def __init__(self, store, error_class):
        self.store, self.error_class = store, error_class
        with store.lock:
            if store.db.in_transaction:
                raise RuntimeError("receipt initialization requires an idle SQLite connection")
            if store.db.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
                raise RuntimeError("creation receipts require SQLite foreign_keys=ON")
            with store.transaction() as db:
                db.execute(_SCHEMA)
                db.execute("CREATE INDEX IF NOT EXISTS creation_receipts_expires ON creation_receipts(expires)")
                db.execute("CREATE INDEX IF NOT EXISTS creation_receipts_scope_expires ON creation_receipts(scope_hash,expires)")

    def _key(self, key):
        if type(key) is not str or not _KEY.fullmatch(key):
            raise self.error_class(400, "invalid_idempotency_key")
        return hashlib.sha256(key.encode("ascii")).hexdigest()

    def key_hash(self, key):
        """Validate/hash a present key for derive_stream_token; None is invalid."""
        return self._key(key)

    def parse_key(self, headers):
        """Accept exactly one strict header, retaining duplicate-header evidence.

        Supports multi-value getlist/get_all headers, ordinary mappings, and
        raw ASGI byte pairs. Never use a lossy dict conversion before this call.
        """
        if headers is None:
            return None
        if callable(getattr(headers, "getlist", None)):
            values = headers.getlist("idempotency-key")
        elif callable(getattr(headers, "get_all", None)):
            values = headers.get_all("Idempotency-Key", [])
        else:
            pairs = headers.items() if callable(getattr(headers, "items", None)) else headers
            values = []
            try:
                for name, value in pairs:
                    if ((type(name) is str and name.lower() == "idempotency-key")
                            or (type(name) is bytes and name.lower() == b"idempotency-key")):
                        values.append(value)
            except (TypeError, ValueError):
                raise self.error_class(400, "invalid_idempotency_key") from None
        if not values:
            return None
        if len(values) != 1:
            raise self.error_class(400, "invalid_idempotency_key")
        key = values[0]
        if type(key) is bytes:
            try:
                key = key.decode("ascii")
            except UnicodeDecodeError:
                raise self.error_class(400, "invalid_idempotency_key") from None
        self._key(key)
        return key

    def _request(self, db, user, operation, key, payload, now):
        if db is not self.store.db or not db.in_transaction:
            raise RuntimeError("creation receipts require the caller's BEGIN IMMEDIATE transaction")
        if not isinstance(user, Mapping) or not all(_identifier(user.get(field)) for field in ("tenant_id", "user_id")):
            raise self.error_class(400, "invalid_idempotency_scope")
        if not _identifier(operation):
            raise self.error_class(400, "invalid_idempotency_operation")
        hashed_key = self._key(key)
        try:
            request_hash = hashlib.sha256(_json_bytes(payload)).hexdigest()
            scope_hash = hashlib.sha256(_json_bytes(["creation-scope-v1", user["tenant_id"], user["user_id"]])).hexdigest()
        except (TypeError, ValueError, OverflowError, RecursionError):
            raise self.error_class(400, "invalid_idempotency_payload") from None
        now = time.time() if now is None else now
        if type(now) not in (int, float) or not math.isfinite(now) or not math.isfinite(now + RECEIPT_TTL_SECONDS):
            raise ValueError("now must be a finite timestamp")
        return (scope_hash, operation, hashed_key), request_hash, now

    @staticmethod
    def _row(db, identity):
        row = db.execute("SELECT * FROM creation_receipts WHERE scope_hash=? AND operation=? AND key_hash=?", identity).fetchone()
        return dict(row) if row is not None else None

    def _check(self, row, request_hash):
        if not hmac.compare_digest(row["request_hash"], request_hash):
            raise self.error_class(409, "idempotency_conflict")
        return row

    def lookup(self, db, user, operation, key, payload, now=None):
        """Return a detached receipt/tombstone, never a cached response body."""
        if key is None:
            return None
        identity, request_hash, now = self._request(db, user, operation, key, payload, now)
        row = self._row(db, identity)
        if row is None:
            return None
        if row["expires"] <= now:
            db.execute("DELETE FROM creation_receipts WHERE scope_hash=? AND operation=? AND key_hash=?", identity)
            return None
        return self._check(row, request_hash)

    def record(self, db, user, operation, key, payload, session_id=None,
               track_id=None, auth_hash=None, now=None):
        """Record atomically after creation; replays never extend the original TTL.

        At capacity raises 429 idempotency_limit. Let the enclosing transaction
        roll back this failure and every resource INSERT, never catch/commit it.
        Up to 100 expired receipts are removed per new record (not live ones).
        """
        if key is None:
            return None
        identity, request_hash, now = self._request(db, user, operation, key, payload, now)
        if any(value is not None and not _identifier(value) for value in (session_id, track_id)):
            raise self.error_class(400, "invalid_idempotency_resource")
        if auth_hash is not None and (type(auth_hash) is not str or not _SHA256.fullmatch(auth_hash)):
            raise self.error_class(400, "invalid_idempotency_auth_hash")
        row = self._row(db, identity)
        if row is not None and row["expires"] > now:
            return self._check(row, request_hash)
        cleanup_limit = EXPIRED_CLEANUP_LIMIT
        if row is not None:
            db.execute("DELETE FROM creation_receipts WHERE scope_hash=? AND operation=? AND key_hash=?", identity)
            cleanup_limit -= 1
        db.execute("DELETE FROM creation_receipts WHERE rowid IN (SELECT rowid FROM creation_receipts WHERE expires<=? ORDER BY expires,rowid LIMIT ?)",
                   (now, cleanup_limit))
        live = db.execute("SELECT COUNT(*) FROM creation_receipts WHERE scope_hash=? AND expires>?",
                          (identity[0], now)).fetchone()[0]
        if live >= MAX_LIVE_RECEIPTS_PER_SCOPE:
            raise self.error_class(429, "idempotency_limit")
        db.execute("INSERT INTO creation_receipts(scope_hash,operation,key_hash,request_hash,session_id,track_id,auth_hash,created,expires) VALUES(?,?,?,?,?,?,?,?,?)",
                   (*identity, request_hash, session_id, track_id, auth_hash, now, now + RECEIPT_TTL_SECONDS))
        return self._row(db, identity)
