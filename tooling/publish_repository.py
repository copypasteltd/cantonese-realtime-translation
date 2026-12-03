"""Offline source plans; explicit apply/push/verify CLI for one authorized repository.

Importing/build_plan never invokes Git, writes files, or accesses the network.
Apply uses temporary indexes/commit-tree and compare-and-swap refs, never git add,
checkout, clean, or a root hard reset. Push is atomic and never forced.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import stat
import subprocess
import sys
import tempfile
import unicodedata
from urllib.parse import quote, unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tooling.supply_chain.source_files import SourceInputError, read_regular_bytes, _metadata

REMOTE = "git@github.com:copypasteltd/cantonese-realtime-translation.git"
WEB_REPOSITORY = "https://github.com/copypasteltd/cantonese-realtime-translation"
BRANCHES = ("main", "docs", "web", "extension", "windows", "macos", "android", "ios", "server")
APPS = {"web": "web", "extension": "chrome-extension", "windows": "windows",
        "macos": "macos", "android": "android", "ios": "ios"}
SOURCE_DIRS = {"apps", "packages", "services", "contracts", "docs", "tests", "tooling"}
ROOT_FILES = {"README.md", "README.en.md", "CHANGELOG.md", "CHANGELOG.en.md", "AGENTS.md", ".gitignore", ".gitattributes",
              ".env.example", "package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock",
              "requirements.txt", "requirements.lock", "requirements-inference.lock"}
EVIDENCE = {"artifacts/code-check/summary.json", "artifacts/dependency-inventory.json"}
PUBLIC_AUTOMATION = {".github/workflows/release.yml"}
IGNORED_DIRS = {".git", ".venv", ".runtime", ".data", "runtime", "data", "keys", "models",
                "corpora", "evaluation-data", "evaluation-inputs", ".wheelhouse", "node_modules",
                "__pycache__", "dist", "build", "bin", "obj", ".gradle", ".build", ".swiftpm",
                ".worktrees", ".publication", "vfs", ".vfs", "logs", "reviews", ".idea", ".vscode",
                "xcuserdata", ".pytest_cache", ".mypy_cache"}
PRIVATE_NAMES = {"local-models.json", "model-assets.json", "model-approval.json", "evaluation-reference.json",
                 "evaluation-results.json", "python-artifacts.control.json", "python-artifacts.inference.json",
                 "local.properties", "local.settings.json", "appsettings.development.json", ".npmrc", ".pypirc",
                 ".netrc", ".git-credentials", "credentials.json", "secrets.json", "id_rsa", "id_ed25519"}
FORBIDDEN_EXT = {".key", ".pem", ".p12", ".pfx", ".jks", ".keystore", ".kdbx", ".sqlite", ".sqlite3", ".db",
                 ".gguf", ".onnx", ".safetensors", ".pt", ".pth", ".bin", ".pyc", ".zip", ".whl", ".tar", ".gz",
                 ".7z", ".exe", ".dll", ".so", ".dylib", ".apk", ".ipa", ".dmg", ".wav", ".mp3", ".flac",
                 ".png", ".gif", ".mp4", ".jpg", ".jpeg", ".webp", ".ico", ".pdf", ".log", ".xcuserstate"}
SOURCE_EXT = {".py", ".mjs", ".js", ".ts", ".tsx", ".jsx", ".html", ".css", ".json", ".md", ".txt", ".lock",
              ".toml", ".yml", ".yaml", ".xml", ".cs", ".csproj", ".xaml", ".sln", ".swift", ".plist",
              ".entitlements", ".kt", ".kts", ".gradle", ".properties", ".xcconfig", ".pbxproj", ".xcscheme",
              ".xcworkspacedata", ".sh", ".ps1", ".cmd", ".bat", ".c", ".h", ".cpp", ".hpp", ".mm", ".sql",
              ".proto", ".graphql", ".gql", ".svg", ".manifest"}
SPECIAL_NAMES = {".gitignore", ".gitattributes", ".env.example", "LICENSE", "NOTICE", "Makefile", "CMakeLists.txt"}
MAX_MEDIA_BYTES = 20 * 1024 * 1024  # Stricter than the requested 25 MiB limit.
MAX_MEDIA_TOTAL = 100 * 1024 * 1024
MAX_FILES = 12000
MAX_DIAGNOSTICS = 80
MEDIA_MANIFEST = "docs/media/publication-manifest.json"
REPORT = ".publication/publication.json"
PLAN = ".publication/plan.json"
HEX = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
RESERVED = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", re.I)
SECRET_PATTERNS = tuple(re.compile(pattern) for pattern in (
    rb"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----",
    rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b", rb"\bgh[pousr]_[A-Za-z0-9]{30,}\b",
    rb"\bgithub_pat_[A-Za-z0-9_]{50,}\b", rb"\bAIza[A-Za-z0-9_-]{35}\b",
    rb"\bxox[baprs]-[A-Za-z0-9-]{20,}\b", rb"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{24,}\b"))
HOST_PATH = re.compile(rb"(?i)(?:[a-z]:[/\\](?:users|dev|repos?|workspace|documents|desktop|appdata)[/\\]|/(?:home|Users)/[^/\s\"\x27]+/|\\\\[A-Za-z0-9_.-]+\\[A-Za-z0-9_$.-]+\\)")
INLINE_LINK = re.compile(r"(!?\[[^\]\n]*\]\(\s*)(<[^>\n]*>|[^\s)\n]+)([^)\n]*\))")
REFERENCE_LINK = re.compile(r"^(\s{0,3}\[[^\]\n]+\]:\s*)(<[^>\n]*>|[^\s\n]+)(.*)$")
HTML_LINK = re.compile(r"(\b(?:href|src)=)([\"\x27])([^\"\x27]+)(\2)", re.I)


class PublicationError(ValueError):
    """Only fixed codes and safe relative paths; never include content/Git output."""
    def __init__(self, code, path=None):
        self.code = code
        self.path = path if isinstance(path, str) and len(path) <= 512 and not any(ord(c) < 32 for c in path) else None
        super().__init__(code)


def canonical(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def _safe_relative(relative):
    if (type(relative) is not str or not relative or len(relative.encode("utf-8")) > 512
            or relative.startswith("/") or any(c in relative for c in "\\:")
            or any(unicodedata.category(c).startswith("C") for c in relative)
            or any(p in {"", ".", ".."} or p.endswith((".", " ")) or RESERVED.fullmatch(p)
                   or any(c in p for c in '<>"|?*') for p in relative.split("/"))):
        raise PublicationError("unsafe_path")
    return relative


def _linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def _chain(path, *, directory=False):
    if not path.is_absolute() or str(path).startswith(("\\\\", "//")) or ".." in path.parts:
        raise PublicationError("unsafe_root")
    current = Path(path.anchor)
    facts = []
    for i, part in enumerate(("", *path.parts[1:])):
        if part:
            current /= part
        info = current.lstat()
        last = i == len(path.parts) - 1
        if _linked(info) or not (stat.S_ISREG(info.st_mode) if last and not directory else stat.S_ISDIR(info.st_mode)):
            raise PublicationError("unsafe_path")
        facts.append((info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, getattr(info, "st_file_attributes", 0)))
    return facts


def _root(root):
    root = Path(os.path.abspath(root))
    try:
        _chain(root, directory=True)
    except OSError:
        raise PublicationError("unsafe_root") from None
    return root


def _read(root, relative):
    try:
        return read_regular_bytes(root, _safe_relative(relative))
    except SourceInputError as error:
        raise PublicationError(error.code, relative) from None


def _scan(relative, payload):
    if any(pattern.search(payload) for pattern in SECRET_PATTERNS):
        raise PublicationError("sensitive_content", relative)
    # Public negative-path tests use an explicitly synthetic host/share fixture.
    path_payload = payload
    if relative.startswith("tests/"):
        slash = bytes([92])
        for fixture in (slash * 2 + slash.join((b"host", b"share", b"model")),
                        slash * 2 + slash.join((b"server", b"share", b"fixture.json")),
                        b"/Users/" + b"person/transcript.txt"):
            path_payload = path_payload.replace(fixture, b"fixture-path")
    if HOST_PATH.search(path_payload):
        raise PublicationError("host_absolute_path", relative)
    if b"\x00" in payload:
        raise PublicationError("unexpected_binary", relative)
    try:
        payload.decode("utf-8")
    except UnicodeDecodeError:
        raise PublicationError("non_utf8_source", relative) from None


def _private_name(relative):
    name = PurePosixPath(relative).name.lower()
    return (name in PRIVATE_NAMES or (name.startswith(".env") and name != ".env.example")
            or name.endswith(("-wal", "-shm", ".local", ".local.json", ".local.yaml", ".local.yml", ".local.toml"))
            or ".local." in name)


def _read_media(root, relative):
    """Separate bounded reader: regular handles plus pre/post ancestor checks."""
    target = root.joinpath(*_safe_relative(relative).split("/"))
    try:
        before = _chain(target)
        if before[-1][3] >= MAX_MEDIA_BYTES:
            raise PublicationError("media_file_budget", relative)
        fd = os.open(target, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or _linked(info) or (info.st_dev, info.st_ino, info.st_size) != (before[-1][0], before[-1][1], before[-1][3]):
                raise PublicationError("source_input_changed", relative)
            with os.fdopen(fd, "rb", closefd=False) as stream:
                payload = stream.read(MAX_MEDIA_BYTES)
            after_fd = os.fstat(fd)
        finally:
            os.close(fd)
        after = _chain(target)
        if before != after or _metadata(info) != _metadata(after_fd) or len(payload) != info.st_size:
            raise PublicationError("source_input_changed", relative)
    except OSError:
        raise PublicationError("unsafe_media", relative) from None
    extension = PurePosixPath(relative).suffix.lower()
    valid = ((extension == ".png" and payload.startswith(b"\x89PNG\r\n\x1a\n"))
             or (extension == ".gif" and payload.startswith((b"GIF87a", b"GIF89a")))
             or (extension == ".mp4" and len(payload) >= 12 and payload[4:8] == b"ftyp"))
    if not valid:
        raise PublicationError("media_type_mismatch", relative)
    if any(pattern.search(payload) for pattern in SECRET_PATTERNS) or HOST_PATH.search(payload):
        raise PublicationError("sensitive_media_metadata", relative)
    return payload


def _media_entries(root):
    try:
        manifest = json.loads(_read(root, MEDIA_MANIFEST))
    except (ValueError, PublicationError):
        raise PublicationError("media_manifest_required", MEDIA_MANIFEST) from None
    if not isinstance(manifest, dict) or manifest.get("schema_version") != 1 or type(manifest.get("files")) is not list or len(manifest["files"]) > 100:
        raise PublicationError("invalid_media_manifest", MEDIA_MANIFEST)
    entries = {}
    for row in manifest["files"]:
        if not isinstance(row, dict):
            raise PublicationError("invalid_media_manifest", MEDIA_MANIFEST)
        relative = _safe_relative(row.get("path"))
        if (not relative.startswith("docs/media/") or PurePosixPath(relative).suffix.lower() not in {".png", ".gif", ".mp4"}
                or row.get("public") is not True or row.get("contains_personal_data") is not False
                or not re.fullmatch(r"[0-9a-f]{64}", str(row.get("sha256", ""))) or relative in entries):
            raise PublicationError("invalid_media_manifest", MEDIA_MANIFEST)
        entries[relative] = row["sha256"]
    return entries


def _scopes(relative):
    result = ["main"]
    first = relative.split("/")[0]
    if first in {"docs", "contracts", "config"} or relative in ROOT_FILES or relative in EVIDENCE:
        result.append("docs")
    for branch, app in APPS.items():
        if (relative in ROOT_FILES or relative in EVIDENCE or first in {"docs", "contracts", "config", "packages", "tooling"}
                or relative.startswith("apps/" + app + "/")
                or relative.startswith(("tests/boundaries/", "tests/fixtures/"))
                or (branch in {"windows", "macos", "android", "ios"} and relative == "services/api/content.py")
                or relative.startswith("tests/" + ("extension" if branch == "extension" else branch) + "/")
                or (branch in {"windows", "macos", "android", "ios"} and relative.startswith("tests/native/")
                    and not any("test_" + other in PurePosixPath(relative).name for other in APPS if other != branch))):
            result.append(branch)
    if (relative in ROOT_FILES or relative in EVIDENCE or first in {"docs", "contracts", "config", "packages", "tooling", "services"}
            or relative.startswith(("tests/api/", "tests/inference/", "tests/evaluation/", "tests/supply_chain/", "tests/boundaries/", "tests/fixtures/"))):
        result.append("server")
    return result


def rewrite_markdown(text, source_path, output_path, included_paths, main_paths, *, source_copies=None):
    """Rebase local Markdown/HTML links; absent branch files point to public main."""
    included, main = set(included_paths), set(main_paths)
    copies = source_copies or {}

    def exists(path, paths):
        return path in paths or any(p.startswith(path.rstrip("/") + "/") for p in paths)

    def target(raw):
        angle = raw.startswith("<") and raw.endswith(">")
        value = raw[1:-1] if angle else raw
        parts = urlsplit(value)
        if parts.scheme or parts.netloc or value.startswith("#"):
            if parts.scheme and parts.scheme not in {"http", "https", "mailto"}:
                raise PublicationError("unsafe_markdown_link", source_path)
            return raw
        if not parts.path:
            return raw
        path = posixpath.normpath(posixpath.join(posixpath.dirname(source_path), unquote(parts.path)))
        if parts.path.startswith("/"):
            path = posixpath.normpath(unquote(parts.path).lstrip("/"))
        if path.startswith("../") or path == ".." or "\\" in path or ":" in path:
            raise PublicationError("unsafe_markdown_link", source_path)
        suffix = ("?" + parts.query if parts.query else "") + ("#" + parts.fragment if parts.fragment else "")
        if path == ".":
            rebased = posixpath.relpath(".", posixpath.dirname(output_path) or ".")
        elif path in copies:
            rebased = posixpath.relpath(copies[path], posixpath.dirname(output_path) or ".")
        elif exists(path, included):
            rebased = posixpath.relpath(path, posixpath.dirname(output_path) or ".")
        elif exists(path, main):
            kind = "blob" if path in main else "tree"
            rebased = WEB_REPOSITORY + "/" + kind + "/main/" + quote(path, safe="/")
        else:
            raise PublicationError("markdown_target_unavailable", source_path + " -> " + path)
        rebased += suffix
        return "<" + rebased + ">" if angle or " " in rebased else rebased

    def transform(line):
        line = INLINE_LINK.sub(lambda m: m[1] + target(m[2]) + m[3], line)
        line = REFERENCE_LINK.sub(lambda m: m[1] + target(m[2]) + m[3], line)
        return HTML_LINK.sub(lambda m: m[1] + m[2] + target(m[3]) + m[4], line)

    output, fence = [], None
    for line in text.splitlines(keepends=True):
        marker = re.match(r"\s{0,3}(" + chr(96) + r"{3,}|~{3,})", line)
        if marker:
            if fence is None:
                fence = marker[1]
            elif marker[1][0] == fence[0] and len(marker[1]) >= len(fence):
                fence = None
            output.append(line)
        elif fence:
            output.append(line)
        else:
            # Inline code examples are not live links.
            code = chr(96)
            output.append("".join(piece if piece.startswith(code) else transform(piece)
                                  for piece in re.split("(" + code + "+[^" + code + "\n]*" + code + "+)", line)))
    return "".join(output)


def _readme_source(raw, branch, language):
    suffix = "README.en.md" if language == "en" else "README.md"
    candidates = (["docs/" + suffix] if branch == "docs" else
                  ["services/" + suffix, "services/api/" + suffix] if branch == "server" else
                  ["apps/" + APPS[branch] + "/" + suffix])
    return next((p for p in candidates + [suffix, "README.md"] if p in raw), None)


def _project(raw, branch):
    if branch not in BRANCHES:
        raise PublicationError("unknown_branch")
    result = {p: b for p, b in raw.items() if branch in _scopes(p)}
    sources = {p: p for p in result}
    if branch == "main":
        # Validate public links without rewriting the canonical source bytes or evidence.
        for path, payload in result.items():
            if path.lower().endswith(".md"):
                rewrite_markdown(payload.decode("utf-8"), path, path, result, raw)
        return result, sources
    copies = {}
    if branch != "main":
        for language, output in (("zh", "README.md"), ("en", "README.en.md")):
            source = _readme_source(raw, branch, language)
            if source and source not in copies:
                copies[source] = output
            heading = "# " + branch + " source projection\n\n" if source is None else ""
            notice = ("> Publication branch: **" + branch + "**. Canonical monorepo paths are retained; other apps/services are omitted. "
                      "This is code-build-only, not a running/signed/accepted release. Root npm test, npm run build and check:all "
                      "refer to the full main checkout and are NOT projection-wide validation commands. "
                      "Use only targeted commands below; shared support/tests may still reference main-only targets.\n\n")
            command = ("node tooling/build.mjs --app " + APPS[branch] + "\nnode --test tests/" + ("extension" if branch == "extension" else "web") + "/*.test.mjs"
                       if branch in {"web", "extension"} else
                       "python -B -m unittest discover -s tests/api -p test_*.py" if branch == "server" else
                       "# Documentation projection: no runtime/build command." if branch == "docs" else
                       "# Native SDK/toolchain builds remain unverified; inspect the app README and capabilities.")
            fence = chr(96) * 3
            appendix = ("\n\n<details>\n<summary>" + ("分支维护与定向检查" if language == "zh" else "Branch maintenance and targeted checks")
                        + "</summary>\n\n" + notice + fence + "text\n" + command + "\n" + fence + "\n\n</details>\n")
            result[output] = heading.encode() + (raw[source] if source else b"") + appendix.encode()
            sources[output] = source or output
    if ".gitignore" in result:
        ignored = result[".gitignore"].decode("utf-8")
        extra = [p for p in (".publication/", ".worktrees/") if p not in ignored.splitlines()]
        if extra:
            result[".gitignore"] += ("\n# Local publication metadata and generated worktrees\n" + "\n".join(extra) + "\n").encode()
    for path in list(result):
        if path.lower().endswith(".md"):
            result[path] = rewrite_markdown(result[path].decode("utf-8"), sources[path], path, result, raw,
                                            source_copies=copies if path in {"README.md", "README.en.md"} else None).encode("utf-8")
    return result, sources


def build_plan(root=ROOT, *, include_media=False):
    """Read-only, Git-free plan. Unknown/oversized selected candidates fail closed."""
    root = _root(root)
    if type(include_media) is not bool:
        raise PublicationError("invalid_media_option")
    media = _media_entries(root) if include_media else {}
    raw, modes, excluded, reasons, seen = {}, {}, [], Counter(), set()

    def exclude(path, reason):
        reasons[reason] += 1
        if len(excluded) < MAX_DIAGNOSTICS:
            excluded.append({"path": path, "reason": reason})

    def visit(directory, prefix=""):
        try:
            with os.scandir(directory) as scan:
                entries = sorted(scan, key=lambda e: e.name)
        except OSError:
            raise PublicationError("source_inventory_unreadable", prefix or None) from None
        for entry in entries:
            relative = prefix + entry.name
            _safe_relative(relative)
            folded = relative.casefold()
            if folded in seen:
                raise PublicationError("case_colliding_paths", relative)
            seen.add(folded)
            if len(seen) > MAX_FILES:
                raise PublicationError("source_inventory_budget")
            info = entry.stat(follow_symlinks=False)
            lower = entry.name.lower()
            parts = relative.split("/")
            if lower in IGNORED_DIRS:
                exclude(relative, "private_runtime_or_generated")
                continue
            if parts[0] == ".github" and relative not in PUBLIC_AUTOMATION and not any(p.startswith(relative + "/") for p in PUBLIC_AUTOMATION):
                exclude(relative, "outside_selected_automation_table")
                continue
            if not prefix and lower not in SOURCE_DIRS | {"config", "artifacts", ".github"} and relative not in ROOT_FILES:
                exclude(relative, "outside_selected_source_table")
                continue
            if parts[0] == "artifacts" and relative not in EVIDENCE and not any(p.startswith(relative + "/") for p in EVIDENCE):
                exclude(relative, "nonpublic_artifact")
                continue
            if _linked(info):
                raise PublicationError("linked_source", relative)
            if stat.S_ISDIR(info.st_mode):
                visit(Path(entry.path), relative + "/")
                continue
            if not stat.S_ISREG(info.st_mode):
                raise PublicationError("nonregular_source", relative)
            if _private_name(relative):
                exclude(relative, "private_settings")
                continue
            if parts[0] == "config" and not lower.endswith(".example.json"):
                exclude(relative, "private_settings")
                continue
            if relative.startswith("docs/media/") and PurePosixPath(relative).suffix.lower() in {".png", ".gif", ".mp4"}:
                if not include_media:
                    exclude(relative, "media_requires_opt_in")
                    continue
                if relative not in media:
                    raise PublicationError("unvetted_media", relative)
                payload = _read_media(root, relative)
                if digest(payload) != media[relative]:
                    raise PublicationError("media_hash_mismatch", relative)
            else:
                extension = PurePosixPath(relative).suffix.lower()
                if extension in FORBIDDEN_EXT:
                    exclude(relative, "forbidden_extension")
                    continue
                if extension not in SOURCE_EXT and entry.name not in SPECIAL_NAMES:
                    raise PublicationError("unknown_source_candidate", relative)
                payload = _read(root, relative)
                _scan(relative, payload)
            raw[relative] = payload
            modes[relative] = "100755" if info.st_mode & stat.S_IXUSR or relative.endswith(".sh") else "100644"
    visit(root)
    if "README.md" not in raw:
        raise PublicationError("root_readme_required")
    if set(media) - set(raw):
        raise PublicationError("media_manifest_file_missing", MEDIA_MANIFEST)
    if sum(len(raw[p]) for p in media) >= MAX_MEDIA_TOTAL:
        raise PublicationError("media_total_budget", MEDIA_MANIFEST)
    if "artifacts/code-check/summary.json" in raw:
        try:
            summary = json.loads(raw["artifacts/code-check/summary.json"])
            if summary.get("passed") is not True or summary.get("service_start_allowed") is not False:
                raise ValueError()
        except (ValueError, AttributeError):
            raise PublicationError("public_code_evidence_invalid", "artifacts/code-check/summary.json") from None
    selected = [{"path": p, "bytes": len(raw[p]), "sha256": digest(raw[p]), "mode": modes[p], "branches": _scopes(p)} for p in sorted(raw)]
    branches = {}
    for branch in BRANCHES:
        projected, sources = _project(raw, branch)
        branches[branch] = {"files": [{"path": p, "source": sources[p], "bytes": len(b), "sha256": digest(b),
                                      "mode": modes.get(p, "100644"), "generated": p not in raw or b != raw[p]}
                                     for p, b in sorted(projected.items())],
                            "worktree": None if branch == "main" else ".worktrees/" + branch}
    plan = {"schema_version": 1, "remote": REMOTE, "include_media": include_media, "selected": selected,
            "branches": branches, "excluded": excluded, "exclusion_counts": dict(sorted(reasons.items())),
            "diagnostics_truncated": sum(reasons.values()) > len(excluded),
            "temporary_manifest": {"storage": ".publication/", "index": "ephemeral per-branch GIT_INDEX_FILE", "report": REPORT}}
    plan["fingerprint"] = digest(canonical(_plan_commitment(plan)))
    return plan


def _plan_commitment(plan):
    # Excluded private trees may change without changing the public snapshot.
    return {key: plan[key] for key in ("schema_version", "remote", "include_media", "selected", "branches", "temporary_manifest")}


def _fresh_plan(root, plan):
    if not isinstance(plan, dict):
        raise PublicationError("invalid_publication_metadata")
    fresh = build_plan(root, include_media=plan.get("include_media", False))
    try:
        valid = canonical(_plan_commitment(fresh)) == canonical(_plan_commitment(plan)) and plan.get("fingerprint") == fresh["fingerprint"]
    except (KeyError, TypeError, ValueError):
        valid = False
    if not valid:
        raise PublicationError("stale_plan")
    return fresh


def _source_payloads(root, plan):
    raw = {}
    for row in plan["selected"]:
        p = row["path"]
        payload = _read_media(root, p) if p.startswith("docs/media/") and PurePosixPath(p).suffix.lower() in {".png", ".gif", ".mp4"} else _read(root, p)
        if digest(payload) != row["sha256"]:
            raise PublicationError("source_input_changed", p)
        raw[p] = payload
    return raw


def project_files(root, plan, branch):
    root = _root(root)
    _fresh_plan(root, plan)
    return _project(_source_payloads(root, plan), branch)[0]


def _git(root, *arguments, input=None, env=None, allowed=(0,)):
    """Never print Git/SSH output: even failing remotes may echo credentials."""
    if arguments and arguments[0] in {"ls-remote", "fetch", "push"}:
        _network_destination(root)
    ssh_environment = {"GIT_SSH", "GIT_SSH_COMMAND", "GIT_SSH_VARIANT"}
    environment = {k: v for k, v in os.environ.items()
                   if not k.upper().startswith("GIT_") or k.upper() in ssh_environment}
    environment.update({"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"})
    environment.update(env or {})
    try:
        process = subprocess.run(["git", "-c", "core.hooksPath=" + str(root / ".publication/no-hooks"),
                                  "-c", "core.fsmonitor=false", "-c", "protocol.ext.allow=never",
                                  "-c", "push.followTags=false", "-C", str(root), *arguments],
                                 input=input, capture_output=True, env=environment, timeout=180, check=False)
    except (OSError, subprocess.SubprocessError):
        raise PublicationError("git_execution_failed") from None
    if process.returncode not in allowed:
        raise PublicationError("git_command_failed")
    return process.returncode, process.stdout


def _oid(output):
    value = output.decode("ascii", errors="replace").strip()
    if not HEX.fullmatch(value):
        raise PublicationError("invalid_git_oid")
    return value


def _ref(root, branch):
    code, output = _git(root, "rev-parse", "--verify", "--quiet", "refs/heads/" + branch, allowed=(0, 1))
    return _oid(output) if code == 0 else None


def _mkdir(root, relative):
    current = root
    _chain(root, directory=True)
    for part in _safe_relative(relative).split("/"):
        current /= part
        if not current.exists() and not current.is_symlink():
            current.mkdir()
        _chain(current, directory=True)
    return current


def _write_json(root, relative, value):
    _safe_relative(relative)
    if not relative.startswith(".publication/"):
        raise PublicationError("output_must_be_private")
    target = root / relative
    _mkdir(root, PurePosixPath(relative).parent.as_posix())
    if target.exists() or target.is_symlink():
        _chain(target)
    fd, temporary = tempfile.mkstemp(prefix="publication-", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(canonical(value))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _load_json(root, relative):
    try:
        return json.loads(_read(root, relative))
    except (ValueError, PublicationError):
        raise PublicationError("invalid_publication_metadata") from None


def _report(root):
    report = _load_json(root, REPORT)
    if (not isinstance(report, dict) or report.get("schema_version") != 1 or report.get("remote") != REMOTE
            or set(report.get("branches", {})) != set(BRANCHES)):
        raise PublicationError("invalid_publication_metadata")
    for branch, row in report["branches"].items():
        if not isinstance(row, dict) or not HEX.fullmatch(str(row.get("oid", ""))) or row.get("path") != ("." if branch == "main" else ".worktrees/" + branch):
            raise PublicationError("invalid_publication_metadata")
    return report


def _author(root, name, email):
    if bool(name) != bool(email):
        raise PublicationError("author_pair_required")
    if not name:
        name = _git(root, "config", "--local", "--get", "user.name", allowed=(0, 1))[1].decode("utf-8").strip()
        email = _git(root, "config", "--local", "--get", "user.email", allowed=(0, 1))[1].decode("utf-8").strip()
    if (not isinstance(name, str) or not 1 <= len(name) <= 100 or any(c in name for c in "<>\r\n\x00")
            or not isinstance(email, str) or not re.fullmatch(r"[^\s<>@\x00]+@[^\s<>@\x00]+\.[^\s<>@\x00]+", email) or len(email) > 254):
        raise PublicationError("local_author_required")
    return {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email}


def _worktree_inventory(root):
    code, output = _git(root, "worktree", "list", "--porcelain", "-z", allowed=(0, 129))
    if code == 129:  # Git before 2.36 has no NUL-delimited worktree listing.
        output = _git(root, "-c", "core.quotepath=false", "worktree", "list", "--porcelain")[1]
        text = output.decode("utf-8")
        fields = text.splitlines()
        if any(field.startswith('worktree "') or "\x00" in field for field in fields):
            raise PublicationError("unsupported_worktree_path_encoding")
    else:
        fields = output.decode("utf-8").split("\x00")
    records, record = [], {}
    for field in fields:
        if not field:
            if record:
                records.append(record)
                record = {}
        elif " " in field:
            key, value = field.split(" ", 1)
            record[key] = value
    if record:
        records.append(record)
    return records


def _preflight_worktrees(root, previous, old_refs):
    registered = {}
    container = root / ".worktrees"
    if container.exists() or container.is_symlink():
        _chain(container, directory=True)
    for record in _worktree_inventory(root):
        branch = record.get("branch", "").removeprefix("refs/heads/")
        if branch not in BRANCHES:
            continue
        expected = root if branch == "main" else root / ".worktrees" / branch
        actual = Path(record.get("worktree", ""))
        if os.path.normcase(os.path.abspath(actual)) != os.path.normcase(str(expected)):
            raise PublicationError("branch_checked_out_elsewhere")
        registered[branch] = expected
    for branch in BRANCHES[1:]:
        if old_refs[branch] and (previous is None or previous["branches"][branch]["oid"] != old_refs[branch]):
            raise PublicationError("unowned_local_branch")
        path = root / ".worktrees" / branch
        if branch in registered:
            _chain(path, directory=True)
            if _git(path, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--ignored=matching")[1]:
                raise PublicationError("dirty_generated_worktree")
        elif path.exists() or path.is_symlink():
            raise PublicationError("worktree_path_conflict")
    return registered


def apply_publication(root, plan, *, message, author_name=None, author_email=None, worktrees=True):
    """Explicit OFFLINE mutation. Caller separately authorizes/checks the remote."""
    root = _root(root)
    _fresh_plan(root, plan)
    _chain(root / ".git", directory=True)  # Root repository, never a linked worktree.
    top = _git(root, "rev-parse", "--show-toplevel")[1].decode("utf-8").strip()
    if os.path.normcase(os.path.abspath(top)) != os.path.normcase(str(root)):
        raise PublicationError("not_repository_root")
    if not isinstance(message, str) or not message.strip() or len(message) > 2000 or "\x00" in message:
        raise PublicationError("commit_message_required")
    _scan("commit-message", message.encode("utf-8"))
    author = _author(root, author_name, author_email)
    if _git(root, "diff", "--cached", "--quiet", "--ita-invisible-in-index", allowed=(0, 1))[0]:
        raise PublicationError("staged_changes_present")
    old_refs = {branch: _ref(root, branch) for branch in BRANCHES}
    head = _git(root, "symbolic-ref", "--quiet", "HEAD", allowed=(0, 1))[1].decode("ascii").strip()
    if head not in ({"refs/heads/main"} if old_refs["main"] else {"refs/heads/main", "refs/heads/master"}):
        raise PublicationError("root_head_must_be_main_or_unborn")
    if not old_refs["main"] and _git(root, "rev-parse", "--verify", "--quiet", "HEAD", allowed=(0, 1))[0] == 0:
        raise PublicationError("existing_nonmain_history")
    previous = _report(root) if (root / REPORT).exists() else None
    registered = _preflight_worktrees(root, previous, old_refs)
    raw = _source_payloads(root, plan)
    directory = _mkdir(root, ".publication")
    _write_json(root, PLAN, plan)  # Recoverable before object/ref mutation.
    new_refs, blob_oids = {}, {}
    with tempfile.TemporaryDirectory(prefix="indexes-", dir=directory) as temp:
        for branch in BRANCHES:
            payloads, _ = _project(raw, branch)
            environment = {**author, "GIT_INDEX_FILE": str(Path(temp) / branch)}
            _git(root, "read-tree", "--empty", env=environment)
            entries = []
            for row in plan["branches"][branch]["files"]:
                blob = payloads[row["path"]]
                if digest(blob) != row["sha256"]:
                    raise PublicationError("projection_changed")
                if row["sha256"] not in blob_oids:
                    blob_oids[row["sha256"]] = _oid(_git(root, "hash-object", "-w", "--stdin", input=blob, env=environment)[1])
                oid = blob_oids[row["sha256"]]
                entries.append((row["mode"] + " " + oid + "\t" + row["path"] + "\x00").encode("utf-8"))
            _git(root, "update-index", "-z", "--index-info", input=b"".join(entries), env=environment)
            tree = _oid(_git(root, "write-tree", env=environment)[1])
            arguments = ["commit-tree", tree]
            if old_refs[branch]:
                arguments += ["-p", old_refs[branch]]
            source_main = new_refs.get("main", "self")
            body = message.strip() + "\n\nPublication-Branch: " + branch + "\nSource-Main: " + source_main + "\nSource-Plan: " + plan["fingerprint"] + "\n"
            new_refs[branch] = _oid(_git(root, *arguments, input=body.encode("utf-8"), env=environment)[1])
    _fresh_plan(root, plan)
    _preflight_worktrees(root, previous, old_refs)
    updates = ["start"] + ["update refs/heads/" + b + " " + new_refs[b] + " " + (old_refs[b] or "0" * len(new_refs[b])) for b in BRANCHES] + ["prepare", "commit"]
    _git(root, "update-ref", "--create-reflog", "--stdin", input=("\n".join(updates) + "\n").encode())
    report = {"schema_version": 1, "remote": REMOTE, "source_fingerprint": plan["fingerprint"],
              "source_main_oid": new_refs["main"], "branches": {b: {"oid": new_refs[b], "source_main_oid": new_refs["main"],
              "path": "." if b == "main" else ".worktrees/" + b, "files": len(plan["branches"][b]["files"])} for b in BRANCHES}}
    _write_json(root, REPORT, report)  # Keep ownership/ref evidence if later worktree setup fails.
    _git(root, "symbolic-ref", "HEAD", "refs/heads/main")
    _git(root, "reset", "--mixed", "--quiet", new_refs["main"])  # Index only; root files remain untouched.
    if worktrees:
        _mkdir(root, ".worktrees")
        for branch in BRANCHES[1:]:
            path = root / ".worktrees" / branch
            if branch in registered:
                _git(path, "reset", "--hard", "--quiet", new_refs[branch])
            else:
                _git(root, "worktree", "add", str(path), branch)
    else:
        for branch, path in registered.items():
            if branch != "main":
                _git(path, "reset", "--hard", "--quiet", new_refs[branch])
    return report


def _network_destination(root):
    """Read inherited config, fail closed on URL routing; do not edit config/auth."""
    # Section/variable names are normalized by Git; explicit case-insensitive
    # character classes also cover unusual provider/version normalization.
    def insensitive(value):
        return "".join("[" + c.lower() + c.upper() + "]" for c in value)
    pattern = "^" + insensitive("url") + r"\..*\.(" + insensitive("insteadof") + "|" + insensitive("pushinsteadof") + ")$"
    code, _ = _git(root, "config", "--null", "--name-only", "--get-regexp", pattern, allowed=(0, 1))
    if code == 0:
        raise PublicationError("ambient_url_rewrite_forbidden")
    # A config section can give even the literal URL a named-remote identity.
    # get-url reads config only; exit 2 means that name is not configured.
    code, output = _git(root, "remote", "get-url", "--push", "--all", REMOTE, allowed=(0, 2))
    if code == 0 and output.decode("utf-8").splitlines() != [REMOTE]:
        raise PublicationError("unexpected_effective_push_url")


def _remote_heads(root):
    output = _git(root, "ls-remote", "--heads", "--refs", "--", REMOTE, *["refs/heads/" + b for b in BRANCHES])[1]
    refs = {}
    for line in output.decode("ascii", errors="replace").splitlines():
        fields = line.split("\t")
        if len(fields) != 2 or not HEX.fullmatch(fields[0]) or fields[1] not in {"refs/heads/" + b for b in BRANCHES} or fields[1] in refs:
            raise PublicationError("unexpected_remote_refs")
        refs[fields[1]] = fields[0]
    return {b: refs.get("refs/heads/" + b) for b in BRANCHES}


def _local_report_refs(root, report):
    refs = {b: _ref(root, b) for b in BRANCHES}
    if any(refs[b] != report["branches"][b]["oid"] for b in BRANCHES):
        raise PublicationError("local_refs_changed")
    return refs


def _verify_remote_snapshot(root, expected):
    if expected != _remote_heads(root):
        raise PublicationError("remote_oid_mismatch")
    return {"verified": True, "remote": REMOTE, "branches": dict(expected)}


def verify_publication(root=ROOT):
    root = _root(root)
    report = _report(root)
    expected = dict(_local_report_refs(root, report))
    return _verify_remote_snapshot(root, expected)


def push_publication(root=ROOT):
    root = _root(root)
    report = _report(root)
    local = dict(_local_report_refs(root, report))  # Immutable OID snapshot, never push mutable ref names.
    remote = _remote_heads(root)  # Read immediately before remote writes.
    missing = [b for b in BRANCHES if remote[b] and _git(root, "cat-file", "-e", remote[b] + "^{commit}", allowed=(0, 1, 128))[0]]
    if missing:
        _git(root, "fetch", "--no-tags", "--no-write-fetch-head", REMOTE, *["refs/heads/" + b for b in missing])
    for branch in BRANCHES:
        if remote[branch] and _git(root, "merge-base", "--is-ancestor", remote[branch], local[branch], allowed=(0, 1))[0]:
            raise PublicationError("remote_not_fast_forward")
    _git(root, "push", "--atomic", "--porcelain", "--no-verify", "--no-follow-tags", REMOTE,
         *[local[b] + ":refs/heads/" + b for b in BRANCHES])
    return _verify_remote_snapshot(root, local)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--remote", default=REMOTE, choices=[REMOTE])
    parser.add_argument("--include-media", action="store_true")
    commands = parser.add_subparsers(dest="command", required=True)
    plan_command = commands.add_parser("plan", help="pure offline plan; no Git effects")
    plan_command.add_argument("--output", help="optional .publication/ JSON path")
    apply_command = commands.add_parser("apply", help="explicit offline commits/worktrees; no network")
    apply_command.add_argument("--plan", default=PLAN)
    apply_command.add_argument("--message", required=True)
    apply_command.add_argument("--author-name")
    apply_command.add_argument("--author-email")
    apply_command.add_argument("--no-worktrees", action="store_true")
    commands.add_parser("push", help="explicit atomic non-forced push to the only allowed remote")
    commands.add_parser("verify", help="network comparison of all nine branch OIDs")
    arguments = parser.parse_args(argv)
    try:
        root = _root(arguments.root)
        if arguments.command == "plan":
            result = build_plan(root, include_media=arguments.include_media)
            if arguments.output:
                _write_json(root, arguments.output, result)
        elif arguments.command == "apply":
            plan = _load_json(root, arguments.plan)
            if arguments.include_media != plan.get("include_media"):
                raise PublicationError("plan_media_option_mismatch")
            result = apply_publication(root, plan, message=arguments.message, author_name=arguments.author_name,
                                       author_email=arguments.author_email, worktrees=not arguments.no_worktrees)
        elif arguments.command == "push":
            result = push_publication(root)
        else:
            result = verify_publication(root)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))
        return 0
    except (PublicationError, OSError, UnicodeError) as error:
        result = {"error": error.code if isinstance(error, PublicationError) else "publication_io_failed"}
        if isinstance(error, PublicationError) and error.path:
            result["path"] = error.path
        print(json.dumps(result), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
