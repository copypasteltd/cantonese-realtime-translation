"""Publication boundaries on temporary sources/mocked Git; no Git/network execution."""
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[2] / "tooling" / "publish_repository.py"
spec = importlib.util.spec_from_file_location("publication_fixture", MODULE)
publication = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publication)


class RepositoryPublicationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.put("README.md", "# Project\n\n[English](<README.en.md>)\n[Guide](<docs/guide.md>)\n")
        self.put("README.en.md", "# Project\n[中文](<README.md>)\n")
        self.put(".gitignore", ".venv/\n")
        self.put("package.json", '{"name":"fixture","private":true}')
        self.put("docs/guide.md", "# Guide\n[Web](<../apps/web/README.md>)\n")
        self.put("contracts/api.md", "# Contract\n")
        self.put("packages/protocol/src/protocol.mjs", "export const version = 1;\n")
        self.put("tooling/build.mjs", "// static build fixture\n")
        self.put("tooling/check.py", "# static fixture\n")
        for branch, app in publication.APPS.items():
            self.put("apps/" + app + "/README.md", "# " + branch + "\n[Source](<src/entry.txt>)\n[Contract](<../../contracts/api.md>)\n")
            self.put("apps/" + app + "/README.en.md", "# " + branch + " English\n[中文](<README.md>)\n")
            self.put("apps/" + app + "/src/entry.txt", "source\n")
        self.put("services/api/README.md", "# API\n[Code](<app.py>)\n[Guide](<../../docs/guide.md>)\n")
        self.put("services/api/app.py", "# API source\n")
        self.put("tests/web/scope.test.mjs", "// fixture\n")
        self.put("tests/extension/scope.test.mjs", "// fixture\n")
        self.put("tests/api/test_scope.py", "# fixture\n")
        self.put("tests/native/test_windows_scope.py", "# fixture\n")
        self.put("tests/native/test_ios_scope.py", "# fixture\n")
        self.put("config/local-models.example.json", '{"path":"D:/approved-models/example"}')
        self.put("artifacts/code-check/summary.json", '{"passed":true,"service_start_allowed":false}')
        self.put("artifacts/dependency-inventory.json", '{"dependencies":[]}')

    def put(self, relative, content):
        target = self.root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return target

    def plan(self, **options):
        return publication.build_plan(self.root, **options)

    def paths(self, plan, branch="main"):
        return {row["path"] for row in plan["branches"][branch]["files"]}

    def assert_error(self, code, action):
        with self.assertRaises(publication.PublicationError) as caught:
            action()
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def manifest(self, relative, payload, **extra):
        self.put(relative, payload)
        row = {"path": relative, "sha256": publication.digest(payload), "public": True, "contains_personal_data": False}
        row.update(extra)
        self.put(publication.MEDIA_MANIFEST, json.dumps({"schema_version": 1, "files": [row]}))

    def test_plan_is_pure_deterministic_and_hash_bound(self):
        before = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))
        with patch.object(publication.subprocess, "run", side_effect=AssertionError("No Git in plan")):
            first, second = self.plan(), self.plan()
        self.assertEqual(first, second)
        self.assertEqual(before, sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*")))
        row = next(x for x in first["selected"] if x["path"] == "services/api/app.py")
        self.assertEqual(row["sha256"], publication.digest(b"# API source\n"))
        self.assertEqual(len(first["fingerprint"]), 64)
        self.assertEqual(set(first["branches"]), set(publication.BRANCHES))
        self.assertNotIn(str(self.root), json.dumps(first))
        self.put(".publication/local-only.json", "excluded metadata")
        self.assertEqual(publication._fresh_plan(self.root, first)["fingerprint"], first["fingerprint"])

    def test_private_runtime_build_and_artifact_allowlist(self):
        excluded = [".env", "config/local-models.json", "config/private.json", "services/api/settings.local.json",
                    "apps/android/local.properties", "apps/windows/local.settings.json", "docs/cert.PEM",
                    "services/api/users.db", "services/api/users.db-wal", "apps/ios/signing.p12",
                    "apps/web/dist/config.json", "docs/recording.mp4", "docs/release.zip", "services/models/weights.gguf",
                    "tests/corpora/private.txt", "evaluation-inputs/private.json", ".runtime/state.json",
                    ".worktrees/web/README.md", ".publication/plan.json", "vfs/hidden.txt",
                    "artifacts/code-check/source.log", "artifacts/reviews/report.md", "artifacts/packages/release.zip",
                    ".github/workflows/unreviewed.yml", ".github/private.txt"]
        for relative in excluded:
            self.put(relative, "private fixture")
        self.put(".github/workflows/release.yml", "name: Verified release\non: push\n")
        plan = self.plan()
        self.assertTrue(self.paths(plan).isdisjoint(excluded))
        self.assertIn(".github/workflows/release.yml", self.paths(plan, "main"))
        for branch in publication.BRANCHES[1:]:
            self.assertNotIn(".github/workflows/release.yml", self.paths(plan, branch))
        self.assertIn("config/local-models.example.json", self.paths(plan))
        self.assertEqual({p for p in self.paths(plan) if p.startswith("artifacts/")}, publication.EVIDENCE)
        self.assertTrue(plan["exclusion_counts"])
        for i in range(100):
            self.put("artifacts/ignored-" + str(i) + ".txt", "excluded")
        bounded = self.plan()
        self.assertLessEqual(len(bounded["excluded"]), publication.MAX_DIAGNOSTICS)
        self.assertTrue(bounded["diagnostics_truncated"])

    def test_unknown_large_binary_and_private_candidates_fail_closed(self):
        for relative, payload, code in (("docs/mystery.unknown", b"unknown", "unknown_source_candidate"),
                                        ("docs/oversized.txt", b"x" * (8 * 1024 * 1024 + 1), "source_input_budget"),
                                        ("services/api/state.json", b'{"binary":"\x00"}', "unexpected_binary")):
            path = self.put(relative, payload)
            self.assert_error(code, self.plan)
            path.unlink()
        self.put("artifacts/code-check/summary.json", '{"passed":true,"service_start_allowed":true}')
        self.assert_error("public_code_evidence_invalid", self.plan)

    def test_unsafe_paths_and_symlink_junction_boundaries(self):
        for relative in ("../escape.py", "docs/../escape.py", "/tmp/escape", "docs/CON.txt", "docs/trailing. ", "docs/x:y", "docs/x\\y", "docs/\nname"):
            self.assert_error("unsafe_path", lambda value=relative: publication._safe_relative(value))
        class Junction:
            st_mode = 0o40755
            st_file_attributes = 0x400
        self.assertTrue(publication._linked(Junction()))
        link = self.root / "docs" / "linked.txt"
        try:
            link.symlink_to(self.root / "README.md")
        except (OSError, NotImplementedError):
            # Real symlinks require developer mode on some Windows hosts; exercise the reader boundary via mock.
            with patch.object(publication, "_linked", side_effect=lambda info: info.st_size == (self.root / "README.md").stat().st_size):
                self.assert_error("linked_source", self.plan)
        else:
            self.assert_error("linked_source", self.plan)

    def test_secret_scanner_redacts_but_test_account_literals_are_not_secrets(self):
        self.put("tests/web/accounts.test.mjs", 'const account="fixture@example.test"; const token="test-token";')
        self.plan()
        key_marker = b"-----BEGIN " + b"PRIVATE KEY-----"
        cloud_key = b"AK" + b"IA" + b"A" * 16
        for payload in (key_marker, cloud_key, b"gh" + b"p_" + b"A" * 36):
            path = self.put("services/api/accidental.txt", payload)
            error = self.assert_error("sensitive_content", self.plan)
            self.assertEqual(str(error), "sensitive_content")
            self.assertNotIn(payload.decode(), str(error))
            path.unlink()
        host = "C:" + "/Users/" + "private-person/Documents/config.json"
        path = self.put("docs/private-host.md", host)
        self.assert_error("host_absolute_path", self.plan)
        path.unlink()

    def test_nine_canonical_branch_projections_are_distinct(self):
        plan = self.plan()
        self.assertIn("services/api/app.py", self.paths(plan))
        self.assertFalse(any(p.startswith(("apps/", "services/", "packages/", "tooling/")) for p in self.paths(plan, "docs")))
        for branch, app in publication.APPS.items():
            files = self.paths(plan, branch)
            self.assertIn("apps/" + app + "/src/entry.txt", files)
            self.assertIn("packages/protocol/src/protocol.mjs", files)
            self.assertIn("tooling/build.mjs", files)
            self.assertIn("contracts/api.md", files)
            self.assertNotIn("services/api/app.py", files)
            self.assertFalse(any(p.startswith("apps/") and not p.startswith("apps/" + app + "/") for p in files))
        self.assertIn("tests/web/scope.test.mjs", self.paths(plan, "web"))
        self.assertNotIn("tests/extension/scope.test.mjs", self.paths(plan, "web"))
        self.assertIn("tests/native/test_windows_scope.py", self.paths(plan, "windows"))
        self.assertNotIn("tests/native/test_ios_scope.py", self.paths(plan, "windows"))
        self.assertIn("services/api/app.py", self.paths(plan, "server"))
        self.assertFalse(any(p.startswith("apps/") for p in self.paths(plan, "server")))

    def test_main_is_exact_source_bytes_and_shared_test_fixtures_survive_projection(self):
        self.put("docs/requirements/requirements.json", b"{\r\n  \"fixture\": true\r\n}\r\n")
        self.put("tests/boundaries/native_role_page_reference.py", "# shared finite fixture\n")
        self.put("tests/fixtures/public.json", "{}\n")
        self.put("services/api/content.py", "# readonly source-contract evidence\n")
        self.put("README.md", "# Canonical\n[Guide](<docs/>)\n")
        plan = self.plan()
        projected = publication.project_files(self.root, plan, "main")
        for row in plan["selected"]:
            self.assertEqual(projected[row["path"]], (self.root / row["path"]).read_bytes())
        for branch in (*publication.APPS, "server"):
            self.assertIn("tests/boundaries/native_role_page_reference.py", self.paths(plan, branch))
            self.assertIn("tests/fixtures/public.json", self.paths(plan, branch))
            if branch in {"windows", "macos", "android", "ios"}:
                self.assertIn("services/api/content.py", self.paths(plan, branch))

    def test_readme_pairs_rebase_and_absent_branch_links_use_public_main(self):
        plan = self.plan()
        web = publication.project_files(self.root, plan, "web")
        self.assertIn(b"<apps/web/src/entry.txt>", web["README.md"])
        self.assertIn(b"<contracts/api.md>", web["README.md"])
        self.assertIn(b"<README.md>", web["README.en.md"])
        self.assertIn(b"NOT projection-wide", web["README.md"])
        self.assertTrue(web["README.md"].startswith((self.root / "apps/web/README.md").read_bytes().splitlines()[0]))
        self.assertLess(web["README.md"].index(b"# web"), web["README.md"].index(b"<details>"))
        self.assertIn(b"--app web", web["README.md"])
        docs = publication.project_files(self.root, plan, "docs")
        expected = publication.WEB_REPOSITORY + "/blob/main/apps/web/README.md"
        self.assertIn(expected.encode(), docs["docs/guide.md"])
        self.assertIn("README.en.md", docs)
        self.assertIn(b".publication/", web[".gitignore"])
        self.assertIn(b".worktrees/", web[".gitignore"])

    def test_markdown_reference_html_fragments_and_missing_targets(self):
        main = {"apps/web/src/a.mjs", "docs/guide.md", "README.md"}
        text = '[Guide](<../../docs/guide.md#part>)\n[ref]: ../../docs/guide.md "title"\n<a href="../../docs/guide.md">guide</a>\n'
        result = publication.rewrite_markdown(text, "apps/web/README.md", "README.md", main, main)
        self.assertIn("<docs/guide.md#part>", result)
        self.assertIn('[ref]: docs/guide.md "title"', result)
        self.assertIn('href="docs/guide.md"', result)
        self.assertEqual(publication.rewrite_markdown("[x](https://example.test/x)\n", "README.md", "README.md", main, main), "[x](https://example.test/x)\n")
        self.assert_error("markdown_target_unavailable", lambda: publication.rewrite_markdown("[x](missing.md)", "README.md", "README.md", main, main))
        self.assert_error("unsafe_markdown_link", lambda: publication.rewrite_markdown("[x](../../escape)", "README.md", "README.md", main, main))
        fence = chr(96) * 3
        code = fence + "text\n[x](missing.md)\n" + fence + "\n"
        self.assertEqual(publication.rewrite_markdown(code, "README.md", "README.md", main, main), code)

    def test_stale_plan_source_mutation_never_reaches_git(self):
        plan = self.plan()
        self.put("services/api/app.py", "# changed source\n")
        with patch.object(publication.subprocess, "run", side_effect=AssertionError("No Git for stale input")):
            self.assert_error("stale_plan", lambda: publication.project_files(self.root, plan, "server"))
            self.assert_error("stale_plan", lambda: publication.apply_publication(self.root, plan, message="fixture"))
        tampered = self.plan()
        tampered["branches"]["web"]["files"][0]["mode"] = "120000"
        self.assert_error("stale_plan", lambda: publication.project_files(self.root, tampered, "web"))

    def test_media_opt_in_manifest_hash_type_size_and_total_budgets(self):
        relative = "docs/media/public-demo.mp4"
        payload = b"\x00\x00\x00\x18ftypisom" + b"x" * (8 * 1024 * 1024)
        self.manifest(relative, payload)
        self.assertNotIn(relative, self.paths(self.plan()))
        self.assertIn(relative, self.paths(self.plan(include_media=True)))
        self.manifest(relative, payload, public=False)
        self.assert_error("invalid_media_manifest", lambda: self.plan(include_media=True))
        self.manifest(relative, b"not-video")
        self.assert_error("media_type_mismatch", lambda: self.plan(include_media=True))
        self.manifest(relative, payload, sha256="0" * 64)
        self.assert_error("media_hash_mismatch", lambda: self.plan(include_media=True))
        self.manifest(relative, payload)
        with patch.object(publication, "MAX_MEDIA_BYTES", len(payload)):
            self.assert_error("media_file_budget", lambda: self.plan(include_media=True))
        with patch.object(publication, "MAX_MEDIA_TOTAL", len(payload)):
            self.assert_error("media_total_budget", lambda: self.plan(include_media=True))
        self.put("docs/media/unreviewed.gif", b"GIF89a")
        self.assert_error("unvetted_media", lambda: self.plan(include_media=True))

    def test_legacy_git_worktree_listing_keeps_unicode_paths_and_rejects_quoted_ambiguity(self):
        old = ("worktree E:/public-fixture/粤语 产品\nHEAD " + "a" * 40 + "\nbranch refs/heads/main\n\n").encode("utf-8")
        with patch.object(publication, "_git", side_effect=[(129, b""), (0, old)]) as git:
            rows = publication._worktree_inventory(self.root)
            self.assertEqual(rows[0]["worktree"], "E:/public-fixture/粤语 产品")
            self.assertEqual(rows[0]["branch"], "refs/heads/main")
            self.assertEqual(git.call_args_list[1].args[1:4], ("-c", "core.quotepath=false", "worktree"))
        with patch.object(publication, "_git", side_effect=[(129, b""), (0, b'worktree "unsafe\\npath"\n\n')]):
            self.assert_error("unsupported_worktree_path_encoding", lambda: publication._worktree_inventory(self.root))

    def test_author_is_explicit_or_local_only_and_apply_rejects_staged_changes(self):
        calls = []
        def local_git(root, *args, **kwargs):
            calls.append(args)
            if args == ("config", "--local", "--get", "user.name"):
                return 0, b"Fixture Author\n"
            if args == ("config", "--local", "--get", "user.email"):
                return 0, b"fixture@example.test\n"
            return 1, b""
        with patch.object(publication, "_git", side_effect=local_git):
            author = publication._author(self.root, None, None)
            self.assertEqual(author["GIT_AUTHOR_NAME"], "Fixture Author")
            self.assertTrue(all(args[0:2] == ("config", "--local") for args in calls))
            self.assert_error("author_pair_required", lambda: publication._author(self.root, "Fixture", None))
        self.put(".git/HEAD", "ref: refs/heads/master\n")
        def staged(root, *args, **kwargs):
            if args == ("rev-parse", "--show-toplevel"):
                return 0, str(self.root).encode()
            if args[:2] == ("diff", "--cached"):
                self.assertIn("--ita-invisible-in-index", args)
                return 1, b""
            raise AssertionError("Stopped before any Git writes")
        with patch.object(publication, "_git", side_effect=staged):
            self.assert_error("staged_changes_present", lambda: publication.apply_publication(
                self.root, self.plan(), message="fixture", author_name="Fixture", author_email="fixture@example.test"))
        self.assertFalse((self.root / publication.REPORT).exists())

    def test_atomic_nonforce_push_ff_guard_and_exact_remote_verification(self):
        local = {branch: format(i + 1, "040x") for i, branch in enumerate(publication.BRANCHES)}
        report = {"branches": {b: {"oid": oid} for b, oid in local.items()}}
        calls = []
        def git(root, *args, **kwargs):
            calls.append(args)
            return 0, b""
        with patch.object(publication, "_report", return_value=report), patch.object(publication, "_local_report_refs", return_value=local), patch.object(publication, "_remote_heads", return_value=local), patch.object(publication, "_git", side_effect=git):
            self.assertTrue(publication.push_publication(self.root)["verified"])
        push = next(args for args in calls if args[0] == "push")
        self.assertIn("--atomic", push)
        self.assertFalse(any(x.startswith("+") or x.startswith("--force") for x in push))
        self.assertEqual({x for x in push if ":refs/heads/" in x}, {local[b] + ":refs/heads/" + b for b in publication.BRANCHES})
        with patch.object(publication, "_report", return_value=report), patch.object(publication, "_local_report_refs", return_value=local), patch.object(publication, "_remote_heads", return_value=local), patch.object(publication, "_git", side_effect=lambda root, *a, **k: (1 if a[0] == "merge-base" else 0, b"")):
            self.assert_error("remote_not_fast_forward", lambda: publication.push_publication(self.root))
        with patch.object(publication, "_report", return_value=report), patch.object(publication, "_local_report_refs", return_value=local), patch.object(publication, "_remote_heads", return_value={b: None for b in publication.BRANCHES}):
            self.assert_error("remote_oid_mismatch", lambda: publication.verify_publication(self.root))
        fake_process = type("Process", (), {"returncode": 128, "stdout": b"private", "stderr": b"sensitive error"})()
        with patch.object(publication.subprocess, "run", return_value=fake_process), patch("sys.stderr", new_callable=io.StringIO) as stderr:
            self.assert_error("git_command_failed", lambda: publication._git(self.root, "status"))
            self.assertEqual(stderr.getvalue(), "")


    def test_push_uses_captured_oids_despite_local_ref_mutation(self):
        original = {b: format(i + 1, "040x") for i, b in enumerate(publication.BRANCHES)}
        changed = {b: "f" * 40 for b in publication.BRANCHES}
        for remote_after in (original, changed):
            mutable = dict(original)
            calls, observations = [], []
            def heads(root):
                observations.append(True)
                if len(observations) == 1:
                    # Simulate branches/report changing after validation, before push.
                    mutable.update(changed)
                    return {b: None for b in publication.BRANCHES}
                return remote_after
            def git(root, *args, **kwargs):
                calls.append(args)
                return 0, b""
            with patch.object(publication, "_report", return_value={}) as report, patch.object(publication, "_local_report_refs", return_value=mutable) as refs, patch.object(publication, "_remote_heads", side_effect=heads), patch.object(publication, "_git", side_effect=git):
                if remote_after == original:
                    self.assertEqual(publication.push_publication(self.root)["branches"], original)
                else:
                    self.assert_error("remote_oid_mismatch", lambda: publication.push_publication(self.root))
                self.assertEqual(report.call_count, 1)
                self.assertEqual(refs.call_count, 1)
            push = next(args for args in calls if args[0] == "push")
            self.assertEqual({a for a in push if ":refs/heads/" in a},
                             {original[b] + ":refs/heads/" + b for b in publication.BRANCHES})

    def test_ambient_url_routing_gate_blocks_every_network_command(self):
        import re
        def process(code, output=b""):
            return type("Process", (), {"returncode": code, "stdout": output, "stderr": b""})()
        for operation in ("ls-remote", "fetch", "push"):
            commands = []
            def rewritten(args, **kwargs):
                commands.append(args)
                self.assertIn("--get-regexp", args)
                pattern = args[-1]
                for key in ("url.ssh://example.invalid/.insteadof", "URL.ssh://example.invalid/.pushInsteadOf",
                            "url.ssh://example.invalid/.PUSHINSTEADOF"):
                    self.assertIsNotNone(re.search(pattern, key))
                self.assertIsNone(re.search(pattern, "remote.origin.url"))
                return process(0, b"url.private-routing.insteadof\x00")
            with patch.object(publication.subprocess, "run", side_effect=rewritten), patch("sys.stderr", new_callable=io.StringIO) as stderr:
                self.assert_error("ambient_url_rewrite_forbidden", lambda: publication._git(self.root, operation, publication.REMOTE))
                self.assertEqual(len(commands), 1)
                self.assertEqual(stderr.getvalue(), "")
        def wrong_push_url(args, **kwargs):
            if "--get-regexp" in args:
                return process(1)
            self.assertIn("get-url", args)
            return process(0, b"ssh://unexpected.example.invalid/repository\n")
        with patch.object(publication.subprocess, "run", side_effect=wrong_push_url):
            self.assert_error("unexpected_effective_push_url", lambda: publication._git(self.root, "push", publication.REMOTE))
        for configured in (False, True):
            def expected_destination(args, **kwargs):
                if "--get-regexp" in args:
                    return process(1)
                if "get-url" in args:
                    return process(0, (publication.REMOTE + "\n").encode()) if configured else process(2)
                self.assertIn("ls-remote", args)
                return process(0)
            with patch.object(publication.subprocess, "run", side_effect=expected_destination):
                self.assertEqual(publication._git(self.root, "ls-remote", publication.REMOTE), (0, b""))

    def test_follow_tags_disabled_and_ssh_auth_environment_preserved(self):
        local = {b: format(i + 1, "040x") for i, b in enumerate(publication.BRANCHES)}
        invocations = []
        def process(args, **kwargs):
            invocations.append((args, kwargs["env"]))
            return type("Process", (), {"returncode": 0, "stdout": b"", "stderr": b""})()
        with patch.object(publication, "_report", return_value={}), patch.object(publication, "_local_report_refs", return_value=local), patch.object(publication, "_remote_heads", return_value=local), patch.object(publication, "_network_destination"), patch.object(publication.subprocess, "run", side_effect=process), patch.dict(os.environ, {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "push.followTags", "GIT_CONFIG_VALUE_0": "true", "GIT_SSH_COMMAND": "ssh -o BatchMode=yes"}):
            publication.push_publication(self.root)
        push, environment = next(item for item in invocations if "push" in item[0])
        self.assertIn("--no-follow-tags", push)
        self.assertIn("push.followTags=false", push)
        self.assertFalse(any("refs/tags/" in arg for arg in push))
        self.assertEqual(environment["GIT_SSH_COMMAND"], "ssh -o BatchMode=yes")
        self.assertNotIn("GIT_CONFIG_COUNT", environment)
        self.assertNotIn("GIT_CONFIG_KEY_0", environment)


if __name__ == "__main__":
    unittest.main()
