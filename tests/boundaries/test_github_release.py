"""Offline release boundaries: temporary fixtures and fake HTTP/Git, no remote writes."""
import copy
import hashlib
import importlib.util
import io
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from tooling import github_release as release

COMMIT = "a" * 40
CONTEXT = {"repository": release.REPOSITORY, "version": "0.36.1", "tag": "v0.36.1", "source_commit": COMMIT}
ENV = {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted", "GITHUB_EVENT_NAME": "push",
       "GITHUB_REPOSITORY": release.REPOSITORY, "GITHUB_REF": "refs/tags/v0.36.1", "RELEASE_TAG": "v0.36.1",
       "RELEASE_COMMIT": COMMIT, "GITHUB_SHA": COMMIT}


class TokenGuard(dict):
    def get(self, key, default=None):
        if key == "GITHUB_TOKEN":
            raise AssertionError("Preflight must not read a token")
        return super().get(key, default)


class FakeClient:
    def __init__(self, assets, existing=False):
        self.payloads, self.calls, self.assets = assets, [], []
        self.release = None
        self.bad_upload = self.fail_upload = self.readback = None
        self.remote_commit, self.annotated, self.patches = COMMIT, False, 0
        if existing:
            self.release = {"id": 23, "tag_name": "v0.36.1", "target_commitish": COMMIT,
                            "name": "v0.36.1 — Source, Web & Chrome Extension / 源码及 Web 与扩展构建",
                            "body": assets["RELEASE-NOTES.md"].decode(), "draft": True, "prerelease": False}

    def asset(self, name):
        payload = self.payloads[name]
        return {"id": 100 + len(self.assets), "name": name, "size": len(payload), "state": "uploaded",
                "digest": "sha256:" + hashlib.sha256(payload).hexdigest()}

    def request(self, method, url, document=None, *, payload=None, **options):
        self.calls.append((method, url, copy.deepcopy(document), payload, options))
        if method == "GET" and url == release.API + "/releases/tags/v0.36.1":
            return copy.deepcopy(self.release)
        if method == "GET" and url == release.API + "/git/ref/tags/v0.36.1":
            return {"ref": "refs/tags/v0.36.1", "object": {
                "type": "tag" if self.annotated else "commit", "sha": "b" * 40 if self.annotated else self.remote_commit}}
        if method == "GET" and url == release.API + "/git/tags/" + "b" * 40:
            return {"sha": "b" * 40, "object": {"type": "commit", "sha": self.remote_commit}}
        if method == "POST" and url == release.API + "/releases":
            assert self.release is None and options["allowed"] == (201,)
            self.release = {"id": 23, **copy.deepcopy(document)}
            return copy.deepcopy(self.release)
        if method == "POST" and url.startswith(release.UPLOADS + "/releases/23/assets?name="):
            name = url.split("?name=")[1]
            assert name in self.payloads and payload == self.payloads[name] and options["allowed"] == (201,)
            value = self.asset(name)
            self.assets.append(value)
            if self.fail_upload:
                raise URLError("uncertain write: private error body")
            if self.bad_upload:
                value = {**value, **self.bad_upload}
            return copy.deepcopy(value)
        if method == "PATCH" and url == release.API + "/releases/23":
            assert len(self.assets) == 6
            assert document == {"draft": False, "prerelease": False, "make_latest": "true"}
            self.release.update(draft=False, prerelease=False)
            self.patches += 1
            return copy.deepcopy(self.release)
        if method == "GET" and url == release.API + "/releases/23/assets?per_page=100":
            values = copy.deepcopy(self.assets)
            if self.patches and self.readback == "asset":
                values[-1]["digest"] = None
            return values
        if method == "GET" and url == release.API + "/releases/23":
            value = copy.deepcopy(self.release)
            if self.patches and self.readback == "release":
                value["body"] = "concurrently changed"
            return value
        raise AssertionError("Unexpected request")


class GitHubReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=release.ROOT / "tests/boundaries")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.put("package.json", b'{"version":"0.36.1"}')
        self.put("apps/chrome-extension/src/manifest.json", b'{"version":"0.36.1"}')
        self.folder = self.root / "assets"
        self.folder.mkdir()
        self.manifest = {key: CONTEXT[key] for key in ("version", "tag", "source_commit")}
        self.assets = {name: ("fixture bytes " + name).encode() for name in release._names("0.36.1")}
        self.assets["release-manifest.json"] = json.dumps(self.manifest).encode()
        self.assets["RELEASE-NOTES.md"] = "# 中文 / English\nSource/Web/extension fixtures; native not_built.\n".encode()
        for name, payload in self.assets.items():
            (self.folder / name).write_bytes(payload)
        self.git_trap = patch.object(release.subprocess, "run", side_effect=AssertionError("Unexpected Git"))
        self.git_trap.start()
        self.addCleanup(self.git_trap.stop)
        self.network_trap = patch.object(release.request.OpenerDirector, "open", side_effect=AssertionError("No network"))
        self.network_trap.start()
        self.addCleanup(self.network_trap.stop)

    def put(self, name, payload):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)

    def publish(self, client):
        with patch.object(release, "_verify_release", return_value=self.manifest):
            return release.publish_release(CONTEXT, self.folder, client)

    def test_context_accepts_full_oids_and_local_readonly_git_without_token(self):
        for length in (40, 64):
            with self.subTest(length=length):
                commit = "a" * length
                env = TokenGuard({**ENV, "GITHUB_SHA": commit, "RELEASE_COMMIT": commit})
                results = [SimpleNamespace(returncode=0, stdout=value) for value in (commit.encode(), commit.encode(), commit.encode(), b"")]
                with patch.object(release.os, "environ", TokenGuard({"PATH": "fixture"})), patch.object(
                        release.subprocess, "run", side_effect=results) as git:
                    context = release.release_context(self.root, env)
                self.assertEqual(context, {**CONTEXT, "source_commit": commit})
                self.assertEqual(git.call_count, 4)
                arguments = [call.args[0] for call in git.call_args_list]
                self.assertIn("HEAD^{commit}", arguments[0])
                self.assertIn("refs/tags/v0.36.1^{commit}", arguments[1])
                self.assertIn("refs/remotes/origin/main^{commit}", arguments[2])
                self.assertEqual(arguments[3][-4:], ["merge-base", "--is-ancestor", commit, "refs/remotes/origin/main"])
                child_env = git.call_args.kwargs["env"]
                self.assertNotIn("GITHUB_TOKEN", child_env)
                self.assertEqual(child_env["GIT_NO_LAZY_FETCH"], "1")

    def test_context_rejects_ref_injection_wrong_sha_versions_head_and_ancestry(self):
        invalid = [("GITHUB_REPOSITORY", "other/project"), ("GITHUB_EVENT_NAME", "pull_request"),
                   ("GITHUB_ACTIONS", "false"), ("RUNNER_ENVIRONMENT", "self-hosted"),
                   ("RELEASE_TAG", "v0.36.1;touch injected"), ("RELEASE_TAG", "v0.36.1-rc.1"),
                   ("RELEASE_TAG", "v00.36.1"), ("GITHUB_REF", "refs/heads/main"),
                   ("GITHUB_SHA", "b" * 40), ("RELEASE_COMMIT", "a" * 39), ("RELEASE_COMMIT", "z" * 40)]
        for key, value in invalid:
            with self.subTest(key=key, value=value), self.assertRaises(release.ReleaseError):
                release.release_context(self.root, {**ENV, key: value})
        for relative in ("package.json", "apps/chrome-extension/src/manifest.json"):
            self.put(relative, b'{"version":"0.35.0"}')
            with self.assertRaises(release.ReleaseError):
                release.release_context(self.root, ENV)
            self.put(relative, b'{"version":"0.36.1"}')
        for outcomes in (["b" * 40], [COMMIT, "b" * 40], [COMMIT, COMMIT, "b" * 40],
                         [COMMIT, COMMIT, COMMIT, release.ReleaseError("failed")]):
            with patch.object(release, "_git", side_effect=outcomes), self.assertRaises(release.ReleaseError):
                release.release_context(self.root, ENV)

    def test_import_preflight_and_cli_errors_reveal_no_token_paths_or_bodies(self):
        module_spec = importlib.util.spec_from_file_location("release_import_fixture", release.__file__)
        with patch.object(release.os, "environ", TokenGuard()), patch.object(release.request, "build_opener") as opener:
            module_spec.loader.exec_module(importlib.util.module_from_spec(module_spec))
            opener.assert_not_called()
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(release, "release_context", return_value=CONTEXT), patch.object(release.os, "environ", TokenGuard()), patch.object(
                release, "GitHubClient", side_effect=AssertionError("No client in preflight")), patch("sys.stdout", stdout), patch("sys.stderr", stderr):
            self.assertEqual(release.main(["--preflight"]), 0)
        self.assertEqual(json.loads(stdout.getvalue()), {"tag": "v0.36.1", "source_commit": COMMIT})
        self.assertEqual(stderr.getvalue(), "")
        for argv in (["--unexpected-private-token"], ["--publish"], ["--preflight", "--artifacts", "private/path"]):
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch("sys.stdout", stdout), patch("sys.stderr", stderr):
                self.assertEqual(release.main(argv), 1)
            self.assertEqual(stdout.getvalue(), "")
            self.assertEqual(stderr.getvalue(), "release_error: publication_incomplete; existing drafts are preserved\n")
        with patch.object(release, "release_context", side_effect=RuntimeError("private-token/path/body")), patch("sys.stderr", stderr):
            self.assertEqual(release.main(["--preflight"]), 1)
        self.assertNotIn("private-token", stderr.getvalue())

    def test_creates_201_draft_uploads_exact_six_bytes_then_publishes_and_reads_back(self):
        client = FakeClient(self.assets)
        result = self.publish(client)
        self.assertEqual(client.calls[0][:2], ("GET", release.API + "/releases/tags/v0.36.1"))
        creation = next(call for call in client.calls if call[:2] == ("POST", release.API + "/releases"))
        self.assertTrue(creation[2]["draft"])
        self.assertFalse(creation[2]["prerelease"])
        self.assertEqual(creation[2]["target_commitish"], COMMIT)
        self.assertEqual(creation[2]["body"], self.assets["RELEASE-NOTES.md"].decode())
        uploads = [call for call in client.calls if call[0] == "POST" and call[1].startswith(release.UPLOADS)]
        self.assertEqual(len(uploads), 6)
        self.assertEqual({call[1].split("?name=")[1]: call[3] for call in uploads}, self.assets)
        self.assertEqual(client.patches, 1)
        self.assertFalse(client.release["draft"])
        self.assertEqual(client.calls[-2][:2], ("GET", release.API + "/releases/23"))
        self.assertEqual(client.calls[-1][:2], ("GET", release.API + "/releases/23/assets?per_page=100"))
        self.assertEqual(result["tag"], "v0.36.1")
        self.assertEqual(result["source_commit"], COMMIT)
        self.assertEqual(result["assets"], [{"name": name, "sha256": hashlib.sha256(payload).hexdigest(),
                                             "bytes": len(payload)} for name, payload in self.assets.items()])

    def test_upload_failure_unknown_result_or_missing_digest_never_publishes_or_retries(self):
        for defect in ({"digest": None}, {"digest": "sha256:" + "0" * 64}, {"size": 0},
                       {"state": "new"}, {"name": "unknown.exe"}, "uncertain"):
            with self.subTest(defect=defect):
                client = FakeClient(self.assets)
                if defect == "uncertain":
                    client.fail_upload = True
                else:
                    client.bad_upload = defect
                with self.assertRaises((release.ReleaseError, URLError)):
                    self.publish(client)
                self.assertIs(client.release["draft"], True)
                self.assertEqual(client.patches, 0)
                self.assertEqual(len(client.assets), 1)
                self.assertFalse(any(call[0] in {"DELETE", "PATCH"} for call in client.calls))

    def test_existing_release_or_asset_collisions_are_readonly_failures(self):
        for fields in ({"body": "other body"}, {"target_commitish": "b" * 40}, {"tag_name": "v0.35.0"},
                       {"name": "other title"}, {"prerelease": True}, {"draft": "false"}, {"id": True}):
            with self.subTest(fields=fields):
                client = FakeClient(self.assets, existing=True)
                client.release.update(fields)
                with self.assertRaises(release.ReleaseError):
                    self.publish(client)
                self.assertTrue(all(call[0] == "GET" for call in client.calls))
        for defect in ("unknown", "digest", "duplicate"):
            client = FakeClient(self.assets, existing=True)
            client.assets.append(client.asset(next(iter(self.assets))))
            if defect == "unknown":
                client.assets[0]["name"] = "unexpected.exe"
            elif defect == "digest":
                client.assets[0]["digest"] = None
            else:
                client.assets.append(copy.deepcopy(client.assets[0]))
            with self.subTest(defect=defect), self.assertRaises(release.ReleaseError):
                self.publish(client)
            self.assertTrue(all(call[0] == "GET" for call in client.calls))

    def test_resumes_matching_draft_and_published_rerun_only_reads(self):
        client = FakeClient(self.assets, existing=True)
        client.annotated = True
        first_name = next(iter(self.assets))
        client.assets.append(client.asset(first_name))
        self.publish(client)
        uploads = [call for call in client.calls if call[0] == "POST"]
        self.assertEqual(len(uploads), 5)
        self.assertTrue(all("?name=" + first_name not in call[1] for call in uploads))
        client.calls.clear()
        result = self.publish(client)
        self.assertTrue(all(call[0] == "GET" for call in client.calls))
        self.assertEqual(len(result["assets"]), 6)
        self.assertEqual(client.patches, 1)
        client.assets.pop()
        with self.assertRaises(release.ReleaseError):
            self.publish(client)
        self.assertTrue(all(call[0] == "GET" for call in client.calls))

    def test_local_verification_exact_asset_allowlist_and_budgets_precede_any_api(self):
        client = FakeClient(self.assets)
        for field in ("version", "tag", "source_commit"):
            original = self.manifest[field]
            self.manifest[field] = "mismatch"
            with self.subTest(field=field), self.assertRaises(release.ReleaseError):
                self.publish(client)
            self.manifest[field] = original
        with patch.object(release, "_verify_release", side_effect=ValueError("unverified")), self.assertRaises(ValueError):
            release.publish_release(CONTEXT, self.folder, client)
        extra = self.folder / "native.exe"
        extra.write_bytes(b"not authorized")
        with self.assertRaises(release.ReleaseError):
            self.publish(client)
        extra.unlink()
        with patch.object(release, "MAX_ASSET", 16), self.assertRaises(release.ReleaseError):
            self.publish(client)
        self.assertEqual(client.calls, [])
        self.put("package.json", b'{"version":"0.36.1","version":"0.36.1"}')
        with self.assertRaises(release.ReleaseError):
            release.release_context(self.root, ENV)
        if hasattr(Path, "symlink_to"):
            linked = self.folder / next(iter(self.assets))
            original = linked.read_bytes()
            target = self.root / "outside.bin"
            target.write_bytes(original)
            linked.unlink()
            try:
                linked.symlink_to(target)
            except OSError:
                linked.write_bytes(original)
            else:
                with self.assertRaises(ValueError):
                    self.publish(client)
        self.assertEqual(client.calls, [])

    def test_remote_tag_mismatch_prevents_creation_and_postpublish_readback_cannot_falsepass(self):
        client = FakeClient(self.assets)
        client.remote_commit = "b" * 40
        with self.assertRaises(release.ReleaseError):
            self.publish(client)
        self.assertIsNone(client.release)
        self.assertTrue(all(call[0] == "GET" for call in client.calls))
        for readback in ("asset", "release"):
            client = FakeClient(self.assets)
            client.readback = readback
            with self.subTest(readback=readback), self.assertRaises(release.ReleaseError):
                self.publish(client)
            self.assertEqual(client.patches, 1)
            self.assertFalse(any(call[0] == "DELETE" for call in client.calls))

    def test_http_exact_hosts_headers_refused_redirects_safe_json_and_error_redaction(self):
        client = release.GitHubClient("fixture-token")
        client._opener = Mock()
        url = release.API + "/releases/tags/v0.36.1"
        invalid = [url.replace("https:", "http:"), url.replace("api.github.com", "api.github.com.evil.test"),
                   url.replace("api.github.com", "fixture-token@api.github.com"), url + "?token=fixture-token",
                   url.replace("api.github.com", "api.github.com:443"), url.replace(release.REPOSITORY, "other/project"),
                   release.API + "/../other/releases", release.API + "-suffix/releases", release.UPLOADS + "/arbitrary",
                   release.UPLOADS + "/releases/23/assets?name=private.exe"]
        for unsafe in invalid:
            with self.subTest(url=unsafe), self.assertRaises(release.ReleaseError):
                client.request("GET", unsafe)
        client._opener.open.assert_not_called()
        response = Mock(status=201)
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        upload = release.UPLOADS + "/releases/23/assets?name=SHA256SUMS"
        response.geturl.return_value, response.read.return_value = upload, b'{"id":1}'
        client._opener.open.return_value = response
        self.assertEqual(client.request("POST", upload, payload=b"fixture", allowed=(201,)), {"id": 1})
        req = client._opener.open.call_args.args[0]
        self.assertEqual(req.full_url, upload)
        self.assertEqual(req.get_header("Authorization"), "Bearer fixture-token")
        self.assertEqual(req.get_header("X-github-api-version"), "2022-11-28")
        self.assertEqual(req.get_header("Accept"), "application/vnd.github+json")
        self.assertEqual(req.data, b"fixture")
        response.read.assert_called_once_with(release.MAX_JSON + 1)
        with self.assertRaises(release.ReleaseError):
            release._NoRedirect().redirect_request(req, None, 302, "redirect", {}, "https://evil.test/")
        response.status, response.geturl.return_value = 200, url
        for body in (b'{"x":1,"x":2}', b'{"x":NaN}', b'{"x":Infinity}', b'{"x":1e400}', b'"\xff"', b"[" * 2000):
            response.read.return_value = body
            with self.subTest(body=body[:20]), self.assertRaises(release.ReleaseError):
                client.request("GET", url)
        response.read.return_value = b"x" * 65
        with patch.object(release, "MAX_JSON", 64), self.assertRaises(release.ReleaseError):
            client.request("GET", url)
        body = Mock()
        failure = HTTPError(url, 401, "private error body fixture-token", {}, body)
        client._opener.open.side_effect = failure
        before = client._opener.open.call_count
        with self.assertRaises(release.ReleaseError) as caught:
            client.request("POST", release.API + "/releases", {"body": "private"}, allowed=(201,))
        self.assertEqual(client._opener.open.call_count, before + 1)
        self.assertNotIn("fixture-token", str(caught.exception))
        self.assertNotIn("private", str(caught.exception))
        body.read.assert_not_called()
        client._opener.open.side_effect = HTTPError(url, 404, "private", {}, Mock())
        self.assertIsNone(client.request("GET", url, allowed=(200, 404)))


if __name__ == "__main__":
    unittest.main()
