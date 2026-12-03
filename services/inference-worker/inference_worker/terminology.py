"""Pure terminology validation and JSON data rendering; no inference or SDK imports.

Providers must keep their translation rules fixed, and put render_terms() in a
user-message data section. Term values, even command-like strings, are data and
never become system/developer instructions. This module never rewrites ASR text.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

MAX_TERMS = 50
MAX_TERM_CHARS = 80
MAX_TOTAL_CHARS = 4000
MAX_VERSION = 2**63 - 1

__all__ = ["TranslationContext", "validate_terms", "render_terms", "MAX_TERMS",
           "MAX_TERM_CHARS", "MAX_TOTAL_CHARS"]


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
    """Copy a strict list of source/target strings; None means no terminology.

    All validation is bounded: <=50 terms, 1..80 characters per side, <=4000
    source+target characters. NFKC/casefold collisions reject duplicate source
    names, without normalizing saved spelling or replacing transcript text.
    """
    if entries is None:
        return []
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


def _hash(entries) -> str:
    raw = json.dumps(entries, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True, init=False)
class TranslationContext:
    """Immutable validated snapshot from {version, entries, content_hash?}.

    A raw entries list or None is accepted for non-versioned callers, using the
    empty-profile version tenant0/session0. Missing hashes are computed; supplied
    hashes must match the exact literal entries, so metadata cannot mislabel data.
    ``entries`` and ``to_dict`` return fresh JSON copies.
    """
    version: str
    content_hash: str
    _pairs: tuple[tuple[str, str], ...]

    def __init__(self, terminology=None):
        if isinstance(terminology, TranslationContext):
            version, entries, claimed_hash = terminology.version, terminology.entries, terminology.content_hash
        elif isinstance(terminology, dict):
            if "entries" not in terminology or set(terminology) - {"version", "entries", "content_hash"}:
                raise ValueError("invalid_terminology")
            if not isinstance(terminology["entries"], list):
                raise ValueError("invalid_terminology")
            version = terminology.get("version", "tenant0/session0")
            entries = validate_terms(terminology["entries"])
            claimed_hash = terminology.get("content_hash")
            if "content_hash" in terminology and claimed_hash is None:
                raise ValueError("invalid_glossary_hash")
        else:
            version, entries, claimed_hash = "tenant0/session0", validate_terms(terminology), None
        if not isinstance(version, str) or not re.fullmatch(r"tenant[0-9]{1,19}/session[0-9]{1,19}", version):
            raise ValueError("invalid_glossary_version")
        tenant_version, session_version = version.removeprefix("tenant").split("/session")
        if any(int(value) > MAX_VERSION for value in (tenant_version, session_version)):
            raise ValueError("invalid_glossary_version")
        sha = _hash(entries)
        if claimed_hash is not None and (not isinstance(claimed_hash, str) or claimed_hash != sha):
            raise ValueError("invalid_glossary_hash")
        object.__setattr__(self, "version", version)
        object.__setattr__(self, "content_hash", sha)
        object.__setattr__(self, "_pairs", tuple((item["source"], item["target"]) for item in entries))

    @staticmethod
    def validate_terms(entries):
        return validate_terms(entries)

    @property
    def entries(self) -> list[dict[str, str]]:
        return [{"source": source, "target": target} for source, target in self._pairs]

    def to_dict(self) -> dict:
        return {"version": self.version, "entries": self.entries, "content_hash": self.content_hash}

    def render_terms(self) -> str:
        """JSON only. Do not use this untrusted payload as a system message.

        ASCII JSON escaping also prevents literal markup delimiters in values
        from closing an outer data section. Decoding recovers every input string.
        """
        return (json.dumps(self.to_dict(), ensure_ascii=True, sort_keys=True, separators=(",", ":"))
                .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


def render_terms(terminology=None) -> str:
    return TranslationContext(terminology).render_terms()
