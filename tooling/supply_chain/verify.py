"""Verify bounded untrusted ZIP bytes; integrity is not authenticity/acceptance.

No filesystem access, extraction, archive code imports, processes or network.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import math
import re
import stat
import struct
import unicodedata
import zipfile
import zlib

MAX_COMPRESSED = 32 * 1024 * 1024
MAX_MEMBERS = 2000
MAX_MEMBER = 8 * 1024 * 1024
MAX_TOTAL = 64 * 1024 * 1024
MAX_MANIFEST = 2 * 1024 * 1024
MAX_JSON_DEPTH = 32
MAX_JSON_NODES = 200000
MAX_EVIDENCE_ROWS = 20000
MANIFEST_NAME = "product/CODE_BASELINE_MANIFEST.json"
INVENTORY_PATH = "artifacts/dependency-inventory.json"
SUMMARY_PATH = "artifacts/code-check/summary.json"
REGISTRY = "fixed-source-declarations-v1"
SCOPE = "source + independently built Web/extension static code, no live service or model"
# Independent of the untrusted inventory and the inventory producer.
MANIFEST_PATHS = (
    "requirements.txt", "requirements.lock", "requirements-inference.lock",
    "services/api/requirements.txt", "services/inference-worker/requirements.txt",
    "package.json", "apps/web/package.json", "apps/chrome-extension/src/manifest.json",
    "packages/audio/package.json", "packages/protocol/package.json",
    "packages/session-state/package.json", "packages/stream-client/package.json",
    "apps/windows/CantoneseCaption.Windows.csproj", "apps/android/app/build.gradle.kts",
    "apps/android/build.gradle.kts", "apps/android/settings.gradle.kts",
    "apps/macos/Package.swift", "apps/ios/project.yml",
)
ERROR_CODES = frozenset({
    "package_invalid", "package_budget", "package_digest", "package_path",
    "package_manifest", "package_content", "package_evidence",
})
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_VERSION = re.compile(r"([0-9]+\.[0-9]+\.[0-9]+)-code-baseline\Z")
_RESERVED = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])\Z", re.IGNORECASE)


class ArchiveVerificationError(ValueError):
    """Only a fixed public code, never archive content."""

    def __init__(self, code: str):
        if code not in ERROR_CODES:
            code = "package_invalid"
        self.code = code
        super().__init__(code)


def _fail(code: str) -> None:
    raise ArchiveVerificationError(code) from None


def _integer(value: object, minimum: int, maximum: int) -> bool:
    return type(value) is int and minimum <= value <= maximum


def _hash(value: object) -> bool:
    return type(value) is str and _SHA256.fullmatch(value) is not None


def _name(value: object) -> str:
    """Validate relative UTF-8 and return its NFC/casefold collision identity."""
    if type(value) is not str or not value or value.startswith("/"):
        _fail("package_path")
    try:
        if len(value.encode("utf-8")) > 512:
            _fail("package_path")
        parts = value.split("/")
        if len(parts) > 16:
            _fail("package_path")
        for part in parts:
            if not part or part in {".", ".."} or part.endswith((".", " ")):
                _fail("package_path")
            if len(part.encode("utf-8")) > 180 or _RESERVED.fullmatch(part.split(".", 1)[0]):
                _fail("package_path")
            for char in part:
                if char in ':\\<>"|?*' or unicodedata.category(char) in {"Cc", "Cf", "Cs"}:
                    _fail("package_path")
    except UnicodeError:
        _fail("package_path")
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", value).casefold())


def _extra(blob: bytes) -> dict[int, bytes]:
    result = {}
    offset = 0
    while offset < len(blob):
        if offset + 4 > len(blob):
            _fail("package_invalid")
        kind, size = struct.unpack_from("<HH", blob, offset)
        offset += 4
        if offset + size > len(blob) or kind in result:
            _fail("package_invalid")
        result[kind] = blob[offset:offset + size]
        offset += size
    return result


def _zip64_sizes(size: int, compressed: int, extra: bytes) -> tuple[int, int]:
    data = _extra(extra).get(1, b"")
    offset = 0
    values = []
    for value in (size, compressed):
        if value == 0xFFFFFFFF:
            if offset + 8 > len(data):
                _fail("package_invalid")
            value = struct.unpack_from("<Q", data, offset)[0]
            offset += 8
        values.append(value)
    return values[0], values[1]


def _directory(blob: bytes) -> tuple[int, int, int]:
    """Bound member inventory before ZipFile allocates central entry objects."""
    eocd = blob.rfind(b"PK\x05\x06", max(0, len(blob) - 65557))
    if eocd < 0 or eocd + 22 > len(blob):
        _fail("package_invalid")
    disk, cd_disk, disk_count, count, size, start, comment = struct.unpack_from("<4H2IH", blob, eocd + 4)
    if eocd + 22 + comment != len(blob) or disk or cd_disk or disk_count != count:
        _fail("package_invalid")
    end = eocd
    locator = eocd - 20
    has_zip64 = locator >= 0 and blob[locator:locator + 4] == b"PK\x06\x07"
    if has_zip64:
        disk64, record, disks = struct.unpack_from("<IQI", blob, locator + 4)
        if disk64 or disks != 1 or record + 56 > locator or blob[record:record + 4] != b"PK\x06\x06":
            _fail("package_invalid")
        record_size = struct.unpack_from("<Q", blob, record + 4)[0]
        if record_size < 44 or record + 12 + record_size != locator:
            _fail("package_invalid")
        _, _, disk64, cd_disk64, disk_count64, count64, size64, start64 = struct.unpack_from("<HHIIQQQQ", blob, record + 12)
        if disk64 or cd_disk64 or disk_count64 != count64:
            _fail("package_invalid")
        for old, new, sentinel in ((count, count64, 0xFFFF), (size, size64, 0xFFFFFFFF), (start, start64, 0xFFFFFFFF)):
            if old != sentinel and old != new:
                _fail("package_invalid")
        count, size, start, end = count64, size64, start64, record
    elif count == 0xFFFF or size == 0xFFFFFFFF or start == 0xFFFFFFFF:
        _fail("package_invalid")
    if count > MAX_MEMBERS:
        _fail("package_budget")
    if count == 0 or start + size != end or start > len(blob):
        _fail("package_invalid")
    offset = start
    actual = 0
    while offset < end:
        if offset + 46 > end or blob[offset:offset + 4] != b"PK\x01\x02":
            _fail("package_invalid")
        name_size, extra_size, comment_size = struct.unpack_from("<HHH", blob, offset + 28)
        offset += 46 + name_size + extra_size + comment_size
        actual += 1
        if actual > MAX_MEMBERS:
            _fail("package_budget")
        if offset > end:
            _fail("package_invalid")
    if actual != count:
        _fail("package_invalid")
    return start, end, count


def _members(blob: bytes, archive: zipfile.ZipFile, start: int, count: int) -> dict[str, tuple]:
    infos = archive.infolist()
    if len(infos) != count or len(infos) > MAX_MEMBERS or archive.start_dir != start:
        _fail("package_invalid")
    seen = set()
    result = {}
    ranges = []
    claimed_total = 0
    for info in infos:
        original = info.orig_filename
        key = _name(original)
        if info.filename != original or key in seen or not original.startswith("product/"):
            _fail("package_path")
        seen.add(key)
        if info.is_dir() or info.external_attr & 0x10:
            _fail("package_path")
        mode = info.external_attr >> 16
        file_type = stat.S_IFMT(mode)
        if file_type == stat.S_IFLNK or (info.create_system == 3 and file_type not in (0, stat.S_IFREG)):
            _fail("package_path")
        if info.flag_bits & (1 | 0x40 | 0x2000) or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            _fail("package_invalid")
        if any(ord(char) > 127 for char in original) and not info.flag_bits & 0x800:
            _fail("package_path")
        _extra(info.extra)
        limit = MAX_MANIFEST if original == MANIFEST_NAME else MAX_MEMBER
        if not _integer(info.file_size, 0, limit) or not _integer(info.compress_size, 0, MAX_COMPRESSED):
            _fail("package_budget")
        claimed_total += info.file_size
        if claimed_total > MAX_TOTAL:
            _fail("package_budget")
        pos = info.header_offset
        if pos < 0 or pos + 30 > start or blob[pos:pos + 4] != b"PK\x03\x04":
            _fail("package_invalid")
        _, flags, method, _, _, crc, compressed, size, name_size, extra_size = struct.unpack_from("<5H3I2H", blob, pos + 4)
        data_start = pos + 30 + name_size + extra_size
        data_end = data_start + info.compress_size
        if data_start > start or data_end > start:
            _fail("package_invalid")
        raw_name = blob[pos + 30:pos + 30 + name_size]
        expected_name = original.encode("utf-8" if flags & 0x800 else "ascii")
        if raw_name != expected_name or flags != info.flag_bits or method != info.compress_type:
            _fail("package_path" if raw_name != expected_name else "package_invalid")
        size, compressed = _zip64_sizes(size, compressed, blob[pos + 30 + name_size:data_start])
        if size > limit or compressed > MAX_COMPRESSED:
            _fail("package_budget")
        if flags & 8:
            if size not in (0, info.file_size) or compressed not in (0, info.compress_size) or crc not in (0, info.CRC):
                _fail("package_content")
        elif (size, compressed, crc) != (info.file_size, info.compress_size, info.CRC):
            _fail("package_content")
        if method == zipfile.ZIP_STORED and info.file_size != info.compress_size:
            _fail("package_content")
        ranges.append((pos, data_end))
        result[original] = (info, data_start, data_end, limit)
    ranges.sort()
    for previous, current in zip(ranges, ranges[1:]):
        if previous[1] > current[0]:
            _fail("package_invalid")
    if MANIFEST_NAME not in result:
        _fail("package_manifest")
    return result


def _read_member(blob: bytes, member: tuple, total: list[int]) -> bytes:
    """Bound actual output independently of the claimed uncompressed size."""
    info, start, end, limit = member
    output = bytearray()
    crc = 0

    def consume(data: bytes) -> None:
        nonlocal crc
        total[0] += len(data)
        if len(output) + len(data) > limit or total[0] > MAX_TOTAL:
            _fail("package_budget")
        if len(output) + len(data) > info.file_size:
            _fail("package_content")
        output.extend(data)
        crc = zlib.crc32(data, crc)

    try:
        if info.compress_type == zipfile.ZIP_STORED:
            for offset in range(start, end, 65536):
                consume(blob[offset:min(offset + 65536, end)])
        else:
            decoder = zlib.decompressobj(-15)
            for offset in range(start, end, 65536):
                pending = blob[offset:min(offset + 65536, end)]
                while pending:
                    allowance = min(65536, limit - len(output) + 1, MAX_TOTAL - total[0] + 1)
                    consume(decoder.decompress(pending, allowance))
                    pending = decoder.unconsumed_tail
                    if decoder.unused_data:
                        _fail("package_content")
            if not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
                _fail("package_content")
        if len(output) != info.file_size or crc & 0xFFFFFFFF != info.CRC:
            _fail("package_content")
    except ArchiveVerificationError:
        raise
    except (zlib.error, zipfile.BadZipFile, EOFError, OSError, RuntimeError, ValueError):
        _fail("package_content")
    return bytes(output)


def _json(data: bytes, code: str) -> object:
    def pairs(items: list) -> dict:
        result = {}
        for key, value in items:
            if key in result:
                _fail(code)
            result[key] = value
        return result

    def constant(_: str) -> None:
        _fail(code)

    try:
        text = data.decode("utf-8")
        # Enforce depth before the recursive decoder sees attacker input.
        depth = 0
        quoted = False
        escaped = False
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
                    _fail(code)
            elif char in "]}":
                depth -= 1
        value = json.loads(text, object_pairs_hook=pairs, parse_constant=constant)
        stack = [value]
        nodes = 0
        while stack:
            item = stack.pop()
            nodes += 1
            if nodes > MAX_JSON_NODES:
                _fail("package_budget")
            if type(item) is str:
                item.encode("utf-8")
            elif type(item) is float and not math.isfinite(item):
                _fail(code)
            elif type(item) is dict:
                stack.extend(item.keys())
                stack.extend(item.values())
            elif type(item) is list:
                stack.extend(item)
        return value
    except ArchiveVerificationError:
        raise
    except (UnicodeError, ValueError, TypeError, RecursionError, OverflowError):
        _fail(code)


def _records(value: object, code: str, *, exact: bool) -> dict[str, dict]:
    if type(value) is not list or len(value) > MAX_MEMBERS - 1:
        _fail(code)
    result = {}
    seen = set()
    for row in value:
        if type(row) is not dict or (exact and set(row) != {"path", "bytes", "sha256"}):
            _fail(code)
        path = row.get("path")
        key = _name(path)
        if key in seen:
            _fail(code)
        seen.add(key)
        if not _integer(row.get("bytes"), 0, MAX_MEMBER) or not _hash(row.get("sha256")):
            _fail(code)
        result[path] = row
    return result


def _manifest(data: bytes) -> tuple[dict, dict, str]:
    value = _json(data, "package_manifest")
    keys = {"schema_version", "version", "phase", "production_ready", "native_compilation_verified", "runtime_acceptance_verified", "scope", "files", "provenance"}
    if type(value) is not dict or set(value) != keys:
        _fail("package_manifest")
    version = value.get("version")
    match = _VERSION.fullmatch(version) if type(version) is str else None
    if (type(value["schema_version"]) is not int or value["schema_version"] != 2 or not match
            or value["phase"] != "CODE BUILD ONLY" or value["scope"] != SCOPE
            or any(value[key] is not False for key in ("production_ready", "native_compilation_verified", "runtime_acceptance_verified"))):
        _fail("package_manifest")
    rows = _records(value["files"], "package_manifest", exact=True)
    if not {"README.md", "AGENTS.md", "package.json", INVENTORY_PATH, SUMMARY_PATH}.issubset(rows):
        _fail("package_manifest")
    provenance = value["provenance"]
    if type(provenance) is not dict or set(provenance) != {"dependencies", "code_check", "registry"} or provenance["registry"] != REGISTRY:
        _fail("package_evidence")
    for key, path in (("dependencies", INVENTORY_PATH), ("code_check", SUMMARY_PATH)):
        pointer = provenance[key]
        if type(pointer) is not dict or set(pointer) != {"path", "sha256"} or pointer.get("path") != path or not _hash(pointer.get("sha256")) or pointer["sha256"] != rows[path]["sha256"]:
            _fail("package_evidence")
    return value, rows, match.group(1)


def _list(value: object, limit: int = MAX_EVIDENCE_ROWS) -> list:
    if type(value) is not list or len(value) > limit:
        _fail("package_evidence")
    return value


def _summary(data: bytes) -> int:
    value = _json(data, "package_evidence")
    if type(value) is not dict or value.get("phase") != "code-build-only" or value.get("passed") is not True:
        _fail("package_evidence")
    if any(value.get(key) is not False for key in ("service_start_allowed", "model_load_allowed", "browser_start_allowed", "native_compilation_verified")):
        _fail("package_evidence")
    steps = _list(value.get("steps"), MAX_MEMBERS)
    if not steps:
        _fail("package_evidence")
    for row in steps:
        if type(row) is not dict or type(row.get("exit_code")) is not int or row["exit_code"] != 0 or row.get("passed") is not True:
            _fail("package_evidence")
    assertions = value.get("executed_test_assertions")
    if type(assertions) is not int or assertions <= 0:
        _fail("package_evidence")
    return assertions


def _inventory(data: bytes, records: dict[str, dict]) -> tuple[int, int]:
    value = _json(data, "package_evidence")
    keys = {"schema_version", "kind", "scope", "files", "components", "conflicts", "diagnostics", "verification", "product_acceptance"}
    if type(value) is not dict or set(value) != keys or type(value.get("schema_version")) is not int or value["schema_version"] != 1 or value["kind"] != "declared-dependency-inventory" or value["scope"] != REGISTRY or value["product_acceptance"] != "not_evaluated":
        _fail("package_evidence")
    flags = value["verification"]
    if type(flags) is not dict or set(flags) != {"installed", "downloaded", "license_verified", "vulnerabilities_checked", "transitive_graph_complete", "model_assets_included"} or any(flag is not False for flag in flags.values()):
        _fail("package_evidence")
    files = _records(value["files"], "package_evidence", exact=False)
    if set(files) != set(MANIFEST_PATHS):
        _fail("package_evidence")
    for path, row in files.items():
        if path not in records or any(row[key] != records[path][key] for key in ("bytes", "sha256")):
            _fail("package_evidence")
        if set(row) != {"path", "format", "sha256", "bytes", "coverage", "limitations"}:
            _fail("package_evidence")
        if any(type(row[key]) is not str or not 0 < len(row[key]) <= 128 for key in ("format", "coverage")):
            _fail("package_evidence")
        if any(type(item) is not str or len(item) > 4096 for item in _list(row["limitations"], 128)):
            _fail("package_evidence")
    components = _list(value["components"])
    for row in components:
        if type(row) is not dict or type(row.get("scope")) is not str or row["scope"] not in ("declared", "lock", "build-plugin"):
            _fail("package_evidence")
        if type(row.get("source_path")) is not str or row["source_path"] not in files:
            _fail("package_evidence")
    conflicts = _list(value["conflicts"])
    diagnostics = _list(value["diagnostics"])
    if any(type(row) is not dict for row in conflicts + diagnostics):
        _fail("package_evidence")
    # Counts describe declarations, not semantic consistency or license/security.
    return len(components), len(conflicts)


def _verify(blob: bytes, archive_hash: str) -> dict:
    start, _, count = _directory(blob)
    try:
        with zipfile.ZipFile(io.BytesIO(blob), "r") as archive:
            members = _members(blob, archive, start, count)
    except ArchiveVerificationError:
        raise
    except (zipfile.BadZipFile, zipfile.LargeZipFile, UnicodeError, ValueError, NotImplementedError, struct.error, EOFError, OSError):
        _fail("package_invalid")
    total = [0]
    _, records, version = _manifest(_read_member(blob, members[MANIFEST_NAME], total))
    actual_paths = {name[len("product/"):] for name in members if name != MANIFEST_NAME}
    if actual_paths != set(records):
        _fail("package_manifest")
    evidence = {}
    for path, row in records.items():
        payload = _read_member(blob, members["product/" + path], total)
        if len(payload) != row["bytes"] or not hmac.compare_digest(hashlib.sha256(payload).hexdigest(), row["sha256"]):
            _fail("package_content")
        if path in {"package.json", INVENTORY_PATH, SUMMARY_PATH}:
            evidence[path] = payload
    package = _json(evidence["package.json"], "package_manifest")
    if type(package) is not dict or package.get("version") != version:
        _fail("package_manifest")
    components, conflicts = _inventory(evidence[INVENTORY_PATH], records)
    assertions = _summary(evidence[SUMMARY_PATH])
    return {
        "verified": True, "archive_sha256": archive_hash, "source_files": len(records),
        "declared_components": components, "declaration_conflicts": conflicts,
        "code_check_assertions": assertions,
        "integrity_scope": "archive-content-and-declared-evidence-only",
        "authenticity_verified": False, "license_verified": False,
        "vulnerability_audit": False, "native_build_verified": False,
        "product_acceptance": "not_evaluated",
    }


def verify_archive_bytes(blob: bytes, expected_sha256: str | None = None) -> dict:
    """Verify actual supplied bytes; an optional SHA anchor is not authenticity."""
    if type(blob) is not bytes:
        _fail("package_invalid")
    if len(blob) > MAX_COMPRESSED:
        _fail("package_budget")
    archive_hash = hashlib.sha256(blob).hexdigest()
    if expected_sha256 is not None and (not _hash(expected_sha256) or not hmac.compare_digest(archive_hash, expected_sha256)):
        _fail("package_digest")
    try:
        return _verify(blob, archive_hash)
    except ArchiveVerificationError:
        raise
    except (ValueError, TypeError, KeyError, IndexError, UnicodeError, OverflowError, RecursionError, struct.error, zlib.error):
        raise ArchiveVerificationError("package_invalid") from None
