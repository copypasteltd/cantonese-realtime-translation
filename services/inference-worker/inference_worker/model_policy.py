"""Pinned, local-only model asset policy verification (stdlib; no providers).

An approval is a local operator attestation, NOT legal advice or an independent
licence determination. This module never creates approvals or infers consent.
Both document digests must be supplied independently by the operator. Verification
is point-in-time: it does not lock assets for a subsequent model loader. Callers
must preserve their own load boundary and enforce approval_expires_at thereafter.
"""
from __future__ import annotations

import errno
import hashlib
import hmac
import json
import math
import os
import re
import stat
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

__all__ = ["ModelPolicyError", "verify_model_policy"]

_CODES = frozenset({
    "model_policy_missing", "model_policy_invalid",
    "model_policy_pin_mismatch", "model_approval_rejected",
    "model_purpose_denied", "model_approval_expired",
    "model_asset_missing", "model_asset_mismatch",
    "model_asset_unsafe", "model_asset_changed", "model_policy_deadline",
})
_ROLES = frozenset({"asr", "mt", "runtime"})
_PURPOSES = frozenset({"local-evaluation", "commercial-service"})
_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
_HEX = re.compile(r"[0-9a-fA-F]{64}\Z")
_UTC_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)\Z")
_MAX_DOCUMENT = 256 * 1024
_CHUNK_SIZE = 1024 * 1024
_MAX_ASSET = 64 * 1024 ** 3
_MAX_TOTAL = 128 * 1024 ** 3
_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


class ModelPolicyError(ValueError):
    """Public, redacted failure; args and str contain only a fixed code."""

    def __init__(self, code: str):
        self.code = code if isinstance(code, str) and code in _CODES else "model_policy_invalid"
        super().__init__(self.code)


def _fail(code):
    raise ModelPolicyError(code) from None


def _check_deadline(deadline):
    if time.monotonic() >= deadline:
        _fail("model_policy_deadline")


def _identifier(value):
    return isinstance(value, str) and _SAFE_ID.fullmatch(value) is not None


def _digest(value, code):
    if not isinstance(value, str) or _HEX.fullmatch(value) is None:
        _fail(code)
    return value.lower()


def _object(value, fields, code):
    if type(value) is not dict or set(value) != set(fields):
        _fail(code)


def _relative_path(value):
    # Keep spelling literal: never normalize away a forbidden path component.
    if (not isinstance(value, str) or not value or value.startswith("/")
            or any(c in value for c in "\\:\x00")
            or any(c.isspace() or unicodedata.category(c).startswith("C") for c in value)):
        _fail("model_asset_unsafe")
    parts = value.split("/")
    if any(part in ("", ".", "..") or part.endswith(".") for part in parts):
        _fail("model_asset_unsafe")
    # Windows aliases and device files must not turn a relative path into I/O.
    for part in parts:
        stem = part.split(".", 1)[0].upper()
        if stem in {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} or re.fullmatch(r"(?:COM|LPT)[1-9¹²³]", stem):
            _fail("model_asset_unsafe")
        if any(c in part for c in '<>"|?*'):
            _fail("model_asset_unsafe")
    return tuple(parts)


def _metadata(info):
    # atime changes on reads and is intentionally excluded; ctime captures most
    # attempts to restore mtime after a write. Reparse attributes are significant.
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns, getattr(info, "st_file_attributes", 0))


def _fd_matches_path(fd_info, path_info):
    left, right = list(_metadata(fd_info)), list(_metadata(path_info))
    if os.name == "nt":
        # CPython/Windows lstat exposes legacy creation-time ctime while fstat
        # can expose change-time ctime. Also, path stat infers execute bits from
        # an .exe suffix; fd stat cannot. Omit only these cross-API differences;
        # file type/read/write bits and every other identity field remain exact.
        # Path-pre/post and fd-pre/post comparisons retain full mode and ctime.
        execute_bits = stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
        left[2] &= ~execute_bits
        right[2] &= ~execute_bits
        return left[:6] + left[7:] == right[:6] + right[7:]
    return left == right


def _is_link(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & _REPARSE)


def _checked_chain(path, *, directory, deadline, missing_code, unsafe_code):
    """lstat every lexical component, including ancestors of a binding root."""
    current = Path(path.anchor)
    observations = []
    paths = [current]
    for part in path.parts[1:]:
        current = current / part
        paths.append(current)
    for index, current in enumerate(paths):
        _check_deadline(deadline)
        try:
            info = os.lstat(current)
        except FileNotFoundError:
            _fail(missing_code)
        except (OSError, ValueError):
            _fail(unsafe_code)
        last = index == len(paths) - 1
        if _is_link(info) or not (stat.S_ISDIR(info.st_mode) if not last or directory else stat.S_ISREG(info.st_mode)):
            _fail(unsafe_code)
        observations.append((current, info))
    return observations


def _same_chain(before, after, *, changed_code):
    if len(before) != len(after):
        _fail(changed_code)
    for (before_path, old), (after_path, new) in zip(before, after):
        # Shared ancestors may have unrelated directory-entry changes. Their
        # identity/type/reparse bits, not mtime/size, establish this path chain.
        if (before_path != after_path or (old.st_dev, old.st_ino, old.st_mode,
                getattr(old, "st_file_attributes", 0)) != (new.st_dev, new.st_ino,
                new.st_mode, getattr(new, "st_file_attributes", 0))):
            _fail(changed_code)
    if _metadata(before[-1][1]) != _metadata(after[-1][1]):
        _fail(changed_code)


def _absolute_path(value, code):
    try:
        raw = os.fspath(value)
        if not isinstance(raw, str):
            _fail(code)
        path = Path(raw)
    except (TypeError, ValueError):
        _fail(code)
    parts = re.split(r"[/\\]", raw) if os.name == "nt" else raw.split("/")
    local = raw[2:] if os.name == "nt" else raw
    if (not path.is_absolute() or any(part in (".", "..") for part in parts)
            or any(unicodedata.category(c).startswith("C") for c in raw)
            or "\x00" in raw or raw.startswith(("\\\\", "//")) or ":" in local
            or (os.name == "nt" and (re.fullmatch(r"[A-Za-z]:", path.drive) is None
                or any(c in local for c in '<>"|?*')
                or any(part.endswith((".", " ")) for part in parts)))):
        _fail(code)
    return path


def _open_regular(path, before, *, code, changed_code, deadline):
    _check_deadline(deadline)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            _fail(code)
        _fail(changed_code)
    try:
        _check_deadline(deadline)
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or _is_link(info):
            _fail(code)
        if not _fd_matches_path(info, before[-1][1]):
            _fail(changed_code)
        stream = os.fdopen(descriptor, "rb", buffering=0)
    except BaseException:
        os.close(descriptor)
        raise
    return stream, info


def _read_document(value, pin, deadline):
    path = _absolute_path(value, "model_policy_invalid")
    before = _checked_chain(path, directory=False, deadline=deadline,
                            missing_code="model_policy_missing", unsafe_code="model_policy_invalid")
    if before[-1][1].st_size > _MAX_DOCUMENT:
        _fail("model_policy_invalid")
    stream, initial = _open_regular(path, before, code="model_policy_invalid",
                                    changed_code="model_policy_invalid", deadline=deadline)
    with stream:
        _check_deadline(deadline)
        data = stream.read(_MAX_DOCUMENT + 1)
        _check_deadline(deadline)
        if len(data) > _MAX_DOCUMENT:
            _fail("model_policy_invalid")
        after_fd = os.fstat(stream.fileno())
        after = _checked_chain(path, directory=False, deadline=deadline,
                               missing_code="model_policy_invalid", unsafe_code="model_policy_invalid")
        _same_chain(before, after, changed_code="model_policy_invalid")
        if _metadata(initial) != _metadata(after_fd) or len(data) != initial.st_size:
            _fail("model_policy_invalid")
    if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), pin):
        _fail("model_policy_pin_mismatch")
    return data


def _no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _fail("model_policy_invalid")
        result[key] = value
    return result


def _reject_constant(_value):
    _fail("model_policy_invalid")


def _parse(data, deadline):
    _check_deadline(deadline)
    try:
        value = json.loads(data.decode("utf-8", errors="strict"),
                           object_pairs_hook=_no_duplicate_keys, parse_constant=_reject_constant)
    except (UnicodeError, ValueError, RecursionError):
        _fail("model_policy_invalid")
    _check_deadline(deadline)
    return value


def _validate_manifest(document, profile, deadline):
    code = "model_policy_invalid"
    _object(document, {"schema_version", "profile", "assets"}, code)
    if (type(document["schema_version"]) is not int or document["schema_version"] != 1
            or not _identifier(document["profile"]) or document["profile"] != profile):
        _fail(code)
    assets = document["assets"]
    if type(assets) is not list or not 1 <= len(assets) <= 128:
        _fail(code)
    ids, paths, licences = set(), set(), set()
    total = 0
    for asset in assets:
        _check_deadline(deadline)
        _object(asset, {"id", "role", "path", "bytes", "sha256", "license_id"}, code)
        if (not _identifier(asset["id"]) or not _identifier(asset["license_id"])
                or not isinstance(asset["role"], str) or asset["role"] not in _ROLES
                or type(asset["bytes"]) is not int or not 0 < asset["bytes"] <= _MAX_ASSET):
            _fail(code)
        _digest(asset["sha256"], code)
        _relative_path(asset["path"])  # Validate unbound roles, without touching their files.
        path_key = (asset["role"], asset["path"].casefold())
        if asset["id"] in ids or path_key in paths:
            _fail(code)
        ids.add(asset["id"])
        paths.add(path_key)
        licences.add(asset["license_id"])
        total += asset["bytes"]
        if total > _MAX_TOTAL:
            _fail(code)
    return assets, licences


def _utc_time(value):
    if not isinstance(value, str) or _UTC_TIME.fullmatch(value) is None:
        _fail("model_approval_rejected")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        _fail("model_approval_rejected")


def _now(value):
    if value is None:
        return datetime.now(timezone.utc)
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        _fail("model_policy_invalid")
    return value.astimezone(timezone.utc)


def _validate_approval(document, profile, manifest_pin, purpose, licences, now, deadline):
    code = "model_approval_rejected"
    _object(document, {"schema_version", "profile", "manifest_sha256", "purposes",
                       "approved_by", "decision", "approved_at", "expires_at", "license_records"}, code)
    if (type(document["schema_version"]) is not int or document["schema_version"] != 1
            or not _identifier(document["profile"]) or document["profile"] != profile
            or not _identifier(document["approved_by"]) or document["decision"] != "approved"
            or not hmac.compare_digest(_digest(document["manifest_sha256"], code), manifest_pin)):
        _fail(code)
    purposes = document["purposes"]
    if (type(purposes) is not list or not 1 <= len(purposes) <= 2
            or any(not isinstance(item, str) or item not in _PURPOSES for item in purposes)
            or len(set(purposes)) != len(purposes)):
        _fail(code)
    if purpose not in purposes:
        _fail("model_purpose_denied")
    approved, expires = _utc_time(document["approved_at"]), _utc_time(document["expires_at"])
    if approved > now or expires <= approved or expires - approved > timedelta(days=366):
        _fail(code)
    if expires <= now:
        _fail("model_approval_expired")
    records = document["license_records"]
    if type(records) is not list or not 1 <= len(records) <= 128:
        _fail(code)
    covered = set()
    for record in records:
        _check_deadline(deadline)
        _object(record, {"license_id", "evidence_sha256", "attribution_required",
                         "attribution_notice", "restrictions_acknowledged"}, code)
        notice = record["attribution_notice"]
        if (not _identifier(record["license_id"]) or record["license_id"] in covered
                or type(record["attribution_required"]) is not bool
                or record["restrictions_acknowledged"] is not True
                or not isinstance(notice, str) or len(notice) > 4000
                or (record["attribution_required"] and not notice.strip())):
            _fail(code)
        _digest(record["evidence_sha256"], code)
        try:
            notice.encode("utf-8", errors="strict")
        except UnicodeError:
            _fail(code)
        covered.add(record["license_id"])
    if covered != licences:
        _fail(code)
    return expires.timestamp()


def _bindings(bindings, assets, deadline):
    if type(bindings) is not dict or not bindings or any(role not in _ROLES for role in bindings):
        _fail("model_policy_invalid")
    result = {}
    for role, binding in bindings.items():
        _check_deadline(deadline)
        _object(binding, {"root", "required"}, "model_policy_invalid")
        root = _absolute_path(binding["root"], "model_asset_unsafe")
        before = _checked_chain(root, directory=True, deadline=deadline,
                                missing_code="model_asset_missing", unsafe_code="model_asset_unsafe")
        try:
            resolved = root.resolve(strict=True)
        except (OSError, ValueError, RuntimeError):
            _fail("model_asset_unsafe")
        if os.path.normcase(str(root)) != os.path.normcase(str(resolved)):
            _fail("model_asset_unsafe")
        required = binding["required"]
        if type(required) is not list or len(required) > 128:
            _fail("model_policy_invalid")
        for item in required:
            _relative_path(item)
        if len(set(item.casefold() for item in required)) != len(required):
            _fail("model_policy_invalid")
        listed = {asset["path"] for asset in assets if asset["role"] == role}
        if not listed or not set(required) <= listed:
            _fail("model_asset_missing")
        result[role] = (root, before)
    return result


def _verify_asset(asset, root, root_before, deadline):
    path = root.joinpath(*_relative_path(asset["path"]))
    before = _checked_chain(path, directory=False, deadline=deadline,
                            missing_code="model_asset_missing", unsafe_code="model_asset_unsafe")
    _same_chain(root_before, before[:len(root_before)], changed_code="model_asset_changed")
    try:
        path.resolve(strict=True).relative_to(root)
    except (OSError, ValueError, RuntimeError):
        _fail("model_asset_unsafe")
    stream, initial = _open_regular(path, before, code="model_asset_unsafe",
                                    changed_code="model_asset_changed", deadline=deadline)
    with stream:
        if initial.st_size != asset["bytes"]:
            _fail("model_asset_mismatch")
        hasher, count = hashlib.sha256(), 0
        while True:
            _check_deadline(deadline)
            chunk = stream.read(_CHUNK_SIZE)
            _check_deadline(deadline)
            if not chunk:
                break
            count += len(chunk)
            hasher.update(chunk)
            if count > asset["bytes"]:
                _fail("model_asset_changed")
        final = os.fstat(stream.fileno())
        after = _checked_chain(path, directory=False, deadline=deadline,
                               missing_code="model_asset_changed", unsafe_code="model_asset_unsafe")
        _same_chain(before, after, changed_code="model_asset_changed")
        if _metadata(initial) != _metadata(final) or not _fd_matches_path(final, after[-1][1]):
            _fail("model_asset_changed")
        if count != asset["bytes"] or not hmac.compare_digest(hasher.hexdigest(), asset["sha256"].lower()):
            _fail("model_asset_mismatch")
    _check_deadline(deadline)


def verify_model_policy(manifest_path, manifest_sha256, approval_path, approval_sha256,
                        *, purpose, profile, bindings, now=None, timeout_seconds=30):
    """Verify pinned documents and every asset of the explicitly bound roles.

    ``bindings`` maps asr/mt/runtime to ``{root: absolute_dir, required: [path]}``.
    Paths use literal POSIX-relative spelling. Unbound assets are schema/licence
    checked but never opened. Counts cover bound assets only; roles is sorted.
    ``now`` may be an aware datetime for deterministic tests; production defaults
    to current UTC. The monotonic deadline is checked before/after each I/O and
    1 MiB asset chunk; a blocked OS read cannot be preempted by stdlib code.
    No approval file is ever written and no provider or model SDK is imported.
    """
    try:
        if (type(timeout_seconds) not in (int, float) or not math.isfinite(timeout_seconds)
                or timeout_seconds <= 0):
            _fail("model_policy_invalid")
        deadline = time.monotonic() + timeout_seconds
        if not math.isfinite(deadline):
            _fail("model_policy_invalid")
        _check_deadline(deadline)
        manifest_pin = _digest(manifest_sha256, "model_policy_pin_mismatch")
        approval_pin = _digest(approval_sha256, "model_policy_pin_mismatch")
        if not _identifier(profile):
            _fail("model_policy_invalid")
        if not isinstance(purpose, str) or purpose not in _PURPOSES:
            _fail("model_purpose_denied")
        current = _now(now)
        # Verify BOTH independent pins before interpreting either document.
        manifest_bytes = _read_document(manifest_path, manifest_pin, deadline)
        approval_bytes = _read_document(approval_path, approval_pin, deadline)
        manifest, approval = _parse(manifest_bytes, deadline), _parse(approval_bytes, deadline)
        assets, licences = _validate_manifest(manifest, profile, deadline)
        expires = _validate_approval(approval, profile, manifest_pin, purpose, licences, current, deadline)
        selected = _bindings(bindings, assets, deadline)
        count, total = 0, 0
        for asset in assets:
            if asset["role"] in selected:
                _verify_asset(asset, *selected[asset["role"]], deadline)
                count += 1
                total += asset["bytes"]
        _check_deadline(deadline)
        # Hashing may cross the expiry boundary. A supplied test clock is fixed;
        # production UTC is sampled again immediately before a successful grant.
        if now is None and _now(None).timestamp() >= expires:
            _fail("model_approval_expired")
        return {"verified": True, "manifest_sha256": manifest_pin,
                "approval_sha256": approval_pin, "purpose": purpose, "profile": profile,
                "asset_count": count, "total_bytes": total, "roles": sorted(selected),
                "approval_expires_at": expires}
    except ModelPolicyError:
        raise
    except (OSError, ValueError, TypeError, OverflowError, RecursionError):
        # Never leak paths, document text, licences, or OS exception details.
        _fail("model_policy_invalid")
