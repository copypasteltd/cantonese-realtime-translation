"""Deterministic v0.36.1 release assets from an immutable Git snapshot.

Only Git reads and the reviewed static Node build run. No installation, publishing,
native compiler, model, audio device, listener, or product acceptance runs here.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tarfile
import tempfile
import unicodedata
import zipfile

VERSION = "0.36.1"
TAG = "v" + VERSION
PRODUCT = "canto-product"
NOTES_PATH = "docs/releases/" + TAG + ".md"
SUMMARY_PATH = "artifacts/code-check/summary.json"
MAX_SOURCE_BYTES = 40 * 1024 * 1024
MAX_FILES = 12000
MAX_ASSET_BYTES = MAX_SOURCE_BYTES + MAX_FILES * 1024 + 1024 * 1024
ZIP_NAMES = {
    "source": "canto-product-" + VERSION + "-source.zip",
    "web": "canto-web-" + VERSION + ".zip",
    "chrome-extension": "canto-chrome-extension-" + VERSION + ".zip",
}
ASSET_NAMES = frozenset((*ZIP_NAMES.values(), "release-manifest.json", "SHA256SUMS", "RELEASE-NOTES.md"))
STATUS = {"native": {target: "not_built" for target in ("windows", "macos", "android", "ios")},
          "product_acceptance": "not_evaluated"}
EVIDENCE_LIMIT = ("Quoted tracked code-build-only summary; not executed by this release builder, "
                  "not evidence of release CI, native compilation, real audio/model runtime, or product acceptance.")
FORBIDDEN_DIRS = {
    ".git", ".venv", ".runtime", ".data", "runtime", "data", "keys", "models", "corpora",
    "evaluation-data", "evaluation-inputs", ".wheelhouse", "node_modules", "__pycache__",
    "dist", "build", "bin", "obj", ".gradle", ".build", ".swiftpm", ".worktrees",
    ".publication", "vfs", ".vfs", "logs", "reviews", ".idea", ".vscode", "xcuserdata",
    ".pytest_cache", ".mypy_cache",
}
PRIVATE_NAMES = {
    "local-models.json", "model-assets.json", "model-approval.json", "evaluation-reference.json",
    "evaluation-results.json", "python-artifacts.control.json", "python-artifacts.inference.json",
    "local.properties", "local.settings.json", "appsettings.development.json", ".npmrc", ".pypirc",
    ".netrc", ".git-credentials", "credentials.json", "secrets.json", "id_rsa", "id_ed25519",
}
FORBIDDEN_SUFFIXES = {
    ".key", ".pem", ".p12", ".pfx", ".jks", ".keystore", ".kdbx", ".sqlite", ".sqlite3", ".db",
    ".gguf", ".onnx", ".safetensors", ".pt", ".pth", ".bin", ".ckpt", ".h5", ".tflite", ".pyc",
    ".zip", ".whl", ".tar", ".gz", ".7z", ".exe", ".dll", ".so", ".dylib", ".apk", ".ipa",
    ".dmg", ".log", ".xcuserstate",
}
OID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
RESERVED = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", re.I)
ZIP_DATE = (1980, 1, 1, 0, 0, 0)
ZIP_MODE = (stat.S_IFREG | 0o644) << 16


class ReleaseError(ValueError):
    """Fixed diagnostics omit process output, secrets and host paths."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def canonical(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def _json(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ReleaseError("duplicate_json_key")
            result[key] = value
        return result
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=unique,
                          parse_constant=lambda value: (_ for _ in ()).throw(ReleaseError("invalid_json")))
    except (UnicodeError, ValueError, TypeError) as error:
        if isinstance(error, ReleaseError):
            raise
        raise ReleaseError("invalid_json") from None


def _safe_path(name):
    if (type(name) is not str or not name or len(name.encode("utf-8")) > 512
            or unicodedata.normalize("NFC", name) != name
            or any(unicodedata.category(c).startswith("C") for c in name)
            or any(c in name for c in "\\:<>\"|?*")
            or any(part in {"", ".", ".."} or part.endswith((".", " ")) or RESERVED.fullmatch(part)
                   for part in name.split("/"))):
        raise ReleaseError("unsafe_path")
    return name


def _public_path(name, *, source=False):
    _safe_path(name)
    parts = name.lower().split("/")
    basename = parts[-1]
    if (any(part in FORBIDDEN_DIRS for part in parts[:-1])
            or basename in PRIVATE_NAMES
            or (basename.startswith(".env") and basename != ".env.example")
            or Path(basename).suffix in FORBIDDEN_SUFFIXES
            or re.search(r"\.(?:db|sqlite|sqlite3)-(?:wal|shm|journal)$", basename)
            or (source and parts[0] == "artifacts" and name not in {
                SUMMARY_PATH, "artifacts/dependency-inventory.json"})):
        raise ReleaseError("private_path")


def _validate_paths(names):
    seen = set()
    for name in names:
        _safe_path(name)
        folded = name.casefold()
        if folded in seen:
            raise ReleaseError("duplicate_path")
        seen.add(folded)
    if any("/".join(name.split("/")[:i]).casefold() in seen
           for name in names for i in range(1, len(name.split("/")))):
        raise ReleaseError("path_type_conflict")


def _validate_files(files, *, source=False):
    if not files or len(files) > MAX_FILES:
        raise ReleaseError("file_count_limit")
    _validate_paths(files)
    if any(type(data) is not bytes for data in files.values()):
        raise ReleaseError("invalid_file_bytes")
    if sum(map(len, files.values())) > MAX_SOURCE_BYTES:
        raise ReleaseError("size_limit")
    for name in files:
        _public_path(name, source=source)
    if "RELEASE-INFO.json" in files:
        raise ReleaseError("reserved_release_info")


def _is_link(metadata):
    return (stat.S_ISLNK(metadata.st_mode)
            or bool(getattr(metadata, "st_file_attributes", 0) & 0x400))


def _directory(path, *, create=False):
    path = Path(os.path.abspath(path))
    for item in (*reversed(path.parents), path):
        if not item.exists() and not item.is_symlink():
            if create:
                item.mkdir()
            else:
                raise ReleaseError("missing_directory")
        metadata = item.lstat()
        if _is_link(metadata) or not stat.S_ISDIR(metadata.st_mode):
            raise ReleaseError("unsafe_directory")
    return path


def _read_regular(path, limit=MAX_ASSET_BYTES):
    try:
        metadata = path.lstat()
        if (_is_link(metadata) or not stat.S_ISREG(metadata.st_mode)
                or metadata.st_nlink != 1 or metadata.st_size > limit):
            raise ReleaseError("unsafe_file")
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) != metadata.st_size:
            raise ReleaseError("file_changed_or_oversized")
        return data
    except OSError:
        raise ReleaseError("unreadable_file") from None


def _git(root, *arguments):
    environment = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ATTR_NOSYSTEM": "1"}
    try:
        result = subprocess.run(["git", "-C", str(root), "-c", "core.attributesFile=",
                                 "-c", "core.autocrlf=false", "-c", "core.eol=lf", *arguments],
                                capture_output=True, env=environment, timeout=120, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise ReleaseError("git_read_failed") from None
    if result.returncode:
        raise ReleaseError("git_read_failed")
    return result.stdout


def _resolve_commit(root, ref):
    if (type(ref) is not str or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./-]*", ref)
            or ".." in ref or ref.endswith("/")):
        raise ReleaseError("invalid_ref")
    commit = _git(root, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode("ascii").strip()
    if not OID.fullmatch(commit):
        raise ReleaseError("invalid_commit")
    symbolic = _git(root, "rev-parse", "--symbolic-full-name", "--verify", "--end-of-options", ref).decode("utf-8").strip()
    tag = symbolic[len("refs/tags/"):] if symbolic.startswith("refs/tags/") else None
    if tag is not None and tag != TAG:
        raise ReleaseError("tag_version_mismatch")
    return commit, tag


def _tree(root, commit):
    files = {}
    total = 0
    for row in _git(root, "ls-tree", "-r", "-l", "-z", "--full-tree", commit).split(b"\0"):
        if not row:
            continue
        try:
            header, encoded = row.split(b"\t", 1)
            mode, kind, oid, size = header.split()
            name = encoded.decode("utf-8")
        except (ValueError, UnicodeError):
            raise ReleaseError("invalid_git_tree") from None
        if mode not in {b"100644", b"100755"} or kind != b"blob":
            raise ReleaseError("unsafe_git_type")
        try:
            size = int(size)
        except ValueError:
            raise ReleaseError("invalid_git_tree") from None
        _public_path(name, source=True)
        if name in files or not OID.fullmatch(oid.decode("ascii")) or size < 0:
            raise ReleaseError("invalid_git_tree")
        files[name] = {"oid": oid.decode("ascii"), "size": size}
        total += size
        if len(files) > MAX_FILES or total > MAX_SOURCE_BYTES:
            raise ReleaseError("source_limit")
    _validate_paths(files)
    if not files:
        raise ReleaseError("empty_git_tree")
    return files


def _extract_snapshot(archive, expected, destination):
    """Extract only regular, digest-checked Git blobs, without tar link handling."""
    if len(archive) > MAX_ASSET_BYTES:
        raise ReleaseError("archive_size_limit")
    files = {}
    directories = set()
    try:
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as tar:
            for member in tar:
                name = member.name.rstrip("/") if member.isdir() else member.name
                _safe_path(name)
                if member.isdir():
                    if name in directories or not any(path.startswith(name + "/") for path in expected):
                        raise ReleaseError("unexpected_archive_directory")
                    directories.add(name)
                    continue
                if not member.isfile() or member.linkname:
                    raise ReleaseError("unsafe_archive_type")
                if name not in expected or name in files or member.size > MAX_SOURCE_BYTES:
                    raise ReleaseError("archive_tree_mismatch")
                stream = tar.extractfile(member)
                if stream is None:
                    raise ReleaseError("missing_archive_file")
                data = stream.read(MAX_SOURCE_BYTES + 1)
                oid = expected[name]["oid"]
                hasher = hashlib.sha1 if len(oid) == 40 else hashlib.sha256
                if len(data) != member.size:
                    raise ReleaseError("archive_blob_mismatch")
                # Git archive honors tracked eol=crlf; restore only bytes proven by the blob OID.
                candidates = (data, data.replace(b"\r\n", b"\n"))
                data = next((candidate for candidate in candidates
                             if len(candidate) == expected[name]["size"]
                             and hasher(b"blob " + str(len(candidate)).encode("ascii")
                                        + b"\0" + candidate).hexdigest() == oid), None)
                if data is None:
                    raise ReleaseError("archive_blob_mismatch")
                files[name] = data
                if len(files) + len(directories) > MAX_FILES * 2:
                    raise ReleaseError("file_count_limit")
    except (tarfile.TarError, OSError):
        raise ReleaseError("invalid_git_archive") from None
    if set(files) != set(expected):
        raise ReleaseError("archive_tree_mismatch")
    _validate_files(files, source=True)
    for name, data in files.items():
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(data)
    return files


def _collect_build(directory):
    directory = _directory(directory)
    files = {}
    for parent, directories, names in os.walk(directory, followlinks=False):
        for name in directories:
            _directory(Path(parent) / name)
        for name in names:
            path = Path(parent) / name
            relative = path.relative_to(directory).as_posix()
            _public_path(relative)
            files[relative] = _read_regular(path, MAX_SOURCE_BYTES)
    _validate_files(files)
    return files


def _source_metadata(source, tag):
    _validate_files(source, source=True)
    if "package.json" not in source:
        raise ReleaseError("missing_package")
    package = _json(source["package.json"])
    if not isinstance(package, dict) or package.get("name") != PRODUCT or package.get("version") != VERSION:
        raise ReleaseError("package_version_mismatch")
    if tag is not None and tag != TAG:
        raise ReleaseError("tag_version_mismatch")
    if not source.get(NOTES_PATH, b"").strip():
        raise ReleaseError("missing_release_notes")
    if SUMMARY_PATH not in source:
        raise ReleaseError("missing_tracked_test_summary")
    summary = _json(source[SUMMARY_PATH])
    if not isinstance(summary, dict):
        raise ReleaseError("invalid_test_summary")
    return {"kind": "quoted_tracked_summary", "path": SUMMARY_PATH,
            "sha256": digest(source[SUMMARY_PATH]), "summary": summary, "evidence_limit": EVIDENCE_LIMIT}


def _validate_builds(web, extension):
    for files in (web, extension):
        _validate_files(files)
    if "index.html" not in web or not web["index.html"].strip():
        raise ReleaseError("missing_web_build")
    if "manifest.json" not in extension:
        raise ReleaseError("missing_extension_manifest")
    manifest = _json(extension["manifest.json"])
    if (not isinstance(manifest, dict) or manifest.get("manifest_version") != 3
            or manifest.get("version") != VERSION):
        raise ReleaseError("extension_version_mismatch")
    background = manifest.get("background", {})
    side_panel = manifest.get("side_panel", {})
    if not isinstance(background, dict) or not isinstance(side_panel, dict):
        raise ReleaseError("invalid_extension_manifest")
    for name in (background.get("service_worker"), side_panel.get("default_path")):
        if not isinstance(name, str) or name not in extension:
            raise ReleaseError("missing_extension_entry")
        _safe_path(name)


def _zip(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED, allowZip64=False) as archive:
        for name, data in sorted(files.items()):
            entry = zipfile.ZipInfo(name, date_time=ZIP_DATE)
            entry.create_system = 3
            entry.external_attr = ZIP_MODE
            entry.compress_type = zipfile.ZIP_STORED
            archive.writestr(entry, data)
    return buffer.getvalue()


def _package_assets(source, web, extension, commit, tag=None):
    """Pure packaging helper for synthetic fixtures and real immutable snapshots."""
    if not isinstance(commit, str) or not OID.fullmatch(commit):
        raise ReleaseError("invalid_commit")
    evidence = _source_metadata(source, tag)
    _validate_builds(web, extension)
    common = {"schema_version": 1, "product": PRODUCT, "version": VERSION,
              "source_commit": commit, "tag": TAG, "status": STATUS}
    assets = {"RELEASE-NOTES.md": source[NOTES_PATH]}
    records = []
    for kind, files in (("source", source), ("web", web), ("chrome-extension", extension)):
        info = {**common, "package": kind}
        if kind == "chrome-extension":
            info["distribution"] = "unpacked-extension-not-signed-crx"
        packaged = {**files, "RELEASE-INFO.json": canonical(info)}
        name = ZIP_NAMES[kind]
        assets[name] = _zip(packaged)
        records.append({"name": name, "kind": kind, "bytes": len(assets[name]), "sha256": digest(assets[name]),
                        "entries": len(packaged), "members": [
                            {"path": path, "bytes": len(data), "sha256": digest(data)}
                            for path, data in sorted(packaged.items())]})
    records.append({"name": "RELEASE-NOTES.md", "kind": "release-notes", "bytes": len(assets["RELEASE-NOTES.md"]),
                    "sha256": digest(assets["RELEASE-NOTES.md"]), "entries": 0, "members": []})
    manifest = {**common, "build": {"command": ["node", "tooling/build.mjs"],
                "scope": "static-web-and-chrome-extension-only", "dependency_installation": "not_performed"},
                "test_evidence": evidence, "artifacts": records}
    assets["release-manifest.json"] = canonical(manifest)
    assets["SHA256SUMS"] = "".join(digest(data) + "  " + name + "\n"
                                    for name, data in sorted(assets.items())).encode("ascii")
    return assets


def _check_output(output):
    names = set()
    for path in output.iterdir():
        if path.name not in ASSET_NAMES:
            raise ReleaseError("unexpected_output_file")
        _read_regular(path)
        names.add(path.name)
    return names


def _publish_assets(output, assets):
    output = _directory(output, create=True)
    _check_output(output)
    for name, data in assets.items():
        target = output / name
        if (target.exists() or target.is_symlink()) and _read_regular(target) != data:
            raise ReleaseError("existing_asset_differs")
    for name, data in sorted(assets.items()):
        target = output / name
        if target.exists():
            continue
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=output, prefix=".release-write-", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                # Atomic creation without replacing an existing file, including a racing writer.
                os.link(temporary, target)
            except FileExistsError:
                if _read_regular(target) != data:
                    raise ReleaseError("existing_asset_differs") from None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    return verify_release(output)


def build_release(root, ref, output, node):
    """Build six assets from ref; writes only output and an owned temporary snapshot."""
    root = _directory(root)
    commit, tag = _resolve_commit(root, ref)
    tree = _tree(root, commit)
    archive = _git(root, "archive", "--format=tar", commit)
    with tempfile.TemporaryDirectory(prefix=".release-snapshot-", dir=root) as temporary:
        snapshot = Path(temporary)
        source = _extract_snapshot(archive, tree, snapshot)
        _source_metadata(source, tag)
        if "tooling/build.mjs" not in source:
            raise ReleaseError("missing_build_script")
        if source.get("tooling/build_release.py") != _read_regular(Path(__file__)):
            raise ReleaseError("builder_snapshot_mismatch")
        try:
            result = subprocess.run([os.fspath(node), "tooling/build.mjs"], cwd=snapshot,
                                    capture_output=True, timeout=120, check=False)
        except (OSError, subprocess.TimeoutExpired):
            raise ReleaseError("node_build_failed") from None
        if result.returncode:
            raise ReleaseError("node_build_failed")
        if any(_read_regular(snapshot / name) != data for name, data in source.items()):
            raise ReleaseError("build_modified_source")
        assets = _package_assets(source, _collect_build(snapshot / "apps/web/dist"),
                                 _collect_build(snapshot / "apps/chrome-extension/dist"), commit, tag)
    return _publish_assets(output, assets)


def _read_zip(data):
    files = {}
    total = 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if not entries or len(entries) > MAX_FILES + 1 or archive.comment:
                raise ReleaseError("invalid_zip_inventory")
            names = [entry.filename for entry in entries]
            _validate_paths(names)
            if names != sorted(names):
                raise ReleaseError("unsorted_zip")
            for entry in entries:
                _public_path(entry.filename)
                if (entry.is_dir() or entry.create_system != 3 or entry.external_attr != ZIP_MODE
                        or entry.date_time != ZIP_DATE or entry.compress_type != zipfile.ZIP_STORED
                        or entry.flag_bits & ~0x800 or entry.extra or entry.comment
                        or entry.file_size > MAX_SOURCE_BYTES):
                    raise ReleaseError("unsafe_zip_member")
                total += entry.file_size
                if total > MAX_SOURCE_BYTES + 4096:
                    raise ReleaseError("zip_size_limit")
                files[entry.filename] = archive.read(entry)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, RuntimeError, OSError):
        raise ReleaseError("invalid_zip") from None
    return files


def verify_release(output):
    """Verify offline integrity and structure; this does not authenticate a Git signature."""
    output = _directory(output)
    if _check_output(output) != ASSET_NAMES:
        raise ReleaseError("missing_release_asset")
    assets = {name: _read_regular(output / name) for name in ASSET_NAMES}
    manifest = _json(assets["release-manifest.json"])
    if (not isinstance(manifest, dict) or "source_commit" not in manifest or "tag" not in manifest):
        raise ReleaseError("invalid_release_manifest")
    packages = {}
    for kind, name in ZIP_NAMES.items():
        members = _read_zip(assets[name])
        if "RELEASE-INFO.json" not in members:
            raise ReleaseError("missing_release_info")
        members.pop("RELEASE-INFO.json")
        packages[kind] = members
    expected = _package_assets(packages["source"], packages["web"], packages["chrome-extension"],
                               manifest["source_commit"], manifest["tag"])
    for name, data in expected.items():
        if assets[name] != data:
            raise ReleaseError("checksum_mismatch" if name == "SHA256SUMS" else "release_asset_mismatch")
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--node", default="node")
    parser.add_argument("--verify", action="store_true")
    arguments = parser.parse_args(argv)
    try:
        manifest = (verify_release(arguments.output) if arguments.verify else
                    build_release(Path(__file__).resolve().parents[1], arguments.ref, arguments.output, arguments.node))
    except (ReleaseError, OSError) as error:
        parser.exit(1, "release failed: " + (error.code if isinstance(error, ReleaseError) else "filesystem_error") + "\n")
    print(json.dumps({"verified": True, "version": VERSION, "source_commit": manifest["source_commit"],
                      "tag": manifest["tag"], "assets": sorted(ASSET_NAMES), "status": manifest["status"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
