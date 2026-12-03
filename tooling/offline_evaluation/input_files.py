"""Bounded, explicit local JSON inputs only. No audio, model, network or discovery."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import unicodedata

MAX_DOCUMENT_BYTES = 8 * 1024 * 1024
MAX_JSON_DEPTH = 32
REPARSE_POINT = 0x400
DEVICE = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", re.IGNORECASE)


class EvaluationInputError(ValueError):
    def __init__(self, code="eval_input_invalid"):
        self.code = code if code in {"eval_input_invalid", "eval_input_unsafe", "eval_input_too_large", "eval_input_changed"} else "eval_input_invalid"
        super().__init__(self.code)


def _path(value):
    try:
        raw = os.fspath(value)
        if type(raw) is not str:
            raise ValueError()
        path = Path(raw)
        if path.suffix.lower() != ".json":
            raise ValueError()
        parts = re.split(r"[/\\]", raw) if os.name == "nt" else raw.split("/")
        tail = raw[2:] if os.name == "nt" else raw
        if (not path.is_absolute() or raw.startswith(("\\\\", "//")) or ":" in tail
                or any(unicodedata.category(c).startswith("C") for c in raw)
                or any(part in {".", ".."} for part in parts)
                or (os.name == "nt" and (not re.fullmatch(r"[A-Za-z]:", path.drive)
                    or any(c in tail for c in '<>"|?*')
                    or any(part.endswith((".", " ")) or DEVICE.fullmatch(part) for part in parts[1:])))):
            raise ValueError()
        return path
    except (TypeError, ValueError, OSError):
        raise EvaluationInputError("eval_input_unsafe") from None


def _linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & REPARSE_POINT)


def _chain(path):
    current = Path(path.anchor)
    paths = [current]
    for part in path.parts[1:]:
        current = current / part
        paths.append(current)
    values = []
    for index, current in enumerate(paths):
        info = os.lstat(current)
        if _linked(info) or not (stat.S_ISREG(info.st_mode) if index == len(paths)-1 else stat.S_ISDIR(info.st_mode)):
            raise EvaluationInputError("eval_input_unsafe")
        values.append(info)
    return values


def _metadata(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns, getattr(info, "st_file_attributes", 0))


def _same_handle(path_info, fd_info):
    left, right = list(_metadata(path_info)), list(_metadata(fd_info))
    if os.name == "nt":
        # Windows path stat infers execute bits from suffix and differs in ctime semantics.
        # Same-source pre/post comparisons below retain complete mode and ctime.
        mask = stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
        left[2] &= ~mask; right[2] &= ~mask
        return left[:6] + left[7:] == right[:6] + right[7:]
    return left == right


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError()
        result[key] = value
    return result


def _depth(text):
    depth = 0
    quoted = escaped = False
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in "[{":
            depth += 1
            if depth > MAX_JSON_DEPTH:
                raise EvaluationInputError("eval_input_invalid")
        elif char in "]}":
            depth -= 1
            if depth < 0:
                raise EvaluationInputError("eval_input_invalid")


def read_document(value):
    """Read exactly one caller-selected regular file; return document and raw-byte digest."""
    try:
        path = _path(value)
        before = _chain(path)
        if before[-1].st_size > MAX_DOCUMENT_BYTES:
            raise EvaluationInputError("eval_input_too_large")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        descriptor = os.open(path, flags)
        try:
            opened = os.fstat(descriptor)
            if _linked(opened) or not stat.S_ISREG(opened.st_mode) or not _same_handle(before[-1], opened):
                raise EvaluationInputError("eval_input_changed")
            if opened.st_size > MAX_DOCUMENT_BYTES:
                raise EvaluationInputError("eval_input_too_large")
            with os.fdopen(descriptor, "rb", closefd=False) as stream:
                raw = stream.read(MAX_DOCUMENT_BYTES + 1)
            after_fd = os.fstat(descriptor)
        finally:
            os.close(descriptor)
        after = _chain(path)
        if (len(before) != len(after) or _metadata(opened) != _metadata(after_fd)
                or _metadata(before[-1]) != _metadata(after[-1]) or not _same_handle(after[-1], after_fd)
                or any((a.st_dev, a.st_ino, a.st_mode, getattr(a, "st_file_attributes", 0)) !=
                       (b.st_dev, b.st_ino, b.st_mode, getattr(b, "st_file_attributes", 0))
                       for a, b in zip(before, after)) or len(raw) != opened.st_size):
            raise EvaluationInputError("eval_input_changed")
        if len(raw) > MAX_DOCUMENT_BYTES:
            raise EvaluationInputError("eval_input_too_large")
        text = raw.decode("utf-8", "strict")
        _depth(text)
        document = json.loads(text, object_pairs_hook=_unique,
                              parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        if type(document) is not dict:
            raise EvaluationInputError("eval_input_invalid")
        return document, hashlib.sha256(raw).hexdigest()
    except EvaluationInputError:
        raise
    except (OSError, ValueError, TypeError, UnicodeError, OverflowError, RecursionError):
        # Never include source text, local paths, IDs, system exception strings or chained causes.
        raise EvaluationInputError("eval_input_invalid") from None
