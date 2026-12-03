"""Temporary SQLite + manual ASGI only: no sockets/lifespan/providers/devices.

All passwords/hashes and persisted caption bodies below are explicit fast fixtures,
not real-password or microphone/model evidence. Actual scrypt coverage belongs to
the application integration suite.
"""
import asyncio
import hashlib
import hmac
import importlib.util
import json
from pathlib import Path
import socket
import sqlite3
import threading
import time
import unittest
from unittest.mock import patch

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from services.api.access import WorkspaceAccess
from services.api.account_security import (AccountSecurity, ChangePassword,
                                           RevokeAllCredentials, install_account_security)
from services.api.content import install_content
from services.api.idempotency import CreationReceipts
from services.api.settings import Settings
from services.api.store import Store, digest
from services.api.streaming import StreamManager

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("account_security_no_socket", ROOT / "tests/api/test_events.py")
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
ORIGIN = "http://127.0.0.1:18930"
CLIENT_ORIGIN = "chrome-extension://explicit-fixture"
OLD = "fixture-old-passphrase"
NEW = "fixture-new-passphrase"
OTHER = "fixture-other-passphrase"
ABSENT = object()


def fast_hash(password):
    return "fixture$" + hashlib.sha256(password.encode("utf-8")).hexdigest()


class FixtureError(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code


class CleanupManager:
    """Models only the required postcommit in-flight cleanup hook, no provider."""
    def __init__(self, store):
        self.store = store
        self.refreshed = []
        self.cleaned = []
        self.contexts = {}
        self.fail_refresh = False

    def refresh_session(self, db, sid):
        if not db.in_transaction:
            raise AssertionError("metadata refresh must share revocation transaction")
        if self.fail_refresh:
            raise RuntimeError("fixture metadata refresh failure")
        self.refreshed.append(sid)
        StreamManager.refresh_session(db, sid)

    async def revoke_credentials(self, credential_hashes):
        if self.store.db.in_transaction:
            raise AssertionError("cleanup awaited inside database transaction")
        if not isinstance(credential_hashes, tuple):
            raise AssertionError("cleanup contract is a detached credential-hash tuple")
        for value in credential_hashes:
            if self.store.one("SELECT hash FROM auth_tokens WHERE hash=?", (value,)):
                raise AssertionError("cleanup ran before credentials committed deleted")
            for track in self.store.all("SELECT * FROM tracks WHERE auth_hash=?", (value,)):
                if track["state"] != "ended" or track["pending_token_hash"] is not None:
                    raise AssertionError("cleanup ran before leases committed invalidated")
        self.cleaned.append(credential_hashes)
        tasks = []
        for tid, context in list(self.contexts.items()):
            if context["auth_hash"] in credential_hashes:
                context["closed"] = True
                context["pending"].clear()
                context["worker"].cancel()
                tasks.append(context["worker"])
                del self.contexts[tid]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)


class AccountSecurityTests(unittest.TestCase):
    def setUp(self):
        for operation in ("bind", "listen", "connect", "connect_ex"):
            guard = patch.object(socket.socket, operation, side_effect=AssertionError("no sockets allowed"))
            guard.start()
            self.addCleanup(guard.stop)
        self.loop = fixture.NoSocketLoop()
        self.addCleanup(self.loop.close)
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.app = FastAPI()  # Deliberately no runtime lifespan.
        self.settings = Settings(client_origins=(CLIENT_ORIGIN,))
        self.manager = CleanupManager(self.store)
        self.crypto_calls = []
        self.verify_action = None
        self.hash_action = None
        self.identity_override = None
        self.identity_flags = []
        self.limit_calls = []
        self.enforce_limit = False
        self.loop_thread = threading.get_ident()
        self.seed()
        WorkspaceAccess(self.store)
        CreationReceipts(self.store, FixtureError)
        install_content(self.app, self.store, self.identity, self.unused_owner, FixtureError)

        @self.app.exception_handler(FixtureError)
        async def failure(request, exc):
            return JSONResponse({"error": {"code": exc.code}}, status_code=exc.status)

        self.security = install_account_security(
            self.app, self.store, self.identity, self.manager, FixtureError,
            self.verify_password, self.hash_password, self.limit, self.settings)
        self.seed_content()

    def seed(self):
        now = time.time()
        for suffix in ("a", "b", "team", "third"):
            self.store.execute("INSERT INTO tenants VALUES(?,?)", ("tenant-" + suffix, "Fixture " + suffix))
        # Deliberately preserve the legacy five-column INSERT protocol.
        for suffix, password in (("a", OLD), ("b", OTHER)):
            self.store.execute("INSERT INTO users VALUES(?,?,?,?,?)",
                               ("user-" + suffix, "tenant-" + suffix, suffix + "@example.test",
                                "Fixture " + suffix, fast_hash(password)))
        self.credentials = {}
        for token, user, kind, expires in (
                ("cookie-a", "a", "cookie", now + 600),
                ("cookie-a-secondary", "a", "cookie", now + 600),
                ("bearer-a", "a", "bearer", now + 600),
                ("bearer-a-secondary", "a", "bearer", now + 600),
                ("expired-a", "a", "bearer", now - 1),
                ("cookie-b", "b", "cookie", now + 600),
                ("bearer-b", "b", "bearer", now + 600)):
            self.credentials[token] = digest(token)
            self.store.execute("INSERT INTO auth_tokens VALUES(?,?,?,?,?)",
                               (digest(token), "user-" + user, kind, "csrf-" + user, expires))
        for sid, owner, tenant in (("own", "a", "a"), ("team", "a", "team"),
                                   ("third", "a", "third"), ("expired", "a", "team"),
                                   ("other", "b", "b")):
            self.store.execute(
                "INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,state,created) "
                "VALUES(?,?,?,?,'conversation','yue-zh-CN','live',?)",
                (sid, "user-" + owner, "tenant-" + tenant, "private fixture title " + sid, now))
            self.store.execute("INSERT INTO usage VALUES(?,?)", (sid, 32000))
        self.owned_tracks = {"created", "active", "draining", "ended", "collector-a", "expired-track"}
        for tid, sid, state, token in (
                ("created", "own", "created", "cookie-a"),
                ("active", "team", "active", "cookie-a-secondary"),
                ("draining", "third", "draining", "bearer-a"),
                ("ended", "team", "ended", "bearer-a-secondary"),
                ("collector-a", "other", "active", "bearer-a"),
                ("expired-track", "team", "created", "expired-a"),
                ("collector-b", "own", "active", "bearer-b"),
                ("other-track", "other", "active", "cookie-b")):
            self.store.execute(
                "INSERT INTO tracks(id,session_id,source_type,client_instance,state,epoch,lease_generation,"
                "last_seen,token_hash,token_expires,origin_scope,auth_hash,pending_token_hash,pending_token_expires) "
                "VALUES(?,?,'mic','private fixture device',?,1,7,?,?,?,'web',?,?,?)",
                (tid, sid, state, now, digest("stream-" + tid), now + 300, digest(token),
                 digest("pending-" + tid), now + 300))
        for iid, sid, revoked, expiry in (("invite-own", "own", 0, now + 600),
                                          ("invite-team", "team", 0, now + 600),
                                          ("invite-third", "third", 0, now + 600),
                                          ("invite-expired", "expired", 0, 0),
                                          ("invite-old", "own", 1, now + 600),
                                          ("invite-other", "other", 0, now + 600)):
            self.store.execute("INSERT INTO invites VALUES(?,?,?,?,?)", (iid, sid, digest(iid), expiry, revoked))
            self.store.execute("INSERT INTO viewer_grants VALUES(?,?,?)", (digest("viewer-" + iid), iid, now + 600))

    def seed_content(self):
        now = time.time()
        for tenant in ("team", "third"):
            self.store.execute("INSERT INTO memberships VALUES(?,?,'org_admin','active',1,?)",
                               ("tenant-" + tenant, "user-a", now))
        self.store.execute("INSERT INTO memberships VALUES('tenant-a','user-b','member','active',1,?)", (now,))
        self.store.execute("INSERT INTO session_roles VALUES('own','user-b','collector',0,1,?)", (now,))
        self.store.execute("INSERT INTO session_roles VALUES('other','user-a','collector',0,1,?)", (now,))
        self.store.execute("INSERT INTO frames VALUES('created',1,'0','0',320,'fixture-frame-hash')")
        self.store.execute(
            "INSERT INTO segments VALUES('segment','own','created',0,20,"
            "'private fixture source','private fixture translation',1,1,1,'fixture-profile','complete')")
        self.store.execute(
            "INSERT INTO human_edits(session_id,segment_id,edit_version,machine_revision,source_revision,"
            "translated_text,author_id) VALUES('own','segment',1,1,1,'private fixture edit','user-a')")
        self.store.execute("INSERT INTO usage_ledger VALUES('private fixture meter','2026-12-01',64000)")
        self.store.execute("INSERT INTO creation_receipts VALUES(?,?,?,?,?,?,?,?,?)",
                           (digest("scope"), "track.create", digest("key"), digest("request"),
                            "own", "created", digest("cookie-a"), now, now + 86400))

    def unused_owner(self, *args, **kwargs):
        raise AssertionError("account security never selects a session owner")

    def verify_password(self, password, encoded):
        self.crypto_calls.append(("verify", threading.get_ident(), self.store.db.in_transaction))
        if self.verify_action:
            self.verify_action()
        return hmac.compare_digest(fast_hash(password), encoded)

    def hash_password(self, password):
        self.crypto_calls.append(("hash", threading.get_ident(), self.store.db.in_transaction))
        if self.hash_action:
            self.hash_action()
        return fast_hash(password)

    def limit(self, request, category, maximum):
        self.limit_calls.append((category, maximum, len(self.crypto_calls)))
        if self.enforce_limit and len(self.limit_calls) > maximum:
            raise FixtureError(429, "rate_limited")

    def identity(self, request, mutation=False, viewer=False):
        self.identity_flags.append((mutation, viewer))
        if self.identity_override is not None:
            return self.identity_override
        authorization = request.headers.get("authorization", "")
        if authorization:
            if not authorization.startswith("Bearer "):
                raise FixtureError(401, "invalid_auth")
            token, kind = authorization[7:], "bearer"
        else:
            token, kind = request.cookies.get(self.settings.cookie_name), "cookie"
        if not token:
            raise FixtureError(401, "authentication_required")
        actor = self.store.one(
            "SELECT a.*,u.tenant_id FROM auth_tokens a JOIN users u ON u.id=a.user_id "
            "WHERE a.hash=? AND a.expires>? AND a.kind=?", (digest(token), time.time(), kind))
        if actor is None:
            raise FixtureError(401, "invalid_auth")
        origin = CLIENT_ORIGIN if kind == "bearer" else ORIGIN
        if request.headers.get("origin") != origin:
            raise FixtureError(403, "origin_forbidden")
        if mutation and kind == "cookie" and request.headers.get("x-csrf-token") != actor["csrf"]:
            raise FixtureError(403, "csrf_invalid")
        return actor

    async def send(self, path="/v1/auth/password", *, body=ABSENT, token="cookie-a", headers=None, **kwargs):
        bearer = token and (token.startswith("bearer") or token.startswith("viewer") or token == "expired-a")
        values = {"Origin": CLIENT_ORIGIN if bearer else ORIGIN, "X-CSRF-Token": "csrf-b" if token == "cookie-b" else "csrf-a"}
        cookies = {}
        if token:
            if bearer:
                values["Authorization"] = "Bearer " + token
            else:
                cookies[self.settings.cookie_name] = token
        values.update(headers or {})
        if body is not ABSENT:
            kwargs["json"] = body
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url=ORIGIN, cookies=cookies) as client:
            return await client.post(path, headers=values, **kwargs)

    def request(self, path="/v1/auth/password", **kwargs):
        return self.loop.run_until_complete(self.send(path, **kwargs))

    def actor(self, token="cookie-a"):
        return self.store.one("SELECT * FROM auth_tokens WHERE hash=?", (digest(token),))

    def state(self):
        names = [row["name"] for row in self.store.all(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        return {name: self.store.all('SELECT * FROM "' + name + '" ORDER BY rowid') for name in names}

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.json(), {"error": {"code": code}})
        self.assertNotIn("set-cookie", response.headers)

    def assert_success(self, response):
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"ok": True, "requires_login": True,
                                           "revoked_credentials": 5, "revoked_viewing_invites": 4})
        self.assertNotIn("set-cookie", response.headers, "Security responses must not erase a subsequent shared-browser login")

    def test_installer_idempotent_schema_and_legacy_users_insert_remains_valid(self):
        routes = tuple(self.app.routes)
        installed = install_account_security(self.app, self.store, None, None, None, None, None, None, None)
        self.assertIs(installed, self.security)
        self.assertIs(self.app.state.account_security, self.security)
        self.assertEqual(routes, tuple(self.app.routes))
        self.assertIn("/v1/auth/password", self.app.openapi()["paths"])
        self.assertIn("/v1/auth/revoke-all", self.app.openapi()["paths"])
        self.assertEqual(len(self.store.all("PRAGMA table_info(users)")), 5)
        epoch = self.store.all("PRAGMA table_info(account_auth_epochs)")[1]
        self.assertEqual((epoch["name"], epoch["type"], epoch["notnull"], epoch["dflt_value"]), ("epoch", "INTEGER", 1, "0"))
        snapshot = self.security.snapshot_user("user-a")
        self.assertEqual(snapshot["auth_epoch"], 0)
        snapshot["auth_epoch"] = 99
        self.assertEqual(self.security.snapshot_user("user-a")["auth_epoch"], 0)
        self.assertIsNone(self.security.snapshot_user("absent-user"))
        self.store.execute("INSERT INTO users VALUES('user-c','tenant-a','c@example.test','Fixture C',?)", (fast_hash(OLD),))
        self.store.execute("INSERT INTO auth_tokens(hash,user_id,kind,csrf,expires) VALUES(?,'user-c','cookie','csrf-c',?)",
                           (digest("cookie-c"), time.time() + 600))
        self.assertEqual(self.security.snapshot_user("user-c")["auth_epoch"], 0)
        result = self.loop.run_until_complete(self.security.revoke_all(self.actor("cookie-c"), OLD, self.manager))
        self.assertEqual(result["revoked_credentials"], 1)
        self.assertEqual(self.security.snapshot_user("user-c")["auth_epoch"], 1)

    def test_openapi_exposes_exact_strict_ui_request_and_redacted_result(self):
        schema = self.app.openapi()
        models = schema["components"]["schemas"]
        for path, model, required in (("/v1/auth/password", "ChangePassword", {"current_password", "new_password"}),
                                      ("/v1/auth/revoke-all", "RevokeAllCredentials", {"current_password"})):
            operation = schema["paths"][path]["post"]
            self.assertTrue(operation["requestBody"]["required"])
            self.assertEqual(operation["requestBody"]["content"]["application/json"]["schema"]["$ref"],
                             "#/components/schemas/" + model)
            self.assertEqual(set(models[model]["required"]), required)
            self.assertEqual(set(models[model]["properties"]), required)
            self.assertIs(models[model]["additionalProperties"], False)
            self.assertEqual(models[model]["properties"]["current_password"]["maxLength"], 1024)
        self.assertEqual(models["ChangePassword"]["properties"]["new_password"]["minLength"], 12)
        self.assertEqual(set(models["AccountSecurityResult"]["properties"]),
                         {"ok", "requires_login", "revoked_credentials", "revoked_viewing_invites"})

    def test_missing_null_extra_and_nonstring_bodies_never_mutate_or_echo_input(self):
        before = self.state()
        for path, bodies in (("/v1/auth/password",
                              [ABSENT, None, [], {}, {"current_password": OLD},
                               {"current_password": OLD, "new_password": NEW, "user_id": "user-b"},
                               {"current_password": 123456, "new_password": NEW},
                               {"current_password": OLD, "new_password": False}]),
                             ("/v1/auth/revoke-all",
                              [ABSENT, None, {}, {"current_password": None},
                               {"current_password": OLD, "new_password": NEW},
                               {"current_password": OLD, "tenant_id": "tenant-b"}])):
            for body in bodies:
                with self.subTest(path=path, body_type=type(body).__name__):
                    self.assert_error(self.request(path, body=body), 422, "invalid_password")
        self.assertEqual(self.state(), before)
        self.assertEqual(self.crypto_calls, [])
        self.assertEqual(self.manager.cleaned, [])

    def test_password_unicode_bounds_control_surrogate_blank_and_exact_equality(self):
        before = self.state()
        for current in ("", " " * 12, "x" * 1025, "fixture\nold", "fixture\x00old", "fixture\x7fold", "\ud800"):
            with self.subTest(which="current", length=len(current)):
                content = json.dumps({"current_password": current, "new_password": NEW})
                self.assert_error(self.request(content=content, headers={"Content-Type": "application/json"}), 422, "invalid_password")
        for new in ("x" * 11, "x" * 1025, "\u2003" * 12, "fixture\nnew-passphrase",
                    "fixture\tnew-passphrase", "fixture\x85new-passphrase", "fixture\ud800new-passphrase"):
            with self.subTest(which="new", length=len(new)):
                content = json.dumps({"current_password": OLD, "new_password": new})
                self.assert_error(self.request(content=content, headers={"Content-Type": "application/json"}), 422, "invalid_password")
        self.assertEqual(self.crypto_calls, [])
        self.assert_error(self.request(body={"current_password": OLD, "new_password": OLD}), 422, "password_unchanged")
        self.assertEqual([kind for kind, _, _ in self.crypto_calls], ["verify"])
        self.assertEqual(self.state(), before)
        maximum = "\U0001f642" * 1024
        self.assertEqual(len(maximum.encode("utf-8")), 4096)
        self.assertEqual(ChangePassword(current_password="x", new_password=maximum).new_password, maximum)
        self.assertEqual(RevokeAllCredentials(current_password=maximum).current_password, maximum)
        with self.assertRaises(ValidationError):
            ChangePassword(current_password="x", new_password=maximum + "x")

    def test_unicode_password_is_not_normalized_or_trimmed(self):
        exact = "  e\u0301-fixture-passphrase  "
        self.store.execute("UPDATE users SET password_hash=? WHERE id='user-a'", (fast_hash(exact),))
        self.assert_error(self.request(body={"current_password": exact.strip(), "new_password": NEW}), 403, "invalid_current_password")
        self.assert_success(self.request(body={"current_password": exact, "new_password": "  \u00e9-fixture-passphrase  "}))
        self.assertEqual(self.security.snapshot_user("user-a")["password_hash"], fast_hash("  \u00e9-fixture-passphrase  "))

    def test_bad_current_password_retains_all_identity_data_and_cookie(self):
        before = self.state()
        for path, body in (("/v1/auth/password", {"current_password": OTHER, "new_password": NEW}),
                           ("/v1/auth/revoke-all", {"current_password": OTHER})):
            self.assert_error(self.request(path, body=body), 403, "invalid_current_password")
        self.assertEqual(self.state(), before)
        self.assertEqual([kind for kind, _, _ in self.crypto_calls], ["verify", "verify"])
        self.assertEqual(self.manager.cleaned, [])

    def test_authentication_csrf_origin_and_viewer_do_not_reach_crypto(self):
        before = self.state()
        cases = [(None, {}, 401, "authentication_required"),
                 ("cookie-a", {"X-CSRF-Token": "wrong"}, 403, "csrf_invalid"),
                 ("cookie-a", {"Origin": "https://foreign.example"}, 403, "origin_forbidden"),
                 ("bearer-a", {"Origin": ORIGIN}, 403, "origin_forbidden"),
                 ("expired-a", {}, 401, "invalid_auth"),
                 ("viewer-invite-own", {}, 401, "invalid_auth")]
        for token, headers, status, code in cases:
            with self.subTest(token=token, code=code):
                self.assert_error(self.request(body={"current_password": OLD, "new_password": NEW},
                                               token=token, headers=headers), status, code)
        self.identity_override = {"viewer_session": "own"}
        self.assert_error(self.request(body={"current_password": OLD, "new_password": NEW}), 401, "invalid_auth")
        self.assertTrue(all(mutation and not viewer for mutation, viewer in self.identity_flags))
        self.assertEqual(self.crypto_calls, [])
        self.assertEqual(self.state(), before)

    def test_other_account_password_cannot_target_or_mutate_another_account(self):
        before = self.state()
        self.assert_error(self.request(token="cookie-b", body={"current_password": OLD, "new_password": NEW}),
                          403, "invalid_current_password")
        self.assert_error(self.request(body={"current_password": OLD, "new_password": NEW, "user_id": "user-b"}),
                          422, "invalid_password")
        self.assertEqual(self.state(), before)

    def test_password_change_globally_revokes_only_own_credentials_and_invites_without_deleting_data(self):
        before = self.state()
        self.assert_success(self.request(body={"current_password": OLD, "new_password": NEW}))
        after = self.state()
        self.assertEqual(self.security.snapshot_user("user-a")["auth_epoch"], 1)
        self.assertEqual(self.security.snapshot_user("user-a")["password_hash"], fast_hash(NEW))
        self.assertEqual(self.security.snapshot_user("user-b")["auth_epoch"], 0)
        self.assertEqual(len(after["auth_tokens"]), 2)
        self.assertTrue(all(row["user_id"] == "user-b" for row in after["auth_tokens"]))
        for track in after["tracks"]:
            original = next(row for row in before["tracks"] if row["id"] == track["id"])
            if track["id"] in self.owned_tracks:
                expected = {**original, "state": "ended", "lease_generation": original["lease_generation"] + 1,
                            "pending_token_hash": None, "pending_token_expires": None}
                self.assertEqual(track, expected)
            else:
                self.assertEqual(track, original, "other people's collector/owner tracks must remain byte-for-byte intact")
        self.assertEqual(set(self.manager.refreshed), {"own", "team", "third", "other"})
        self.assertEqual(len(self.manager.refreshed), 4)
        self.assertEqual({r["id"]: r["state"] for r in after["sessions"]},
                         {"own": "live", "team": "idle", "third": "idle", "expired": "live", "other": "live"})
        self.assertTrue(all(row["revoked"] == 1 for row in after["invites"] if row["session_id"] != "other"))
        self.assertEqual([r["invite_id"] for r in after["viewer_grants"]], ["invite-other"])
        self.assertEqual(self.manager.cleaned, [tuple(sorted(row["hash"] for row in before["auth_tokens"] if row["user_id"] == "user-a"))])
        for table in ("tenants", "memberships", "session_roles", "frames", "segments", "transcript_history",
                      "human_edits", "usage", "usage_ledger", "creation_receipts"):
            self.assertEqual(before[table], after[table], table)
        for session in after["sessions"]:
            original = next(row for row in before["sessions"] if row["id"] == session["id"])
            self.assertEqual({key: value for key, value in session.items() if key not in {"state", "version"}},
                             {key: value for key, value in original.items() if key not in {"state", "version"}})
        self.assertTrue(all(thread != self.loop_thread and not in_transaction for _, thread, in_transaction in self.crypto_calls))
        self.assertEqual(self.limit_calls, [("account-security", 5, 0)])
        self.assertEqual(after["account_security_audit"][0]["action"], "password.changed")

    def test_revoke_all_accepts_bearer_keeps_password_and_rejects_reuse_of_all_old_credentials(self):
        encoded = self.security.snapshot_user("user-a")["password_hash"]
        self.assert_success(self.request("/v1/auth/revoke-all", token="bearer-a", body={"current_password": OLD}))
        self.assertEqual(self.security.snapshot_user("user-a")["password_hash"], encoded)
        self.assertEqual(self.security.snapshot_user("user-a")["auth_epoch"], 1)
        self.assertEqual([kind for kind, _, _ in self.crypto_calls], ["verify"])
        for token in ("cookie-a", "cookie-a-secondary", "bearer-a", "bearer-a-secondary"):
            self.assert_error(self.request("/v1/auth/revoke-all", token=token, body={"current_password": OLD}), 401, "invalid_auth")
        self.assertEqual(self.store.one("SELECT action FROM account_security_audit")["action"], "credentials.revoked")

    def test_limit_runs_before_crypto_shared_between_both_endpoints(self):
        self.enforce_limit = True
        before = self.state()
        for index in range(5):
            path = "/v1/auth/password" if index % 2 else "/v1/auth/revoke-all"
            body = {"current_password": OTHER}
            if path.endswith("password"):
                body["new_password"] = NEW
            self.assert_error(self.request(path, body=body), 403, "invalid_current_password")
        self.assert_error(self.request(body={"current_password": OLD, "new_password": NEW}), 429, "rate_limited")
        self.assertEqual([call[2] for call in self.limit_calls], [0, 1, 2, 3, 4, 5])
        self.assertTrue(all(call[:2] == ("account-security", 5) for call in self.limit_calls))
        self.assertEqual(len(self.crypto_calls), 5)
        self.assertEqual(self.state(), before)

    def test_postcommit_cleanup_discards_own_inflight_and_buffers_not_other_collectors(self):
        async def scenario():
            release = asyncio.Event()
            contexts = []
            for tid, token in (("active", "cookie-a-secondary"), ("collector-b", "bearer-b")):
                context = {"auth_hash": digest(token), "closed": False, "pending": ["fixture pending work"], "published": []}
                async def work(current=context):
                    await release.wait()
                    current["published"].append("fixture completed work")
                context["worker"] = asyncio.create_task(work())
                self.manager.contexts[tid] = context
                contexts.append(context)
            await asyncio.sleep(0)
            response = await self.send(body={"current_password": OLD, "new_password": NEW})
            release.set()
            await asyncio.gather(*(context["worker"] for context in contexts), return_exceptions=True)
            return response, contexts
        response, (own, other) = self.loop.run_until_complete(scenario())
        self.assert_success(response)
        self.assertTrue(own["closed"])
        self.assertEqual(own["pending"], [])
        self.assertEqual(own["published"], [])
        self.assertTrue(own["worker"].cancelled())
        self.assertFalse(other["closed"])
        self.assertEqual(other["published"], ["fixture completed work"])
        self.assertIn("collector-b", self.manager.contexts)
        self.assertNotIn("active", self.manager.contexts)
        self.assertTrue(all(row["lease_generation"] == 8 for row in self.store.all("SELECT * FROM tracks") if row["id"] in self.owned_tracks))

    def test_concurrent_password_cas_only_one_commit_and_one_cleanup(self):
        barrier = threading.Barrier(2, timeout=5)
        self.verify_action = barrier.wait
        async def race():
            return await asyncio.gather(self.send(body={"current_password": OLD, "new_password": NEW}),
                                        self.send(body={"current_password": OLD, "new_password": OTHER}))
        responses = self.loop.run_until_complete(race())
        self.assertEqual(sorted(response.status_code for response in responses), [200, 409])
        conflict = next(response for response in responses if response.status_code != 200)
        self.assert_error(conflict, 409, "account_security_conflict")
        self.assertEqual(self.security.snapshot_user("user-a")["auth_epoch"], 1)
        self.assertIn(self.security.snapshot_user("user-a")["password_hash"], {fast_hash(NEW), fast_hash(OTHER)})
        self.assertEqual(len(self.manager.cleaned), 1)
        self.assertEqual(len(self.store.all("SELECT * FROM account_security_audit")), 1)

    def test_concurrent_revoke_all_epoch_fences_same_hash_snapshot(self):
        barrier = threading.Barrier(2, timeout=5)
        self.verify_action = barrier.wait
        async def race():
            return await asyncio.gather(self.send("/v1/auth/revoke-all", body={"current_password": OLD}),
                                        self.send("/v1/auth/revoke-all", token="bearer-a", body={"current_password": OLD}))
        responses = self.loop.run_until_complete(race())
        self.assertEqual(sorted(response.status_code for response in responses), [200, 409])
        self.assert_error(next(response for response in responses if response.status_code == 409), 409, "account_security_conflict")
        self.assertEqual(self.security.snapshot_user("user-a")["password_hash"], fast_hash(OLD))
        self.assertEqual(self.security.snapshot_user("user-a")["auth_epoch"], 1)
        self.assertEqual(len(self.manager.cleaned), 1)

    def test_hash_or_epoch_changed_during_verify_await_is_conflict_not_overwritten(self):
        for mutation in ("hash", "epoch"):
            with self.subTest(mutation=mutation):
                with self.store.transaction() as db:
                    db.execute("UPDATE users SET password_hash=? WHERE id='user-a'", (fast_hash(OLD),))
                    db.execute("UPDATE account_auth_epochs SET epoch=0 WHERE user_id='user-a'")
                before = self.state()
                if mutation == "hash":
                    self.verify_action = lambda: self.store.execute("UPDATE users SET password_hash=? WHERE id='user-a'", (fast_hash(OTHER),))
                else:
                    self.verify_action = lambda: self.store.execute("UPDATE account_auth_epochs SET epoch=epoch+1 WHERE user_id='user-a'")
                self.assert_error(self.request(body={"current_password": OLD, "new_password": NEW}), 409, "account_security_conflict")
                after = self.state()
                for table in before.keys() - {"users", "account_auth_epochs"}:
                    self.assertEqual(before[table], after[table], table)
                self.assertEqual(self.manager.cleaned, [])

    def test_credential_deleted_expired_or_reassigned_during_verify_cannot_commit(self):
        original = self.actor()
        for mutation in ("delete", "expire", "reassign"):
            with self.subTest(mutation=mutation):
                self.store.execute("INSERT OR REPLACE INTO auth_tokens(hash,user_id,kind,csrf,expires,active_tenant_id) VALUES(?,?,?,?,?,?)",
                                   tuple(original.get(key) for key in ("hash", "user_id", "kind", "csrf", "expires", "active_tenant_id")))
                before = self.state()
                if mutation == "delete":
                    self.verify_action = lambda: self.store.execute("DELETE FROM auth_tokens WHERE hash=?", (original["hash"],))
                elif mutation == "expire":
                    self.verify_action = lambda: self.store.execute("UPDATE auth_tokens SET expires=0 WHERE hash=?", (original["hash"],))
                else:
                    self.verify_action = lambda: self.store.execute("UPDATE auth_tokens SET user_id='user-b' WHERE hash=?", (original["hash"],))
                self.assert_error(self.request(body={"current_password": OLD, "new_password": NEW}), 401, "invalid_auth")
                after = self.state()
                for table in before.keys() - {"auth_tokens"}:
                    self.assertEqual(before[table], after[table], table)
        self.assertEqual(self.manager.cleaned, [])

    def test_password_hash_await_also_rechecks_user_snapshot_and_credential(self):
        self.hash_action = lambda: self.store.execute("UPDATE account_auth_epochs SET epoch=epoch+1 WHERE user_id='user-a'")
        before = self.state()
        self.assert_error(self.request(body={"current_password": OLD, "new_password": NEW}), 409, "account_security_conflict")
        self.assertEqual(self.security.snapshot_user("user-a")["password_hash"], fast_hash(OLD))
        after = self.state()
        for table in before.keys() - {"account_auth_epochs"}:
            self.assertEqual(before[table], after[table], table)
        self.assertEqual(self.manager.cleaned, [])

    def test_audit_insert_failure_rolls_back_password_epoch_credentials_invites_and_tracks(self):
        self.store.execute("CREATE TRIGGER fixture_audit_failure BEFORE INSERT ON account_security_audit BEGIN SELECT RAISE(ABORT,'fixture audit failure'); END")
        before = self.state()
        for path, body in (("/v1/auth/password", {"current_password": OLD, "new_password": NEW}),
                           ("/v1/auth/revoke-all", {"current_password": OLD})):
            with self.subTest(path=path), self.assertRaisesRegex(sqlite3.IntegrityError, "fixture audit failure"):
                self.request(path, body=body)
            self.assertEqual(self.state(), before)
        self.assertEqual(self.manager.cleaned, [])

    def test_metadata_refresh_failure_rolls_back_everything_and_skips_cleanup(self):
        self.manager.fail_refresh = True
        before = self.state()
        with self.assertRaisesRegex(RuntimeError, "fixture metadata refresh failure"):
            self.request(body={"current_password": OLD, "new_password": NEW})
        self.assertEqual(self.state(), before)
        self.assertEqual(self.manager.cleaned, [])

    def test_account_audit_and_response_only_counts_never_password_hash_tokens_path_or_ip(self):
        response = self.request(body={"current_password": OLD, "new_password": NEW})
        self.assert_success(response)
        audit = self.store.all("SELECT * FROM account_security_audit")
        self.assertEqual(len(audit), 1)
        self.assertEqual(set(audit[0]), {"id", "actor_id", "created", "action", "revoked_credentials", "revoked_viewing_invites"})
        self.assertEqual(audit[0]["actor_id"], "user-a")
        self.assertTrue(audit[0]["id"].startswith("asec_"))
        self.assertGreater(audit[0]["created"], 0)
        serialized = response.text + json.dumps(audit)
        for secret in (OLD, NEW, fast_hash(OLD), fast_hash(NEW), "cookie-a", "bearer-a",
                       "127.0.0.1", "/v1/auth/password", "private fixture", digest("cookie-a"), digest("pending-active")):
            self.assertNotIn(secret, serialized)


if __name__ == "__main__":
    unittest.main()
