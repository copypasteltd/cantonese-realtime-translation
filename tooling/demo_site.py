"""Explicitly authorized LOCAL, NON-MODEL publication demo; never a production entry point.

Importing this module opens no files, sockets, browser, devices or model providers.
create_demo_app() uses the production API and lead-built Web distribution, plus
RAM-only, visibly synthetic fixtures. Only the coordinating parent starts/stops
the CLI and captures media. No real recognition/native acceptance is implied.
"""
from __future__ import annotations

import argparse
import ipaddress
import os
from pathlib import Path
import re
import time

DEMO_HOST = "127.0.0.1"
DEMO_PORT = 18780
DEMO_ORIGIN = f"http://{DEMO_HOST}:{DEMO_PORT}"
# PUBLIC disposable fixture credentials, deliberately NOT production secrets.
DEMO_EMAIL = "demo@example.test"
DEMO_PASSWORD = "PUBLIC-local-demo-18780"
DEMO_USER_ID = "usr_demo_owner"
DEMO_TENANT_ID = "ten_demo_synthetic"
DEMO_SESSION_ID = "ses_demo_synthetic"
DEMO_SEGMENT_ID = "seg_demo_001"
DEMO_LABEL = (
    "LOCAL DEMO · Synthetic seeded text · No audio/model · "
    "Not production/native acceptance"
)
DEMO_BANNER = (
    '<aside id="local-demo-banner" role="note" aria-label="Local non-model demo">'
    + DEMO_LABEL + '</aside>'
)
BANNER_CSS = """
html { scroll-padding-top: 7rem; }
body { padding-top: 4.5rem !important; }
#local-demo-banner {
  position: fixed; top: 0; left: 0; right: 0; z-index: 2147483647;
  min-height: 3.25rem; display: flex; align-items: center; justify-content: center;
  padding: .7rem 1rem; border-bottom: 3px solid #e8b449; background: #25364b;
  color: #fff6d9; font: 600 14px/1.45 system-ui, sans-serif; text-align: center;
}
body.demo-extension > header, body.demo-extension > footer,
body.demo-extension main > section:not(#management-panel),
body.demo-extension main > #status { display: none !important; }
body.demo-extension #demo-extension-host { padding: 16px 20px; }
body.demo-extension #demo-extension-host h1 { font-size: 20px; }
body.demo-extension #demo-extension-host p { font-size: 14px; }
body.demo-extension main { max-width: 780px; margin: 0 auto; }
@media (max-width: 640px) { body { padding-top: 6.5rem !important; } }
"""

# This host runs ONLY the actual extension management panel + management worker
# module, NOT the real MV3 service worker/sidepanel entrypoint. No Chrome shim,
# permission/capture/offscreen API, token storage, or audio module is installed.
EXTENSION_HOST_JS = r"""
import {createSessionManagement} from '/_demo/extension-assets/session-management.mjs';
import {createSessionManagementPanel} from '/_demo/extension-assets/management-panel.mjs';
const status = document.getElementById('demo-extension-status');
const connect = document.getElementById('demo-connect');
let context = null, scope = {}, generation = 0, panel = null;
const fail = code => Object.assign(new Error(code), {code});
const same = captured => !!context && captured.base === context.base &&
  captured.auth.token === context.auth.token && captured.auth.generation === generation &&
  captured.sessionId === context.sessionId && captured.tenantId === context.tenantId;
const manager = createSessionManagement({
  fetcher: (url, options) => {
    if (new URL(url, location.origin).origin !== location.origin) throw fail('manage_forbidden');
    return fetch(url, options);
  },
  capture: async () => {
    if (!context) throw fail('manage_login_required');
    return structuredClone(context);
  },
  guard: async captured => { if (!same(captured)) throw fail('manage_scope_changed'); },
  identity: async captured => same(captured),
  credentialIdentity: async captured => same(captured),
  syncWorkspace: async (captured, read) => {
    const value = await read('/v1/workspaces');
    if (value.active_tenant_id !== captured.tenantId ||
        !value.workspaces.some(row => row.id === captured.tenantId)) throw fail('manage_scope_changed');
  },
  unauthorized: async captured => {
    if (!same(captured)) return false;
    context = null; scope = {}; generation++; panel?.reset(); return true;
  },
  denied: async captured => {
    if (!same(captured)) return false;
    scope = {...scope, owner: false, read: false}; panel?.reset(); return true;
  },
  expired: async () => { scope = {...scope, sessionExpired: true}; panel?.update(); }
});
panel = createSessionManagementPanel({document, window,
  send: (type, payload) => manager.handle({type, ...payload}), getScope: () => scope});
connect.addEventListener('click', async () => {
  if (context) return;
  connect.disabled = true;
  try {
    // PUBLIC fixture identity through the real production client-login endpoint.
    // The resulting bearer lives only in this closure; never URL/storage/logs.
    const response = await fetch('/v1/auth/client-login', {method: 'POST',
      headers: {'Content-Type': 'application/json'}, credentials: 'omit',
      cache: 'no-store', redirect: 'error',
      body: JSON.stringify({email: 'demo@example.test', password: 'PUBLIC-local-demo-18780'})});
    if (!response.ok) throw fail('manage_login_required');
    const login = await response.json();
    const auth = {token: login.access_token, generation: ++generation,
      expiresAt: Date.now() + login.expires_in * 1000, userId: login.user.id};
    const snapshotResponse = await fetch('/v1/sessions/ses_demo_synthetic', {
      headers: {Authorization: 'Bearer ' + auth.token}, credentials: 'omit', cache: 'no-store'});
    if (!snapshotResponse.ok) throw fail('manage_forbidden');
    const snapshot = await snapshotResponse.json();
    context = {base: location.origin, auth, tenantId: snapshot.tenant_id, sessionId: snapshot.id};
    scope = {authenticated: true, base: location.origin, authGeneration: generation,
      uiGeneration: 1, tenantId: snapshot.tenant_id, sessionId: snapshot.id,
      owner: snapshot.permissions.owner === true, read: snapshot.permissions.read === true,
      idle: true, snapshotFresh: true, sessionExpiryKnown: true,
      sessionExpired: snapshot.expires_at !== null && snapshot.expires_at * 1000 <= Date.now(),
      sessionState: snapshot.state, completed: snapshot.completed,
      allTracksEnded: snapshot.tracks.every(track => track.state === 'ended')};
    panel.update();
    status.textContent = 'Synthetic local demo connected through production API. Explicitly Load one card; no automatic card read. Chrome messaging is mocked.';
  } catch {
    context = null; scope = {}; panel.reset(); connect.disabled = false;
    status.textContent = 'Local demo login failed. No provider, capture or retry was started.';
  }
});
window.addEventListener('pagehide', () => {
  panel.destroy(); manager.invalidate(); context = null; scope = {}; generation++;
}, {once: true});
"""


class DisabledDemoProvider:
    """No network transport exists here; any inference attempt is a test failure."""

    async def health(self):
        return {"ready": False, "profile": "local-demo-disabled", "streaming_asr": False}

    async def transcribe(self, *args, **kwargs):
        raise AssertionError("demo_capture_disabled: no transcription permitted")

    async def translate(self, *args, **kwargs):
        raise AssertionError("demo_capture_disabled: no translation permitted")

    async def open_online(self, *args, **kwargs):
        raise AssertionError("demo_capture_disabled: no online provider permitted")


class DemoBoundaryMiddleware:
    """Outer ASGI guard: loopback only, no capture, and honest HTML labelling.

    Buffers only small HTML responses (including FileResponse body chunks); API,
    CSS, JS, exports and events stream unmodified. Only fixed markup is injected.
    Production CSP remains intact: our CSS is a same-origin external resource.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        from services.api.security import CSP, error_response

        async def reject(code):
            if scope["type"] == "websocket":
                # Reject before accept: ASGI servers produce HTTP 403, not a live WS.
                return await send({"type": "websocket.close", "code": 4403, "reason": code})
            response = error_response(403, code)
            response.headers.update({"Content-Security-Policy": CSP,
                                     "Cache-Control": "no-store",
                                     "X-Content-Type-Options": "nosniff",
                                     "Referrer-Policy": "no-referrer",
                                     "Permissions-Policy": "microphone=(), camera=(), display-capture=()"})
            await response(scope, receive, send)

        peer = (scope.get("client") or ("", 0))[0]
        try:
            local = ipaddress.ip_address(peer).is_loopback
        except ValueError:
            local = False
        headers = scope.get("headers", [])
        hosts = [value.decode("latin-1").lower() for key, value in headers if key.lower() == b"host"]
        origins = [value.decode("latin-1") for key, value in headers if key.lower() == b"origin"]
        if not local or hosts != [f"{DEMO_HOST}:{DEMO_PORT}"] or (origins and origins != [DEMO_ORIGIN]):
            return await reject("demo_loopback_only")
        path = scope.get("path", "")
        if (scope["type"] == "websocket" and path.startswith("/v1/stream")
                or scope["type"] == "http" and scope.get("method") == "POST"
                and re.fullmatch(r"/v1/sessions/[^/]+/tracks(?:/.*)?", path)):
            return await reject("demo_capture_disabled")
        if scope["type"] == "websocket":
            return await self.app(scope, receive, send)
        # StaticFiles may otherwise use an optional file-send extension that skips
        # response.body messages. Disable it for this tiny local wrapper only.
        scope = {**scope, "extensions": {key: value for key, value in scope.get("extensions", {}).items()
                                         if key != "http.response.pathsend"}}
        start, chunks, html = None, [], False

        async def labelled(message):
            nonlocal start, html
            if message["type"] == "http.response.start":
                values = [(key, value) for key, value in message.get("headers", [])
                          if key.lower() not in (b"permissions-policy", b"cache-control")]
                values.extend([(b"permissions-policy", b"microphone=(), camera=(), display-capture=()"),
                               (b"cache-control", b"no-store")])
                start = {**message, "headers": values}
                html = message["status"] == 200 and scope.get("method") != "HEAD" and any(
                    key.lower() == b"content-type" and value.lower().startswith(b"text/html")
                    for key, value in values)
                if not html:
                    await send(start)
                return
            if message["type"] == "http.response.body" and html:
                chunks.append(message.get("body", b""))
                if message.get("more_body", False):
                    return
                body = b"".join(chunks)
                body = body.replace(b"</head>", b'<link rel="stylesheet" href="/_demo/banner.css"></head>', 1)
                body = re.sub(rb"(<body\b[^>]*>)", lambda match: match[1] + DEMO_BANNER.encode("utf-8"), body, count=1)
                start["headers"] = [(key, value) for key, value in start["headers"]
                                    if key.lower() not in (b"content-length", b"etag", b"last-modified")]
                start["headers"].append((b"content-length", str(len(body)).encode("ascii")))
                await send(start)
                return await send({"type": "http.response.body", "body": body})
            await send(message)

        await self.app(scope, receive, labelled)


def _seed_synthetic(app):
    """Seed text-only records, never audio frames, usage, real identities or models."""
    from services.api.app import password_hash
    from services.api.store import digest

    store, now = app.state.store, time.time()
    encoded = password_hash(DEMO_PASSWORD)
    with store.transaction() as db:
        db.execute("INSERT INTO tenants VALUES(?,?)", (DEMO_TENANT_ID, "SYNTHETIC · 本机演示工作空间"))
        db.execute("INSERT INTO users VALUES(?,?,?,?,?)", (
            DEMO_USER_ID, DEMO_TENANT_ID, DEMO_EMAIL, "PUBLIC DEMO · 合成管理员", encoded))
        db.execute("INSERT INTO memberships VALUES(?,?,'org_admin','active',1,?)", (DEMO_TENANT_ID, DEMO_USER_ID, now))
        for index in range(1, 28):
            user_id = f"usr_demo_member_{index:02d}"
            db.execute("INSERT INTO users VALUES(?,?,?,?,?)", (
                user_id, DEMO_TENANT_ID, f"synthetic{index:02d}@example.test", f"SYNTHETIC · 合成成员 {index:02d}", encoded))
            db.execute("INSERT INTO memberships VALUES(?,?,'member','active',1,?)", (DEMO_TENANT_ID, user_id, now + index))
        for sid, title, scenario, completed, offset in (
            (DEMO_SESSION_ID, "SYNTHETIC · 逐段审校与角色分页演示", "meeting", 0, 0),
            ("ses_demo_archive", "SYNTHETIC · 已完成会议（非识别记录）", "meeting", 1, 3600),
            ("ses_demo_conversation", "SYNTHETIC · 对话示例（无音频）", "conversation", 0, 7200),
        ):
            db.execute("INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,state,completed,created,expires_at) VALUES(?,?,?,?,?,'yue-zh-CN','idle',?,?,?)", (
                sid, DEMO_USER_ID, DEMO_TENANT_ID, title, scenario, completed, now - offset, now + 30 * 86400))
            db.execute("INSERT INTO usage(session_id,sample_count) VALUES(?,0)", (sid,))
        for index in range(1, 28):
            db.execute("INSERT INTO session_roles VALUES(?,?,?,?,?,?)", (
                DEMO_SESSION_ID, f"usr_demo_member_{index:02d}", ("viewer", "collector", "controller")[(index - 1) % 3],
                0, 1, now + index))
        # An ended metadata-only track is needed by the real segment FK. Neither
        # frames nor PCM nor live stream credentials are ever seeded.
        db.execute("INSERT INTO tracks(id,session_id,source_type,client_instance,state,epoch,last_seen,token_hash,token_expires,origin_scope) VALUES(?,?,'mic','SYNTHETIC-no-device','ended',1,?,?,0,'web')", (
            "trk_demo_metadata_only", DEMO_SESSION_ID, now, digest("not-an-issued-demo-stream-token")))
        texts = (
            ("SYNTHETIC · 合成示例：今日我哋只演示字幕审校界面，冇录音。", "合成示例：今天只演示字幕审校界面，没有录音。"),
            ("SYNTHETIC · 合成示例：请先睇原稿，再核对人工稿嘅版本。", "合成示例：请先查看原稿，再核对人工稿版本。"),
            ("SYNTHETIC · 合成示例：呢度嘅成员同会话全部都係临时资料。", "合成示例：这里的成员与会话全部是临时资料。"),
            ("SYNTHETIC · 合成示例：术语只用于后续片段，唔代表模型结果。", "合成示例：术语只用于后续片段，不代表模型结果。"),
            ("SYNTHETIC · 合成示例：角色分页要明确加载，唔会自动保存。", "合成示例：角色分页需要明确加载，不会自动保存。"),
            ("SYNTHETIC · 合成示例：演示结束后，记忆体资料会被清除。", "合成示例：演示结束后，内存数据会被清除。"),
        )
        for index, (source, target) in enumerate(texts, 1):
            db.execute("INSERT INTO segments(id,session_id,track_id,start_ms,end_ms,source_text,translated_text,revision,source_revision,is_final,model_profile_version,translation_state) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (
                f"seg_demo_{index:03d}", DEMO_SESSION_ID, "trk_demo_metadata_only", (index - 1) * 5000,
                index * 5000 - 500, source, "SYNTHETIC · " + target, 1, 1, 1,
                "synthetic-seeded-not-model", "completed"))
        # 27 revisions and 27 human records exercise the real history page path.
        # They are fixture rows, not actual machine/human recognition history.
        for revision in range(2, 28):
            db.execute("UPDATE segments SET revision=?,source_revision=?,source_text=?,translated_text=? WHERE id=?", (
                revision, revision, texts[0][0] + f" [合成历史 {revision:02d}]",
                "SYNTHETIC · " + texts[0][1] + f" [合成历史 {revision:02d}]", DEMO_SEGMENT_ID))
        for version in range(1, 28):
            db.execute("INSERT INTO human_edits(session_id,segment_id,edit_version,machine_revision,source_revision,source_text,translated_text,author_id,reason) VALUES(?,?,?,?,?,?,?,?,?)", (
                DEMO_SESSION_ID, DEMO_SEGMENT_ID, version, 27, 27,
                f"SYNTHETIC · 合成人工稿示例 {version:02d}：冇录音，只演示核对流程。",
                f"SYNTHETIC · 合成人工稿示例 {version:02d}：没有录音，只演示核对流程。",
                DEMO_USER_ID, "SYNTHETIC fixture history; not a recorded recognition result"))
    glossary = app.state.streams.glossary
    glossary.set_tenant(DEMO_TENANT_ID, [
        {"source": "合成演示术语", "target": "Synthetic demo term"},
        {"source": "工作空间", "target": "工作空间（合成示例）"},
    ], 0)
    glossary.set_session(DEMO_SESSION_ID, [
        {"source": "本机示例", "target": "仅本机合成示例"},
        {"source": "审校", "target": "人工审校（非模型结果）"},
    ], 0)


def _extension_html(path):
    """Reuse the built extension DOM/CSS; never load its capture-capable entrypoint."""
    source = path.read_text(encoding="utf-8")
    source = source.replace('href="sidepanel.css"', 'href="/_demo/extension-assets/sidepanel.css"')
    source = source.replace('<script type="module" src="sidepanel.mjs"></script>',
                            '<script type="module" src="/_demo/host.mjs"></script>')
    host = (
        '<aside id="demo-extension-host"><h1>Extension UI HARNESS</h1>'
        '<p>Actual panel modules · mocked Chrome messaging · NOT a loaded extension. '
        'Not service-worker/offscreen/permission/audio/native acceptance.</p>'
        '<p>仅挂载实际扩展的当前会话管理面板；其余未接线区域隐藏。合成数据，非识别结果。</p>'
        '<button id="demo-connect" type="button">Connect PUBLIC synthetic local demo</button>'
        '<p id="demo-extension-status" role="status">No card loaded. Explicit connection required.</p></aside>'
    )
    return source.replace('<body>', '<body class="demo-extension">' + host, 1)


def create_demo_app():
    """Construct the isolated production-UI demo; does not bind or run lifespan."""
    from fastapi.responses import HTMLResponse, Response
    from fastapi.staticfiles import StaticFiles
    from services.api import Settings, create_app

    root = Path(__file__).resolve().parents[1]
    webdist = root / "apps/web/dist"
    extension = root / "apps/chrome-extension/dist"
    required = [webdist / "index.html", extension / "sidepanel.html", extension / "sidepanel.css",
                extension / "session-management.mjs", extension / "management-panel.mjs", extension / "role-pages.mjs"]
    if not all(path.is_file() for path in required):
        raise ValueError("Lead-built Web and extension distributions are required; demo never builds apps")
    settings = Settings(db_path=":memory:", host=DEMO_HOST, port=DEMO_PORT,
                        allowed_origins=(DEMO_ORIGIN,), client_origins=(DEMO_ORIGIN,),
                        allow_native_clients=True, local_pilot_registration=False,
                        inference_enabled=False, inference_key="", webdist=None)
    app = create_app(settings, provider=DisabledDemoProvider())
    try:
        _seed_synthetic(app)
        extension_html = _extension_html(extension / "sidepanel.html")

        @app.get("/_demo/banner.css", include_in_schema=False)
        async def demo_css():
            return Response(BANNER_CSS, media_type="text/css")

        @app.get("/_demo/host.mjs", include_in_schema=False)
        async def demo_host():
            return Response(EXTENSION_HOST_JS, media_type="text/javascript")

        @app.get("/_demo/extension", include_in_schema=False)
        async def extension_harness():
            return HTMLResponse(extension_html)

        app.mount("/_demo/extension-assets", StaticFiles(directory=extension), name="demo-extension-assets")
        app.mount_web(webdist)
        app.add_middleware(DemoBoundaryMiddleware)
        return app
    except BaseException:
        app.state.store.db.close()
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description="PUBLIC synthetic, non-model, loopback-only UI demo")
    parser.add_argument("--authorized-demo", action="store_true", help="Confirm explicit current task authorization")
    parser.add_argument("--host", choices=(DEMO_HOST,), default=DEMO_HOST)
    parser.add_argument("--port", type=int, choices=(DEMO_PORT,), default=DEMO_PORT)
    args = parser.parse_args(argv)
    if not args.authorized_demo or os.environ.get("CANTO_DEMO_AUTHORIZED") != "1":
        parser.error("requires --authorized-demo AND CANTO_DEMO_AUTHORIZED=1; no listener started")
    # Import the server only after both explicit gates. No reload/multiprocess,
    # access/request logging, config discovery, or inference startup.
    import uvicorn

    app = create_demo_app()
    uvicorn.run(app, host=args.host, port=args.port, access_log=False, log_level="warning",
                proxy_headers=False, server_header=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
