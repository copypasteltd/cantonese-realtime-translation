"""Pure in-process ASGI/SQLite fixtures; no sockets, lifespan, audio or models.

Password callbacks are deliberately fake and only exercise credential boundaries.
"""
import asyncio
import importlib.util
import json
from pathlib import Path
import socket
import threading
import time
import unittest
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from services.api.access import WorkspaceAccess
from services.api.account_security import install_account_security
from services.api.login_inventory import install_login_inventory
from services.api.settings import Settings
from services.api.store import Store, digest
from services.api.streaming import StreamManager

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("login_inventory_no_socket", ROOT / "tests/api/test_events.py")
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
ORIGIN = "http://127.0.0.1:18930"
CLIENT = "chrome-extension://fixture-login-inventory"
PASSWORD = "fixture current password"
ABSENT = object()


class FixtureError(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code


class Manager:
    def __init__(self, store):
        self.store, self.refreshed, self.cleaned = store, [], []
        self.fail_refresh = False
        self.cleanup = None

    def refresh_session(self, db, session_id):
        if not db.in_transaction:
            raise AssertionError("refresh must be atomic")
        if self.fail_refresh:
            raise RuntimeError("fixture refresh failure")
        self.refreshed.append(session_id)
        StreamManager.refresh_session(db, session_id)

    async def revoke_credentials(self, hashes):
        if self.store.db.in_transaction or not isinstance(hashes, tuple):
            raise AssertionError("cleanup must be a detached post-commit tuple")
        for value in hashes:
            if self.store.one("SELECT hash FROM auth_tokens WHERE hash=?", (value,)):
                raise AssertionError("credential not deleted before cleanup")
            if self.store.one("SELECT id FROM tracks WHERE auth_hash=? AND state!='ended'", (value,)):
                raise AssertionError("track lease not invalidated before cleanup")
        self.cleaned.append(hashes)
        if self.cleanup:
            await self.cleanup(hashes)


class LoginInventoryTests(unittest.TestCase):
    def setUp(self):
        for name in ("bind", "listen", "connect", "connect_ex"):
            guard = patch.object(socket.socket, name, side_effect=AssertionError("no sockets allowed"))
            guard.start()
            self.addCleanup(guard.stop)
        self.loop = fixture.NoSocketLoop()
        self.addCleanup(self.loop.close)
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.app = FastAPI()
        self.settings = Settings(client_origins=(CLIENT,))
        self.crypto, self.flags, self.limits = [], [], []
        self.verify_action = None
        self.loop_thread = threading.get_ident()
        now = time.time()
        for name in ("a", "b"):
            self.store.execute("INSERT INTO tenants VALUES(?,?)", ("tenant-" + name, "Fixture " + name))
            self.store.execute("INSERT INTO users VALUES(?,?,?,?,?)",
                               ("user-" + name, "tenant-" + name, name + "@example.test", "Fixture " + name,
                                "fixture-hash:" + PASSWORD))
        for token, user, kind, expiry in (
                ("cookie-a", "a", "cookie", now + 600),
                ("cookie-a-other", "a", "cookie", now + 700),
                ("bearer-a", "a", "bearer", now + 800),
                ("expired-a", "a", "bearer", now - 1),
                ("cookie-b", "b", "cookie", now + 900)):
            # Historical five-column raw INSERT must remain valid before Access migration.
            self.store.execute("INSERT INTO auth_tokens VALUES(?,?,?,?,?)",
                               (digest(token), "user-" + user, kind, "csrf-" + user, expiry))
        WorkspaceAccess(self.store)
        self.manager = Manager(self.store)

        @self.app.exception_handler(FixtureError)
        async def error(request, exc):
            return JSONResponse({"error": {"code": exc.code}}, status_code=exc.status)

        self.security = install_account_security(
            self.app, self.store, self.identity, self.manager, FixtureError,
            self.verify_password, lambda password: "fixture-hash:" + password, self.limit, self.settings)
        self.service = install_login_inventory(
            self.app, self.store, self.identity, self.manager, FixtureError, self.limit)
        self.seed_content(now)

    def seed_content(self, now):
        for name in ("own", "other"):
            self.store.execute(
                "INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,state,created) "
                "VALUES(?,'user-a','tenant-a',?,'meeting','yue-zh-CN','live',?)",
                (name, "private fixture title " + name, now))
            self.store.execute("INSERT INTO usage VALUES(?,160)", (name,))
        for tid, sid, state, token in (
                ("target-created", "own", "created", "bearer-a"),
                ("target-active", "other", "active", "bearer-a"),
                ("target-draining", "own", "draining", "bearer-a"),
                ("target-ended", "own", "ended", "bearer-a"),
                ("self-active", "own", "active", "cookie-a"),
                ("peer-active", "own", "active", "cookie-b"),
                ("other-login", "own", "active", "cookie-a-other")):
            self.store.execute(
                "INSERT INTO tracks(id,session_id,source_type,client_instance,state,epoch,lease_generation,"
                "last_seen,token_hash,token_expires,origin_scope,auth_hash,pending_token_hash,pending_token_expires) "
                "VALUES(?,?,'mic','private fixture',?,1,4,?,'fixture-stream',?,'web',?,'pending-fixture',?)",
                (tid, sid, state, now, now + 300, digest(token), now + 300))
        self.store.execute("INSERT INTO segments VALUES('seg','own','self-active',0,20,"
                           "'private fixture source','private fixture translation',1,1,1,'fixture','complete')")
        self.store.execute("INSERT INTO invites VALUES('invite','own','fixture-invite',?,0)", (now + 600,))
        self.store.execute("INSERT INTO viewer_grants VALUES(?,'invite',?)", (digest("viewer-a"), now + 600))
        self.store.execute("INSERT INTO usage_ledger VALUES('fixture-meter','2026-12-01',160)")

    def verify_password(self, password, encoded):
        self.crypto.append((threading.get_ident(), self.store.db.in_transaction, password))
        if self.verify_action:
            self.verify_action()
        return encoded == "fixture-hash:" + password

    def limit(self, request, category, maximum):
        self.limits.append((category, maximum, len(self.crypto)))

    def identity(self, request, mutation=False, viewer=False):
        self.flags.append((mutation, viewer))
        authorization = request.headers.get("authorization", "")
        token = authorization[7:] if authorization.startswith("Bearer ") else request.cookies.get("cav_session")
        kind = "bearer" if authorization else "cookie"
        actor = self.store.one(
            "SELECT a.*,u.tenant_id FROM auth_tokens a JOIN users u ON u.id=a.user_id "
            "WHERE a.hash=? AND a.expires>? AND a.kind=?", (digest(token or ""), time.time(), kind))
        if actor is None:
            raise FixtureError(401, "invalid_auth")
        if request.headers.get("origin") != (CLIENT if kind == "bearer" else ORIGIN):
            raise FixtureError(403, "origin_forbidden")
        if mutation and kind == "cookie" and request.headers.get("x-csrf-token") != actor["csrf"]:
            raise FixtureError(403, "csrf_invalid")
        return actor

    async def send(self, method="GET", path="/v1/auth/logins", *, token="cookie-a", body=ABSENT, headers=None):
        bearer = token and (token.startswith("bearer") or token.startswith("viewer") or token.startswith("expired"))
        values = {"Origin": CLIENT if bearer else ORIGIN, "X-CSRF-Token": "csrf-b" if token == "cookie-b" else "csrf-a"}
        cookies = {}
        if bearer:
            values["Authorization"] = "Bearer " + token
        elif token:
            cookies["cav_session"] = token
        values.update(headers or {})
        payload = {}
        if body is not ABSENT:
            values["Content-Type"] = "application/json"
            payload["content"] = json.dumps(body, ensure_ascii=True, separators=(",", ":")).encode("ascii")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url=ORIGIN, cookies=cookies) as client:
            return await client.request(method, path, headers=values, **payload)

    def req(self, *args, **kwargs):
        return self.loop.run_until_complete(self.send(*args, **kwargs))

    def metadata(self):
        result = self.req()
        self.assertEqual(result.status_code, 200, result.text)
        return {row["auth_hash"]: row["login_id"] for row in self.store.all("SELECT * FROM login_inventory")}

    def body(self, token="bearer-a", **changes):
        value = {"login_id": self.metadata()[digest(token)], "current_password": PASSWORD, "confirmed": True}
        value.update(changes)
        return value

    def post(self, body=None, **kwargs):
        return self.req("POST", "/v1/auth/logins/revoke", body=body or self.body(), **kwargs)

    def actor(self, token="cookie-a"):
        return self.store.one("SELECT a.*,u.tenant_id FROM auth_tokens a JOIN users u ON u.id=a.user_id WHERE hash=?",
                              (digest(token),))

    def error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.json(), {"error": {"code": code}})
        self.assertNotIn("set-cookie", response.headers)

    def test_installer_schema_idempotence_cascade_and_no_auth_column_changes(self):
        routes = tuple(self.app.routes)
        self.assertIs(install_login_inventory(self.app, None, None, None, None, None), self.service)
        self.assertEqual(tuple(self.app.routes), routes)
        self.assertEqual(len(self.store.all("PRAGMA table_info(users)")), 5)
        self.assertEqual(len(self.store.all("PRAGMA table_info(auth_tokens)")), 6)
        self.assertIs(self.service.account_security, self.security)
        ids = self.metadata()
        self.store.execute("DELETE FROM auth_tokens WHERE hash=?", (digest("cookie-a-other"),))
        self.assertIsNone(self.store.one("SELECT login_id FROM login_inventory WHERE login_id=?", (ids[digest("cookie-a-other")],)))
        self.assertIn("/v1/auth/logins/revoke", self.app.openapi()["paths"])

    def test_new_record_is_independent_precise_and_rolled_back_with_credential(self):
        now = time.time()
        with self.store.transaction() as db:
            db.execute("INSERT INTO auth_tokens(hash,user_id,kind,expires) VALUES(?,'user-a','bearer',?)", (digest("issued"), now + 900))
            login_id = self.service.record(db, digest("issued"), now)
        self.assertNotEqual(login_id, digest("issued"))
        self.assertNotEqual(login_id, "issued")
        self.assertEqual(self.store.one("SELECT created_at FROM login_inventory WHERE login_id=?", (login_id,))["created_at"], now)
        with self.assertRaises(RuntimeError):
            with self.store.transaction() as db:
                db.execute("INSERT INTO auth_tokens(hash,user_id,kind,expires) VALUES(?,'user-a','bearer',?)", (digest("rollback"), now + 900))
                self.service.record(db, digest("rollback"), now)
                raise RuntimeError("fixture rollback")
        self.assertIsNone(self.store.one("SELECT hash FROM auth_tokens WHERE hash=?", (digest("rollback"),)))
        self.assertIsNone(self.store.one("SELECT auth_hash FROM login_inventory WHERE auth_hash=?", (digest("rollback"),)))
        with self.assertRaises(RuntimeError):
            self.service.record(self.store.db, digest("issued"), now)

    def test_list_exact_public_page_and_real_current_cookie(self):
        response = self.req()
        self.assertEqual(response.status_code, 200, response.text)
        page = response.json()
        self.assertEqual(set(page), {"logins", "limit", "next_after", "scope", "device_identity"})
        self.assertEqual((page["limit"], page["next_after"], page["scope"], page["device_identity"]),
                         (50, None, "account_credentials", "not_attested"))
        self.assertEqual(len(page["logins"]), 3)
        for row in page["logins"]:
            self.assertEqual(set(row), {"login_id", "kind", "created_at", "expires_at", "is_current"})
            self.assertIsNone(row["created_at"])
            self.assertIs(type(row["is_current"]), bool)
            self.assertGreater(row["expires_at"], time.time())
        current = [row for row in page["logins"] if row["is_current"]]
        self.assertEqual(len(current), 1)
        self.assertEqual(current[0]["kind"], "cookie")
        self.assertEqual(self.crypto, [])
        self.assertEqual(self.flags, [(False, False)])

    def test_bearer_identity_marks_actual_credential_and_missing_viewer_never_grants(self):
        response = self.req(token="bearer-a")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["kind"] for row in response.json()["logins"] if row["is_current"]], ["bearer"])
        for token in (None, "viewer-a", "expired-a"):
            self.error(self.req(token=token), 401, "invalid_auth")
            self.error(self.post(body={"login_id": "unknown", "current_password": PASSWORD, "confirmed": True}, token=token), 401, "invalid_auth")

    def test_page_keyset_uses_lookahead_and_removed_cursor_still_continues(self):
        ids = self.metadata()
        expected = sorted(ids[digest(token)] for token in ("cookie-a", "cookie-a-other", "bearer-a"))
        first = self.req(path="/v1/auth/logins?limit=2").json()
        self.assertEqual([row["login_id"] for row in first["logins"]], expected[:2])
        self.assertEqual(first["next_after"], expected[1])
        next_page = self.req(path="/v1/auth/logins?limit=2&after=" + first["next_after"]).json()
        self.assertEqual([row["login_id"] for row in next_page["logins"]], expected[2:])
        self.assertIsNone(next_page["next_after"])
        # A cursor is a position, not an existence/account capability check.
        self.assertEqual(self.req(path="/v1/auth/logins?after=zzzz").json()["logins"], [])
        noncurrent = next(row for row in first["logins"] if not row["is_current"])
        self.store.execute("DELETE FROM auth_tokens WHERE hash=(SELECT auth_hash FROM login_inventory WHERE login_id=?)", (noncurrent["login_id"],))
        self.assertEqual(self.req(path="/v1/auth/logins?after=" + noncurrent["login_id"]).status_code, 200)

    def test_list_caps_fifty_and_emits_last_id_only_if_more(self):
        self.metadata()
        now = time.time()
        with self.store.transaction() as db:
            for index in range(51):
                token_hash = digest("fixture-large-" + str(index))
                db.execute("INSERT INTO auth_tokens(hash,user_id,kind,expires) VALUES(?,'user-a','bearer',?)", (token_hash, now + 600))
                self.service.record(db, token_hash, now)
        page = self.req().json()
        self.assertEqual(len(page["logins"]), 50)
        self.assertEqual(len({row["login_id"] for row in page["logins"]}), 50)
        self.assertEqual(page["next_after"], page["logins"][-1]["login_id"])
        last = self.req(path="/v1/auth/logins?after=" + page["next_after"]).json()
        self.assertEqual(len(last["logins"]), 4)
        self.assertIsNone(last["next_after"])

    def test_limit_after_and_query_fields_are_strict_canonical_complete_matches(self):
        queries = ["limit=0", "limit=51", "limit=01", "limit=+1", "limit=1.0", "limit=1e1", "limit=",
                   "limit=1&limit=2", "after=", "after=a%0A", "after=a%2Fb", "after=%C3%A9",
                   "after=" + "a" * 129, "after=a&after=b", "unknown=x"]
        for query in queries:
            with self.subTest(query=query):
                self.error(self.req(path="/v1/auth/logins?" + query), 422, "invalid_login_query")
        self.assertEqual(self.req(path="/v1/auth/logins?limit=1&after=" + "a" * 128).status_code, 200)

    def test_legacy_backfill_is_stable_nullable_account_only_and_accepts_exact_cap(self):
        first = self.metadata()
        self.assertNotIn(digest("cookie-b"), first)
        self.assertEqual(len(first), 4)
        self.assertEqual(self.metadata(), first)
        self.assertTrue(all(row["created_at"] is None for row in self.store.all("SELECT * FROM login_inventory")))
        now = time.time()
        with self.store.transaction() as db:
            for index in range(1000):
                db.execute("INSERT INTO auth_tokens(hash,user_id,kind,expires) VALUES(?,'user-a','bearer',?)",
                           (digest("cap-" + str(index)), now + 600))
        self.assertEqual(self.req().status_code, 200)
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM login_inventory")["n"], 1004)

    def test_backfill_overflow_is_explicit_413_and_rolls_back_without_truncation(self):
        now = time.time()
        with self.store.transaction() as db:
            for index in range(1000):
                db.execute("INSERT INTO auth_tokens(hash,user_id,kind,expires) VALUES(?,'user-a','bearer',?)",
                           (digest("overflow-" + str(index)), now + 600))
        self.error(self.req(), 413, "inventory_limit")
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM login_inventory")["n"], 0)
        self.assertIsNotNone(self.actor())

    def test_invalid_stored_timestamps_fail_closed_no_nonfinite_json(self):
        ids = self.metadata()
        target = ids[digest("bearer-a")]
        for expiry in (float("inf"), 253402300800.0):
            self.store.execute("UPDATE auth_tokens SET expires=? WHERE hash=?", (expiry, digest("bearer-a")))
            self.error(self.req(), 500, "invalid_login_inventory")
        self.store.execute("UPDATE auth_tokens SET expires=? WHERE hash=?", (time.time() + 600, digest("bearer-a")))
        self.store.execute("UPDATE login_inventory SET created_at=? WHERE login_id=?", (time.time() + 700, target))
        self.error(self.req(), 500, "invalid_login_inventory")

    def test_post_exact_fields_confirmation_and_password_errors_are_redacted(self):
        good = self.body()
        invalid = [{}, {**good, "extra": PASSWORD}, {**good, "confirmed": False},
                   {**good, "confirmed": 1}, {**good, "confirmed": "true"},
                   {**good, "login_id": "bad\n"}, {**good, "login_id": 1}]
        invalid += [{**good, "current_password": value} for value in
                    ("", "  ", "a\x00b", "a\ud800b", "x" * 1025, 42, None)]
        for value in invalid:
            with self.subTest(fields=tuple(value)):
                response = self.req("POST", "/v1/auth/logins/revoke", body=value)
                self.error(response, 422, "invalid_login_request")
                self.assertNotIn(PASSWORD, response.text)
                self.assertNotIn("current_password", response.text)
        self.assertEqual(self.crypto, [])
        self.assertIsNotNone(self.actor("bearer-a"))

    def test_password_preserves_unicode_spelling_and_spaces_without_normalization(self):
        literal = "  e\u0301\U0001f600 exact fixture  "
        self.store.execute("UPDATE users SET password_hash=? WHERE id='user-a'", ("fixture-hash:" + literal,))
        response = self.post(body=self.body(current_password=literal))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.crypto[-1][2], literal)
        self.assertFalse(response.json()["requires_login"])

    def test_wrong_password_preserves_credentials_and_audit_without_echo(self):
        response = self.post(body=self.body(current_password="wrong private fixture password"))
        self.error(response, 403, "invalid_current_password")
        self.assertNotIn("wrong private", response.text)
        self.assertIsNotNone(self.actor())
        self.assertIsNotNone(self.actor("bearer-a"))
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM login_inventory_audit")["n"], 0)
        self.assertEqual(self.manager.cleaned, [])

    def test_missing_foreign_and_stale_target_share_identical_404(self):
        ids = self.metadata()
        self.req(token="cookie-b")
        foreign = self.store.one("SELECT login_id FROM login_inventory WHERE auth_hash=?", (digest("cookie-b"),))["login_id"]
        stale = ids[digest("cookie-a-other")]
        self.store.execute("DELETE FROM auth_tokens WHERE hash=?", (digest("cookie-a-other"),))
        for target in ("not-known", foreign, stale):
            self.error(self.post(body={"login_id": target, "current_password": PASSWORD, "confirmed": True}), 404, "login_not_found")
        self.assertIsNotNone(self.actor("cookie-b"))
        self.assertEqual(self.manager.cleaned, [])

    def test_targeted_revoke_only_nonended_tracks_lease_pending_and_preserves_other_data(self):
        body = self.body()
        untouched = {name: self.store.all("SELECT * FROM " + name) for name in
                     ("invites", "viewer_grants", "segments", "usage", "usage_ledger", "users", "account_auth_epochs")}
        ended = self.store.one("SELECT * FROM tracks WHERE id='target-ended'")
        others = self.store.all("SELECT * FROM tracks WHERE auth_hash!=?", (digest("bearer-a"),))
        response = self.post(body=body)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"ok": True, "revoked_login_id": body["login_id"], "requires_login": False,
                                           "revoked_tracks": 3, "scope": "selected_credential_only"})
        self.assertNotIn("set-cookie", response.headers)
        for tid in ("target-created", "target-active", "target-draining"):
            self.assertEqual(self.store.one("SELECT state,lease_generation,pending_token_hash,pending_token_expires FROM tracks WHERE id=?", (tid,)),
                             {"state": "ended", "lease_generation": 5, "pending_token_hash": None, "pending_token_expires": None})
        self.assertEqual(self.store.one("SELECT * FROM tracks WHERE id='target-ended'"), ended)
        self.assertEqual(self.store.all("SELECT * FROM tracks WHERE auth_hash!=?", (digest("bearer-a"),)), others)
        for name, before in untouched.items():
            self.assertEqual(self.store.all("SELECT * FROM " + name), before, name)
        self.assertEqual(set(self.manager.refreshed), {"own", "other"})
        self.assertEqual(self.manager.cleaned, [(digest("bearer-a"),)])
        self.assertIsNone(self.actor("bearer-a"))
        self.assertIsNone(self.store.one("SELECT login_id FROM login_inventory WHERE login_id=?", (body["login_id"],)))
        self.assertIsNotNone(self.actor())
        self.assertIsNotNone(self.actor("cookie-a-other"))

    def test_self_revoke_receipt_requires_login_and_never_set_cookie(self):
        body = self.body("cookie-a")
        result = self.post(body=body)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertTrue(result.json()["requires_login"])
        self.assertEqual(result.json()["revoked_tracks"], 1)
        self.assertNotIn("set-cookie", result.headers)
        self.error(self.req(), 401, "invalid_auth")
        self.assertIsNotNone(self.actor("bearer-a"))
        self.assertEqual(self.security.snapshot_user("user-a")["auth_epoch"], 0)

    def test_password_crypto_runs_offloop_outside_transaction_then_cleanup_postcommit(self):
        response = self.post()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(self.crypto), 1)
        thread, transaction, _ = self.crypto[0]
        self.assertNotEqual(thread, self.loop_thread)
        self.assertFalse(transaction)
        self.assertEqual(self.flags[-1], (True, False))
        self.assertEqual(self.limits, [("account-security", 5, 0)])

    def test_epoch_or_password_race_after_verification_returns_409_without_target_mutation(self):
        body = self.body()
        for change in ("epoch", "password"):
            def concurrent_change():
                if change == "epoch":
                    self.store.execute("UPDATE account_auth_epochs SET epoch=epoch+1 WHERE user_id='user-a'")
                else:
                    self.store.execute("UPDATE users SET password_hash='changed-fixture-password' WHERE id='user-a'")
            self.verify_action = concurrent_change
            self.error(self.post(body=body), 409, "account_security_conflict")
            self.assertIsNotNone(self.actor("bearer-a"))
        self.assertEqual(self.manager.cleaned, [])

    def test_removed_or_expired_caller_after_password_await_returns_401(self):
        body = self.body()
        for expiry in (False, True):
            with self.subTest(expiry=expiry):
                self.store.execute("INSERT OR REPLACE INTO auth_tokens(hash,user_id,kind,csrf,expires) "
                                   "VALUES(?,'user-a','cookie','csrf-a',?)", (digest("cookie-a"), time.time() + 600))
                self.verify_action = (lambda: self.store.execute("UPDATE auth_tokens SET expires=0 WHERE hash=?", (digest("cookie-a"),))) if expiry else (
                    lambda: self.store.execute("DELETE FROM auth_tokens WHERE hash=?", (digest("cookie-a"),)))
                self.error(self.post(body=body), 401, "invalid_auth")
                self.assertIsNotNone(self.actor("bearer-a"))
        self.assertEqual(self.manager.cleaned, [])

    def test_scope_switch_during_verify_is_fenced_but_home_recovery_is_permitted(self):
        body = self.body()
        self.store.execute("INSERT INTO tenants VALUES('team','Fixture team')")
        self.store.execute("INSERT INTO memberships VALUES('team','user-a','member','active',1,?)", (time.time(),))
        self.verify_action = lambda: self.store.execute("UPDATE auth_tokens SET active_tenant_id='team' WHERE hash=?", (digest("cookie-a"),))
        self.error(self.post(body=body), 403, "workspace_changed")
        self.verify_action = None
        self.store.execute("UPDATE memberships SET status='removed' WHERE tenant_id='team'")
        self.assertEqual(self.post(body=body).status_code, 200)

    def test_final_list_caller_and_epoch_fence_prevents_publish_and_backfill_commit(self):
        original = self.service._public_row
        for change in ("caller", "epoch"):
            self.store.execute("DELETE FROM login_inventory")
            actor = self.actor()
            changed = False
            def mutate(row, captured):
                nonlocal changed
                value = original(row, captured)
                if not changed:
                    changed = True
                    if change == "caller":
                        self.store.execute("DELETE FROM auth_tokens WHERE hash=?", (actor["hash"],))
                    else:
                        self.store.execute("UPDATE account_auth_epochs SET epoch=epoch+1 WHERE user_id='user-a'")
                return value
            with patch.object(self.service, "_public_row", side_effect=mutate):
                self.error(self.req(), 401 if change == "caller" else 409,
                           "invalid_auth" if change == "caller" else "account_security_conflict")
            self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM login_inventory")["n"], 0)
            self.assertIsNotNone(self.actor())

    def test_refresh_failure_rolls_back_target_delete_tracks_audit_and_metadata(self):
        body = self.body()
        before = self.store.all("SELECT * FROM tracks")
        self.manager.fail_refresh = True
        with self.assertRaises(RuntimeError):
            self.post(body=body)
        self.assertIsNotNone(self.actor("bearer-a"))
        self.assertEqual(self.store.all("SELECT * FROM tracks"), before)
        self.assertIsNotNone(self.store.one("SELECT login_id FROM login_inventory WHERE login_id=?", (body["login_id"],)))
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM login_inventory_audit")["n"], 0)
        self.assertEqual(self.manager.cleaned, [])

    def test_cleanup_cancels_inflight_and_cannot_affect_new_or_other_credentials(self):
        body = self.body()
        async def exercise():
            emitted = []
            ready = asyncio.Event()
            async def worker():
                ready.set()
                await asyncio.Event().wait()
                emitted.append("must never publish")
            task = asyncio.create_task(worker())
            await ready.wait()
            async def cleanup(hashes):
                self.assertEqual(hashes, (digest("bearer-a"),))
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                now = time.time()
                with self.store.transaction() as db:
                    db.execute("INSERT INTO auth_tokens(hash,user_id,kind,expires) VALUES(?,'user-a','bearer',?)",
                               (digest("new-successor"), now + 600))
                    self.service.record(db, digest("new-successor"), now)
            self.manager.cleanup = cleanup
            result = await self.send("POST", "/v1/auth/logins/revoke", body=body)
            self.assertTrue(task.cancelled())
            self.assertEqual(emitted, [])
            return result
        result = self.loop.run_until_complete(exercise())
        self.assertEqual(result.status_code, 200, result.text)
        self.assertIsNotNone(self.actor("new-successor"))
        self.assertIsNotNone(self.actor("cookie-a-other"))

    def test_audit_contains_only_opaque_identity_user_count_no_hash_token_password_or_retries(self):
        body = self.body()
        first = self.post(body=body)
        self.assertEqual(first.status_code, 200)
        self.error(self.post(body=body), 404, "login_not_found")
        audit = self.store.all("SELECT * FROM login_inventory_audit")
        self.assertEqual(len(audit), 1)
        self.assertEqual(set(audit[0]), {"id", "actor_id", "login_id", "revoked_tracks", "created"})
        self.assertEqual((audit[0]["actor_id"], audit[0]["login_id"], audit[0]["revoked_tracks"]),
                         ("user-a", body["login_id"], 3))
        public = first.text + json.dumps(audit)
        for value in (PASSWORD, "bearer-a", "cookie-a", digest("bearer-a"), "private fixture source", "csrf-a"):
            self.assertNotIn(value, public)
        self.assertEqual(self.manager.cleaned, [(digest("bearer-a"),)])


if __name__ == "__main__":
    unittest.main()
