"""Opt-in management pages; caller holds an authorized, deferred read snapshot.

No store/application/provider lifecycle, SQL writes or retained page state. The
version is an O(n), bounded streaming digest, not a concurrent/large-directory SLO.
"""
from dataclasses import dataclass
import hashlib
import json
import re

from .retention import COMPLETION_GRACE_SECONDS, DAY, RetentionPolicy

MAX_ROW_ID = 9007199254740991
MAX_PAGE_SIZE = 20
MAX_SCAN_ROWS = 100000
MAX_SCAN_BYTES = 32 * 1024 * 1024
MAX_PAGE_BYTES = 1024 * 1024
_QUERY_NAMES = frozenset({"page_size", "after", "directory_version"})
_DECIMAL = re.compile(r"(?:0|[1-9][0-9]{0,15})\Z", re.ASCII)
_SIZE = re.compile(r"[1-9][0-9]?\Z", re.ASCII)
_VERSION = re.compile(r"[a-f0-9]{64}\Z", re.ASCII)
_ID = re.compile(r"[A-Za-z0-9_-]{1,128}\Z", re.ASCII)

# Every identifier/column comes from these fixed statements, never query input.
_MEMBERS = """SELECT m.rowid AS directory_row_id,m.user_id,m.role,m.status,
    m.version,u.display_name FROM memberships m JOIN users u ON u.id=m.user_id
    WHERE m.tenant_id=?"""
_ROLES = """SELECT rowid AS directory_row_id,user_id,role,revoked,version
    FROM session_roles WHERE session_id=?"""
_SQL = {
    "members": (
        _MEMBERS + " ORDER BY m.rowid",
        _MEMBERS + " AND m.rowid>? ORDER BY m.rowid LIMIT ?",
        "SELECT m.rowid AS directory_row_id FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.tenant_id=? AND m.rowid=?",
        "SELECT m.rowid AS directory_row_id FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.tenant_id=? AND m.rowid<=? ORDER BY m.rowid DESC LIMIT ?",
    ),
    "roles": (
        _ROLES + " ORDER BY rowid",
        _ROLES + " AND rowid>? ORDER BY rowid LIMIT ?",
        "SELECT rowid AS directory_row_id FROM session_roles WHERE session_id=? AND rowid=?",
        "SELECT rowid AS directory_row_id FROM session_roles WHERE session_id=? AND rowid<=? ORDER BY rowid DESC LIMIT ?",
    ),
}


@dataclass(frozen=True)
class DirectoryPageRequest:
    page_size: int
    after: int
    version: str | None


def parse_directory_request(query_items, fail):
    """Parse decoded multi-items only AFTER authorization; duplicates never collapse."""
    values = {}
    for key, value in query_items:
        if key not in _QUERY_NAMES or key in values:
            raise fail(422, "invalid_directory_query")
        values[key] = value
    if not values:
        return None
    if "page_size" not in values:
        raise fail(422, "directory_page_size_required")
    raw_size = values["page_size"]
    if type(raw_size) is not str or _SIZE.fullmatch(raw_size) is None:
        raise fail(422, "invalid_directory_page_size")
    size = int(raw_size)
    if not 1 <= size <= MAX_PAGE_SIZE:
        raise fail(422, "invalid_directory_page_size")
    raw_after = values.get("after", "0")
    if type(raw_after) is not str or _DECIMAL.fullmatch(raw_after) is None:
        raise fail(422, "invalid_directory_cursor")
    after = int(raw_after)
    if after > MAX_ROW_ID:
        raise fail(422, "invalid_directory_cursor")
    version = values.get("directory_version")
    if "directory_version" in values and (type(version) is not str or _VERSION.fullmatch(version) is None):
        raise fail(422, "invalid_directory_version")
    if after and version is None:
        raise fail(422, "directory_version_required")
    return DirectoryPageRequest(size, after, version)


def require_directory_owner(db, user, session_id, fail, *, now):
    """Same selected-tenant/owner/content authority, with NO retention preparation.

    identity() has already verified the current credential and active membership
    inside this snapshot. Never call retention.check_session/_prepare here: those
    may backfill expiry or block an expired live session by writing to the DB.
    """
    row = db.execute(
        "SELECT id,owner_id,tenant_id,created,completed,retention_days,expires_at,retention_blocked,retention_completed_at FROM sessions WHERE id=? AND owner_id=? AND tenant_id=?",
        (session_id, user["user_id"], user["tenant_id"]),
    ).fetchone()
    if row is None:
        raise fail(404, "session_not_found")
    current = dict(row)
    if current["expires_at"] is None:
        if current["retention_days"] > 0:
            current["expires_at"] = current["created"] + current["retention_days"] * DAY
        elif current["retention_days"] == 0 and current["completed"]:
            if current["retention_completed_at"] is None:
                # A rolling now+grace would manufacture a fresh lifetime on each
                # GET. Only an established retention hook may resolve this row.
                if current["retention_blocked"]:
                    raise fail(410, "content_unavailable")
                raise fail(409, "directory_retention_unresolved")
            current["expires_at"] = current["retention_completed_at"] + COMPLETION_GRACE_SECONDS
    if not RetentionPolicy._status(current, now)["accessible"]:
        raise fail(410, "content_unavailable")
    return current


def _too_large(fail):
    return fail(413, "directory_too_large")


def _identifier(value, fail):
    if type(value) is not str or _ID.fullmatch(value) is None:
        raise _too_large(fail)
    return value


def _positive_integer(value, fail):
    if type(value) is not int or not 1 <= value <= MAX_ROW_ID:
        raise _too_large(fail)
    return value


def _public_row(row, kind, fail):
    row_id = _positive_integer(row["directory_row_id"], fail)
    user_id = _identifier(row["user_id"], fail)
    version = _positive_integer(row["version"], fail)
    if kind == "members":
        if row["role"] not in ("org_admin", "member") or row["status"] not in ("active", "removed"):
            raise _too_large(fail)
        name = row["display_name"]
        if type(name) is not str or len(name) > 1000 or any(0xD800 <= ord(char) <= 0xDFFF for char in name):
            raise _too_large(fail)
        public = {"user_id": user_id, "role": row["role"], "status": row["status"],
                  "version": version, "display_name": name}
    else:
        if row["role"] not in ("viewer", "collector", "controller") or type(row["revoked"]) is not int or row["revoked"] not in (0, 1):
            raise _too_large(fail)
        public = {"user_id": user_id, "role": row["role"], "revoked": row["revoked"], "version": version}
    return row_id, public


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _directory_version(db, kind, tenant_id, session_id, scope_id, fail):
    # Framing is canonical UTF-8 JSON plus LF: embedded LF is escaped by JSON.
    # No public/private directory list is retained, only one row and hash state.
    header = _canonical(["management-directory-v1", kind, tenant_id, session_id]) + b"\n"
    digest = hashlib.sha256()
    digest.update(header)
    byte_count = len(header)
    row_count = 0
    previous_id = 0
    cursor = db.execute(_SQL[kind][0], (scope_id,))
    try:
        for row in cursor:
            row_count += 1
            if row_count > MAX_SCAN_ROWS:
                raise _too_large(fail)
            row_id, public = _public_row(row, kind, fail)
            if row_id <= previous_id:
                raise _too_large(fail)
            previous_id = row_id
            chunk = _canonical([row_id, public]) + b"\n"
            byte_count += len(chunk)
            if byte_count > MAX_SCAN_BYTES:
                raise _too_large(fail)
            digest.update(chunk)
            del chunk, public
    finally:
        cursor.close()
    if byte_count > MAX_SCAN_BYTES:
        raise _too_large(fail)
    return digest.hexdigest()


def read_directory_page(db, kind, tenant_id, session_id, options, fail):
    """Read one authorized page in the caller's snapshot; returns public fields.

    Authorization MUST precede this helper and query parsing. Versions cover all
    scoped public row values/internal rowids, excluding unrelated/private fields.
    """
    if kind not in _SQL or (kind == "members" and session_id is not None) or (kind == "roles" and session_id is None):
        raise ValueError("invalid internal directory scope")
    _identifier(tenant_id, fail)
    if session_id is not None:
        _identifier(session_id, fail)
    scope_id = tenant_id if kind == "members" else session_id
    version = _directory_version(db, kind, tenant_id, session_id, scope_id, fail)
    if options.version is not None and options.version != version:
        raise fail(409, "directory_version_conflict")
    if options.after and db.execute(_SQL[kind][2], (scope_id, options.after)).fetchone() is None:
        raise fail(422, "directory_cursor_not_found")
    # This fetch is bounded to page_size+1, never the full directory scan.
    rows = db.execute(_SQL[kind][1], (scope_id, options.after, options.page_size + 1)).fetchall()
    checked = [_public_row(row, kind, fail) for row in rows]
    selected = checked[:options.page_size]
    next_cursor = str(selected[-1][0]) if len(checked) > options.page_size else None
    previous = None
    if options.after:
        preceding = db.execute(_SQL[kind][3], (scope_id, options.after, options.page_size + 1)).fetchall()
        for row in preceding:
            _positive_integer(row["directory_row_id"], fail)
        previous = str(preceding[-1]["directory_row_id"]) if len(preceding) > options.page_size else "0"
    result = {kind: [public for _, public in selected], "directory_page": {
        "kind": kind, "tenant_id": tenant_id, "session_id": session_id, "version": version,
        "page_size": options.page_size, "after": str(options.after), "next": next_cursor,
        "previous": previous, "row_cursors": [str(row_id) for row_id, _ in selected],
    }}
    # Same encoding as Starlette JSONResponse.render (no approximate char count).
    payload = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=None, separators=(",", ":")).encode("utf-8")
    if len(payload) > MAX_PAGE_BYTES:
        raise _too_large(fail)
    return result
