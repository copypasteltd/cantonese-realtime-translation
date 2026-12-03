import { managementScope } from './management-client.mjs';
import { mountLoginInventory, createLoginInventoryClient } from './login-inventory.mjs';

const forbiddenPassword = /[\p{Cc}\p{Cs}]/u;
const signedIn = context => Boolean(context && !context.viewer && typeof context.user?.id === 'string' && context.user.id);
const available = context => signedIn(context) && !context.captureBusy && !context.actionBusy;
const identity = context => JSON.stringify([managementScope(context), context?.user?.role ?? null, context?.user?.disabled ?? null,
  context?.session?.tenant_id ?? null]);

function validPassword(value, minimum, nonblank = false) {
  return typeof value === 'string' && value.length <= 2048 && [...value].length >= minimum && [...value].length <= 1024 &&
    new TextEncoder().encode(value).byteLength <= 4096 && !forbiddenPassword.test(value) && (!nonblank || Boolean(value.trim()));
}

function publicError(error) {
  const code = typeof error?.code === 'string' && /^[a-z][a-z0-9_]{0,79}$/u.test(error.code) ? error.code : 'request_failed';
  const status = Number.isInteger(error?.status) ? error.status : 0;
  const messages = {
    invalid_current_password: '当前密码不正确，请重新输入；当前登录未被此错误退出。',
    invalid_password: '新密码不符合服务端规则，请检查后重新输入。',
    password_unchanged: '新密码不能与当前密码相同，请重新选择密码。',
    account_security_conflict: '账户安全状态已改变，请重新登录核对后再手动提交；不会自动重试。',
    invalid_identity: '密码格式不符合服务端规则，请检查后重新输入。',
    csrf_invalid: '操作授权已失效，请重新登录后核对账户状态。',
    invalid_auth: '登录已失效，请重新登录。',
    authentication_required: '请先重新登录，再执行账户安全操作。',
    reauthentication_required: '请使用当前账户密码重新验证身份。',
    rate_limited: '操作过于频繁，请稍后手动重试。',
    invalid_security_response: '服务端未确认全局撤权完成，请重新登录核对账户状态；不会自动重试。',
    network_error: '连接中断，操作结果可能已提交。请重新登录核对账户状态；不会自动重试。',
    request_timeout: '请求超时，操作结果可能已提交。请重新登录核对账户状态；不会自动重试。',
    request_cancelled: '请求已取消，若已经提交请重新登录核对账户状态；不会自动重试。'
  };
  const message = messages[code] ?? ({ 401: '登录已失效，请重新登录。', 403: '当前账户无权执行此操作，请核对权限。',
    422: '提交信息不符合服务端规则，请重新输入。', 429: '操作过于频繁，请稍后手动重试。' })[status] ??
    '操作未确认完成，请重新登录核对账户状态；不会自动重试。';
  return Object.assign(new Error(message), { code, status });
}

/**
 * Dedicated root only. The lead sets client context BEFORE update and owns full identity teardown.
 * No requests on update; no password model, autosave, automatic retry, login or credential recovery.
 * Optional beginAccountSecurity() synchronously locks sibling actions and returns release() or null.
 */
export function mountAccountSecurity({ root, client, loginClient, loginOptions, onLoginError = () => {}, onRevoked = () => {}, onError = () => {} }) {
  if (root?.id !== 'account-security' || !root.ownerDocument?.createElement) throw new TypeError('需要专用 #account-security 根节点。');
  if (!client || typeof client.scope !== 'string' || ['run', 'cancel'].some(name => typeof client[name] !== 'function')) {
    throw new TypeError('需要带作用域保护的管理客户端。');
  }
  loginClient ??= loginOptions ? createLoginInventoryClient(loginOptions) : null;
  const document = root.ownerDocument;
  let context = null, scope = null, clientScope = null, generation = 0, destroyed = false;
  let view = null, pending = null, revoked = false, cleanups = [], loginPanel = null;
  root.classList.add('management-panel');

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function listen(node, event, handler) {
    const builtAt = generation;
    const wrapped = eventObject => {
      if (event === 'submit') eventObject.preventDefault();
      if (destroyed || generation !== builtAt || !context || node.disabled || client.scope !== clientScope || identity(context) !== scope) return;
      handler(eventObject);
    };
    node.addEventListener(event, wrapped);
    cleanups.push(() => node.removeEventListener(event, wrapped));
  }
  function clearPasswords(target) {
    for (const field of target?.passwords ?? []) field.value = '';
  }
  function clearConfirmations(target) {
    for (const card of target?.cards ?? []) card.confirm.checked = false;
  }
  function clearInvalid(card) {
    for (const field of card.fields) field.removeAttribute('aria-invalid');
  }
  function message(card, text, error = false) {
    card.status.textContent = text;
    card.status.classList.toggle('management-error', error);
    if (error) card.status.focus();
  }
  function invalid(card, field, text) {
    field.setAttribute('aria-invalid', 'true');
    message(card, text, true);
  }
  function syncControls() {
    if (!view) return;
    const disabled = Boolean(pending || loginClient?.busy || revoked || !available(context) || client.scope !== clientScope);
    for (const field of view.controls) field.disabled = disabled;
    root.setAttribute('aria-busy', String(Boolean(pending)));
    view.busy.textContent = context.captureBusy ? '采集或收尾期间不能修改密码或退出所有设备。普通退出登录仍可使用。' :
      context.actionBusy && !pending ? '其他操作进行中，账户安全操作暂不可用。普通退出登录仍可使用。' :
      '必须输入当前密码重新验证身份；权限、密码规则与撤权结果均以服务端为准。';
  }

  function field(card, suffix, labelText, autocomplete, checkbox = false) {
    const wrapper = element('label', checkbox ? 'management-field management-check' : 'management-field');
    const label = element('span', 'management-label', labelText);
    const input = element('input', 'management-input');
    input.id = 'account-security-' + card.name + '-' + suffix;
    input.name = suffix.replaceAll('-', '_');
    input.type = checkbox ? 'checkbox' : 'password';
    input.required = true;
    if (!checkbox) {
      input.autocomplete = autocomplete;
      input.maxLength = 2048;
      input.spellcheck = false;
      input.setAttribute('autocapitalize', 'none');
      view.passwords.push(input);
    }
    input.setAttribute('aria-describedby', card.note.id + ' ' + card.status.id);
    wrapper.setAttribute('for', input.id);
    if (checkbox) wrapper.append(input, label); else wrapper.append(label, input);
    card.form.append(wrapper);
    card.fields.push(input); view.controls.push(input);
    return input;
  }
  function buildCard(name, title, description) {
    const form = element('form', 'management-section');
    form.noValidate = true;
    const heading = element('h3', 'management-heading', title);
    heading.id = 'account-security-' + name + '-heading';
    form.setAttribute('aria-labelledby', heading.id);
    const note = element('p', 'management-note', description);
    note.id = 'account-security-' + name + '-note';
    const status = element('p', 'management-status', '尚未提交。请确认影响范围后手动提交。');
    status.id = 'account-security-' + name + '-status';
    status.setAttribute('role', 'status'); status.setAttribute('aria-live', 'polite'); status.setAttribute('aria-atomic', 'true');
    status.tabIndex = -1;
    form.append(heading, note, status);
    const card = { name, form, note, status, fields: [] };
    view.cards.push(card); view.grid.append(form);
    card.current = field(card, 'current-password', '当前密码（必填，用于重新验证身份）', 'current-password');
    if (name === 'password') {
      card.next = field(card, 'new-password', '新密码（必填，12–1024 个 Unicode 码点）', 'new-password');
      card.repeat = field(card, 'confirm-password', '再次输入新密码（必填，必须完全一致）', 'new-password');
    }
    card.confirm = field(card, 'confirm', name === 'password' ?
      '我确认更改密码，并撤销全部设备登录、流式凭据及我创建的观看邀请；当前页面也必须重新登录。' :
      '我确认退出所有设备，并撤销全部登录、流式凭据及我创建的观看邀请；当前页面也将退出，密码不变。', '', true);
    const row = element('div', 'management-row');
    const button = element('button', 'management-button', name === 'password' ? '更改密码并撤销全部凭据' : '退出所有设备并撤销全部凭据');
    button.id = 'account-security-' + name + '-submit'; button.dataset.action = 'account-' + name;
    button.type = 'submit'; button.setAttribute('aria-describedby', note.id + ' ' + status.id);
    row.append(button); form.append(row); view.controls.push(button);
    listen(form, 'submit', event => { event.preventDefault(); void submit(card); });
    return card;
  }
  function build() {
    root.hidden = false;
    const heading = element('h2', 'management-heading', '账户安全');
    heading.id = 'account-security-heading'; root.setAttribute('aria-labelledby', heading.id);
    const note = element('p', 'management-note', '修改密码和退出所有设备都会立即全局撤权，包括其他页面、设备及已发出的观看邀请。这不是删除账户，也不是密码重置邮件；不会自动重新登录或恢复凭据。');
    const busy = element('p', 'management-note');
    busy.id = 'account-security-availability';
    busy.setAttribute('role', 'status'); busy.setAttribute('aria-live', 'polite');
    const grid = element('div', 'management-grid');
    view = { busy, grid, controls: [], passwords: [], cards: [] };
    root.append(heading, note, busy, grid);
    buildCard('password', '更改密码', '新密码需 12–1024 个 Unicode 码点、UTF-8 不超过 4096 字节，不能全为空白或包含控制字符、孤立代理字符。当前密码需 1–1024 个码点且 UTF-8 不超过 4096 字节，不能全为空白或包含控制字符、孤立代理字符；不裁剪或归一化密码。');
    buildCard('revokeall', '退出所有设备', '密码保持不变。需要再次输入当前密码并独立确认；撤销此账户全部登录与流式凭据、我创建的全部观看邀请，不只当前会话。');
    if (loginClient) {
      const child = element('section'); child.id = 'account-login-inventory'; root.append(child);
      loginPanel = mountLoginInventory({ root: child, client: loginClient, onError: onLoginError });
      loginPanel.update(context);
    }
    syncControls();
  }

  async function submit(card) {
    if (destroyed || pending || loginClient?.busy || revoked || !available(context) || client.scope !== clientScope || identity(context) !== scope) return;
    clearInvalid(card);
    if (!validPassword(card.current.value, 1, true)) {
      invalid(card, card.current, '请输入 1–1024 个 Unicode 码点的当前密码（UTF-8 最多 4096 字节），不能全为空白或包含控制字符、孤立代理字符。'); return;
    }
    if (card.name === 'password') {
      if (!validPassword(card.next.value, 12, true)) {
        invalid(card, card.next, '新密码需 12–1024 个 Unicode 码点（UTF-8 最多 4096 字节），不能全为空白或包含控制字符、孤立代理字符。'); return;
      }
      if (card.repeat.value !== card.next.value) {
        invalid(card, card.repeat, '两次新密码必须完全一致；密码不会被裁剪或归一化。'); return;
      }
    }
    if (!card.confirm.checked) { invalid(card, card.confirm, '请勾选本操作的独立确认，明确同意撤销全部凭据及观看邀请。'); return; }

    // Secrets live only in DOM until explicit submit, then this invocation's short-lived body.
    let body = { current_password: card.current.value };
    if (card.name === 'password') body.new_password = card.next.value;
    loginPanel?.reset();
    const submittedView = view, startedAt = generation, startedScope = scope, startedClientScope = clientScope;
    const ticket = {};
    const slot = card.name === 'password' ? 'account-password' : 'account-revokeall';
    let release = null;
    pending = ticket;
    const local = () => !destroyed && generation === startedAt && scope === startedScope && client.scope === startedClientScope &&
      pending === ticket && identity(context) === startedScope;
    const current = next => local() && identity(next) === startedScope && signedIn(next) && !next.captureBusy && (release || !next.actionBusy);
    const discard = () => {
      clearPasswords(submittedView);
      if (body) { body.current_password = ''; if ('new_password' in body) body.new_password = ''; body = null; }
    };
    message(card, '正在重新验证身份并提交，请稍候。'); syncControls();
    try {
      if (typeof client.beginAccountSecurity === 'function') {
        const acquired = client.beginAccountSecurity();
        if (typeof acquired !== 'function') { if (local()) message(card, '其他操作进行中，未提交账户安全操作。请稍后重新输入并手动提交。', true); return; }
        release = acquired;
      }
      if (!current(context)) return;
      await client.run(slot, current, async (request, next) => {
        if (!current(next) || !body) return undefined;
        try {
          return await request(card.name === 'password' ? '/v1/auth/password' : '/v1/auth/revoke-all', { method: 'POST', body });
        } finally { discard(); }
      }, (result, next) => {
        if (!current(next)) return;
        if (result?.requires_login !== true || result?.ok !== true) throw Object.assign(new Error('账户安全响应无效。'), { code: 'invalid_security_response', status: 0 });
        clearPasswords(submittedView); clearConfirmations(submittedView);
        revoked = true;
        message(card, '操作完成，全部凭据与观看邀请已撤销。请重新登录。'); syncControls();
        onRevoked(result);
      });
    } catch (error) {
      if (!current(context) || error?.name === 'AbortError') return;
      const safe = publicError(error);
      if (safe.code === 'invalid_current_password') card.current.setAttribute('aria-invalid', 'true');
      message(card, safe.message, true);
      if (!(safe.status === 403 && safe.code === 'invalid_current_password')) onError(safe);
    } finally {
      discard(); clearConfirmations(submittedView);
      if (local()) { pending = null; syncControls(); }
      if (release) release();
    }
  }

  function wipe(node) {
    for (const child of [...node.children]) wipe(child);
    if (node.tagName === 'INPUT') { node.value = ''; node.checked = false; node.disabled = true; }
    node.textContent = '';
  }
  function reset() {
    generation += 1;
    loginPanel?.destroy(); loginPanel = null;
    for (const cleanup of cleanups) cleanup();
    cleanups = [];
    client.cancel('account-password'); client.cancel('account-revokeall');
    // Clear the tracked fields even if a caller already detached one from the root.
    clearPasswords(view); clearConfirmations(view);
    for (const field of view?.controls ?? []) { field.value = ''; field.checked = false; field.disabled = true; }
    wipe(root); root.replaceChildren(); root.hidden = true; root.setAttribute('aria-busy', 'false');
    context = null; scope = null; clientScope = null; view = null; pending = null; revoked = false;
  }
  function update(next = {}) {
    if (destroyed) return;
    const nextScope = identity(next), nextClientScope = client.scope;
    if (scope !== nextScope || clientScope !== nextClientScope) {
      reset(); context = next; scope = nextScope; clientScope = nextClientScope;
      if (signedIn(next)) build();
    } else { context = next; syncControls(); loginPanel?.update(next); }
  }
  function destroy() { if (!destroyed) { reset(); loginClient?.destroy(); destroyed = true; } }
  reset();
  function clearLogins() { loginPanel?.reset(); clearPasswords(view); clearConfirmations(view); }
  return loginClient ? { update, reset, destroy, clearLogins } : { update, reset, destroy };
}
