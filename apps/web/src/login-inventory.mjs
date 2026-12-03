/** Account login credentials, never physical-device identity. No content/session transport. */
export const LOGIN_ERRORS = Object.freeze(['login_failed', 'login_cancelled', 'login_busy', 'login_required',
  'login_scope_changed', 'login_invalid_request', 'login_invalid_response', 'login_too_large', 'login_timeout',
  'login_conflict', 'login_not_found', 'login_wrong_password', 'login_reload_required']);
const messages = Object.freeze({
  login_failed: '请求未确认完成，请显式刷新核对；不会自动重试。',
  login_cancelled: '已取消本地请求。已提交操作仍可能完成，请显式刷新核对；不会自动重试。',
  login_busy: '其他操作进行中，请等待结束后手动加载。',
  login_required: '当前登录已失效，请重新登录。',
  login_scope_changed: '账户或操作范围已改变，请重新加载登录凭据。',
  login_invalid_request: '请选择已加载的登录凭据，输入有效当前密码并独立确认。',
  login_invalid_response: '服务端未返回有效确认，请显式刷新核对；不会自动重试。',
  login_too_large: '登录凭据清单或请求超过上限，请核对账户状态。',
  login_timeout: '请求超时，撤销可能已提交。请显式刷新核对；不会自动重试。',
  login_conflict: '账户安全状态已改变，请显式刷新后重新选择；不会自动重试。',
  login_not_found: '所选登录凭据已不存在或不可访问，请显式刷新。',
  login_wrong_password: '当前密码不正确；当前登录保留，请显式刷新后重新输入。',
  login_reload_required: '请先显式刷新，再选择登录凭据并重新确认。'
});
export class LoginInventoryError extends Error {
  constructor(code, status = 0) {
    const safe = LOGIN_ERRORS.includes(code) ? code : 'login_failed';
    super(messages[safe]); this.name = 'LoginInventoryError'; this.code = safe; this.status = status;
  }
}
const fail = (code = 'login_invalid_response', status = 0) => { throw new LoginInventoryError(code, status); };
const id = value => typeof value === 'string' && value.length >= 1 && value.length <= 128 && !/[^A-Za-z0-9_-]/u.test(value);
const exact = (value, keys) => value !== null && typeof value === 'object' && !Array.isArray(value) &&
  Object.keys(value).length === keys.length && keys.every(key => Object.prototype.hasOwnProperty.call(value, key));
const unix = value => typeof value === 'number' && Number.isFinite(value) && value > 0 && value <= 253402300799;
export function validLoginPassword(value) {
  return typeof value === 'string' && value.length <= 2048 && [...value].length >= 1 && [...value].length <= 1024 &&
    new TextEncoder().encode(value).byteLength <= 4096 && !/[\p{Cc}\p{Cs}]/u.test(value) && Boolean(value.trim());
}
export function validateLoginPage(value, after = null) {
  if (after !== null && !id(after)) fail('login_invalid_request');
  if (!exact(value, ['logins', 'limit', 'next_after', 'scope', 'device_identity']) || value.limit !== 50 ||
    value.scope !== 'account_credentials' || value.device_identity !== 'not_attested' || !Array.isArray(value.logins) || value.logins.length > 50) fail();
  let previous = after, currents = 0;
  const logins = Array.from(value.logins, row => {
    if (!exact(row, ['login_id', 'kind', 'created_at', 'expires_at', 'is_current']) || !id(row.login_id) ||
      !['cookie', 'bearer'].includes(row.kind) || typeof row.is_current !== 'boolean' || !unix(row.expires_at) ||
      !(row.created_at === null || (typeof row.created_at === 'number' && Number.isFinite(row.created_at) && row.created_at >= 0 && row.created_at <= row.expires_at)) ||
      (previous !== null && row.login_id <= previous) || (row.is_current && ++currents > 1)) fail();
    previous = row.login_id;
    return Object.freeze({ login_id: row.login_id, kind: row.kind, created_at: row.created_at, expires_at: row.expires_at, is_current: row.is_current });
  });
  if (value.next_after !== null && (!id(value.next_after) || logins.length !== 50 || value.next_after !== previous)) fail();
  return Object.freeze({ logins: Object.freeze(logins), limit: 50, next_after: value.next_after, scope: 'account_credentials', device_identity: 'not_attested' });
}
export function validateLoginRevocation(value, loginId, isCurrent) {
  if (!id(loginId) || typeof isCurrent !== 'boolean') fail('login_invalid_request');
  if (!exact(value, ['ok', 'revoked_login_id', 'requires_login', 'revoked_tracks', 'scope']) || value.ok !== true ||
    value.revoked_login_id !== loginId || value.requires_login !== isCurrent ||
    !Number.isSafeInteger(value.revoked_tracks) || value.revoked_tracks < 0 || value.scope !== 'selected_credential_only') fail();
  return Object.freeze({ ok: true, revoked_login_id: loginId, requires_login: isCurrent, revoked_tracks: value.revoked_tracks, scope: 'selected_credential_only' });
}
const RESPONSE_BYTES = 256 * 1024, REQUEST_BYTES = 65536;
function discardResponse(response) {
  try { const discarded = response?.body?.cancel?.(); discarded?.catch?.(() => {}); } catch { /* Body is never logged. */ }
}
async function readLoginJSON(response) {
  const mime = response.headers?.get?.('Content-Type') ?? '';
  const encoding = response.headers?.get?.('Content-Encoding');
  const declared = response.headers?.get?.('Content-Length');
  if (!/^application\/json(?: *; *charset=utf-8)?(?![\s\S])/iu.test(mime) || (encoding !== null && encoding !== undefined && encoding.toLowerCase() !== 'identity')) { discardResponse(response); fail(); }
  if (declared !== null && declared !== undefined && !/^(0|[1-9][0-9]*)(?![\s\S])/u.test(declared)) { discardResponse(response); fail(); }
  if (declared != null && (!Number.isSafeInteger(Number(declared)) || Number(declared) > RESPONSE_BYTES)) { discardResponse(response); fail('login_too_large'); }
  if (typeof response.body?.getReader !== 'function') { discardResponse(response); fail(); }
  const reader = response.body.getReader(), decoder = new TextDecoder('utf-8', { fatal: true });
  let bytes = 0, text = '';
  try {
    for (;;) {
      const part = await reader.read();
      if (part.done) break;
      if (!(part.value instanceof Uint8Array)) fail();
      bytes += part.value.byteLength;
      if (bytes > RESPONSE_BYTES) fail('login_too_large');
      text += decoder.decode(part.value, { stream: true });
    }
    text += decoder.decode();
    if (declared != null && bytes !== Number(declared)) fail();
    return JSON.parse(text);
  } catch (error) {
    try { await reader.cancel(); } catch { /* Best-effort transport release. */ }
    if (error instanceof LoginInventoryError) throw error;
    fail();
  } finally { reader.releaseLock?.(); }
}
/** getAccount returns only {userId,generation,csrf}; generation changes for every accepted identity. */
export function createLoginInventoryClient({ fetchImpl = globalThis.fetch, getAccount = () => null,
  beginAccountSecurity, onInvalidated = () => {}, onSelfRevoked = () => {}, timers = globalThis } = {}) {
  let pending = null, loaded = null, destroyed = false;
  const capture = () => {
    const value = getAccount();
    return value && typeof value.userId === 'string' && value.userId && Number.isSafeInteger(value.generation) && value.generation >= 0 &&
      typeof value.csrf === 'string' ? { userId: value.userId, generation: value.generation } : null;
  };
  const sameAccount = account => { const live = capture(); return !destroyed && live !== null && live.userId === account.userId && live.generation === account.generation; };
  const scope = () => { const account = capture(); return account ? JSON.stringify([account.userId, account.generation]) : ''; };
  function cancel() {
    const ticket = pending; pending = null; loaded = null;
    if (ticket) { ticket.abort.abort(); ticket.release?.(); }
  }
  async function request(kind, after, selected, outgoing) {
    if (destroyed) fail('login_scope_changed');
    const account = capture();
    if (!account) fail('login_required');
    if (pending) fail('login_busy');
    const ticket = { abort: new AbortController(), release: null };
    pending = ticket;
    let timedOut = false, timer;
    const current = () => sameAccount(account) && pending === ticket && !ticket.abort.signal.aborted;
    try {
      if (typeof beginAccountSecurity === 'function') {
        const release = beginAccountSecurity();
        if (typeof release !== 'function') fail('login_busy');
        let released = false; ticket.release = () => { if (!released) { released = true; release(); } };
      }
      if (!current()) fail('login_scope_changed');
      const headers = { Accept: 'application/json' };
      if (kind === 'revoke') { headers['Content-Type'] = 'application/json'; headers['X-CSRF-Token'] = getAccount().csrf; }
      const path = kind === 'list' ? '/v1/auth/logins?limit=50' + (after === null ? '' : '&after=' + encodeURIComponent(after)) : '/v1/auth/logins/revoke';
      timer = timers.setTimeout(() => { timedOut = true; ticket.abort.abort(); }, 15000);
      // A dispatched mutation consumes the loaded baseline, whatever the eventual outcome.
      loaded = null;
      const transport = fetchImpl(path, { method: kind === 'list' ? 'GET' : 'POST', headers, credentials: 'same-origin',
        cache: 'no-store', redirect: 'error', signal: ticket.abort.signal, ...(kind === 'revoke' ? { body: outgoing } : {}) });
      outgoing = '';
      const response = await transport;
      // Account authority is checked before operation cancellation and before reading any body.
      if (!sameAccount(account)) { discardResponse(response); fail('login_scope_changed'); }
      if (response.status === 401) {
        discardResponse(response); loaded = null;
        const error = new LoginInventoryError('login_required', 401); onInvalidated(error, account); throw error;
      }
      if (response.status !== 200) {
        discardResponse(response);
        const code = response.status === 403 && kind === 'revoke' ? 'login_wrong_password' :
          ({ 404: 'login_not_found', 409: 'login_conflict', 413: 'login_too_large' })[response.status] ?? 'login_failed';
        fail(code, response.status);
      }
      const payload = await readLoginJSON(response);
      if (!sameAccount(account)) fail('login_scope_changed');
      const result = kind === 'list' ? validateLoginPage(payload, after) : validateLoginRevocation(payload, selected.login_id, selected.is_current);
      // Cancel only acknowledges local intent. A verified self-target receipt still invalidates this credential.
      if (kind === 'revoke' && result.requires_login) { loaded = null; onSelfRevoked(result, account); return result; }
      if (!current()) fail(timedOut ? 'login_timeout' : 'login_cancelled');
      if (kind === 'list') loaded = { account, page: result };
      return result;
    } catch (error) {
      if (error instanceof LoginInventoryError && error.code === 'login_required') throw error;
      if (!sameAccount(account)) fail('login_scope_changed');
      if (ticket.abort.signal.aborted) fail(timedOut ? 'login_timeout' : 'login_cancelled');
      if (error instanceof LoginInventoryError) throw error;
      fail('login_failed');
    } finally {
      outgoing = ''; timers.clearTimeout(timer);
      if (pending === ticket) pending = null;
      ticket.release?.();
    }
  }
  return Object.freeze({
    get scope() { return scope(); }, get busy() { return pending !== null; },
    get page() { return loaded && sameAccount(loaded.account) ? loaded.page : null; },
    list(after = null) { if (after !== null && !id(after)) return Promise.reject(new LoginInventoryError('login_invalid_request')); return request('list', after, null, ''); },
    revoke(loginId, currentPassword, confirmed) {
      const row = loaded && sameAccount(loaded.account) ? loaded.page.logins.find(item => item.login_id === loginId) : null;
      if (!row || confirmed !== true || !validLoginPassword(currentPassword)) return Promise.reject(new LoginInventoryError('login_invalid_request'));
      let body = JSON.stringify({ login_id: row.login_id, current_password: currentPassword, confirmed: true });
      currentPassword = '';
      if (new TextEncoder().encode(body).byteLength > REQUEST_BYTES) { body = ''; return Promise.reject(new LoginInventoryError('login_too_large')); }
      const result = request('revoke', null, row, body); body = ''; return result;
    },
    cancel, reset: cancel, destroy() { cancel(); destroyed = true; }
  });
}

/** Dedicated plain-DOM child. Passwords exist only in its secure input until explicit submission. */
export function mountLoginInventory({ root, client, onError = () => {} }) {
  if (root?.id !== 'account-login-inventory' || !root.ownerDocument?.createElement ||
    !client || ['list', 'revoke', 'cancel'].some(name => typeof client[name] !== 'function')) throw new TypeError('需要独立登录凭据面板与账户客户端。');
  const document = root.ownerDocument;
  let context = null, accountScope = '', resourceScope = '', generation = 0, pending = null, page = null, selected = null, view = null, destroyed = false;
  let cleanups = [], rowCleanups = [];
  const signedIn = value => Boolean(value && !value.viewer && value.user?.id);
  const resource = value => JSON.stringify([value?.tenant?.id ?? '', value?.session?.id ?? '', value?.selection ?? 0,
    value?.captureBusy === true, value?.phase ?? 'idle']);
  const available = () => signedIn(context) && !context.captureBusy && !context.actionBusy && !pending && client.scope === accountScope;
  function element(tag, text, className = '') { const node = document.createElement(tag); if (text !== undefined) node.textContent = text; if (className) node.className = className; return node; }
  function listen(node, name, handler, rows = false) {
    const builtAt = generation;
    const wrapped = event => {
      if (name === 'submit') event.preventDefault();
      if (!destroyed && builtAt === generation && !node.disabled && client.scope === accountScope) handler(event);
    };
    node.addEventListener(name, wrapped); (rows ? rowCleanups : cleanups).push(() => node.removeEventListener(name, wrapped));
  }
  function clearSecret() { if (view) { view.password.value = ''; view.confirm.checked = false; view.password.removeAttribute('aria-invalid'); view.confirm.removeAttribute('aria-invalid'); } }
  function message(text, error = false) { if (!view) return; view.status.textContent = text; view.status.classList.toggle('management-error', error); if (error) view.status.focus(); }
  function sync() {
    if (!view) return;
    const disabled = !available();
    view.load.disabled = disabled; view.next.disabled = disabled || page?.next_after == null;
    view.password.disabled = disabled || !selected; view.confirm.disabled = disabled || !selected;
    view.submit.disabled = disabled || !selected || !page; view.cancel.disabled = !signedIn(context);
    for (const button of view.rowButtons) button.disabled = disabled || !page;
    root.setAttribute('aria-busy', String(Boolean(pending)));
    view.availability.textContent = context?.captureBusy ? '采集与收尾期间暂停加载或撤销登录凭据。停止和退出登录仍可使用。' :
      context?.actionBusy && !pending ? '其他操作进行中，请等待结束后手动加载。' : '清单仅由手动加载更新；每页最多 50 项，翻页替换当前页。';
  }
  function clearRows() {
    for (const cleanup of rowCleanups) cleanup(); rowCleanups = [];
    for (const button of view?.rowButtons ?? []) { button.disabled = true; button.textContent = ''; }
    view?.rows.replaceChildren(); if (view) view.rowButtons = [];
    page = null; selected = null; clearSecret();
    if (view) view.target.textContent = '未选择登录凭据。';
  }
  function renderPage(value) {
    clearRows(); page = value;
    for (const row of page.logins) {
      const card = element('div', undefined, 'management-item');
      const summary = element('p', '登录凭据 ' + row.login_id + ' · ' + row.kind + ' · ' + (row.is_current ? '当前登录' : '其他登录'));
      const created = row.created_at === null ? '创建时间未知（旧登录凭据）' : '创建于 ' + new Date(row.created_at * 1000).toISOString();
      const timing = element('p', created + ' · 到期 ' + new Date(row.expires_at * 1000).toISOString(), 'management-note');
      const button = element('button', '选择 ' + row.login_id, 'management-button'); button.type = 'button';
      button.id = 'account-login-select-' + row.login_id; button.setAttribute('aria-pressed', 'false');
      listen(button, 'click', () => {
        if (!available() || page !== value) return;
        clearSecret(); selected = row;
        for (const option of view.rowButtons) option.setAttribute('aria-pressed', String(option === button));
        view.target.textContent = '确认目标：' + row.login_id + '（' + row.kind + '；' + (row.is_current ? '当前登录，完成后本页必须重新登录' : '其他登录，保留当前登录') + '）。';
        message('仅撤销这个登录凭据及其音轨；其他登录、观看邀请与密码保留。'); sync();
      }, true);
      view.rowButtons.push(button); card.append(summary, timing, button); view.rows.append(card);
    }
    message(page.logins.length ? '已加载本页 ' + page.logins.length + ' 个登录凭据，请选择后独立确认。' : '本页没有登录凭据，请按需显式刷新。'); sync();
  }
  async function load(after = null) {
    if (!available()) return;
    clearRows(); const ticket = {}; pending = ticket; const startedAt = generation, scope = accountScope;
    message('正在加载账户登录凭据。'); sync();
    try {
      const result = await client.list(after);
      if (!destroyed && generation === startedAt && pending === ticket && client.scope === scope) renderPage(validateLoginPage(result, after));
    } catch (error) {
      if (!destroyed && generation === startedAt && pending === ticket && client.scope === scope) {
        const safe = new LoginInventoryError(error?.code, error instanceof LoginInventoryError ? error.status : 0); message(safe.message, true); onError(safe);
      }
    } finally { if (pending === ticket) { pending = null; sync(); } }
  }
  async function revoke() {
    if (!available() || !selected || !page) { clearSecret(); return; }
    let password = view.password.value; const confirmed = view.confirm.checked, target = selected;
    clearSecret(); // Clear synchronously, including rejected local validation and lock refusal.
    if (!validLoginPassword(password) || confirmed !== true) {
      view[confirmed !== true ? 'confirm' : 'password'].setAttribute('aria-invalid', 'true'); password = '';
      message('请输入有效当前密码，并勾选所选登录凭据的独立确认。', true); return;
    }
    const ticket = {}; pending = ticket; const startedAt = generation, scope = accountScope;
    message('正在验证当前密码并撤销所选登录凭据。'); sync();
    try {
      const operation = client.revoke(target.login_id, password, confirmed); password = '';
      const result = validateLoginRevocation(await operation, target.login_id, target.is_current);
      if (!destroyed && generation === startedAt && pending === ticket && client.scope === scope) {
        clearRows(); message(result.requires_login ? '所选当前登录凭据已撤销，请重新登录；其他登录与观看邀请保留。' :
          '所选登录凭据及其音轨已撤销；当前登录、其他登录与观看邀请保留。请显式刷新核对。');
      }
    } catch (error) {
      if (!destroyed && generation === startedAt && pending === ticket && client.scope === scope) {
        clearRows(); const safe = new LoginInventoryError(error?.code, error instanceof LoginInventoryError ? error.status : 0);
        message(safe.message, true); if (safe.code === 'login_wrong_password') view.password.setAttribute('aria-invalid', 'true'); onError(safe);
      }
    } finally { password = ''; if (pending === ticket) { pending = null; sync(); } }
  }
  function build() {
    root.hidden = false; root.classList.add('management-section');
    const heading = element('h3', '登录凭据清单', 'management-heading'); heading.id = 'account-login-heading'; root.setAttribute('aria-labelledby', heading.id);
    const note = element('p', '登录凭据不等于物理设备：身份未经过硬件验证。cookie / bearer 仅表示凭据类型。撤销只影响所选登录凭据及其音轨，不更改密码或撤销其他登录、观看邀请。', 'management-note');
    const availability = element('p', undefined, 'management-note');
    const status = element('p', '尚未加载，请手动加载登录凭据。', 'management-status'); status.id = 'account-login-status'; status.tabIndex = -1;
    status.setAttribute('role', 'status'); status.setAttribute('aria-live', 'polite');
    const actions = element('div', undefined, 'management-row');
    const loadButton = element('button', '加载 / 刷新', 'management-button'), next = element('button', '下一页', 'management-button'), cancelButton = element('button', '取消', 'management-button');
    for (const [button, suffix] of [[loadButton, 'load'], [next, 'next'], [cancelButton, 'cancel']]) { button.type = 'button'; button.id = 'account-login-' + suffix; actions.append(button); }
    const rows = element('div', undefined, 'management-grid'), form = element('form'); form.noValidate = true; form.setAttribute('aria-describedby', status.id);
    const target = element('p', '未选择登录凭据。', 'management-note'); target.id = 'account-login-target';
    const passwordLabel = element('label', undefined, 'management-field'), password = element('input', undefined, 'management-input');
    password.type = 'password'; password.id = 'account-login-current-password'; password.autocomplete = 'current-password'; password.maxLength = 2048; password.required = true;
    password.spellcheck = false; password.setAttribute('autocapitalize', 'none'); password.setAttribute('aria-describedby', status.id);
    passwordLabel.setAttribute('for', password.id); passwordLabel.append(element('span', '当前密码（必填，用于重新验证身份）', 'management-label'), password);
    const confirmLabel = element('label', undefined, 'management-field management-check'), confirm = element('input'); confirm.type = 'checkbox'; confirm.id = 'account-login-confirm'; confirm.required = true;
    confirm.setAttribute('aria-describedby', target.id + ' ' + status.id); confirmLabel.setAttribute('for', confirm.id);
    confirmLabel.append(confirm, element('span', '我确认仅撤销以上所选登录凭据及其音轨；若为当前登录，本页将退出。'));
    const submit = element('button', '撤销所选登录凭据', 'management-button'); submit.type = 'submit'; submit.id = 'account-login-revoke';
    form.append(target, passwordLabel, confirmLabel, submit); root.append(heading, note, availability, status, actions, rows, form);
    view = { availability, status, load: loadButton, next, cancel: cancelButton, rows, form, target, password, confirm, submit, rowButtons: [] };
    listen(loadButton, 'click', () => { void load(); }); listen(next, 'click', () => { if (page?.next_after != null) void load(page.next_after); });
    listen(form, 'submit', () => { void revoke(); });
    listen(cancelButton, 'click', () => { clear(); if (signedIn(context)) { build(); message(messages.login_cancelled); sync(); } }); sync();
  }
  function clear() {
    generation++; pending = null; clearSecret(); clearRows();
    for (const cleanup of cleanups) cleanup(); cleanups = [];
    for (const control of view ? [view.load, view.next, view.cancel, view.password, view.confirm, view.submit] : []) control.disabled = true;
    root.textContent = ''; root.hidden = true; root.setAttribute('aria-busy', 'false'); view = null;
    client.cancel();
  }
  function update(next = {}) {
    if (destroyed) return;
    const nextScope = client.scope, nextResource = resource(next);
    if (accountScope !== nextScope || resourceScope !== nextResource || !signedIn(next)) {
      context = next; accountScope = nextScope; resourceScope = nextResource; clear();
    } else context = next;
    if (!view && signedIn(next)) build(); else sync();
  }
  function destroy() { if (!destroyed) { destroyed = true; clear(); context = null; } }
  return { update, reset: clear, destroy };
}
