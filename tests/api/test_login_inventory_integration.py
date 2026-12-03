"""Actual app factory integration over ASGI only, using fake crypto and wires.

No socket/listener/lifespan is started, no inference/audio/native SDK is used.
"""
import asyncio
import importlib.util
from pathlib import Path
import socket
import time
import unittest
from unittest.mock import patch

from services.api.app import APIError
from services.api.store import digest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "login_inventory_account_fixture", ROOT / "tests/api/test_account_security_integration.py")
account_fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(account_fixture)
CURRENT, ORIGIN, CLIENT = account_fixture.CURRENT, account_fixture.ORIGIN, account_fixture.CLIENT


class LoginInventoryIntegrationTests(unittest.TestCase):
    # Reuse helper callbacks, not the old TestCase inheritance/test methods.
    req = account_fixture.AccountIntegrationTests.req
    send = account_fixture.AccountIntegrationTests.send
    seed = account_fixture.AccountIntegrationTests.seed

    def setUp(self):
        for name in ("bind", "listen", "connect", "connect_ex"):
            guard = patch.object(socket.socket, name, side_effect=AssertionError("no sockets allowed"))
            guard.start()
            self.addCleanup(guard.stop)
        account_fixture.AccountIntegrationTests.setUp(self)

    def login_id(self, token=None):
        token = token or self.accounts["a"]["cookie"]
        return self.store.one("SELECT login_id FROM login_inventory WHERE auth_hash=?", (digest(token),))["login_id"]

    def revoke_body(self, token=None, password=CURRENT):
        return {"login_id": self.login_id(token), "current_password": password, "confirmed": True}

    def client_login(self):
        response = self.req("POST", "/v1/auth/client-login", token=None, headers={"Origin": CLIENT},
                            body={"email": "a@example.test", "password": CURRENT})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["access_token"]

    def test_registration_cookie_and_client_issuance_record_precise_timestamp_atomically(self):
        a = self.accounts["a"]
        row = self.store.one("SELECT a.*,l.created_at,l.login_id FROM auth_tokens a JOIN login_inventory l "
                             "ON l.auth_hash=a.hash WHERE a.hash=?", (digest(a["cookie"]),))
        self.assertEqual(row["expires"] - row["created_at"], self.app.state.settings.auth_ttl_seconds)
        self.assertGreater(row["created_at"], 0)
        original = self.app.state.login_inventory.record
        calls = []
        def capture(db, token_hash, created_at):
            self.assertTrue(db.in_transaction)
            self.assertIsNotNone(db.execute("SELECT hash FROM auth_tokens WHERE hash=?", (token_hash,)).fetchone())
            calls.append((token_hash, created_at))
            return original(db, token_hash, created_at)
        with patch.object(self.app.state.login_inventory, "record", side_effect=capture):
            token = self.client_login()
        self.assertEqual(len(calls), 1)
        value = self.store.one("SELECT a.expires,l.created_at FROM auth_tokens a JOIN login_inventory l "
                               "ON l.auth_hash=a.hash WHERE a.hash=?", (digest(token),))
        self.assertEqual(value["created_at"], calls[0][1])
        self.assertEqual(value["expires"] - value["created_at"], self.app.state.settings.client_ttl_seconds)

    def test_issue_metadata_failure_rolls_back_auth_insert(self):
        before_auth = self.store.all("SELECT * FROM auth_tokens ORDER BY hash")
        before_metadata = self.store.all("SELECT * FROM login_inventory ORDER BY login_id")
        with patch.object(self.app.state.login_inventory, "record", side_effect=APIError(500, "fixture_record_failed")):
            response = self.req("POST", "/v1/auth/login", token=None,
                                body={"email": "a@example.test", "password": CURRENT})
        self.assertEqual(response.status_code, 500, response.text)
        self.assertNotIn("set-cookie", response.headers)
        self.assertEqual(self.store.all("SELECT * FROM auth_tokens ORDER BY hash"), before_auth)
        self.assertEqual(self.store.all("SELECT * FROM login_inventory ORDER BY login_id"), before_metadata)

    def test_normal_cookie_bearer_list_works_without_content_and_never_echoes_private_identity(self):
        token = self.client_login()
        for credentials in ({}, {"token": None, "bearer": token}):
            response = self.req("GET", "/v1/auth/logins", **credentials)
            self.assertEqual(response.status_code, 200, response.text)
            page = response.json()
            self.assertEqual(len(page["logins"]), 2)
            self.assertEqual(sum(row["is_current"] for row in page["logins"]), 1)
            self.assertEqual(response.headers["cache-control"], "no-store")
            for row in page["logins"]:
                self.assertEqual(set(row), {"login_id", "kind", "created_at", "expires_at", "is_current"})
            for value in (self.accounts["a"]["cookie"], token, digest(token), self.accounts["a"]["user"]["id"],
                          self.accounts["a"]["tenant"]["id"], self.accounts["a"]["csrf"]):
                self.assertNotIn(value, response.text)
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM sessions")["n"], 0)

    def test_cookie_csrf_and_origin_bearer_origin_native_rules_preserved(self):
        token = self.client_login()
        body = self.revoke_body(token)
        for headers, code in (({"X-CSRF-Token": "bad-fixture"}, "csrf_invalid"),
                              ({"Origin": "https://forbidden.example"}, "origin_forbidden")):
            response = self.req("POST", "/v1/auth/logins/revoke", body=body, headers=headers)
            self.assertEqual(response.status_code, 403, response.text)
            self.assertEqual(response.json()["error"]["code"], code)
        response = self.req("GET", "/v1/auth/logins", token=None, bearer=token,
                            headers={"Origin": "https://forbidden.example"})
        self.assertEqual(response.status_code, 403)
        native_settings = self.app.state.settings.allow_native_clients
        object.__setattr__(self.app.state.settings, "allow_native_clients", True)
        try:
            async def native():
                import httpx
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url=ORIGIN) as client:
                    return await client.get("/v1/auth/logins", headers={"Authorization": "Bearer " + token})
            self.assertEqual(self.loop.run_until_complete(native()).status_code, 200)
        finally:
            object.__setattr__(self.app.state.settings, "allow_native_clients", native_settings)

    def test_account_recovery_allows_removed_selected_workspace_for_list_and_revoke(self):
        a = self.accounts["a"]
        token = self.client_login()
        self.store.execute("INSERT INTO tenants VALUES('team','Fixture team')")
        self.store.execute("INSERT INTO memberships VALUES('team',?,'member','removed',1,?)",
                           (a["user"]["id"], time.time()))
        self.store.execute("UPDATE auth_tokens SET active_tenant_id='team' WHERE hash=?", (digest(a["cookie"]),))
        response = self.req("GET", "/v1/auth/logins")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.req("POST", "/v1/auth/logins/revoke", body=self.revoke_body(token)).status_code, 200)
        self.assertEqual(self.req("GET", "/v1/auth/me").status_code, 200)
        self.store.execute("UPDATE memberships SET status='removed' WHERE user_id=?", (a["user"]["id"],))
        self.assertEqual(self.req("GET", "/v1/auth/logins").status_code, 403)

    def test_target_revoke_uses_real_manager_stops_only_selected_stream_and_preserves_peers_and_content(self):
        context, wire, meter = self.seed()
        # seed() inserts a legacy bearer; listing backfills its unknown creation time.
        before = {name: self.store.all("SELECT * FROM " + name) for name in
                  ("invites", "viewer_grants", "segments", "usage", "usage_ledger")}
        body = self.revoke_body()
        response = self.req("POST", "/v1/auth/logins/revoke", body=body)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"ok": True, "revoked_login_id": body["login_id"], "requires_login": True,
                                           "revoked_tracks": 1, "scope": "selected_credential_only"})
        self.assertTrue(context.superseded)
        self.assertTrue(context.ended.is_set())
        self.assertTrue(context.queue.empty())
        self.assertNotIn("track-a", self.app.state.streams.connections)
        self.assertEqual(self.store.one("SELECT state,lease_generation,pending_token_hash FROM tracks WHERE id='track-a'"),
                         {"state": "ended", "lease_generation": 2, "pending_token_hash": None})
        for tid in ("track-b", "track-bearer"):
            self.assertEqual(self.store.one("SELECT state,lease_generation FROM tracks WHERE id=?", (tid,)),
                             {"state": "active", "lease_generation": 1})
        for name, values in before.items():
            self.assertEqual(self.store.all("SELECT * FROM " + name), values, name)
        self.assertEqual(self.req("GET", "/v1/auth/me").status_code, 401)
        self.assertEqual(self.req("GET", "/v1/auth/me", token=None, bearer="fixture-bearer-A").status_code, 200)
        self.assertEqual(self.req("GET", "/v1/auth/me", token="b").status_code, 200)
        self.assertEqual(self.app.state.account_security.snapshot_user(self.accounts["a"]["user"]["id"])["auth_epoch"], 0)

    def test_wrong_password_missing_foreign_and_viewer_errors_preserve_current_identity(self):
        self.seed()
        good = self.revoke_body()
        wrong = self.req("POST", "/v1/auth/logins/revoke", body={**good, "current_password": "wrong fixture password"})
        self.assertEqual((wrong.status_code, wrong.json()["error"]["code"]), (403, "invalid_current_password"))
        self.assertNotIn("wrong fixture password", wrong.text)
        foreign = self.login_id(self.accounts["b"]["cookie"])
        for value in (foreign, "opaque-unknown"):
            response = self.req("POST", "/v1/auth/logins/revoke", body={**good, "login_id": value})
            self.assertEqual((response.status_code, response.json()["error"]["code"]), (404, "login_not_found"))
        self.assertEqual(self.req("GET", "/v1/auth/logins", token=None, bearer="fixture-viewer-grant").status_code, 401)
        self.assertEqual(self.req("GET", "/v1/auth/me").status_code, 200)
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM login_inventory_audit")["n"], 0)

    def test_late_self_revoke_response_does_not_clear_successor_cookie(self):
        body = self.revoke_body()
        wait, started = asyncio.Event(), asyncio.Event()
        original = self.app.state.streams.revoke_credentials
        async def cleanup(hashes):
            self.assertFalse(self.store.db.in_transaction)
            started.set()
            await wait.wait()
            await original(hashes)
        async def exercise():
            import httpx
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url=ORIGIN) as client:
                client.cookies.set("cav_session", self.accounts["a"]["cookie"], domain="127.0.0.1", path="/")
                with patch.object(self.app.state.streams, "revoke_credentials", side_effect=cleanup):
                    pending = asyncio.create_task(client.post("/v1/auth/logins/revoke",
                        headers={"Origin": ORIGIN, "X-CSRF-Token": self.accounts["a"]["csrf"]}, json=body))
                    try:
                        await asyncio.wait_for(started.wait(), 3)
                        login = await client.post("/v1/auth/login", headers={"Origin": ORIGIN},
                                                  json={"email": "a@example.test", "password": CURRENT})
                        self.assertEqual(login.status_code, 200, login.text)
                        successor = client.cookies.get("cav_session")
                        wait.set()
                        result = await asyncio.wait_for(pending, 3)
                        self.assertEqual(result.status_code, 200, result.text)
                        self.assertTrue(result.json()["requires_login"])
                        self.assertNotIn("set-cookie", result.headers)
                        self.assertEqual(client.cookies.get("cav_session"), successor)
                        self.assertEqual((await client.get("/v1/auth/me")).status_code, 200)
                    finally:
                        wait.set()
                        if not pending.done():
                            pending.cancel()
                        await asyncio.gather(pending, return_exceptions=True)
        self.loop.run_until_complete(asyncio.wait_for(exercise(), 8))

    def test_after_selected_revoke_existing_revoke_all_still_cascades_remaining_inventory(self):
        token = self.client_login()
        result = self.req("POST", "/v1/auth/logins/revoke", body=self.revoke_body(token))
        self.assertEqual(result.status_code, 200, result.text)
        self.assertFalse(result.json()["requires_login"])
        self.assertEqual(self.req("GET", "/v1/auth/me").status_code, 200)
        response = self.req("POST", "/v1/auth/revoke-all", body={"current_password": CURRENT})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["revoked_credentials"], 1)
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM login_inventory l JOIN auth_tokens a ON a.hash=l.auth_hash "
                                       "WHERE a.user_id=?", (self.accounts["a"]["user"]["id"],))["n"], 0)
        self.assertIsNotNone(self.store.one("SELECT login_id FROM login_inventory WHERE auth_hash=?",
                                           (digest(self.accounts["b"]["cookie"]),)))

    def test_security_ingress_bounds_invalid_utf8_control_json_duplicate_fields_and_password_no_echo(self):
        import httpx
        login_id = self.login_id()
        payloads = [(b"x" * 65537, 413),
                    (b'{"login_id":"a","current_password":"bad","confirmed":true,"confirmed":true}', 400),
                    (b'{"current_password":"\xff"}', 400),
                    (b'{"login_id":"' + login_id.encode("ascii") + b'","current_password":"private invalid","confirmed":1}', 422)]
        async def exercise():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url=ORIGIN,
                                         cookies={"cav_session": self.accounts["a"]["cookie"]}) as client:
                for payload, expected in payloads:
                    response = await client.post("/v1/auth/logins/revoke", content=payload,
                        headers={"Origin": ORIGIN, "Content-Type": "application/json",
                                 "X-CSRF-Token": self.accounts["a"]["csrf"]})
                    self.assertEqual(response.status_code, expected, response.text)
                    self.assertNotIn("private invalid", response.text)
                    self.assertNotIn(CURRENT, response.text)
        self.loop.run_until_complete(exercise())
        self.assertEqual(self.req("GET", "/v1/auth/me").status_code, 200)


if __name__ == "__main__":
    unittest.main()
