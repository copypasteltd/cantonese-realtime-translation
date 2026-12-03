import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { mountManagementPanel, parseGlossaryText, formatGlossaryText, glossarySourceKey, parseRetentionDays, retentionIsEditable } from '../../apps/web/src/management-panel.mjs';
import { ManagementClient } from '../../apps/web/src/management-client.mjs';

// No browser or DOM dependency: unsupported APIs and any HTML sink fail immediately.
class StrictNode {
  constructor(document, tag) {
    this.ownerDocument = document; this.tagName = tag.toUpperCase(); this.children = []; this.parentNode = null;
    this.attributes = new Map(); this.listeners = new Map(); this.dataset = {}; this.className = ''; this.id = '';
    this._text = ''; this._value = ''; this.disabled = false; this.hidden = false; this.checked = false;
    this.classList = {
      add: (...names) => { this.className = [...new Set([...this.className.split(/\s+/u).filter(Boolean), ...names])].join(' '); },
      contains: name => this.className.split(/\s+/u).includes(name),
      toggle: (name, force) => {
        const current = new Set(this.className.split(/\s+/u).filter(Boolean));
        if (force ?? !current.has(name)) current.add(name); else current.delete(name);
        this.className = [...current].join(' '); return current.has(name);
      }
    };
  }
  get textContent() { return this._text + this.children.map(child => child.textContent).join(''); }
  set textContent(value) { this.replaceChildren(); this._text = String(value); }
  get value() { return this._value; }
  set value(value) {
    this._value = String(value);
    if (this.tagName === 'SELECT' && !this.children.some(child => child.value === this._value)) this._value = '';
  }
  get innerHTML() { throw new Error('HTML sink forbidden'); }
  set innerHTML(_value) { throw new Error('HTML sink forbidden'); }
  get outerHTML() { throw new Error('HTML sink forbidden'); }
  set outerHTML(_value) { throw new Error('HTML sink forbidden'); }
  insertAdjacentHTML() { throw new Error('HTML sink forbidden'); }
  append(...nodes) {
    for (const node of nodes) {
      assert.ok(node instanceof StrictNode);
      if (node.parentNode) {
        const index = node.parentNode.children.indexOf(node); node.parentNode.children.splice(index, 1);
      }
      node.parentNode = this; this.children.push(node);
    }
  }
  replaceChildren(...nodes) { for (const node of this.children) node.parentNode = null; this.children = []; this._text = ''; this.append(...nodes); }
  setAttribute(name, value) { assert.doesNotMatch(name, /^on|^style$/iu); this.attributes.set(name, String(value)); }
  getAttribute(name) { return this.attributes.get(name) ?? null; }
  removeAttribute(name) { this.attributes.delete(name); }
  addEventListener(name, callback) { const group = this.listeners.get(name) ?? new Set(); group.add(callback); this.listeners.set(name, group); }
  removeEventListener(name, callback) { this.listeners.get(name)?.delete(callback); }
  dispatch(name = 'click') {
    if (this.disabled) return;
    for (const callback of [...this.listeners.get(name) ?? []]) callback({ target: this, preventDefault() {} });
  }
  focus() { this.ownerDocument.activeElement = this; }
}
class StrictDocument {
  constructor() { this.activeElement = null; }
  createElement(tag) { assert.match(tag, /^(section|h2|h3|p|div|label|span|input|textarea|select|option|button|ul|li)$/u); return new StrictNode(this, tag); }
}
function all(root) { return [root, ...root.children.flatMap(all)]; }
function byId(root, suffix) { const node = all(root).find(node => node.id === 'management-' + suffix); assert.ok(node, suffix); return node; }
function action(root, name) { const node = all(root).find(node => node.dataset.action === name); assert.ok(node, name); return node; }
function section(root, name) { return byId(root, name + '-heading').parentNode; }
function deferred() { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no; }); return { promise, resolve, reject }; }
const flush = () => new Promise(resolve => setImmediate(resolve));
const failure = (status, code = 'version_conflict') => Object.assign(new Error('raw-private-server-message'), { status, code });
function baseContext(patch = {}) {
  return { viewer: false, user: { id: 'owner' }, tenant: { id: 'tenant-a', name: '测试工作区' },
    session: { id: 'session-a', title: '测试会话', owner_id: 'owner', tenant_id: 'tenant-a', state: 'idle', version: 1, tracks: [] },
    selection: 1, workspaceRole: 'org_admin', captureBusy: false, actionBusy: false, ...patch };
}
function harness({ context = baseContext(), respond = () => ({}), workspaceSelected, sessionChanged, useClient = true } = {}) {
  const document = new StrictDocument(), root = document.createElement('section'); root.id = 'management-panel';
  const calls = [], errors = [], selections = [], changes = [];
  const client = new ManagementClient(async (path, options = {}) => { calls.push({ path, ...options }); return respond(path, options); });
  client.setContext(context);
  let panel;
  const update = next => { context = next; client.setContext(next); panel.update(next); };
  const supplied = useClient ? client : {
    isOwner: next => client.isOwner(next), isAdmin: next => client.isAdmin(next), sessionPath: next => client.sessionPath(next),
    run: async (_slot, _guard, operation, apply) => {
      // Deliberately broken lead: local generation must STILL reject late apply and errors.
      const captured = context; const result = await operation((path, options = {}) => { calls.push({ path, ...options }); return respond(path, options); }, captured);
      apply(result, captured); return result;
    }
  };
  panel = mountManagementPanel({ root, client: supplied, onError: error => errors.push(error),
    onWorkspaceSelected: result => { selections.push(result); workspaceSelected?.(result, update); },
    onSessionChanged: result => { changes.push(result); sessionChanged?.(result, update); } });
  panel.update(context);
  return { document, root, panel, client, calls, errors, selections, changes, update, get context() { return context; } };
}
async function click(h, name) { action(h.root, name).dispatch(); await flush(); }
function put(h, id, value) { byId(h.root, id).value = value; }

test('glossary preserves literal spelling and rejects normalized duplicate source forms', () => {
  const pairs = [{ source: ' ＡＳＲ ', target: '<tag>识别</tag>' }, { source: '粤語', target: '粤语' }];
  assert.deepEqual(parseGlossaryText(formatGlossaryText(pairs)), pairs);
  assert.deepEqual(parseGlossaryText('\r\n粤語\t粤语\r\n\n'), [{ source: '粤語', target: '粤语' }]);
  assert.deepEqual(parseGlossaryText('   \n'), []);
  for (const [first, second] of [[' ASR ', 'ａｓｒ'], ['Straße', 'STRASSE'], ['Σ', 'ς'], ['ﬀ', 'ff'], ['ᾲ', 'ὰι']]) {
    assert.equal(glossarySourceKey(first), glossarySourceKey(second));
    assert.throws(() => parseGlossaryText(first + '\tx\n' + second + '\ty'), /重复/u);
  }
  assert.notEqual(glossarySourceKey('ı'), glossarySourceKey('i'));
});

test('glossary limits count code points, reject control characters and enforce exact TSV shape', () => {
  assert.equal(parseGlossaryText('😀'.repeat(80) + '\tx')[0].source.length, 160);
  for (const value of ['a', 'a\tb\tc', '\tb', 'a\t', '\t', ' \t ', 'a\t\u200b', 'a\t\u0000', '\ud800\tx', 'a\t\u2028', 'x'.repeat(81) + '\tx', '℀'.repeat(40) + '\tx']) {
    assert.throws(() => parseGlossaryText(value), value);
  }
  const fifty = Array.from({ length: 50 }, (_, i) => ({ source: '词' + i, target: '译' }));
  assert.equal(parseGlossaryText(formatGlossaryText(fifty)).length, 50);
  assert.throws(() => formatGlossaryText([...fifty, { source: '额外', target: '多' }]), /50/u);
  const max = Array.from({ length: 25 }, (_, i) => ({ source: (String(i) + 'a'.repeat(80)).slice(0, 80), target: '中'.repeat(80) }));
  assert.equal(parseGlossaryText(formatGlossaryText(max)).length, 25);
  assert.throws(() => formatGlossaryText([...max, { source: '超出', target: '一' }]), /4000/u);
  assert.throws(() => formatGlossaryText([{ source: 'a', target: 'b', extra: 'x' }]));
  assert.throws(() => parseGlossaryText(' '.repeat(8193)));
});

test('dependency-free generated glossary roundtrips and key idempotence cover bounded spelling space', () => {
  let seed = 20261201;
  const next = n => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return seed % n; };
  const alphabet = [...'粤語AbßΣς😀中ﬀＡı'];
  for (let sample = 0; sample < 100; sample += 1) {
    const entries = Array.from({ length: next(20) }, (_, i) => ({ source: String(i) + ':' + Array.from({ length: next(30) }, () => alphabet[next(alphabet.length)]).join(''), target: '译' + i }));
    assert.deepEqual(parseGlossaryText(formatGlossaryText(entries)), entries);
    for (const entry of entries) assert.equal(glossarySourceKey(glossarySourceKey(entry.source)), glossarySourceKey(entry.source));
  }
});

test('retention range parser and idle gate fail closed', () => {
  for (let days = 0; days <= 365; days += 1) assert.equal(parseRetentionDays(String(days)), days);
  for (const value of ['', ' ', '-1', '366', '1.5', '1e2', '0x10', '+1', 'NaN', '∞', '9999', 1, null]) assert.throws(() => parseRetentionDays(value));
  assert.equal(retentionIsEditable(baseContext()), true);
  for (const patch of [{ captureBusy: true }, { actionBusy: true }, { session: { state: 'live', tracks: [] } },
    { session: { state: 'idle' } }, { session: { state: 'idle', tracks: [{ state: 'created' }] } }, { session: { state: 'idle', tracks: [{ state: 'draining' }] } }]) {
    assert.equal(retentionIsEditable(baseContext(patch)), false);
  }
  assert.equal(retentionIsEditable(baseContext({ session: { state: 'idle', tracks: [{ state: 'ended' }] } })), true);
});

test('mount requires dedicated root and update/polls cause zero HTTP or form overwrite', async () => {
  const document = new StrictDocument();
  assert.throws(() => mountManagementPanel({ root: document.createElement('div'), client: {} }), /management-panel/u);
  const h = harness();
  put(h, 'workspace-name', '未保存名称');
  for (let version = 2; version < 12; version += 1) h.update({ ...h.context, session: { ...h.context.session, version } });
  assert.equal(h.calls.length, 0); assert.equal(byId(h.root, 'workspace-name').value, '未保存名称');
  assert.deepEqual(Object.keys(h.panel).sort(), ['destroy', 'reset', 'update']);
  assert.equal(all(h.root).filter(node => node.getAttribute('role') === 'status').length, 6);
  for (const input of all(h.root).filter(node => ['INPUT', 'TEXTAREA', 'SELECT'].includes(node.tagName))) {
    assert.equal(input.parentNode.tagName, 'LABEL'); assert.ok(input.parentNode.textContent.trim());
    assert.ok(input.getAttribute('aria-describedby'));
  }
});

test('viewer/logged out cannot render or request; member sees only appropriate sections', async () => {
  for (const context of [baseContext({ viewer: true }), baseContext({ user: null })]) {
    const h = harness({ context }); assert.equal(h.root.hidden, true); assert.equal(h.root.children.length, 0); assert.equal(h.calls.length, 0);
  }
  const h = harness({ context: baseContext({ user: { id: 'member' }, workspaceRole: 'member' }) });
  assert.equal(section(h.root, 'members').hidden, true); assert.equal(section(h.root, 'roles').hidden, true);
  assert.equal(section(h.root, 'session-glossary').hidden, true); assert.equal(section(h.root, 'retention').hidden, true);
  assert.equal(section(h.root, 'tenant-glossary').hidden, false);
  await click(h, 'members-load'); await click(h, 'roles-load'); assert.equal(h.calls.length, 0);
  assert.equal(action(h.root, 'tenant-glossary-save').disabled, true);
  assert.equal(byId(h.root, 'tenant-glossary-entries').readOnly, true);
  const empty = harness({ context: baseContext({ session: null }) });
  assert.equal(section(empty.root, 'workspaces').hidden, false); assert.equal(section(empty.root, 'tenant-glossary').hidden, false);
});

test('workspaces refresh/create only explicit requests and render hostile text literally', async () => {
  const h = harness({ respond: (_path, options) => options.method === 'POST' ? { workspace: { id: 't/new', name: '<img onerror=x>' } } :
    { workspaces: [{ id: 'tenant-a', name: '<script>x</script>', role: 'org_admin' }] } });
  await click(h, 'workspace-refresh');
  assert.equal(h.calls.length, 1); assert.equal(h.calls[0].path, '/v1/workspaces');
  assert.ok(byId(h.root, 'workspace').textContent.includes('<script>x</script>'));
  put(h, 'workspace-name', ' 新团队 '); await click(h, 'workspace-create');
  assert.deepEqual(h.calls[1].body, { name: '新团队' }); assert.equal(h.calls[1].path, '/v1/workspaces');
  assert.equal(h.selections.length, 0); assert.equal(byId(h.root, 'workspace').value, 't/new');
  assert.match(h.root.textContent, /<img onerror=x>/u);
  assert.equal(byId(h.root, 'workspace-name').value, '');
});

test('workspace selection is disabled by capture/action busy and has no HTTP after synchronous callback', async () => {
  const result = { user: { id: 'owner' }, tenant: { id: 't/new', name: '新团队' }, csrf: 'fixture' };
  let h; h = harness({ respond: path => path.endsWith('/select') ? result : { workspaces: [{ id: 't/new', name: '新团队', role: 'org_admin' }] },
    workspaceSelected: (_value, update) => { assert.equal(h.calls.length, 2); update(baseContext({ tenant: result.tenant, session: null, selection: 3 })); } });
  await click(h, 'workspace-refresh');
  for (const patch of [{ captureBusy: true }, { actionBusy: true }]) {
    h.update({ ...h.context, ...patch }); assert.equal(action(h.root, 'workspace-select').disabled, true);
    await click(h, 'workspace-select'); assert.equal(h.calls.length, 1);
    h.update({ ...h.context, captureBusy: false, actionBusy: false });
  }
  await click(h, 'workspace-select');
  assert.equal(h.calls[1].path, '/v1/workspaces/t%2Fnew/select'); assert.deepEqual(h.calls[1].body, {});
  assert.deepEqual(h.selections, [result]); assert.equal(h.calls.length, 2);
  assert.equal(byId(h.root, 'workspace').value, ''); assert.doesNotMatch(h.root.textContent, /测试会话/u);
});

test('workspace switch hook runs before run, survives synchronous reset and releases lock once', async () => {
  const gate = deferred();
  const h = harness({ respond: path => path.endsWith('/select') ? gate.promise : { workspaces: [{ id: 'target', name: '目标', role: 'member' }] } });
  await click(h, 'workspace-refresh');
  const events = [];
  h.client.beginWorkspaceSwitch = () => {
    events.push('begin'); h.client.switching = true;
    h.update({ ...h.context, session: null, selection: 2, actionBusy: true });
    return () => { events.push('release'); h.client.switching = false; h.update({ ...h.context, actionBusy: false }); };
  };
  const run = h.client.run.bind(h.client);
  h.client.run = (...args) => { events.push(args[0]); return run(...args); };
  action(h.root, 'workspace-select').dispatch();
  assert.deepEqual(events, ['begin', 'workspace-switch']);
  assert.equal(h.calls.length, 2); assert.equal(h.calls[1].path, '/v1/workspaces/target/select');
  assert.equal(action(h.root, 'workspace-select').disabled, true);
  gate.resolve({ user: { id: 'owner' }, tenant: { id: 'target' } }); await flush();
  assert.deepEqual(events, ['begin', 'workspace-switch', 'release']); assert.equal(h.selections.length, 1);
  assert.equal(h.calls.length, 2);
});

test('failed workspace switch releases hook, reports inline current error and does not callback', async () => {
  const h = harness({ respond: path => path.endsWith('/select') ? Promise.reject(failure(403)) : { workspaces: [{ id: 'target', name: '目标', role: 'member' }] } });
  await click(h, 'workspace-refresh'); let releases = 0;
  h.client.beginWorkspaceSwitch = () => () => { releases += 1; };
  await click(h, 'workspace-select');
  assert.equal(releases, 1); assert.equal(h.selections.length, 0); assert.equal(h.errors.length, 1);
  assert.equal(h.document.activeElement, byId(h.root, 'workspaces-status'));
  assert.match(byId(h.root, 'workspaces-status').textContent, /无权/u); assert.doesNotMatch(h.root.textContent, /raw-private/u);
});

function directoryFixture(kind, values) {
  const rows = values.map(row => kind === 'members' ? { ...row, display_name: 'Fixture' } : row);
  return { [kind]: rows, directory_page: { kind, tenant_id: 'tenant-a', session_id: kind === 'members' ? null : 'session-a',
    version: 'a'.repeat(64), page_size: 20, after: '0', next: null, previous: null, row_cursors: rows.map((_, index) => String(index + 1)) } };
}

test('members use current-page row CAS, invalidate after save and require explicit reload', async () => {
  const members = new Map([['known', { user_id: 'known', role: 'member', status: 'active', version: 7 }]]);
  const h = harness({ respond: (_path, options) => {
    if (options.method !== 'POST') return directoryFixture('members', [...members.values()]);
    const body = options.body, row = { user_id: body.user_id, role: body.role === 'removed' ? 'member' : body.role,
      status: body.role === 'removed' ? 'removed' : 'active', version: body.expected_version + 1 };
    members.set(row.user_id, row); return { member: row };
  } });
  await click(h, 'members-load');
  assert.equal(h.calls[0].path, '/v1/workspaces/tenant-a/members?page_size=20&after=0');
  put(h, 'member-id', 'known'); put(h, 'member-role', 'org_admin'); await click(h, 'members-save');
  assert.equal(h.calls[1].path, '/v1/workspaces/tenant-a/members');
  assert.deepEqual(h.calls[1].body, { user_id: 'known', role: 'org_admin', expected_version: 7 });
  assert.equal(action(h.root, 'members-save').disabled, true); await click(h, 'members-save'); assert.equal(h.calls.length, 2);
  assert.equal(byId(h.root, 'member-id').value, 'known'); assert.match(byId(h.root, 'members-receipt').textContent, /只读保存回执/u);
  await click(h, 'members-load'); put(h, 'member-role', 'removed'); await click(h, 'members-save');
  assert.equal(h.calls[3].body.expected_version, 8); assert.equal(h.calls.length, 4);
  await click(h, 'members-load'); put(h, 'member-id', 'new-account'); put(h, 'member-role', 'member'); await click(h, 'members-save');
  assert.equal(h.calls[5].body.expected_version, 0); assert.equal(h.calls.length, 6);
  assert.match(h.root.textContent, /现有账户 ID.*直接设置成员关系/u); assert.match(h.root.textContent, /不是已验证的邀请/u);
});

test('role CAS remains compound and explicit reload is separate from permission projection', async () => {
  const roles = new Map([
    ['member:viewer', { user_id: 'member', role: 'viewer', revoked: 0, version: 3 }],
    ['member:collector', { user_id: 'member', role: 'collector', revoked: 0, version: 9 }],
  ]);
  const h = harness({ respond: (_path, options) => {
    if (options.method !== 'POST') return directoryFixture('roles', [...roles.values()]);
    const body = options.body, row = { user_id: body.user_id, role: body.role, revoked: body.revoked, version: body.expected_version + 1 };
    roles.set(row.user_id + ':' + row.role, { ...row, revoked: row.revoked ? 1 : 0 }); return { role: row };
  } });
  await click(h, 'roles-load');
  assert.equal(h.calls[0].path, '/v1/sessions/session-a/roles?page_size=20&after=0');
  put(h, 'role-user-id', 'member'); put(h, 'session-role', 'collector'); byId(h.root, 'role-revoked').checked = true;
  await click(h, 'roles-save');
  assert.deepEqual(h.calls[1].body, { user_id: 'member', role: 'collector', expected_version: 9, revoked: true });
  assert.equal(action(h.root, 'roles-save').disabled, true); await click(h, 'roles-save'); assert.equal(h.calls.length, 2);
  assert.equal(byId(h.root, 'role-revoked').checked, true); assert.match(byId(h.root, 'roles-receipt').textContent, /只读保存回执/u);
  await click(h, 'roles-load'); put(h, 'session-role', 'viewer'); byId(h.root, 'role-revoked').checked = false;
  await click(h, 'roles-save'); assert.equal(h.calls[3].body.expected_version, 3);
  await click(h, 'roles-load'); put(h, 'session-role', 'controller'); await click(h, 'roles-save');
  assert.equal(h.calls[5].body.expected_version, 0); assert.equal(h.calls.length, 6);
  assert.ok(h.root.textContent.includes('各角色独立授予/撤销')); assert.equal(h.changes.length, 0);
});

test('tenant glossary requires same-scope load, preserves draft and loaded version across polls', async () => {
  const h = harness({ respond: (_path, options) => options.method === 'POST' ? { version: 5, entries: options.body.entries } : { version: 4, entries: [{ source: 'old', target: '旧' }] } });
  assert.equal(action(h.root, 'tenant-glossary-save').disabled, true);
  await click(h, 'tenant-glossary-load'); put(h, 'tenant-glossary-entries', 'new\t新');
  h.update({ ...h.context, session: { ...h.context.session, version: 88 } });
  assert.equal(byId(h.root, 'tenant-glossary-entries').value, 'new\t新');
  await click(h, 'tenant-glossary-save');
  assert.deepEqual(h.calls[1].body, { expected_version: 4, entries: [{ source: 'new', target: '新' }] });
  assert.equal(h.calls.length, 2); assert.match(byId(h.root, 'tenant-glossary-status').textContent, /版本 5/u);
  h.update({ ...h.context, tenant: { id: 'other', name: '另一工作区' }, session: null });
  assert.equal(byId(h.root, 'tenant-glossary-entries').value, ''); assert.equal(action(h.root, 'tenant-glossary-save').disabled, true);
});

test('session glossary null inheritance differs from explicit empty and active change needs consent', async () => {
  let version = 2;
  const h = harness({ respond: (_path, options) => options.method === 'POST' ? { version: ++version, entries: options.body.entries } : { version, entries: null } });
  await click(h, 'session-glossary-load'); assert.equal(byId(h.root, 'glossary-inherit').checked, true);
  await click(h, 'session-glossary-save'); assert.equal(h.calls[1].body.entries, null);
  byId(h.root, 'glossary-inherit').checked = false; byId(h.root, 'glossary-inherit').dispatch('change');
  await click(h, 'session-glossary-save'); assert.deepEqual(h.calls[2].body.entries, []); assert.equal(h.calls[2].body.expected_version, 3);
  h.update({ ...h.context, session: { ...h.context.session, state: 'live', tracks: [{ state: 'streaming' }] }, captureBusy: true });
  assert.equal(action(h.root, 'session-glossary-save').disabled, true);
  byId(h.root, 'glossary-allow-active').checked = true; byId(h.root, 'glossary-allow-active').dispatch('change');
  assert.equal(action(h.root, 'session-glossary-save').disabled, false);
  await click(h, 'session-glossary-save'); assert.equal(h.calls[3].body.allow_active, true);
  assert.equal(byId(h.root, 'glossary-allow-active').checked, false);
  h.update({ ...h.context, session: { ...h.context.session, state: 'draining' } });
  byId(h.root, 'glossary-allow-active').checked = true; byId(h.root, 'glossary-allow-active').dispatch('change');
  assert.equal(action(h.root, 'session-glossary-save').disabled, true);
});

test('409 invalidates glossary form version without retry; reload is explicit', async () => {
  const h = harness({ respond: (_path, options) => options.method === 'POST' ? Promise.reject(failure(409)) : { version: 8, entries: [] } });
  await click(h, 'tenant-glossary-load'); put(h, 'tenant-glossary-entries', 'term\t词'); await click(h, 'tenant-glossary-save');
  assert.equal(h.calls.length, 2); assert.equal(h.errors.length, 1); assert.equal(action(h.root, 'tenant-glossary-save').disabled, true);
  assert.equal(byId(h.root, 'tenant-glossary-entries').value, 'term\t词'); assert.match(byId(h.root, 'tenant-glossary-status').textContent, /未自动重试/u);
  assert.equal(h.document.activeElement, byId(h.root, 'tenant-glossary-status'));
  await click(h, 'tenant-glossary-save'); assert.equal(h.calls.length, 2);
  await click(h, 'tenant-glossary-load'); assert.equal(h.calls.length, 3); assert.equal(action(h.root, 'tenant-glossary-save').disabled, false);
});

test('invalid glossary input focuses associated inline status without HTTP', async () => {
  const h = harness({ respond: () => ({ version: 0, entries: [] }) });
  await click(h, 'tenant-glossary-load'); put(h, 'tenant-glossary-entries', 'bad-line'); await click(h, 'tenant-glossary-save');
  assert.equal(h.calls.length, 1); assert.equal(byId(h.root, 'tenant-glossary-entries').getAttribute('aria-invalid'), 'true');
  assert.equal(h.document.activeElement, byId(h.root, 'tenant-glossary-status')); assert.match(byId(h.root, 'tenant-glossary-status').textContent, /制表符/u);
});

test('retention policy uses its loaded version not snapshot version and disables all edits while live', async () => {
  const h = harness({ respond: (_path, options) => ({ session_id: 'session-a', retention_days: options.body?.retention_days ?? 30, version: options.method === 'POST' ? 8 : 7 }) });
  assert.equal(action(h.root, 'retention-save').disabled, true); await click(h, 'retention-load'); put(h, 'retention-days', '0');
  h.update({ ...h.context, session: { ...h.context.session, version: 97 } }); await click(h, 'retention-save');
  assert.deepEqual(h.calls[1].body, { retention_days: 0, expected_version: 7 });
  assert.equal(h.changes.length, 1);
  for (const patch of [{ captureBusy: true }, { actionBusy: true }, { session: { ...h.context.session, state: 'live' } },
    { session: { ...h.context.session, tracks: [{ state: 'created' }] } }]) {
    const original = h.context; h.update({ ...original, ...patch });
    assert.equal(byId(h.root, 'retention-days').disabled, true); assert.equal(action(h.root, 'retention-save').disabled, true); h.update(original);
  }
  assert.match(h.root.textContent, /本机 SQLite/u); assert.match(h.root.textContent, /云备份/u); assert.match(h.root.textContent, /不是纯内存/u);
});

test('bad or expired policy cannot arm save; retention conflict requires explicit reload', async () => {
  let response = { session_id: 'another-session', retention_days: 30, version: 2 };
  const h = harness({ respond: (_path, options) => options.method === 'POST' ? Promise.reject(failure(409)) : response });
  await click(h, 'retention-load'); assert.equal(action(h.root, 'retention-save').disabled, true);
  response = { session_id: 'session-a', retention_days: 30, version: 2, expired: true };
  await click(h, 'retention-load'); assert.equal(action(h.root, 'retention-save').disabled, true); assert.equal(byId(h.root, 'retention-days').disabled, true);
  response = { session_id: 'session-a', retention_days: 30, version: 2 };
  await click(h, 'retention-load'); put(h, 'retention-days', '10'); await click(h, 'retention-save');
  assert.equal(h.calls.length, 4); assert.equal(action(h.root, 'retention-save').disabled, true); assert.equal(byId(h.root, 'retention-days').value, '10');
});

test('reset clears detached private controls/list text and unregisters all old event handlers', async () => {
  const h = harness({ respond: () => ({ version: 0, entries: [{ source: 'private', target: '私有' }] }) });
  await click(h, 'tenant-glossary-load'); put(h, 'member-id', 'private-account');
  const oldNodes = all(h.root); const stale = action(h.root, 'members-save'); const oldHandler = [...stale.listeners.get('click')][0];
  h.panel.reset();
  assert.equal(h.root.children.length, 0); assert.equal(h.root.hidden, true);
  for (const node of oldNodes) {
    if (['INPUT', 'TEXTAREA', 'SELECT', 'OPTION'].includes(node.tagName)) { assert.equal(node.value, ''); assert.equal(node.checked, false); }
    assert.doesNotMatch(node.textContent, /private|私有/u);
    for (const callbacks of node.listeners.values()) assert.equal(callbacks.size, 0);
  }
  h.panel.update(h.context); oldHandler({}); assert.equal(h.calls.length, 1);
  assert.equal(action(h.root, 'tenant-glossary-save').disabled, true);
});

test('late success/error after local reset is ignored even if lead incorrectly invokes apply', async () => {
  for (const reject of [false, true]) {
    const gate = deferred(); const h = harness({ useClient: false, respond: () => gate.promise });
    const staleInput = byId(h.root, 'tenant-glossary-entries');
    action(h.root, 'tenant-glossary-load').dispatch(); h.panel.reset(); h.panel.update(h.context);
    if (reject) gate.reject(failure(403)); else gate.resolve({ version: 13, entries: [{ source: 'secret', target: '私有' }] });
    await flush();
    assert.equal(staleInput.value, ''); assert.equal(byId(h.root, 'tenant-glossary-entries').value, '');
    assert.equal(h.errors.length, 0); assert.equal(action(h.root, 'tenant-glossary-save').disabled, true);
  }
});

test('account/workspace/session/selection/role changes invalidate all private drafts', async () => {
  const patches = [
    { user: { id: 'other-account' } }, { tenant: { id: 'tenant-b', name: '另一个' } },
    { session: { ...baseContext().session, id: 'session-b' } }, { selection: 2 }, { workspaceRole: 'member' },
    { session: { ...baseContext().session, owner_id: 'other' } },
    { session: { ...baseContext().session, permissions: { capture: false } } }, { viewer: true }
  ];
  for (const patch of patches) {
    const h = harness({ respond: () => ({ version: 2, entries: [] }) });
    await click(h, 'tenant-glossary-load'); put(h, 'tenant-glossary-entries', 'private\t私有');
    const old = byId(h.root, 'tenant-glossary-entries'); h.update({ ...h.context, ...patch });
    assert.equal(old.value, ''); assert.doesNotMatch(h.root.textContent, /private|私有/u); assert.equal(h.calls.length, 1);
  }
});

test('latest generation wins while old same-scope success finishes after newer load', async () => {
  const first = deferred(), second = deferred(); let count = 0;
  const h = harness({ useClient: false, respond: () => ++count === 1 ? first.promise : second.promise });
  action(h.root, 'tenant-glossary-load').dispatch(); h.panel.reset(); h.panel.update(h.context);
  action(h.root, 'tenant-glossary-load').dispatch();
  second.resolve({ version: 5, entries: [{ source: 'new', target: '新' }] }); await flush();
  first.resolve({ version: 1, entries: [{ source: 'old', target: '旧' }] }); await flush();
  assert.equal(byId(h.root, 'tenant-glossary-entries').value, 'new\t新'); assert.match(byId(h.root, 'tenant-glossary-status').textContent, /版本 5/u);
});

test('reset aborts owned transport slots; destroy ignores late callbacks and later update', async () => {
  const gate = deferred(); const h = harness({ respond: () => gate.promise });
  action(h.root, 'tenant-glossary-load').dispatch(); assert.equal(h.calls[0].signal.aborted, false);
  h.panel.destroy(); assert.equal(h.calls[0].signal.aborted, true);
  gate.resolve({ version: 1, entries: [{ source: 'secret', target: '密' }] }); await flush();
  h.panel.update(h.context); assert.equal(h.root.children.length, 0); assert.equal(h.errors.length, 0); assert.equal(h.root.hidden, true);
});

test('source and styles remain external dependency-free DOM-only and scoped/accessibly sized', async () => {
  const source = await readFile(new URL('../../apps/web/src/management-panel.mjs', import.meta.url), 'utf8');
  const css = await readFile(new URL('../../apps/web/src/management.css', import.meta.url), 'utf8');
  assert.deepEqual([...source.matchAll(/^import .* from '([^']+)';$/gm)].map(row => row[1]), ['./capture-gate.mjs', './management-directory-pages.mjs']);
  assert.doesNotMatch(source.replace(/^import .*;\r?\n/gm, ''), /innerHTML|outerHTML|insertAdjacentHTML|document\.write|localStorage|sessionStorage|fetch\s*\(|setInterval|setTimeout|^import\s/mu);
  assert.doesNotMatch(css, /@import|url\s*\(|:root|\bbody\s*\{|!important(?!;?\s*\})/u);
  assert.match(css, /min-height: 44px/u); assert.match(css, /focus-visible/u); assert.match(css, /prefers-reduced-motion/u);
  assert.match(css, /var\(--ink, #1c3345\)/u); assert.match(css, /var\(--blue, #274e68\)/u);
});
