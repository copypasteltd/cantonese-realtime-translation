"""Eight LOCAL demo boundary checks: in-process ASGI only, no lifespan/listeners."""
import asyncio
import contextlib
import importlib.util
import io
from pathlib import Path
import socket
import sys
import types
import unittest
from unittest.mock import Mock, patch

import httpx

from tooling import demo_site as demo

ROOT = Path(__file__).resolve().parents[2]


class DemoSiteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # No test may bind a socket or fall back to an actual outbound connection.
        self.block_bind = patch.object(socket.socket, "bind", side_effect=AssertionError("no test listener"))
        self.block_connect = patch.object(socket.socket, "connect", side_effect=AssertionError("no test network"))
        self.block_bind.start()
        self.block_connect.start()
        self.addCleanup(self.block_connect.stop)
        self.addCleanup(self.block_bind.stop)
        self.app = demo.create_demo_app()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app, client=("127.0.0.1", 49100)),
                                        base_url=demo.DEMO_ORIGIN, headers={"Origin": demo.DEMO_ORIGIN})

    async def asyncTearDown(self):
        await self.client.aclose()
        self.assertIsNone(self.app.state.streams.reaper)
        self.assertFalse(self.app.state.streams.tasks)
        self.assertFalse(self.app.state.streams.connections)
        self.app.state.store.db.close()

    async def login(self, client=None):
        response = await (client or self.client).post("/v1/auth/login", json={
            "email": demo.DEMO_EMAIL, "password": demo.DEMO_PASSWORD})
        self.assertEqual(response.status_code, 200)
        return response.json()

    async def test_01_import_has_no_runtime_side_effects_and_cli_requires_both_gates(self):
        spec = importlib.util.spec_from_file_location("demo_import_boundary", ROOT / "tooling/demo_site.py")
        module = importlib.util.module_from_spec(spec)
        with patch("sqlite3.connect", side_effect=AssertionError("import opened DB")), \
                patch.object(Path, "read_text", side_effect=AssertionError("import read data")), \
                patch.object(asyncio, "create_task", side_effect=AssertionError("import spawned task")):
            spec.loader.exec_module(module)
        server = types.SimpleNamespace(run=Mock())
        app_marker = object()
        with patch.dict(sys.modules, {"uvicorn": server}), patch.object(module, "create_demo_app", return_value=app_marker) as factory:
            for argv, flag in (([], "0"), (["--authorized-demo"], "0"), ([], "1"),
                               (["--authorized-demo", "--host", "0.0.0.0"], "1"),
                               (["--authorized-demo", "--port", "18930"], "1")):
                with patch.dict("os.environ", {"CANTO_DEMO_AUTHORIZED": flag}), contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        module.main(argv)
                factory.assert_not_called()
                server.run.assert_not_called()
            with patch.dict("os.environ", {"CANTO_DEMO_AUTHORIZED": "1"}):
                self.assertEqual(module.main(["--authorized-demo"]), 0)
            self.assertEqual(server.run.call_args.kwargs["host"], "127.0.0.1")
            self.assertEqual(server.run.call_args.kwargs["port"], 18780)
            self.assertFalse(server.run.call_args.kwargs["access_log"])
            self.assertFalse(server.run.call_args.kwargs["proxy_headers"])

    async def test_02_factory_seeds_memory_only_synthetic_rows_not_audio_or_credentials(self):
        store = self.app.state.store
        self.assertEqual(self.app.state.settings.db_path, ":memory:")
        self.assertIsInstance(self.app.state.provider, demo.DisabledDemoProvider)
        self.assertEqual(store.db.execute("PRAGMA database_list").fetchone()[2], "")
        self.assertEqual(store.one("SELECT COUNT(*) AS n FROM users")["n"], 28)
        self.assertEqual(store.one("SELECT COUNT(*) AS n FROM session_roles")["n"], 27)
        self.assertEqual(store.one("SELECT COUNT(*) AS n FROM auth_tokens")["n"], 0)
        self.assertEqual(store.one("SELECT COUNT(*) AS n FROM frames")["n"], 0)
        self.assertEqual(store.one("SELECT SUM(sample_count) AS n FROM usage")["n"], 0)
        self.assertTrue(all(row["state"] == "ended" for row in store.all("SELECT state FROM tracks")))
        from services.api.app import password_verify
        owner = store.one("SELECT password_hash FROM users WHERE id=?", (demo.DEMO_USER_ID,))
        self.assertTrue(owner["password_hash"].startswith("scrypt$16384$8$1$"))
        self.assertTrue(password_verify(demo.DEMO_PASSWORD, owner["password_hash"]))
        self.assertTrue(all("SYNTHETIC" in row["source_text"] for row in store.all("SELECT source_text FROM segments")))
        self.assertEqual(store.one("SELECT COUNT(*) AS n FROM transcript_history WHERE segment_id=?", (demo.DEMO_SEGMENT_ID,))["n"], 27)
        self.assertEqual(store.one("SELECT COUNT(*) AS n FROM human_edits")["n"], 27)

    async def test_03_real_cookie_login_identity_and_csrf_protect_real_admin_routes(self):
        self.assertEqual((await self.client.get("/v1/auth/me")).status_code, 401)
        auth = await self.login()
        cookie = self.client.cookies.get("cav_session")
        self.assertTrue(cookie)
        identity = (await self.client.get("/v1/auth/me")).json()
        self.assertEqual(identity["user"]["id"], demo.DEMO_USER_ID)
        self.assertEqual(identity["tenant"]["id"], demo.DEMO_TENANT_ID)
        self.assertEqual(identity["csrf"], auth["csrf"])
        forbidden = await self.client.post("/v1/workspaces", json={"name": "SYNTHETIC CSRF check"})
        self.assertEqual(forbidden.status_code, 403)
        created = await self.client.post("/v1/workspaces", json={"name": "SYNTHETIC CSRF check"}, headers={"X-CSRF-Token": auth["csrf"]})
        self.assertEqual(created.status_code, 201)
        workspace = (await self.client.get("/v1/workspaces")).json()
        self.assertEqual(workspace["active_tenant_id"], demo.DEMO_TENANT_ID)
        self.assertEqual(workspace["workspaces"][0]["role"], "org_admin")
        members = await self.client.get(f"/v1/workspaces/{demo.DEMO_TENANT_ID}/members?page_size=20&after=0")
        self.assertEqual(members.status_code, 200)
        self.assertEqual(len(members.json()["members"]), 20)
        self.assertIsNotNone(members.json()["directory_page"]["next"])
        self.assertNotIn("/_demo/login", [getattr(route, "path", "") for route in self.app.routes])
        self.assertIn((await self.client.post("/_demo/login", json={})).status_code, (404, 405))

    async def test_04_production_bearer_role_paging_history_and_glossary_are_live_asgi(self):
        response = await self.client.post("/v1/auth/client-login", json={"email": demo.DEMO_EMAIL, "password": demo.DEMO_PASSWORD})
        self.assertEqual(response.status_code, 200)
        token = response.json()["access_token"]
        headers = {"Authorization": "Bearer " + token}
        root = "/v1/sessions/" + demo.DEMO_SESSION_ID
        snapshot = (await self.client.get(root, headers=headers)).json()
        self.assertTrue(snapshot["permissions"]["owner"])
        self.assertFalse(snapshot["completed"])
        self.assertEqual(len(snapshot["segments"]), 6)
        first = (await self.client.get(root + "/roles?page_size=20&after=0", headers=headers)).json()
        self.assertEqual(len(first["roles"]), 20)
        metadata = first["directory_page"]
        second = (await self.client.get(root + "/roles?page_size=20&after=" + metadata["next"] + "&directory_version=" + metadata["version"], headers=headers)).json()
        self.assertEqual(len(second["roles"]), 7)
        self.assertIsNone(second["directory_page"]["next"])
        self.assertEqual(second["directory_page"]["previous"], "0")
        row = second["roles"][0]
        saved = await self.client.post(root + "/roles", headers=headers, json={"user_id": row["user_id"], "role": row["role"], "expected_version": row["version"], "revoked": True})
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["role"]["version"], 2)
        glossary = (await self.client.get(root + "/glossary", headers=headers)).json()
        self.assertTrue(glossary["override"])
        self.assertEqual(glossary["applies_to"], "future_segments")
        self.assertEqual(len(glossary["entries"]), 2)
        history = (await self.client.get(root + "/segments/" + demo.DEMO_SEGMENT_ID + "/history", headers=headers)).json()
        self.assertEqual(len(history["history"]), 27)
        self.assertEqual(len(history["human_edits"]), 27)
        self.assertTrue(all("SYNTHETIC" in entry["source_text"] for entry in history["human_edits"]))

    async def test_05_capabilities_stay_not_ready_and_every_inference_method_raises(self):
        health = (await self.client.get("/health")).json()
        self.assertEqual(health["status"], "not_ready")
        self.assertFalse(health["provider_ready"])
        caps = (await self.client.get("/v1/capabilities")).json()
        for flag in ("ready", "provider_ready", "translation", "streaming_asr", "partial_captions", "draft_translation"):
            self.assertFalse(caps[flag])
        self.assertEqual(caps["profile"], "local-demo-disabled")
        provider = self.app.state.provider
        for action, args in ((provider.transcribe, (b"", 0, 0)), (provider.translate, ("SYNTHETIC",)),
                             (provider.open_online, ("session", "track", 0))):
            with self.assertRaises(AssertionError):
                await action(*args)

    async def test_06_all_track_posts_and_stream_websockets_fail_before_handlers_or_audio(self):
        for path in ("/v1/sessions/unknown/tracks", f"/v1/sessions/{demo.DEMO_SESSION_ID}/tracks",
                     f"/v1/sessions/{demo.DEMO_SESSION_ID}/tracks/any/control", "/v1/sessions/unknown/tracks/"):
            response = await self.client.post(path, content=b"not even JSON")
            self.assertEqual(response.status_code, 403)
            self.assertEqual(response.json()["error"]["code"], "demo_capture_disabled")
        for path in ("/v1/stream", "/v1/streams", "/v1/streams/any"):
            messages = []
            async def receive():
                raise AssertionError("demo must refuse before reading websocket/audio")
            async def send(message):
                messages.append(message)
            await self.app({"type": "websocket", "path": path, "client": ("127.0.0.1", 49100),
                            "headers": [(b"host", b"127.0.0.1:18780"), (b"origin", demo.DEMO_ORIGIN.encode())]}, receive, send)
            self.assertEqual(messages, [{"type": "websocket.close", "code": 4403, "reason": "demo_capture_disabled"}])
        self.assertEqual(self.app.state.store.one("SELECT COUNT(*) AS n FROM tracks")["n"], 1)
        self.assertEqual(self.app.state.store.one("SELECT COUNT(*) AS n FROM frames")["n"], 0)

    async def test_07_actual_production_web_is_served_with_external_css_banner_and_media_ban(self):
        original = (ROOT / "apps/web/dist/index.html").read_text(encoding="utf-8")
        for path in ("/", "/view"):
            response = await self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertIn(demo.DEMO_LABEL, response.text)
            self.assertEqual(response.text.count('id="local-demo-banner"'), 1)
            without = response.text.replace(demo.DEMO_BANNER, "").replace('<link rel="stylesheet" href="/_demo/banner.css">', "")
            self.assertEqual(without, original)
            self.assertEqual(int(response.headers["content-length"]), len(response.content))
            self.assertNotIn("unsafe-inline", response.headers["content-security-policy"])
            self.assertIn("microphone=()", response.headers["permissions-policy"])
            self.assertIn("display-capture=()", response.headers["permissions-policy"])
        css = await self.client.get("/_demo/banner.css")
        self.assertEqual(css.status_code, 200)
        self.assertIn("position: fixed", css.text)
        self.assertEqual((await self.client.get("/app.mjs")).content, (ROOT / "apps/web/dist/app.mjs").read_bytes())
        self.assertEqual((await self.client.get("/styles.css")).content, (ROOT / "apps/web/dist/styles.css").read_bytes())

    async def test_08_harness_is_honest_actual_modules_and_remote_host_origin_are_refused(self):
        response = await self.client.get("/_demo/extension")
        self.assertEqual(response.status_code, 200)
        self.assertIn(demo.DEMO_LABEL, response.text)
        self.assertIn("Extension UI HARNESS", response.text)
        self.assertIn("mocked Chrome messaging", response.text)
        self.assertIn("NOT a loaded extension", response.text)
        self.assertNotIn('src="sidepanel.mjs"', response.text)
        self.assertIn('src="/_demo/host.mjs"', response.text)
        for name in ("session-management.mjs", "management-panel.mjs", "role-pages.mjs", "sidepanel.css"):
            actual = await self.client.get("/_demo/extension-assets/" + name)
            self.assertEqual(actual.status_code, 200)
            self.assertEqual(actual.content, (ROOT / "apps/chrome-extension/dist" / name).read_bytes())
        script = (await self.client.get("/_demo/host.mjs")).text
        self.assertIn("createSessionManagementPanel", script)
        self.assertIn("/v1/auth/client-login", script)
        for forbidden in ("localStorage", "sessionStorage", "getUserMedia", "getDisplayMedia", "chrome.runtime", "tabCapture"):
            self.assertNotIn(forbidden, script)
        for headers in ({"Host": "evil.example:18780"}, {"Origin": "https://evil.example"}):
            denied = await self.client.get("/", headers=headers)
            self.assertEqual(denied.status_code, 403)
            self.assertEqual(denied.json()["error"]["code"], "demo_loopback_only")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app, client=("192.0.2.4", 1234)), base_url=demo.DEMO_ORIGIN) as remote:
            denied = await remote.get("/")
            self.assertEqual(denied.status_code, 403)
            self.assertEqual(denied.json()["error"]["code"], "demo_loopback_only")


if __name__ == "__main__":
    unittest.main()
