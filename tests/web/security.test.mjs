import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createApiClient, streamUrl } from '../../apps/web/src/api.mjs';
test('normal account uses cookie+CSRF, viewer snapshot uses memory Bearer without cookies', async () => {
  const calls = []; const api = createApiClient({ getCsrf: () => 'csrf-test', getViewerToken: () => 'memory-test', fetchImpl: async (url, options) => { calls.push({ url, options }); return { ok: true, status: 200, json: async () => ({}) }; } });
  await api('/v1/sessions', { method: 'POST', body: { title: '测试' } });
  assert.equal(calls[0].options.credentials, 'same-origin'); assert.equal(calls[0].options.headers['X-CSRF-Token'], 'csrf-test'); assert.equal(calls[0].options.headers.Authorization, undefined);
  await api('/v1/sessions/s', { viewer: true }); assert.equal(calls[1].options.credentials, 'omit'); assert.equal(calls[1].options.headers.Authorization, 'Bearer memory-test');
  await assert.rejects(api('/v1/sessions/s/export?format=txt', { viewer: true }));
  await assert.rejects(api('/v1/sessions/s/tracks', { viewer: true, method: 'POST' }));
  await assert.rejects(api('/v1/sessions/s', { viewer: true, method: 'DELETE' }));
  await assert.rejects(api('/v1/sessions/s/invites/i', { viewer: true, method: 'DELETE' }));
  await assert.rejects(api('https://other.invalid/v1/sessions'));
});
test('viewer event reads are canonical scoped GET only without mutations or parameter escape',async()=>{const calls=[];const api=createApiClient({getViewerToken:()=> 'fixture',fetchImpl:async(path)=>{calls.push(path);return{ok:true,status:200,json:async()=>({})};}});await api('/v1/sessions/s/events?after=9007199254740993&limit=100',{viewer:true});for(const path of ['/v1/sessions/s/events?after=01&limit=100','/v1/sessions/s/events?after=0&limit=100&token=secret','/v1/sessions/s/events?after=0&limit=100#secret','/v1/sessions/s/events?after=0&limit=101','/v1/sessions/s/events/../export?after=0&limit=100'])await assert.rejects(api(path,{viewer:true}));assert.equal(calls.length,1);});
test('contract errors preserve code/message', async () => {
  const api = createApiClient({ fetchImpl: async () => ({ ok: false, status: 403, json: async () => ({ error: { code: 'forbidden', message: '无权访问' } }) }) });
  await assert.rejects(api('/v1/sessions'), error => error.code === 'forbidden' && error.message === '无权访问');
});
test('English/raw or missing API errors get appropriate Chinese fallback while contract code survives', async () => {
  for (const [status, code, message, expected] of [
    [409, 'session_not_idle', 'session_not_idle', /空闲/], [401, 'invite_invalid', 'invite_invalid', /观看邀请.*过期.*撤销/],
    [409, 'stream_ending', 'stream_ending', /续签/], [409, 'version_conflict', 'conflict', /刷新/],
    [503, 'inference_not_ready', undefined, /模型未就绪/], [500, 'unknown_code', 'Internal server error', /请求未完成/]
  ]) {
    const api = createApiClient({ fetchImpl: async () => ({ ok: false, status, json: async () => ({ error: { code, message } }) }) });
    await assert.rejects(api('/v1/sessions'), error => error.code === code && expected.test(error.message));
  }
});
test('stream URLs enforce same-origin without query credentials and non-loopback TLS', () => {
  assert.equal(streamUrl('/v1/streams', 'https://caption.example'), 'wss://caption.example/v1/streams');
  assert.equal(streamUrl('/v1/streams', 'http://127.0.0.1:18930'), 'ws://127.0.0.1:18930/v1/streams');
  for (const url of ['wss://other.invalid/v1/streams', '/v1/streams?token=secret', '/v1/streams#secret']) assert.throws(() => streamUrl(url, 'https://caption.example'));
  assert.throws(() => streamUrl('/v1/streams', 'http://caption.example'));
});
test('source safety: external ESM/CSS, literal text, no executable injection or token storage', async () => {
  const base = new URL('../../apps/web/src/', import.meta.url);
  const files = await Promise.all(['app.mjs', 'core.mjs', 'api.mjs', 'index.html', 'styles.css', 'capture-stream.mjs', 'management-client.mjs', 'management-panel.mjs', 'management.css', 'transcript-manager.mjs', 'account-security.mjs'].map(file => readFile(new URL(file, base), 'utf8')));
  const [app, core, api, html, css] = files; const source = files.join(' ');
  assert.doesNotMatch(source, /innerHTML|outerHTML|insertAdjacentHTML|document.write|localStorage|sessionStorage|unsafe-inline|unsafe-eval|eval\s*\(/);
  assert.doesNotMatch(html, /<script(?![^>]*src=)[^>]*>|on(click|error|load)=|style=/i);
  assert.match(html, /script-src 'self'/); assert.match(html, /name="viewport"/); assert.match(css, /prefers-reduced-motion/); assert.match(css, /focus-visible/);
  assert.match(app, /source.textContent = segment.source_text/); assert.match(app, /history.replaceState/); assert.match(app, /owner-workspace'\).remove/); assert.match(app, /translated.textContent = value/);
  assert.match(app, /mergeSegments\(state.segments, snapshot.segments\)/); assert.match(app, /setTimeout\(\(\) => \{ void pollEvents\(\); \}, 1000\)/);
  assert.match(app, /prepareStream: \(\{ isCurrent \}\) => prepareMicrophoneStream/);
  assert.match(app, /sessionDeletionGate\(\{ \.\.\.state, busy: captureBusy\(\) \}\)/);
  assert.match(app, /await api\(sessionPath\(id\), \{ method: 'DELETE' \}\)/);
  assert.match(app, /window.confirm\(/); assert.match(app, /sessionPath\(invite.sessionId\) \+ '\/invites\/' \+ encodeURIComponent\(invite.id\), \{ method: 'DELETE'/);
  assert.match(html, /id="delete-session"[^>]*aria-describedby="delete-reason"[^>]*disabled/);
  assert.match(html, /id="invite-list"[^>]*aria-label="本页创建的观看邀请"/);
  assert.match(html, /粤语原文/); assert.match(html, /简体中文译文/);
});
