import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { mountAccountSecurity } from '../../apps/web/src/account-security.mjs';
import { ManagementClient, managementScope } from '../../apps/web/src/management-client.mjs';
import { createApiClient } from '../../apps/web/src/api.mjs';

// Strict, dependency-free DOM: the tests cannot silently accept HTML sinks or a native form navigation.
class StrictNode {
  constructor(document, tag) {
    this.ownerDocument = document; this.tagName = tag.toUpperCase(); this.children = []; this.parentNode = null;
    this.attributes = new Map(); this.listeners = new Map(); this.dataset = {}; this.id = ''; this.className = '';
    this._text = ''; this.value = ''; this.disabled = false; this.hidden = false; this.checked = false;
    this.classList = {
      add: (...names) => { this.className = [...new Set([...this.className.split(/\s+/u).filter(Boolean), ...names])].join(' '); },
      contains: name => this.className.split(/\s+/u).includes(name),
      toggle: (name, force) => {
        const names = new Set(this.className.split(/\s+/u).filter(Boolean));
        if (force ?? !names.has(name)) names.add(name); else names.delete(name);
        this.className = [...names].join(' '); return names.has(name);
      }
    };
  }
  get textContent() { return this._text + this.children.map(child => child.textContent).join(''); }
  set textContent(value) { this.replaceChildren(); this._text = String(value); }
  get innerHTML() { throw new Error('HTML sink forbidden'); }
  set innerHTML(_value) { throw new Error('HTML sink forbidden'); }
  get outerHTML() { throw new Error('HTML sink forbidden'); }
  set outerHTML(_value) { throw new Error('HTML sink forbidden'); }
  insertAdjacentHTML() { throw new Error('HTML sink forbidden'); }
  append(...nodes) {
    for (const node of nodes) {
      assert.ok(node instanceof StrictNode);
      if (node.parentNode) node.parentNode.children.splice(node.parentNode.children.indexOf(node), 1);
      node.parentNode = this; this.children.push(node);
    }
  }
  replaceChildren(...nodes) { for (const child of this.children) child.parentNode = null; this.children = []; this._text = ''; this.append(...nodes); }
  setAttribute(name, value) { assert.doesNotMatch(name, /^on|^style$|^action$|^formaction$/iu); this.attributes.set(name, String(value)); }
  getAttribute(name) { return this.attributes.get(name) ?? null; }
  removeAttribute(name) { this.attributes.delete(name); }
  addEventListener(name, handler) { const set = this.listeners.get(name) ?? new Set(); set.add(handler); this.listeners.set(name, set); }
  removeEventListener(name, handler) { this.listeners.get(name)?.delete(handler); }
  dispatch(name = 'click') {
    if (this.disabled) return;
    let prevented = false;
    const event = { target: this, preventDefault() { prevented = true; } };
    for (const handler of [...this.listeners.get(name) ?? []]) handler(event);
    if (name === 'submit') assert.equal(prevented, true, 'native submit must always be prevented');
    if (name === 'click' && this.tagName === 'BUTTON' && this.type === 'submit') {
      let form = this.parentNode; while (form && form.tagName !== 'FORM') form = form.parentNode;
      assert.ok(form); form.dispatch('submit');
    }
  }
  focus() { this.ownerDocument.activeElement = this; }
}
class StrictDocument {
  constructor() { this.activeElement = null; }
  createElement(tag) { assert.match(tag, /^(section|h2|h3|p|div|label|span|input|button|form)$/u); return new StrictNode(this, tag); }
}
const all = root => [root, ...root.children.flatMap(all)];
function node(h, suffix) { const found = all(h.root).find(item => item.id === 'account-security-' + suffix); assert.ok(found, suffix); return found; }
const passwords = root => all(root).filter(item => item.tagName === 'INPUT' && item.type === 'password');
const controls = root => all(root).filter(item => ['INPUT', 'BUTTON'].includes(item.tagName));
const deferred = () => { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no; }); return { promise, resolve, reject }; };
const flush = () => new Promise(resolve => setImmediate(resolve));
const good = () => ({ ok: true, requires_login: true, revoked_credentials: 3, revoked_viewing_invites: 2 });
const failure = (status, code) => Object.assign(new Error('raw-private-secret <script>do-not-render</script>'), { status, code, body: { current_password: 'private' } });
const baseContext = (patch = {}) => ({ viewer: false, user: { id: 'user-a' }, tenant: { id: 'tenant-a' }, selection: 1,
  session: { id: 'session-a', tenant_id: 'tenant-a', owner_id: 'other-owner', state: 'idle', version: 1,
    permissions: { read: true, capture: false, control: false }, tracks: [] },
  workspaceRole: 'member', captureBusy: false, actionBusy: false, ...patch });
function harness({ context = baseContext(), respond = () => good(), revoked, failed, clientFactory } = {}) {
  const document = new StrictDocument(), root = document.createElement('section'); root.id = 'account-security';
  const calls = [], errors = [], revocations = [], slots = [], cancellations = [], bodyRefs = [];
  const request = async (path, options = {}) => {
    bodyRefs.push(options.body);
    calls.push({ path, ...options, ...(options.body ? { body: { ...options.body } } : {}) });
    return respond(path, options);
  };
  const realClient = new ManagementClient(request); realClient.setContext(context);
  const client = clientFactory ? clientFactory({ realClient, request, getContext: () => context }) : realClient;
  const run = client.run.bind(client), cancel = client.cancel.bind(client);
  client.run = (...args) => { slots.push(args[0]); return run(...args); };
  client.cancel = slot => { cancellations.push(slot); return cancel(slot); };
  let panel;
  const update = next => { context = next; realClient.setContext(next); panel.update(next); };
  panel = mountAccountSecurity({ root, client, onRevoked: result => { revocations.push(result); revoked?.(result, update); },
    onError: error => { errors.push(error); failed?.(error, update); } });
  panel.update(context);
  return { root, document, panel, client, realClient, calls, errors, revocations, slots, cancellations, bodyRefs, update,
    get context() { return context; } };
}
function fill(h, name = 'password', { current = 'current fixture', next = 'new fixture password', repeat = next, confirm = true } = {}) {
  node(h, name + '-current-password').value = current;
  if (name === 'password') { node(h, 'password-new-password').value = next; node(h, 'password-confirm-password').value = repeat; }
  node(h, name + '-confirm').checked = confirm;
}
async function submit(h, name = 'password') { node(h, name + '-submit').dispatch(); await flush(); }
function assertWiped(nodes) {
  for (const item of nodes) {
    if (item.tagName === 'INPUT') { assert.equal(item.value, ''); assert.equal(item.checked, false); }
    for (const handlers of item.listeners.values()) assert.equal(handlers.size, 0);
  }
}

test('dedicated mount contract; any authenticated non-viewer is visible without tenant or selected session', () => {
  const document = new StrictDocument(), root = document.createElement('section'), client = new ManagementClient(async () => good());
  assert.throws(() => mountAccountSecurity({ root, client }), /专用/u);
  root.id = 'account-security'; assert.throws(() => mountAccountSecurity({ root, client: {} }), /作用域/u);
  const panel = mountAccountSecurity({ root, client });
  assert.deepEqual(Object.keys(panel).sort(), ['destroy', 'reset', 'update']);
  assert.equal(root.hidden, true); panel.destroy();
  const h = harness({ context: baseContext({ tenant: null, session: null, workspaceRole: null }) });
  assert.equal(h.root.hidden, false); assert.equal(passwords(h.root).length, 4); assert.equal(controls(h.root).every(item => !item.disabled), true);
  for (let version = 2; version < 5; version++) h.update({ ...h.context, user: { ...h.context.user, name: 'poll ' + version } });
  assert.equal(h.calls.length, 0); assert.equal(h.slots.length, 0);
  h.update(baseContext({ viewer: true })); assert.equal(h.root.hidden, true); assert.equal(h.root.children.length, 0);
  h.update(baseContext({ user: null })); assert.equal(h.root.hidden, true); assert.equal(h.calls.length, 0);
});

test('visible labels, password autocomplete, independent confirmation and focusable inline Chinese status use existing classes', () => {
  const h = harness();
  assert.match(h.root.textContent, /不是删除账户.*不是密码重置邮件/u);
  assert.match(h.root.textContent, /全局撤权.*观看邀请/u);
  assert.match(h.root.textContent, /不会自动重新登录或恢复凭据/u);
  assert.equal(h.root.classList.contains('management-panel'), true);
  for (const input of passwords(h.root)) {
    assert.equal(input.maxLength, 2048); assert.equal(input.required, true);
    assert.equal(input.parentNode.tagName, 'LABEL'); assert.equal(input.parentNode.getAttribute('for'), input.id);
    assert.ok(input.parentNode.children.some(child => child.tagName === 'SPAN' && child.textContent));
    assert.ok(input.getAttribute('aria-describedby').includes('status'));
    assert.equal(input.autocomplete, input.id.includes('current') ? 'current-password' : 'new-password');
    assert.equal(input.listeners.has('paste'), false);
  }
  for (const name of ['password', 'revokeall']) {
    assert.equal(node(h, name + '-confirm').checked, false); assert.equal(node(h, name + '-confirm').type, 'checkbox');
    const status = node(h, name + '-status'); assert.equal(status.getAttribute('role'), 'status'); assert.equal(status.tabIndex, -1);
    assert.equal(status.parentNode.tagName, 'FORM'); assert.equal(status.parentNode.noValidate, true);
  }
});

test('password POST body is exact, no session authority required, and all fields clear before onRevoked', async () => {
  let h;
  h = harness({ context: baseContext({ session: null, tenant: null }), revoked: () => {
    assert.ok(passwords(h.root).every(item => item.value === ''));
    assert.ok(all(h.root).filter(item => item.type === 'checkbox').every(item => !item.checked));
  } });
  fill(h, 'revokeall'); fill(h, 'password', { current: ' current fixture ', next: '  新口令 fixture  😀  ' });
  await submit(h);
  assert.equal(h.calls.length, 1); assert.equal(h.calls[0].path, '/v1/auth/password'); assert.equal(h.calls[0].method, 'POST');
  assert.deepEqual(h.calls[0].body, { current_password: ' current fixture ', new_password: '  新口令 fixture  😀  ' });
  assert.deepEqual(h.slots, ['account-password']); assert.equal(h.revocations.length, 1); assert.equal(h.errors.length, 0);
  assert.deepEqual(h.bodyRefs[0], { current_password: '', new_password: '' });
  assert.ok(controls(h.root).every(item => item.disabled));
  await submit(h); assert.equal(h.calls.length, 1);
});

test('revoke-all has a separate reauthentication field and sends only current_password; lead owns identity clearing', async () => {
  let h;
  h = harness({ revoked: (_result, update) => {
    assert.ok(passwords(h.root).every(item => !item.value));
    update(baseContext({ user: null, tenant: null, session: null, selection: 2 }));
  } });
  fill(h); fill(h, 'revokeall', { current: '独立当前密码' });
  const old = all(h.root); await submit(h, 'revokeall');
  assert.deepEqual(h.calls.map(call => [call.path, call.method, call.body]), [['/v1/auth/revoke-all', 'POST', { current_password: '独立当前密码' }]]);
  assert.deepEqual(h.slots, ['account-revokeall']); assert.equal(h.revocations.length, 1);
  assert.equal(h.root.hidden, true); assertWiped(old); assert.equal(h.calls.length, 1);
});

test('both confirmations are explicit, independent, and confirmation passwords compare exactly without normalization', async () => {
  const h = harness(); fill(h, 'password', { confirm: false }); fill(h, 'revokeall', { confirm: true });
  await submit(h); assert.equal(h.calls.length, 0); assert.equal(node(h, 'password-confirm').getAttribute('aria-invalid'), 'true');
  assert.equal(h.document.activeElement, node(h, 'password-status'));
  fill(h, 'password', { next: 'new fixture é password', repeat: 'new fixture e\u0301 password' });
  await submit(h); assert.equal(h.calls.length, 0); assert.match(node(h, 'password-status').textContent, /完全一致/u);
  fill(h, 'revokeall', { confirm: false }); await submit(h, 'revokeall'); assert.equal(h.calls.length, 0);
  fill(h, 'revokeall', { current: '', confirm: true }); await submit(h, 'revokeall'); assert.equal(h.calls.length, 0);
  assert.equal(node(h, 'revokeall-current-password').getAttribute('aria-invalid'), 'true'); assert.equal(h.errors.length, 0);
});

test('new password enforces Unicode codepoint, UTF-8, control, surrogate and nonblank bounds before HTTP', async () => {
  const invalid = ['', 'x'.repeat(11), '😀'.repeat(6), 'x'.repeat(1025), '😀'.repeat(1025), ' '.repeat(12), '\u3000'.repeat(12),
    'x'.repeat(11) + '\u0000', 'x'.repeat(11) + '\u007f', 'x'.repeat(11) + '\u0085', 'x'.repeat(11) + '\ud800', 'x'.repeat(11) + '\udfff'];
  for (const next of invalid) {
    const h = harness(); fill(h, 'password', { next }); await submit(h);
    assert.equal(h.calls.length, 0); assert.equal(node(h, 'password-new-password').getAttribute('aria-invalid'), 'true');
    assert.equal(h.document.activeElement, node(h, 'password-status'));
  }
  for (const next of ['x'.repeat(12), '😀'.repeat(12), '😀'.repeat(1024), '粤'.repeat(1024), 'x'.repeat(11) + '\u200d', ' new fixture ']) {
    const h = harness(); fill(h, 'password', { next }); await submit(h);
    assert.equal(h.calls.length, 1); assert.equal(h.calls[0].body.new_password, next); assert.equal(h.revocations.length, 1);
    assert.ok([...next].length <= 1024); assert.ok(Buffer.byteLength(next, 'utf8') <= 4096);
  }
});

test('current password requires 1–1024 codepoints, rejects allblank/Cc/Cs and preserves exact surrounding whitespace', async () => {
  for (const current of ['', ' ', '\u3000', 'a'.repeat(1025), '😀'.repeat(1025), '\u000a', '\u0085', '\ud800', '\udfff']) {
    const h = harness(); fill(h, 'revokeall', { current }); await submit(h, 'revokeall');
    assert.equal(h.calls.length, 0); assert.equal(node(h, 'revokeall-current-password').getAttribute('aria-invalid'), 'true');
  }
  for (const current of ['a', '😀'.repeat(1024), ' e\u0301 ']) {
    const h = harness(); fill(h, 'revokeall', { current }); await submit(h, 'revokeall');
    assert.equal(h.calls.length, 1); assert.equal(h.calls[0].body.current_password, current);
  }
});

test('wrong current 403 preserves account, never expires globally, and clears ALL password fields before error display', async () => {
  for (const name of ['password', 'revokeall']) {
    const h = harness({ respond: () => Promise.reject(failure(403, 'invalid_current_password')) });
    fill(h); fill(h, 'revokeall'); const user = h.context.user; await submit(h, name);
    assert.equal(h.errors.length, 0); assert.equal(h.revocations.length, 0); assert.equal(h.context.user, user);
    assert.equal(h.root.hidden, false); assert.ok(passwords(h.root).every(item => item.value === ''));
    assert.equal(node(h, name + '-current-password').getAttribute('aria-invalid'), 'true');
    assert.match(node(h, name + '-status').textContent, /当前密码不正确.*当前登录未被此错误退出/u);
    assert.doesNotMatch(h.root.textContent, /raw-private|<script>|private-secret/u);
    assert.equal(h.document.activeElement, node(h, name + '-status'));
    assert.ok(all(h.root).filter(item => item.type === 'checkbox').every(item => !item.checked));
    await submit(h, name); assert.equal(h.calls.length, 1, 'no automatic retry or retained body');
  }
});

test('server remains authority: unchanged-password 422 and conflict are translated, sanitized, and not retried', async () => {
  for (const [status, code, expected] of [[422, 'password_unchanged', /不能与当前密码相同/u], [422, 'invalid_password', /服务端规则/u],
    [409, 'account_security_conflict', /状态已改变/u], [429, 'rate_limited', /过于频繁/u], [0, 'request_timeout', /可能已提交/u],
    [0, 'network_error', /可能已提交/u], [500, 'unknown_code', /未确认完成/u], [403, 'forbidden', /无权/u]]) {
    let h;
    h = harness({ respond: () => Promise.reject(failure(status, code)), failed: () => assert.ok(passwords(h.root).every(item => !item.value)) });
    fill(h, 'password', { current: 'same fixture password', next: 'same fixture password' }); await submit(h);
    assert.equal(h.calls.length, 1); assert.equal(h.errors.length, 1); assert.equal(h.revocations.length, 0);
    assert.equal(h.errors[0].code, code); assert.equal(h.errors[0].status, status); assert.equal(h.errors[0].body, undefined);
    assert.match(node(h, 'password-status').textContent, expected); assert.doesNotMatch(h.errors[0].message, /raw-private|<script>/u);
    h.update(h.context); await flush(); assert.equal(h.calls.length, 1);
  }
});

test('response requires literal ok:true AND requires_login:true before any revocation callback', async () => {
  for (const response of [undefined, {}, { ok: true }, { requires_login: true }, { ok: 'true', requires_login: true }, { ok: true, requires_login: 1 }]) {
    const h = harness({ respond: () => response }); fill(h); await submit(h);
    assert.equal(h.revocations.length, 0); assert.equal(h.errors.length, 1); assert.equal(h.errors[0].code, 'invalid_security_response');
    assert.ok(passwords(h.root).every(item => !item.value)); assert.match(node(h, 'password-status').textContent, /未确认全局撤权/u);
  }
});

test('only current real 401 is sent to lead onError, after clearing secrets, and lead may reset synchronously', async () => {
  let h;
  h = harness({ respond: () => Promise.reject(failure(401, 'invalid_auth')), failed: (_error, update) => {
    assert.ok(passwords(h.root).every(item => !item.value)); update(baseContext({ user: null, tenant: null, session: null, selection: 2 }));
  } });
  fill(h); const old = all(h.root); await submit(h);
  assert.equal(h.errors.length, 1); assert.equal(h.errors[0].code, 'invalid_auth'); assert.equal(h.revocations.length, 0);
  assert.equal(h.root.hidden, true); assertWiped(old);
});

test('pending prevents duplicate submit across both forms; capture/action busy disable only dedicated root controls', async () => {
  const wait = deferred(), h = harness({ respond: () => wait.promise });
  const ordinaryLogout = h.document.createElement('button'); ordinaryLogout.disabled = false;
  fill(h); fill(h, 'revokeall'); node(h, 'password-submit').dispatch();
  assert.equal(h.root.getAttribute('aria-busy'), 'true'); assert.ok(controls(h.root).every(item => item.disabled));
  node(h, 'revokeall-status').parentNode.dispatch('submit'); node(h, 'password-status').parentNode.dispatch('submit');
  assert.equal(h.calls.length, 1); wait.reject(failure(403, 'invalid_current_password')); await flush();
  for (const patch of [{ captureBusy: true }, { actionBusy: true }]) {
    h.update({ ...h.context, ...patch }); assert.ok(controls(h.root).every(item => item.disabled));
    fill(h); node(h, 'password-status').parentNode.dispatch('submit'); assert.equal(h.calls.length, 1);
    assert.equal(ordinaryLogout.disabled, false); assert.match(h.root.textContent, /普通退出登录仍可使用/u);
    h.update({ ...h.context, captureBusy: false, actionBusy: false });
  }
});

test('same-scope poll preserves password DOM and values; identity/selection/privilege changes wipe old refs', () => {
  const h = harness(); fill(h);
  const current = node(h, 'password-current-password');
  h.update({ ...h.context, session: { ...h.context.session, title: 'fresh title', version: 8, tracks: [{ state: 'ended' }] } });
  assert.equal(node(h, 'password-current-password'), current); assert.equal(current.value, 'current fixture');
  assert.equal(node(h, 'password-confirm').checked, true); assert.equal(h.calls.length, 0);
  for (const patch of [ctx => ({ user: { id: 'user-b' } }), ctx => ({ tenant: { id: 'tenant-b' } }),
    ctx => ({ session: null }), ctx => ({ selection: ctx.selection + 1 }), ctx => ({ workspaceRole: 'org_admin' }),
    ctx => ({ user: { ...ctx.user, role: 'org_admin' } }), ctx => ({ session: { id: 'new', permissions: { capture: true } } }),
    ctx => ({ session: { ...ctx.session, permissions: { ...ctx.session.permissions, capture: false } } }), ctx => ({ viewer: true })]) {
    if (h.root.hidden) h.update(baseContext());
    fill(h); const old = all(h.root); h.update({ ...h.context, ...patch(h.context) }); assertWiped(old);
    if (!h.root.hidden) assert.ok(passwords(h.root).every(item => !item.value));
  }
});

test('reset/destroy wipe even externally detached input references and remove all listeners; stale handlers cannot post', async () => {
  const h = harness(); fill(h); fill(h, 'revokeall');
  const old = all(h.root), form = node(h, 'password-status').parentNode;
  const stale = [...form.listeners.get('submit')][0], detached = node(h, 'password-current-password');
  detached.parentNode.replaceChildren(); h.panel.reset(); assertWiped(old);
  assert.equal(detached.value, ''); assert.equal(detached.disabled, true); assert.equal(h.root.children.length, 0);
  h.update(baseContext()); fill(h); let prevented = false;
  stale({ preventDefault() { prevented = true; } }); await flush();
  assert.equal(prevented, true); assert.equal(h.calls.length, 0); assert.equal(node(h, 'password-current-password').value, 'current fixture');
  const newer = all(h.root); h.panel.destroy(); h.panel.destroy(); assertWiped(newer);
  h.update(baseContext({ user: { id: 'user-b' } })); assert.equal(h.root.hidden, true); assert.equal(h.root.children.length, 0);
  assert.ok(h.cancellations.includes('account-password')); assert.ok(h.cancellations.includes('account-revokeall'));
});

for (const outcome of ['success', '401', '403', 'wrong403']) test('real client suppresses late old ' + outcome + ' without clearing new account fields or callbacks', async () => {
  const wait = deferred(), h = harness({ respond: () => wait.promise }); fill(h); node(h, 'password-submit').dispatch();
  const old = all(h.root); assert.equal(h.calls.length, 1);
  h.update(baseContext({ user: { id: 'user-b' }, selection: 2 })); assert.equal(h.calls[0].signal.aborted, true); assertWiped(old);
  fill(h, 'password', { current: 'new account untouched', next: 'new account password' });
  if (outcome === 'success') wait.resolve(good()); else wait.reject(failure(outcome === '401' ? 401 : 403,
    outcome === 'wrong403' ? 'invalid_current_password' : outcome === '401' ? 'invalid_auth' : 'forbidden'));
  await flush(); assert.equal(h.errors.length, 0); assert.equal(h.revocations.length, 0);
  assert.equal(node(h, 'password-current-password').value, 'new account untouched'); assert.equal(node(h, 'password-confirm').checked, true);
  assert.equal(h.root.hidden, false); assert.equal(h.calls.length, 1);
});

test('client epoch change without panel update cannot post old password to a newly logged-in identity', async () => {
  const h = harness(); fill(h);
  h.realClient.setContext(baseContext({ user: { id: 'user-b' }, selection: 2 }));
  node(h, 'password-status').parentNode.dispatch('submit'); await flush(); assert.equal(h.calls.length, 0);
  const old = all(h.root); h.update(baseContext({ user: { id: 'user-b' }, selection: 2 })); assertWiped(old);
});

test('live client guard rechecks capture busy even before panel receives context, suppresses old result and clears inputs', async () => {
  const wait = deferred(), h = harness({ respond: () => wait.promise }); fill(h); node(h, 'password-submit').dispatch();
  h.realClient.setContext({ ...h.context, captureBusy: true }); wait.resolve(good()); await flush();
  assert.equal(h.revocations.length, 0); assert.equal(h.errors.length, 0); assert.ok(passwords(h.root).every(item => !item.value));
  assert.equal(h.calls.length, 1);
});

test('local generation blocks deferred operation dispatch from a broken client, including same-scope ABA reset', async () => {
  const dispatch = deferred();
  const h = harness({ clientFactory: ({ realClient, request, getContext }) => ({
    get scope() { return realClient.scope; }, cancel() {},
    async run(_slot, _guard, operation, apply) {
      const captured = getContext(); await dispatch.promise; const result = await operation(request, captured); apply(result, captured);
    }
  }) });
  fill(h); node(h, 'password-submit').dispatch(); h.panel.reset(); h.update(baseContext());
  fill(h, 'password', { current: 'new epoch password' }); dispatch.resolve(); await flush();
  assert.equal(h.calls.length, 0); assert.equal(h.revocations.length, 0); assert.equal(h.errors.length, 0);
  assert.equal(node(h, 'password-current-password').value, 'new epoch password');
});

for (const outcome of ['success', '401', '403']) test('local generation suppresses old ' + outcome + ' even if noncompliant client ignores guards/cancellation', async () => {
  const wait = deferred();
  const h = harness({ respond: () => wait.promise, clientFactory: ({ realClient, request, getContext }) => ({
    get scope() { return realClient.scope; }, cancel() {},
    async run(_slot, _guard, operation, apply) { const captured = getContext(); const result = await operation(request, captured); apply(result, captured); }
  }) });
  fill(h); node(h, 'password-submit').dispatch(); h.panel.reset(); h.update(baseContext()); fill(h, 'password', { current: 'new epoch password' });
  if (outcome === 'success') wait.resolve(good()); else wait.reject(failure(Number(outcome), outcome === '401' ? 'invalid_auth' : 'forbidden'));
  await flush(); assert.equal(h.calls.length, 1); assert.equal(h.errors.length, 0); assert.equal(h.revocations.length, 0);
  assert.equal(node(h, 'password-current-password').value, 'new epoch password');
});

test('beginAccountSecurity lock captures immutable body before actionBusy update and always releases after failure', async () => {
  const wait = deferred(), h = harness({ respond: () => wait.promise }); let acquired = 0, released = 0;
  h.client.beginAccountSecurity = () => {
    acquired++; h.client.securityBusy = true;
    h.update({ ...h.context, actionBusy: true });
    node(h, 'password-current-password').value = 'must not replace captured body';
    return () => { released++; h.client.securityBusy = false; h.update({ ...h.context, actionBusy: false }); };
  };
  fill(h); node(h, 'password-submit').dispatch();
  assert.equal(acquired, 1); assert.equal(h.calls.length, 1); assert.equal(h.calls[0].body.current_password, 'current fixture');
  assert.equal(h.context.actionBusy, true); assert.equal(released, 0);
  let siblingCalls = 0; await h.realClient.run('workspace-switch', () => true, () => { siblingCalls++; }); assert.equal(siblingCalls, 0);
  wait.reject(failure(403, 'invalid_current_password')); await flush();
  assert.equal(released, 1); assert.equal(h.context.actionBusy, false); assert.ok(controls(h.root).every(item => !item.disabled));
  assert.ok(passwords(h.root).every(item => !item.value)); assert.equal(h.errors.length, 0);
});

test('refused account lock never dispatches, clears secrets, and never invokes global callbacks', async () => {
  const h = harness(); h.client.beginAccountSecurity = () => null;
  fill(h); await submit(h); assert.equal(h.calls.length, 0); assert.equal(h.slots.length, 0);
  assert.ok(passwords(h.root).every(item => !item.value)); assert.equal(h.errors.length, 0); assert.equal(h.revocations.length, 0);
  assert.match(node(h, 'password-status').textContent, /未提交/u);
});

test('old release cannot release new account lock after synchronous onRevoked identity teardown', async () => {
  let active = null, releases = 0, h;
  h = harness({ revoked: (_result, update) => { active = {}; update(baseContext({ user: { id: 'user-b' }, selection: 2 })); fill(h, 'password', { current: 'new identity password' }); } });
  h.client.beginAccountSecurity = () => {
    const ticket = {}; active = ticket; h.update({ ...h.context, actionBusy: true });
    return () => { releases++; if (active !== ticket) return; active = null; h.update({ ...h.context, actionBusy: false }); };
  };
  fill(h); await submit(h); assert.equal(releases, 1); assert.ok(active); assert.equal(h.revocations.length, 1);
  assert.equal(node(h, 'password-current-password').value, 'new identity password'); assert.equal(h.context.user.id, 'user-b');
});

test('real API serialization uses cookie+CSRF only at fixed public route and mocked fetch, no credential logging or query', async () => {
  const wire = [], h = harness();
  h.realClient.api = createApiClient({ getCsrf: () => 'fixture-csrf', fetchImpl: async (path, options) => {
    wire.push({ path, options }); return { ok: true, status: 200, json: async () => good() };
  } });
  fill(h); await submit(h); assert.equal(wire.length, 1);
  assert.equal(wire[0].path, '/v1/auth/password'); assert.doesNotMatch(wire[0].path, /[?#]/u);
  assert.deepEqual(JSON.parse(wire[0].options.body), { current_password: 'current fixture', new_password: 'new fixture password' });
  assert.equal(wire[0].options.method, 'POST'); assert.equal(wire[0].options.credentials, 'same-origin');
  assert.equal(wire[0].options.headers['X-CSRF-Token'], 'fixture-csrf'); assert.equal(wire[0].options.headers.Authorization, undefined);
  assert.equal(wire[0].options.cache, 'no-store'); assert.equal(h.revocations.length, 1);
});

test('external module source has no HTML sinks, storage, global transport, password drafts or automatic activity', async () => {
  const source = await readFile(new URL('../../apps/web/src/account-security.mjs', import.meta.url), 'utf8');
  assert.doesNotMatch(source, /innerHTML|outerHTML|insertAdjacentHTML|document\.write|localStorage|sessionStorage|indexedDB|eval\s*\(|console\.|fetch\s*\(|setTimeout|setInterval|WebSocket|window\./u);
  assert.doesNotMatch(source, /on(click|submit|error)\s*=|\.style\s*=/u);
  assert.deepEqual([...source.matchAll(/['"](\/v1\/[^'"]+)['"]/gu)].map(match => match[1]).sort(), ['/v1/auth/password', '/v1/auth/revoke-all']);
  assert.match(source, /export function mountAccountSecurity/u);
  assert.match(source, /client\.run\(slot, current/u); assert.match(source, /body = null/u);
  const h = harness({ context: baseContext({ viewer: true }) }); assert.equal(h.root.hidden, true); assert.equal(h.calls.length, 0);
  assert.equal(managementScope(h.context), h.client.scope);
});
