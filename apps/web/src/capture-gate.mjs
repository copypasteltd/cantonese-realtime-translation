/** Stop-first NEW-TRACK admission only. No source, stream, provider or session-state controls. */
export const CAPTURE_GATE_ERRORS = Object.freeze(['gate_failed', 'cancelled', 'busy', 'login_required', 'scope_changed',
  'permission_required', 'forbidden', 'expired', 'invalid_request', 'invalid_response', 'too_large', 'timeout', 'conflict', 'reload_required']);
const messages = Object.freeze({
  gate_failed: '准入操作未确认完成，请显式加载核对；不会自动重试。',
  cancelled: '已取消本地请求；已提交的准入操作仍可能完成，请显式加载核对。',
  busy: '请先停止采集，等待全部音轨和其他操作结束，再手动加载。',
  login_required: '当前登录已失效，请重新登录。',
  scope_changed: '账户、工作区或会话范围已改变，请重新加载准入策略。',
  permission_required: '此面板需要当前会话的读取与控制权限。',
  forbidden: '当前会话不可访问，已清除本地准入信息。',
  expired: '会话内容已到期，已清除本地准入信息。',
  invalid_request: '请从已加载版本选择不同的准入策略，并明确确认。',
  invalid_response: '服务端未返回有效的准入确认，请显式加载核对；不会自动重试。',
  too_large: '准入响应或请求超过上限，请显式加载核对。',
  timeout: '请求超时，准入操作可能已提交，请显式加载核对；不会自动重试。',
  conflict: '准入版本或会话状态已改变，请显式加载核对；不会自动重试。',
  reload_required: '请先显式加载准入策略，再选择操作并重新确认。'
});
export class CaptureGateError extends Error {
  constructor(code, status = 0) {
    const safe = CAPTURE_GATE_ERRORS.includes(code) ? code : 'gate_failed';
    super(messages[safe]); this.name = 'CaptureGateError'; this.code = safe; this.status = status;
  }
}
const fail = (code = 'invalid_response', status = 0) => { throw new CaptureGateError(code, status); };
const id = value => typeof value === 'string' && /^[A-Za-z0-9_-]{1,128}(?![\s\S])/u.test(value);
const exact = (value, keys) => value !== null && typeof value === 'object' && !Array.isArray(value) &&
  Reflect.ownKeys(value).length === keys.length && keys.every(key => Object.prototype.hasOwnProperty.call(value, key));
const fields = ['session_id', 'paused', 'version', 'scope', 'requires_explicit_start', 'applies_after_all_tracks_ended'];
export function validateCaptureGate(value, sessionId) {
  if (!id(sessionId)) fail('invalid_request');
  if (!exact(value, fields) || value.session_id !== sessionId || typeof value.paused !== 'boolean' ||
      !Number.isSafeInteger(value.version) || value.version < 0 || value.scope !== 'new_tracks_only' ||
      value.requires_explicit_start !== true || value.applies_after_all_tracks_ended !== true) fail();
  return Object.freeze({ session_id: sessionId, paused: value.paused, version: value.version, scope: 'new_tracks_only',
    requires_explicit_start: true, applies_after_all_tracks_ended: true });
}
function controls(context) {
  return Boolean(context && !context.viewer && id(context.user?.id) && id(context.tenant?.id) && id(context.session?.id) &&
    (!Object.prototype.hasOwnProperty.call(context.session, 'tenant_id') || context.session.tenant_id === context.tenant.id) &&
    context.session.permissions?.read === true && context.session.permissions?.control === true);
}
function expired(context, now) {
  const value = context?.session?.expires_at;
  return value != null && (typeof value !== 'number' || !Number.isFinite(value) || value * 1000 <= now);
}
function available(context) {
  return !['captureBusy', 'actionBusy', 'managementBusy', 'directoryBusy', 'contentBusy', 'exportBusy', 'loginBusy'].some(key => context?.[key]) &&
    (context?.phase === undefined || ['idle', 'released', 'error'].includes(context.phase)) && context?.session?.state === 'idle' &&
    Array.isArray(context.session.tracks) && context.session.tracks.every(track => track?.state === 'ended');
}
function discard(response) {
  try { response?.body?.cancel?.()?.catch?.(() => {}); } catch { /* Never read an error body. */ }
}
const RESPONSE_BYTES = 128 * 1024, REQUEST_BYTES = 4096;
async function readJSON(response, signal) {
  const mime = response.headers?.get?.('Content-Type') ?? '';
  const encoding = response.headers?.get?.('Content-Encoding');
  const length = response.headers?.get?.('Content-Length');
  if (!/^application\/json(?: *; *charset=utf-8)?(?![\s\S])/iu.test(mime) ||
      (encoding != null && encoding.toLowerCase() !== 'identity') ||
      (length != null && !/^(0|[1-9][0-9]*)(?![\s\S])/u.test(length))) { discard(response); fail(); }
  if (length != null && (!Number.isSafeInteger(Number(length)) || Number(length) > RESPONSE_BYTES)) { discard(response); fail('too_large'); }
  if (typeof response.body?.getReader !== 'function') { discard(response); fail(); }
  const reader = response.body.getReader(), decoder = new TextDecoder('utf-8', { fatal: true });
  let bytes = 0, text = '';
  const abort = () => { try { reader.cancel()?.catch?.(() => {}); } catch { /* Best effort. */ } };
  signal.addEventListener('abort', abort, { once: true });
  try {
    for (;;) {
      if (signal.aborted) fail('cancelled');
      const part = await reader.read();
      if (signal.aborted) fail('cancelled');
      if (part.done) break;
      if (!(part.value instanceof Uint8Array)) fail();
      bytes += part.value.byteLength;
      if (bytes > RESPONSE_BYTES) fail('too_large');
      text += decoder.decode(part.value, { stream: true });
    }
    text += decoder.decode();
    if (length != null && bytes !== Number(length)) fail();
    return JSON.parse(text);
  } catch (error) {
    abort();
    if (error instanceof CaptureGateError) throw error;
    fail();
  } finally { signal.removeEventListener('abort', abort); reader.releaseLock?.(); }
}
/** Independent credential + resource tickets; no management-card/caption serial is authority. */
export function createCaptureGateClient({ fetchImpl = globalThis.fetch, getContext = () => null, getAccount = () => null,
  beginOperation, onUnauthorized = () => {}, onResourceInvalidated = () => {}, timers = globalThis, now = Date.now } = {}) {
  let pending = null, loaded = null, destroyed = false;
  const account = () => {
    const value = getAccount();
    return value && id(value.userId) && Number.isSafeInteger(value.generation) && value.generation >= 0 && typeof value.csrf === 'string' &&
      typeof value.backend === 'string' ? { userId: value.userId, generation: value.generation, backend: value.backend } : null;
  };
  const sameAccount = captured => {
    const live = account();
    return live !== null && live.userId === captured.userId && live.generation === captured.generation && live.backend === captured.backend;
  };
  const scope = () => {
    const current = account(), context = getContext();
    return current && context ? JSON.stringify([current.backend, current.userId, current.generation,
      context.lifecycleGeneration ?? 0, context.selection ?? 0, context.tenant?.id ?? '', context.session?.id ?? '']) : '';
  };
  const sameResource = captured => sameAccount(captured.account) && scope() === captured.scope;
  const clear = () => { loaded = null; };
  function cancel(loadToken) {
    // A stale acknowledgement/token must not clear a later loaded baseline.
    if (loadToken !== undefined && loadToken !== loaded?.loadToken && loadToken !== pending?.loadToken) return false;
    const ticket = pending; pending = null; clear();
    if (ticket) { ticket.abort.abort(); ticket.release?.(); }
    return true;
  }
  function sync() {
    if (loaded && (destroyed || loaded.scope !== scope() || !controls(getContext()) || expired(getContext(), now()) || now() >= loaded.expiresAt)) clear();
    if (pending && (destroyed || !sameResource(pending) || !controls(getContext()) || expired(getContext(), now()))) cancel();
  }
  function requireContext() {
    if (destroyed) fail('scope_changed');
    if (!account()) fail('login_required');
    if (!controls(getContext()) || getContext().user.id !== account().userId) fail('permission_required');
    if (expired(getContext(), now())) fail('expired');
    if (!available(getContext())) fail('busy');
    if (pending) fail('busy');
  }
  async function request(paused, baseline) {
    requireContext();
    const context = getContext(), captured = account();
    const ticket = { account: captured, scope: scope(), sessionId: context.session.id, loadToken: baseline?.loadToken, abort: new AbortController(), release: null };
    const saving = baseline !== undefined;
    const outgoing = saving ? JSON.stringify({ expected_version: baseline.document.version, paused, confirmed: true }) : undefined;
    if (saving && new TextEncoder().encode(outgoing).byteLength > REQUEST_BYTES) fail('too_large');
    pending = ticket; let timedOut = false, timer;
    const current = () => !destroyed && sameResource(ticket) && pending === ticket && !ticket.abort.signal.aborted && controls(getContext()) && !expired(getContext(), now());
    try {
      if (typeof beginOperation === 'function') {
        const release = beginOperation();
        if (typeof release !== 'function') fail('busy');
        let released = false;
        ticket.release = () => { if (!released) { released = true; release(); } };
      }
      if (!current()) fail('scope_changed');
      // No same-state write, retry, idempotency key, or baseline borrowed from sessions.version.
      clear();
      const headers = { Accept: 'application/json' };
      if (saving) { headers['Content-Type'] = 'application/json'; headers['X-CSRF-Token'] = getAccount().csrf; }
      timer = timers.setTimeout(() => { timedOut = true; ticket.abort.abort(); }, 15000);
      const response = await fetchImpl('/v1/sessions/' + ticket.sessionId + '/capture-gate', {
        method: saving ? 'POST' : 'GET', headers, credentials: 'same-origin', cache: 'no-store', redirect: 'error',
        signal: ticket.abort.signal, ...(saving ? { body: outgoing } : {})
      });
      // A response from the current credential invalidates it even after Cancel or a resource switch.
      if (!sameAccount(captured)) { discard(response); fail('scope_changed'); }
      if (response.status === 401) {
        discard(response); cancel();
        const error = new CaptureGateError('login_required', 401); onUnauthorized(error, captured); throw error;
      }
      // Resource denials precede operation cancellation, but never cross resource/account generations.
      if ([403, 404, 410].includes(response.status) && sameResource(ticket)) {
        discard(response); cancel();
        const error = new CaptureGateError(response.status === 410 ? 'expired' : 'forbidden', response.status);
        onResourceInvalidated(error, ticket); throw error;
      }
      if (!current()) { discard(response); fail(timedOut ? 'timeout' : sameResource(ticket) ? 'cancelled' : 'scope_changed'); }
      if (response.status !== 200) {
        discard(response);
        fail(({ 409: 'conflict', 413: 'too_large', 422: 'invalid_request' })[response.status] ?? 'gate_failed', response.status);
      }
      const document = validateCaptureGate(await readJSON(response, ticket.abort.signal), ticket.sessionId);
      if (!current()) fail(timedOut ? 'timeout' : sameResource(ticket) ? 'cancelled' : 'scope_changed');
      if (saving) {
        if (document.version !== baseline.document.version + 1 || document.paused !== paused) fail();
        return Object.freeze({ document, requiresReload: true });
      }
      const loadToken = Object.freeze({});
      const expiry = getContext().session.expires_at;
      loaded = { scope: ticket.scope, document, loadToken, expiresAt: Math.min(now() + 300000, typeof expiry === 'number' ? expiry * 1000 : Infinity) };
      return Object.freeze({ document, loadToken });
    } catch (error) {
      if (error instanceof CaptureGateError && [401, 403, 404, 410].includes(error.status)) throw error;
      if (!sameAccount(captured) || !sameResource(ticket)) fail('scope_changed');
      if (ticket.abort.signal.aborted) fail(timedOut ? 'timeout' : 'cancelled');
      if (error instanceof CaptureGateError) throw error;
      fail('gate_failed');
    } finally {
      timers.clearTimeout(timer);
      if (pending === ticket) pending = null;
      ticket.release?.();
    }
  }
  return {
    scope, sync,
    load() { sync(); clear(); return request(); },
    save(input) {
      sync(); requireContext();
      if (!loaded) fail('reload_required');
      if (!exact(input, ['loadToken', 'expectedVersion', 'paused', 'confirmed']) || input.loadToken !== loaded.loadToken ||
          input.expectedVersion !== loaded.document.version || typeof input.paused !== 'boolean' || input.confirmed !== true ||
          input.paused === loaded.document.paused || loaded.document.version === Number.MAX_SAFE_INTEGER || getContext().session.completed === true) fail('invalid_request');
      return request(input.paused, loaded);
    },
    cancel,
    destroy() { cancel(); destroyed = true; },
    hasLoaded() { sync(); return loaded !== null; }
  };
}

/** Optional, plain-DOM sibling panel. Updating metadata never performs HTTP or rebases a loaded version. */
export function mountCaptureGatePanel({ root, client, clientOptions = {}, onConfirmed = () => {} } = {}) {
  if (!root?.ownerDocument?.createElement) return { update() {}, reset() {}, destroy() {} };
  const document = root.ownerDocument;
  let context = null, panelScope = null, generation = 0, destroyed = false, pending = null;
  let baseline = null, selected = null, requiresReload = false, view = null;
  const cleanups = [];
  client ??= createCaptureGateClient({ ...clientOptions, getContext: clientOptions.getContext ?? (() => context),
    onUnauthorized(error, captured) { reset(); clientOptions.onUnauthorized?.(error, captured); },
    onResourceInvalidated(error, captured) { reset(); clientOptions.onResourceInvalidated?.(error, captured); }
  });
  const element = (tag, className, text) => {
    const node = document.createElement(tag); if (className) node.className = className;
    if (text !== undefined) node.textContent = text; return node;
  };
  const listen = (node, event, handler) => {
    node.addEventListener(event, handler); cleanups.push(() => node.removeEventListener(event, handler));
  };
  function message(text, error = false) {
    if (!view) return;
    view.status.textContent = text; view.status.classList.toggle('management-error', error);
  }
  function syncControls() {
    if (!view) return;
    const allowed = controls(context) && !expired(context, Date.now()) && available(context);
    if (baseline && !pending && !requiresReload && !client.hasLoaded()) { baseline = null; selected = null; view.confirm.checked = false; }
    const mutable = allowed && !pending && !requiresReload && baseline !== null && context.session.completed !== true &&
      baseline.document.version < Number.MAX_SAFE_INTEGER;
    view.load.disabled = !allowed || Boolean(pending);
    view.pause.disabled = !mutable || baseline.document.paused;
    view.resume.disabled = !mutable || !baseline.document.paused;
    view.confirm.disabled = !mutable || selected === null;
    view.save.disabled = !mutable || selected === null || !view.confirm.checked;
    view.cancel.disabled = !pending && !baseline && selected === null;
    view.pause.setAttribute('aria-pressed', String(selected === true));
    view.resume.setAttribute('aria-pressed', String(selected === false));
    view.policy.textContent = baseline ? '已加载的独立准入版本 ' + baseline.document.version + ' · ' +
      (baseline.document.paused ? '新音轨准入已暂停' : '新音轨准入开放') : '尚未加载准入策略。';
    root.setAttribute('aria-busy', String(Boolean(pending)));
  }
  async function execute(saving) {
    if (destroyed || pending || !view || !controls(context) || !available(context) || expired(context, Date.now())) return;
    if (saving && (!baseline || requiresReload || selected === null || !view.confirm.checked || context.session.completed === true)) return;
    const ticket = {}, started = generation, scope = client.scope();
    const chosen = selected, previous = baseline;
    if (!saving) { baseline = null; selected = null; requiresReload = false; view.confirm.checked = false; }
    pending = ticket; message('正在核对准入策略，请稍候。'); syncControls();
    const current = () => !destroyed && started === generation && panelScope === scope && pending === ticket;
    try {
      const result = saving ? await client.save({ loadToken: previous.loadToken, expectedVersion: previous.document.version, paused: chosen, confirmed: true }) : await client.load();
      if (!current()) return;
      baseline = result; requiresReload = saving; view.confirm.checked = false;
      message(saving ? '准入策略已确认修改。再次修改必须显式加载；不会自动开始或恢复采集。' :
        '准入策略已加载。选择暂停新音轨或恢复准入，再独立确认；此操作不会启动音源。');
      if (saving) {
        try { await onConfirmed(result.document); }
        catch { if (current()) message('准入修改已确认，但会话权限尚未刷新。请显式刷新会话；不会自动开始采集。'); }
      }
    } catch (error) {
      if (!current()) return;
      requiresReload = true; view.confirm.checked = false;
      if (!saving) baseline = null;
      message(error instanceof CaptureGateError ? error.message : messages.gate_failed, true);
    } finally { if (current()) { pending = null; syncControls(); } }
  }
  function cancel() {
    generation++; pending = null; client.cancel(); baseline = null; selected = null; requiresReload = true;
    if (view) { view.confirm.checked = false; message(messages.cancelled); syncControls(); }
  }
  function build() {
    root.hidden = false; root.classList.add('management-panel');
    const heading = element('h2', 'management-heading', '新音轨准入 · 先停止，再修改');
    heading.id = 'capture-gate-heading'; root.setAttribute('aria-labelledby', heading.id);
    const note = element('p', 'management-note', '请先明确停止采集，等待全部音轨结束。这里仅控制新音轨准入，不会暂停或强制停止其他采集者；恢复后必须明确开始新的音轨，不复用旧音流，也不是无损续录。');
    const policy = element('p', 'management-note'); policy.id = 'capture-gate-policy';
    const row = element('div', 'management-row');
    const button = (action, text) => { const node = element('button', 'management-button', text); node.type = 'button'; node.dataset.action = 'capture-gate-' + action; return node; };
    const load = button('load', '加载 / 刷新准入策略'), pause = button('pause', '暂停新音轨'), resume = button('resume', '恢复准入');
    const save = button('save', '确认修改准入'), cancelButton = button('cancel', '取消');
    const label = element('label', 'management-check');
    const confirm = element('input', 'management-input'); confirm.type = 'checkbox'; confirm.id = 'capture-gate-confirm';
    label.append(confirm, element('span', 'management-label', '我确认仅改变新音轨准入；音源不会自动启动或恢复。'));
    const status = element('p', 'management-status', '请显式加载准入策略；普通同步不会加载或改写本区的版本。');
    status.id = 'capture-gate-status'; status.setAttribute('role', 'status'); status.setAttribute('aria-live', 'polite');
    view = { policy, load, pause, resume, confirm, save, cancel: cancelButton, status };
    row.append(load, pause, resume, save, cancelButton); root.append(heading, note, policy, row, label, status);
    listen(load, 'click', () => { if (!load.disabled) void execute(false); });
    const choose = value => {
      if (destroyed || pending || requiresReload || !baseline) return;
      if (selected !== value) view.confirm.checked = false;
      selected = value; message(value ? '已选择暂停新音轨；请独立确认。' : '已选择恢复准入；仍需明确开始新的音轨。'); syncControls();
    };
    listen(pause, 'click', () => { if (!pause.disabled) choose(true); });
    listen(resume, 'click', () => { if (!resume.disabled) choose(false); });
    listen(confirm, 'change', syncControls);
    listen(save, 'click', () => { if (!save.disabled) void execute(true); });
    listen(cancelButton, 'click', () => { if (!cancelButton.disabled) cancel(); });
    listen(root, 'keydown', event => { if (event.key === 'Escape') { event.preventDefault(); cancel(); } });
    syncControls();
  }
  function reset() {
    generation++; pending = null; baseline = null; selected = null; requiresReload = false; context = null; panelScope = null;
    for (const cleanup of cleanups.splice(0)) cleanup();
    if (view) view.confirm.checked = false;
    view = null; root.replaceChildren(); root.hidden = true; root.setAttribute('aria-busy', 'false'); client.cancel();
  }
  function update(next) {
    if (destroyed) return;
    context = next; client.sync();
    const nextScope = client.scope();
    if (!controls(next) || expired(next, Date.now())) { reset(); return; }
    if (nextScope !== panelScope) { reset(); context = next; panelScope = nextScope; build(); }
    else { context = next; syncControls(); }
  }
  reset();
  return { update, reset, destroy() { if (!destroyed) { reset(); destroyed = true; client.destroy(); } } };
}
