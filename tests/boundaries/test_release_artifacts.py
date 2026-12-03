"""Twelve offline artifact boundaries on temporary synthetic sources, not runtime proof."""
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import stat
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

MODULE = Path(__file__).resolve().parents[2] / "tooling" / "build_release.py"
spec = importlib.util.spec_from_file_location("release_artifacts_fixture", MODULE)
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)
COMMIT = "a" * 40


class ReleaseArtifactTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.summary = {"phase": "code-build-only", "passed": True, "native_compilation_verified": False,
                        "executed_test_assertions": 17, "evidence_limit": "Synthetic fixture, not runtime evidence."}
        self.source = {
            "package.json": release.canonical({"name": "canto-product", "version": "0.36.1"}),
            "README.md": "# 粤语\n".encode("utf-8"),
            "README.en.md": b"# English source\n",
            ".env.example": b"API_KEY=\n",
            ".github/workflows/release.yml": b"name: fixture\n",
            release.NOTES_PATH: b"# v0.36.1\n\nStatic synthetic packaging fixture.\n",
            release.SUMMARY_PATH: release.canonical(self.summary),
            "docs/media/shot.png": b"\x89PNG\r\nfixture",
            "docs/media/demo.mp4": b"public-media-fixture",
            "tooling/build.mjs": b"// synthetic static build fixture\n",
            "tooling/build_release.py": MODULE.read_bytes(),
            "tooling/check.ps1": b"# canonical blob\nexit 0\n",
        }
        self.web = {"index.html": b"<!doctype html><title>Fixture</title>\n",
                    "shared/protocol.mjs": b"export const fixture = true;\n"}
        self.extension = {
            "manifest.json": release.canonical({"manifest_version": 3, "version": "0.36.1",
                "background": {"service_worker": "service-worker.mjs", "type": "module"},
                "side_panel": {"default_path": "sidepanel.html"}}),
            "service-worker.mjs": b"// fixture only\n", "sidepanel.html": b"<title>Fixture</title>\n",
            "shared/protocol.mjs": self.web["shared/protocol.mjs"],
        }

    def assets(self, source=None, web=None, extension=None, tag=None):
        return release._package_assets(self.source if source is None else source,
            self.web if web is None else web, self.extension if extension is None else extension, COMMIT, tag)

    def install(self, assets=None, directory="release"):
        output = self.root / directory
        output.mkdir()
        for name, data in (self.assets() if assets is None else assets).items():
            (output / name).write_bytes(data)
        return output

    def assert_error(self, code, action):
        with self.assertRaises(release.ReleaseError) as caught:
            action()
        self.assertEqual(caught.exception.code, code)

    def tree(self, files):
        return {name: {"size": len(data), "oid": hashlib.sha1(
            b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()}
            for name, data in files.items()}

    def archive(self, files):
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode="w") as archive:
            for name, data in files.items():
                entry = tarfile.TarInfo(name)
                entry.size = len(data)
                entry.mode = 0o644
                archive.addfile(entry, io.BytesIO(data))
        return stream.getvalue()

    def resums(self, output):
        data = "".join(release.digest((output / name).read_bytes()) + "  " + name + "\n"
                       for name in sorted(release.ASSET_NAMES - {"SHA256SUMS"}))
        (output / "SHA256SUMS").write_bytes(data.encode("ascii"))

    def test_deterministic_full_source_and_root_layout(self):
        first = self.assets()
        second = self.assets(source=dict(reversed(list(self.source.items()))),
                             web=dict(reversed(list(self.web.items()))),
                             extension=dict(reversed(list(self.extension.items()))))
        self.assertEqual(first, second)
        self.assertEqual(set(first), release.ASSET_NAMES)
        for kind, expected in (("source", self.source), ("web", self.web), ("chrome-extension", self.extension)):
            with zipfile.ZipFile(io.BytesIO(first[release.ZIP_NAMES[kind]])) as archive:
                self.assertEqual(archive.namelist(), sorted((*expected, "RELEASE-INFO.json")))
                for entry in archive.infolist():
                    self.assertEqual(entry.date_time, (1980, 1, 1, 0, 0, 0))
                    self.assertEqual(entry.external_attr, (stat.S_IFREG | 0o644) << 16)
                    self.assertEqual(entry.create_system, 3)
                    self.assertEqual(entry.compress_type, zipfile.ZIP_STORED)
                    self.assertFalse(entry.extra or entry.comment)
                for name, data in expected.items():
                    self.assertEqual(archive.read(name), data)
                self.assertNotIn(str(self.root).encode(), archive.read("RELEASE-INFO.json"))
        self.assertEqual(first["RELEASE-NOTES.md"], self.source[release.NOTES_PATH])

    def test_manifest_records_every_member_and_quotes_prior_evidence(self):
        assets = self.assets()
        output = self.install(assets)
        manifest = release.verify_release(output)
        self.assertEqual(manifest["version"], "0.36.1")
        self.assertEqual(manifest["tag"], "v0.36.1")
        self.assertEqual(manifest["source_commit"], COMMIT)
        self.assertEqual(manifest["test_evidence"]["summary"], self.summary)
        self.assertEqual(manifest["test_evidence"]["kind"], "quoted_tracked_summary")
        self.assertIn("not executed", manifest["test_evidence"]["evidence_limit"])
        self.assertEqual(manifest["status"]["product_acceptance"], "not_evaluated")
        self.assertEqual(set(manifest["status"]["native"].values()), {"not_built"})
        for record in manifest["artifacts"]:
            payload = assets[record["name"]]
            self.assertEqual(record["sha256"], release.digest(payload))
            self.assertEqual(record["bytes"], len(payload))
            self.assertEqual(record["entries"], len(record["members"]))
            if record["kind"] != "release-notes":
                with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                    self.assertEqual(record["entries"], len(archive.infolist()))
                    for member in record["members"]:
                        data = archive.read(member["path"])
                        self.assertEqual(member["sha256"], release.digest(data))
                        self.assertEqual(member["bytes"], len(data))
        sums = dict(line.split("  ", 1)[::-1] for line in assets["SHA256SUMS"].decode().splitlines())
        self.assertEqual(set(sums), release.ASSET_NAMES - {"SHA256SUMS"})
        self.assertTrue(all(sums[name] == release.digest(assets[name]) for name in sums))

    def test_build_uses_pinned_archive_and_ignores_dirty_untracked_files(self):
        (self.root / "package.json").write_text("dirty unrelated version", encoding="utf-8")
        (self.root / "untracked.txt").write_text("not released", encoding="utf-8")
        expected = self.tree(self.source)
        tree_bytes = b"".join(b"100644 blob " + row["oid"].encode() + b" " + str(row["size"]).encode()
                              + b"\t" + name.encode() + b"\0" for name, row in expected.items())
        calls = []
        def git(root, *arguments):
            calls.append(arguments)
            if arguments[0] == "rev-parse":
                return (COMMIT + "\n").encode() if "--symbolic-full-name" not in arguments else b"refs/heads/main\n"
            if arguments[0] == "ls-tree":
                self.assertEqual(arguments[-1], COMMIT)
                return tree_bytes
            self.assertEqual(arguments, ("archive", "--format=tar", COMMIT))
            crlf_archive = {**self.source, "tooling/check.ps1": self.source["tooling/check.ps1"].replace(b"\n", b"\r\n")}
            return self.archive(crlf_archive)
        def node(arguments, **options):
            self.assertEqual(arguments, ["fixture-node", "tooling/build.mjs"])
            snapshot = options["cwd"]
            self.assertNotEqual(snapshot, self.root)
            self.assertFalse((snapshot / "untracked.txt").exists())
            self.assertEqual((snapshot / "package.json").read_bytes(), self.source["package.json"])
            self.assertEqual((snapshot / "tooling/check.ps1").read_bytes(), self.source["tooling/check.ps1"])
            for app, files in (("web", self.web), ("chrome-extension", self.extension)):
                for name, data in files.items():
                    path = snapshot / "apps" / app / "dist" / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(data)
            return SimpleNamespace(returncode=0)
        with patch.object(release, "_git", side_effect=git), patch.object(release.subprocess, "run", side_effect=node) as spawned:
            manifest = release.build_release(self.root, "HEAD", self.root / "built", "fixture-node")
        self.assertEqual(spawned.call_count, 1)
        self.assertEqual(manifest["source_commit"], COMMIT)
        self.assertEqual(len(calls), 4)
        self.assertFalse(list(self.root.glob(".release-snapshot-*")))
        with zipfile.ZipFile(self.root / "built" / release.ZIP_NAMES["source"]) as archive:
            self.assertNotIn("untracked.txt", archive.namelist())
            self.assertEqual(archive.read("package.json"), self.source["package.json"])

    def test_git_and_tar_links_submodules_devices_are_refused(self):
        for mode, kind, size in (("120000", "blob", "4"), ("160000", "commit", "-")):
            with self.subTest(mode=mode), patch.object(release, "_git", return_value=(
                    mode + " " + kind + " " + COMMIT + " " + size + "\tlinked\0").encode()):
                self.assert_error("unsafe_git_type", lambda: release._tree(self.root, COMMIT))
        expected = self.tree({"linked": b"test"})
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.CHRTYPE, tarfile.FIFOTYPE):
            with self.subTest(tar_type=kind):
                buffer = io.BytesIO()
                with tarfile.open(fileobj=buffer, mode="w") as archive:
                    member = tarfile.TarInfo("linked")
                    member.type = kind
                    member.linkname = "../outside"
                    archive.addfile(member)
                self.assert_error("unsafe_archive_type", lambda: release._extract_snapshot(buffer.getvalue(), expected, self.root))
        self.assertFalse((self.root / "linked").exists())
        self.assertTrue(release._is_link(SimpleNamespace(st_mode=stat.S_IFLNK)))
        self.assertTrue(release._is_link(SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400)))

    def test_traversal_ambiguous_names_and_file_directory_conflicts(self):
        for name in ("../outside", "/absolute", "C:/host", "a\\b", "a//b", "./file", "a/../b", "a/COM1.txt",
                     "a/trailing.", "a/trailing ", "a/control\x00", "a/e\u0301.txt", "a/colon:stream"):
            with self.subTest(name=repr(name)):
                self.assert_error("unsafe_path", lambda: self.assets(source={**self.source, name: b"fixture"}))
        self.assert_error("duplicate_path", lambda: self.assets(source={**self.source, "readme.md": b"collision"}))
        self.assert_error("path_type_conflict", lambda: self.assets(source={**self.source, "docs": b"file"}))
        self.assert_error("unsafe_path", lambda: release._extract_snapshot(
            self.archive({"../outside": b"no"}), self.tree({"../outside": b"no"}), self.root))
        self.assertFalse((self.root.parent / "outside").exists())

    def test_private_runtime_model_database_types_and_size_budget(self):
        forbidden = (".env", "services/api/.ENV.production", "keys/public.txt", "models/config.json",
                     ".runtime/state.json", "services/data/users.json", "docs/cert.PEM", "users.db-wal",
                     "state.sqlite3", "weights.safetensors", "weights.ckpt", "runtime/model.gguf",
                     "node_modules/pkg/index.js", "docs/credentials.json", "apps/android/local.properties",
                     "services/api/python-artifacts.control.json", "apps/web/dist/index.html", "tool.exe",
                     "artifacts/private.json", "tests/corpora/recording.json")
        for name in forbidden:
            with self.subTest(name=name):
                self.assert_error("private_path", lambda: self.assets(source={**self.source, name: b"private fixture"}))
        with patch.object(release, "MAX_SOURCE_BYTES", sum(map(len, self.source.values())) - 1):
            self.assert_error("size_limit", self.assets)
        self.assertIn(".env.example", self.source)

    def test_product_extension_tag_and_commit_versions_must_agree(self):
        wrong = {**self.source, "package.json": release.canonical({"name": "canto-product", "version": "0.35.0"})}
        self.assert_error("package_version_mismatch", lambda: self.assets(source=wrong))
        self.assert_error("tag_version_mismatch", lambda: self.assets(tag="v0.35.0"))
        self.assert_error("invalid_commit", lambda: release._package_assets(self.source, self.web, self.extension, "HEAD"))
        extension = {**self.extension, "manifest.json": self.extension["manifest.json"].replace(b"0.36.1", b"0.11.0")}
        self.assert_error("extension_version_mismatch", lambda: self.assets(extension=extension))
        with patch.object(release, "_git", side_effect=[(COMMIT + "\n").encode(), b"refs/tags/v0.35.0\n"]):
            self.assert_error("tag_version_mismatch", lambda: release._resolve_commit(self.root, "v0.35.0"))
        with patch.object(release, "_git", side_effect=[(COMMIT + "\n").encode(), b"refs/tags/v0.36.1\n"]):
            self.assertEqual(release._resolve_commit(self.root, "v0.36.1"), (COMMIT, "v0.36.1"))
        with patch.object(release, "_git", side_effect=AssertionError("Invalid refs must not reach Git")):
            for ref in ("--upload-pack=bad", "HEAD^{tree}", "main..other", "bad\nref"):
                self.assert_error("invalid_ref", lambda: release._resolve_commit(self.root, ref))

    def test_missing_notes_summary_static_builds_and_extension_entries_fail(self):
        for name, code in ((release.NOTES_PATH, "missing_release_notes"),
                           (release.SUMMARY_PATH, "missing_tracked_test_summary"), ("package.json", "missing_package")):
            source = {key: value for key, value in self.source.items() if key != name}
            self.assert_error(code, lambda: self.assets(source=source))
        self.assert_error("invalid_json", lambda: self.assets(source={**self.source, release.SUMMARY_PATH: b"{"}))
        self.assert_error("missing_web_build", lambda: self.assets(web={"app.mjs": b"// no HTML"}))
        self.assert_error("missing_extension_manifest", lambda: self.assets(extension={"sidepanel.html": b"fixture"}))
        self.assert_error("missing_extension_entry", lambda: self.assets(extension={
            key: value for key, value in self.extension.items() if key != "service-worker.mjs"}))
        self.assert_error("missing_directory", lambda: release._collect_build(self.root / "absent-dist"))
        with patch.object(release, "_resolve_commit", return_value=(COMMIT, None)), \
                patch.object(release, "_tree", return_value=self.tree(self.source)), \
                patch.object(release, "_git", return_value=self.archive(self.source)), \
                patch.object(release.subprocess, "run", return_value=SimpleNamespace(returncode=1)):
            self.assert_error("node_build_failed", lambda: release.build_release(self.root, "HEAD", self.root / "unused", "fixture-node"))
        self.assertFalse((self.root / "unused").exists())
        mismatched = {**self.source, "tooling/build_release.py": b"# different archived builder\n"}
        with patch.object(release, "_resolve_commit", return_value=(COMMIT, None)), \
                patch.object(release, "_tree", return_value=self.tree(mismatched)), \
                patch.object(release, "_git", return_value=self.archive(mismatched)), \
                patch.object(release.subprocess, "run", side_effect=AssertionError("No build with mismatched builder")):
            self.assert_error("builder_snapshot_mismatch", lambda: release.build_release(
                self.root, "HEAD", self.root / "unused", "fixture-node"))

    def test_tampered_members_missing_info_and_link_metadata_are_rejected(self):
        for change in ("bytes", "missing-member", "missing-info", "symlink", "date"):
            with self.subTest(change=change):
                assets = self.assets()
                name = release.ZIP_NAMES["web"]
                members = release._read_zip(assets[name])
                if change == "bytes":
                    members["index.html"] += b"tampered"
                elif change == "missing-member":
                    members.pop("shared/protocol.mjs")
                elif change == "missing-info":
                    members.pop("RELEASE-INFO.json")
                payload = release._zip(members)
                if change in {"symlink", "date"}:
                    buffer = io.BytesIO()
                    with zipfile.ZipFile(io.BytesIO(payload)) as old, zipfile.ZipFile(buffer, "w") as new:
                        for entry in old.infolist():
                            if entry.filename == "index.html":
                                if change == "symlink":
                                    entry.external_attr = (stat.S_IFLNK | 0o777) << 16
                                else:
                                    entry.date_time = (2020, 1, 1, 0, 0, 0)
                            new.writestr(entry, old.read(entry))
                    payload = buffer.getvalue()
                output = self.install({**assets, name: payload}, "tamper-" + change)
                self.resums(output)
                code = ("missing_release_info" if change == "missing-info" else
                        "unsafe_zip_member" if change in {"symlink", "date"} else "release_asset_mismatch")
                self.assert_error(code, lambda: release.verify_release(output))

    def test_manifest_hash_counts_status_identity_and_json_are_strict(self):
        for change in ("count", "member-hash", "asset-size", "status", "commit", "version", "tag", "extra"):
            with self.subTest(change=change):
                assets = self.assets()
                manifest = release._json(assets["release-manifest.json"])
                if change == "count":
                    manifest["artifacts"][0]["entries"] += 1
                elif change == "member-hash":
                    manifest["artifacts"][0]["members"][0]["sha256"] = "0" * 64
                elif change == "asset-size":
                    manifest["artifacts"][0]["bytes"] += 1
                elif change == "status":
                    manifest["status"]["native"]["windows"] = "built"
                elif change == "commit":
                    manifest["source_commit"] = "b" * 40
                elif change == "extra":
                    manifest["unexpected"] = True
                else:
                    manifest[change] = "v0.35.0" if change == "tag" else "0.35.0"
                output = self.install({**assets, "release-manifest.json": release.canonical(manifest)}, "manifest-" + change)
                self.resums(output)
                self.assert_error("tag_version_mismatch" if change == "tag" else "release_asset_mismatch",
                                  lambda: release.verify_release(output))
        output = self.install(directory="duplicate-json")
        (output / "release-manifest.json").write_bytes(b'{"source_commit":"a","source_commit":"b"}')
        self.assert_error("duplicate_json_key", lambda: release.verify_release(output))

    def test_checksum_lines_exact_names_notes_and_complete_asset_set(self):
        assets = self.assets()
        sums = assets["SHA256SUMS"]
        for index, bad in enumerate((sums[:-1], sums + sums.splitlines(keepends=True)[0],
                                     sums.replace(b"RELEASE-NOTES.md", b"notes.md"), b"0" * 64 + sums[64:])):
            output = self.install({**assets, "SHA256SUMS": bad}, "sums-" + str(index))
            self.assert_error("checksum_mismatch", lambda: release.verify_release(output))
        output = self.install(directory="notes-tamper")
        (output / "RELEASE-NOTES.md").write_bytes(b"fabricated notes")
        self.resums(output)
        self.assert_error("release_asset_mismatch", lambda: release.verify_release(output))
        output = self.install(directory="missing-asset")
        (output / "RELEASE-NOTES.md").unlink()
        self.assert_error("missing_release_asset", lambda: release.verify_release(output))
        output = self.install(directory="renamed-asset")
        (output / release.ZIP_NAMES["web"]).rename(output / "other.zip")
        self.assert_error("unexpected_output_file", lambda: release.verify_release(output))

    def test_atomic_output_idempotence_existing_conflicts_and_hardlinks(self):
        assets = self.assets()
        output = self.root / "atomic"
        first = release._publish_assets(output, assets)
        before = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in output.iterdir()}
        self.assertEqual(release._publish_assets(output, assets), first)
        self.assertEqual(before, {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in output.iterdir()})
        (output / "RELEASE-NOTES.md").write_bytes(b"existing differing notes")
        self.assert_error("existing_asset_differs", lambda: release._publish_assets(output, assets))
        self.assertEqual((output / "RELEASE-NOTES.md").read_bytes(), b"existing differing notes")
        unsafe = self.root / "hardlinked"
        unsafe.mkdir()
        outside = self.root / "original-note.txt"
        outside.write_bytes(assets["RELEASE-NOTES.md"])
        os.link(outside, unsafe / "RELEASE-NOTES.md")
        self.assert_error("unsafe_file", lambda: release._publish_assets(unsafe, assets))
        regular = self.root / "not-a-directory"
        regular.write_bytes(b"existing file")
        self.assert_error("unsafe_directory", lambda: release._publish_assets(regular, assets))
        racing = self.root / "racing"
        def raced_link(temporary, target):
            self.assertEqual(Path(temporary).read_bytes(), assets[target.name])
            target.write_bytes(b"racing differing writer")
            raise FileExistsError()
        with patch.object(release.os, "link", side_effect=raced_link):
            self.assert_error("existing_asset_differs", lambda: release._publish_assets(racing, assets))
        self.assertEqual((racing / "RELEASE-NOTES.md").read_bytes(), b"racing differing writer")
        self.assertFalse(list(racing.glob(".release-write-*")))


if __name__ == "__main__":
    unittest.main()
