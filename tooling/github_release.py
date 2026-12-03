"""CI-only regular source/Web/extension releases; import and preflight never use tokens."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib import error, request

from tooling.supply_chain.source_files import _chain, _metadata, _same_handle

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "copypasteltd/cantonese-realtime-translation"
API = "https://api.github.com/repos/" + REPOSITORY
UPLOADS = "https://uploads.github.com/repos/" + REPOSITORY
MAX_ASSET = 64 * 1024 * 1024
MAX_JSON = 2 * 1024 * 1024
SEMVER = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
TAG = re.compile("v" + SEMVER)
OID = re.compile(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})")


class ReleaseError(ValueError):
    """Fixed messages only; never attach API bodies, tokens, Git output or paths."""


def _require(condition):
    if not condition:
        raise ReleaseError("release_validation_failed")


def _json(payload):
    def pairs(items):
        result = {}
        for key, value in items:
            _require(key not in result)
            result[key] = value
        return result

    def number(value):
        parsed = float(value)
        _require(math.isfinite(parsed))
        return parsed

    def invalid(_):
        raise ReleaseError("release_json_invalid")

    try:
        return json.loads(payload.decode("utf-8"), object_pairs_hook=pairs,
                          parse_float=number, parse_constant=invalid)
    except (ValueError, UnicodeError, RecursionError):
        raise ReleaseError("release_json_invalid") from None


def _read(path, limit=MAX_JSON):
    path = Path(path).absolute()
    before = _chain(path)
    _require(before[-1].st_size <= limit)
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
    try:
        opened = os.fstat(fd)
        _require(_same_handle(before[-1], opened))
        with os.fdopen(fd, "rb", closefd=False) as stream:
            payload = stream.read(limit + 1)
        _require(_metadata(opened) == _metadata(os.fstat(fd)))
    finally:
        os.close(fd)
    after = _chain(path)
    _require([_metadata(item) for item in before] == [_metadata(item) for item in after]
             and len(payload) == opened.st_size and len(payload) <= limit)
    return payload


def _git(root, *arguments):
    # Local read-only Git only; do not pass CI tokens or user Git configuration to children.
    environment = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP")
                   if key in os.environ}
    environment.update(GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1",
                       GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_LAZY_FETCH="1")
    try:
        result = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "protocol.allow=never",
                                 "-C", str(root), *arguments], env=environment,
                                capture_output=True, timeout=30, check=False)
        _require(result.returncode == 0)
        return result.stdout.decode("ascii").strip()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise ReleaseError("release_git_failed") from None


def release_context(root=ROOT, env=None):
    env = os.environ if env is None else env
    _require(env.get("GITHUB_REPOSITORY") == REPOSITORY and env.get("GITHUB_ACTIONS") == "true"
             and env.get("RUNNER_ENVIRONMENT") == "github-hosted" and env.get("GITHUB_EVENT_NAME") == "push")
    tag, commit = env.get("RELEASE_TAG", ""), env.get("RELEASE_COMMIT", "")
    _require(type(tag) is str and len(tag) <= 64 and TAG.fullmatch(tag)
             and env.get("GITHUB_REF") == "refs/tags/" + tag)
    _require(type(commit) is str and OID.fullmatch(commit) and env.get("GITHUB_SHA") == commit)
    commit, root = commit.lower(), Path(root).absolute()
    for relative in ("package.json", "apps/chrome-extension/src/manifest.json"):
        document = _json(_read(root / relative))
        _require(type(document) is dict and document.get("version") == tag[1:])
    _require(_git(root, "rev-parse", "--verify", "HEAD^{commit}") == commit
             and _git(root, "rev-parse", "--verify", "refs/tags/" + tag + "^{commit}") == commit
             and _git(root, "rev-parse", "--verify", "refs/remotes/origin/main^{commit}") == commit)
    _git(root, "merge-base", "--is-ancestor", commit, "refs/remotes/origin/main")
    return {"repository": REPOSITORY, "version": tag[1:], "tag": tag, "source_commit": commit}


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ReleaseError("release_redirect_refused")


class GitHubClient:
    def __init__(self, token):
        _require(type(token) is str and re.fullmatch(r"[A-Za-z0-9_.-]{1,4096}", token))
        self._token = token
        self._opener = request.build_opener(request.ProxyHandler({}), _NoRedirect())

    def request(self, method, url, document=None, *, payload=None,
                content_type="application/json", allowed=(200,)):
        api_path = (r"/(?:releases(?:/tags/v" + SEMVER + r"|/assets/[1-9][0-9]*|/[1-9][0-9]*"
                    r"(?:/assets\?per_page=100)?)?|git/ref/tags/v" + SEMVER
                    + r"|git/tags/(?:[0-9a-f]{40}|[0-9a-f]{64}))")
        upload_name = (r"(?:canto-product-" + SEMVER + r"-source\.zip|canto-web-" + SEMVER
                       + r"\.zip|canto-chrome-extension-" + SEMVER
                       + r"\.zip|release-manifest\.json|SHA256SUMS|RELEASE-NOTES\.md)")
        is_api = bool(re.fullmatch(re.escape(API) + api_path, url))
        is_upload = bool(re.fullmatch(re.escape(UPLOADS) + r"/releases/[1-9][0-9]*/assets\?name=" + upload_name, url))
        _require((is_api and method in {"GET", "POST", "PATCH"}) or (is_upload and method == "POST"))
        _require(document is None or payload is None)
        data = payload if document is None else json.dumps(document, ensure_ascii=False, allow_nan=False).encode("utf-8")
        _require(data is None or (type(data) is bytes and len(data) <= MAX_ASSET))
        headers = {"Authorization": "Bearer " + self._token, "Accept": "application/vnd.github+json",
                   "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "canto-source-release",
                   "Content-Type": content_type}
        try:
            req = request.Request(url, data=data, headers=headers, method=method)
            with self._opener.open(req, timeout=60) as response:
                _require(response.status in allowed and response.geturl() == url)
                body = response.read(MAX_JSON + 1)
                _require(len(body) <= MAX_JSON)
                return _json(body)
        except error.HTTPError as failure:
            status = failure.code
            failure.close()  # Never read or log an error body; never retry an uncertain write.
            if method == "GET" and status == 404 and 404 in allowed:
                return None
            raise ReleaseError("release_api_failed") from None
        except (OSError, error.URLError, ValueError):
            raise ReleaseError("release_api_failed") from None


def _verify_release(folder):
    from tooling.build_release import verify_release
    return verify_release(folder)


def _names(version):
    return (f"canto-product-{version}-source.zip", f"canto-web-{version}.zip",
            f"canto-chrome-extension-{version}.zip", "release-manifest.json", "SHA256SUMS", "RELEASE-NOTES.md")


def _id(value):
    _require(type(value) is int and 0 < value < 2 ** 63)
    return value


def _release(value, context, body, title, release_id=None, draft=None):
    _require(type(value) is dict)
    current_id = _id(value.get("id"))
    _require(value.get("tag_name") == context["tag"] and value.get("target_commitish") == context["source_commit"]
             and value.get("body") == body and value.get("name") == title and value.get("prerelease") is False
             and type(value.get("draft")) is bool and (release_id is None or current_id == release_id)
             and (draft is None or value["draft"] is draft))
    return current_id


def _asset(value, assets):
    _require(type(value) is dict and value.get("name") in assets)
    name = value["name"]
    _require(type(value.get("size")) is int and value["size"] == len(assets[name])
             and value.get("state") == "uploaded"
             and value.get("digest") == "sha256:" + hashlib.sha256(assets[name]).hexdigest())
    return name, _id(value.get("id"))


def _assets(client, release_id, assets, complete=False):
    values = client.request("GET", f"{API}/releases/{release_id}/assets?per_page=100")
    _require(type(values) is list and len(values) <= len(assets))
    result = {}
    for value in values:
        name, asset_id = _asset(value, assets)
        _require(name not in result and asset_id not in result.values())
        result[name] = asset_id
    _require(not complete or set(result) == set(assets))
    return result


def _remote_tag(client, context):
    value = client.request("GET", API + "/git/ref/tags/" + context["tag"])
    _require(type(value) is dict and value.get("ref") == "refs/tags/" + context["tag"])
    seen = set()
    for _ in range(8):
        item = value.get("object")
        _require(type(item) is dict and type(item.get("sha")) is str and OID.fullmatch(item["sha"]))
        if item.get("type") == "commit":
            _require(item["sha"] == context["source_commit"])
            return
        _require(item.get("type") == "tag" and item["sha"] not in seen)
        seen.add(item["sha"])
        value = client.request("GET", API + "/git/tags/" + item["sha"])
        _require(type(value) is dict and value.get("sha") == item["sha"])
    raise ReleaseError("release_tag_unresolved")


def publish_release(context, folder, client):
    tag, version, commit = (context.get(key, "") for key in ("tag", "version", "source_commit"))
    _require(context.get("repository") == REPOSITORY and type(tag) is str and TAG.fullmatch(tag)
             and version == tag[1:] and type(commit) is str and OID.fullmatch(commit))
    folder = Path(folder).absolute()
    _require(not folder.is_symlink() and {path.name for path in folder.iterdir()} == set(_names(version)))
    assets = {name: _read(folder / name, MAX_ASSET) for name in _names(version)}
    manifest = _verify_release(folder)
    _require(_json(assets["release-manifest.json"]) == manifest and type(manifest) is dict
             and all(manifest.get(key) == context[key] for key in ("version", "tag", "source_commit")))
    _require(all(_read(folder / name, MAX_ASSET) == payload for name, payload in assets.items()))
    body = assets["RELEASE-NOTES.md"].decode("utf-8")
    _require(0 < len(assets["RELEASE-NOTES.md"]) <= MAX_JSON)
    title = f"{tag} — Source, Web & Chrome Extension / 源码及 Web 与扩展构建"
    release = client.request("GET", API + "/releases/tags/" + tag, allowed=(200, 404))
    _remote_tag(client, context)  # An existing exact tag is required; creation must never create one.
    if release is None:
        release = client.request("POST", API + "/releases", {"tag_name": tag, "target_commitish": commit,
                                 "name": title, "body": body, "draft": True, "prerelease": False}, allowed=(201,))
        _release(release, context, body, title, draft=True)
    release_id = _release(release, context, body, title)
    current = _assets(client, release_id, assets, complete=not release["draft"])
    if release["draft"]:
        for name, payload in assets.items():
            if name not in current:
                value = client.request("POST", f"{UPLOADS}/releases/{release_id}/assets?name={name}", payload=payload,
                                       content_type="application/zip" if name.endswith(".zip") else "application/octet-stream",
                                       allowed=(201,))
                actual_name, asset_id = _asset(value, assets)
                _require(actual_name == name and asset_id not in current.values())
                current[name] = asset_id
        _require(_assets(client, release_id, assets, complete=True) == current)
        value = client.request("PATCH", f"{API}/releases/{release_id}",
                               {"draft": False, "prerelease": False, "make_latest": "true"})
        _release(value, context, body, title, release_id, draft=False)
        value = client.request("GET", f"{API}/releases/{release_id}")
        _release(value, context, body, title, release_id, draft=False)
        _require(_assets(client, release_id, assets, complete=True) == current)
    return {"release_url": f"https://github.com/{REPOSITORY}/releases/tag/{tag}", "tag": tag,
            "source_commit": commit, "assets": [{"name": name, "sha256": hashlib.sha256(payload).hexdigest(),
                                                   "bytes": len(payload)} for name, payload in assets.items()]}


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ReleaseError("release_arguments_invalid")


def main(argv=None):
    parser = _Parser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preflight", action="store_true")
    mode.add_argument("--publish", action="store_true")
    parser.add_argument("--artifacts", type=Path)
    try:
        options = parser.parse_args(argv)
        _require((options.preflight and options.artifacts is None) or (options.publish and options.artifacts is not None))
        context = release_context()
        if options.preflight:
            result = {key: context[key] for key in ("tag", "source_commit")}
        else:
            result = publish_release(context, options.artifacts, GitHubClient(os.environ.get("GITHUB_TOKEN", "")))
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0
    except Exception:
        print("release_error: publication_incomplete; existing drafts are preserved", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
