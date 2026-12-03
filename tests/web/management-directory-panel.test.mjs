import test from 'node:test';
import assert from 'node:assert/strict';
import { mountManagementPanel } from '../../apps/web/src/management-panel.mjs';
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

// This is an independent strict DOM fixture, not browser/visual/product acceptance.
const PIN = 'a'.repeat(64), PIN2 = 'b'.repeat(64);
const memberRows = Array.from({ length: 57 }, (_, index) => ({ user_id: 'user-' + (index + 1), role: index % 11 ? 'member' : 'org_admin',
  status: index % 13 ? 'active' : 'removed', version: index + 7, display_name: index === 0 ? '<img onerror=x>粤語😀' : '成员 ' + (index + 1) }));
const roleRows = Array.from({ length: 67 }, (_, index) => ({ user_id: 'user-' + (Math.floor(index / 3) + 1),
  role: ['viewer', 'collector', 'controller'][index % 3], revoked: index % 2, version: index + 17 }));
const clone = value => structuredClone(value);
function page(path, { members = memberRows, roles = roleRows, pin = PIN, tenantId = 'tenant-a', sessionId = 'session-a' } = {}) {
  const url = new URL(path, 'https://unit.invalid'), kind = url.pathname.endsWith('/members') ? 'members' : 'roles';
  const values = kind === 'members' ? members : roles, after = url.searchParams.get('after') ?? '0';
  const indexed = values.map((row, index) => ({ row, cursor: String(index * 3 + 2) }));
  const previousIndex = indexed.filter(value => Number(value.cursor) <= Number(after)).length - 20 - 1;
  const selected = indexed.filter(value => Number(value.cursor) > Number(after)).slice(0, 20);
  const hasMore = indexed.some(value => Number(value.cursor) > Number(selected.at(-1)?.cursor ?? after));
  return { [kind]: selected.map(value => clone(value.row)), directory_page: { kind, tenant_id: tenantId, session_id: kind === 'members' ? null : sessionId,
    version: pin, page_size: 20, after, next: hasMore ? selected.at(-1).cursor : null,
    previous: after === '0' ? null : previousIndex < 0 ? '0' : indexed[previousIndex].cursor, row_cursors: selected.map(value => value.cursor) } };
}
function success(path, body) {
  if (path.endsWith('/members')) return { member: { user_id: body.user_id, role: body.role === 'removed' ? 'member' : body.role,
    status: body.role === 'removed' ? 'removed' : 'active', version: body.expected_version + 1 } };
  return { role: { user_id: body.user_id, role: body.role, revoked: body.revoked, version: body.expected_version + 1 } };
}
const responder = (path, options) => options.method === 'POST' ? success(path, options.body) : page(path);
const rowsOf = (h, kind) => all(section(h.root, kind)).find(node => node.tagName === 'UL');
const rowText = (h, kind) => rowsOf(h, kind).children.map(node => node.textContent);
const receiptOf = (h, kind) => byId(h.root, kind + '-receipt');
function draft(h) { return ['member-id', 'member-role', 'role-user-id', 'session-role'].map(name => byId(h.root, name).value).concat(byId(h.root, 'role-revoked').checked); }
function typeAll(h) { put(h, 'member-id', 'draft-member'); put(h, 'member-role', 'org_admin'); put(h, 'role-user-id', 'draft-role'); put(h, 'session-role', 'controller'); byId(h.root, 'role-revoked').checked = true; }
function blocked(h, kind) { for (const actionName of ['save', 'previous', 'next']) assert.equal(action(h.root, kind + '-' + actionName).disabled, true, kind + '-' + actionName); }
function fresh(h, patch) { return { ...h.context, ...patch }; }

test('01 no render/login/poll requests; explicit Load exposes20query and keyboard navigation labels with aria-busy', async () => {
  const gate = deferred(), h = harness({ respond: () => gate.promise });
  blocked(h, 'members'); blocked(h, 'roles'); assert.equal(h.calls.length, 0);
  for (const kind of ['members', 'roles']) for (const [suffix, label] of [['previous', 'Previous'], ['next', 'Next']]) {
    const node = action(h.root, kind + '-' + suffix); assert.equal(node.tagName, 'BUTTON'); assert.equal(node.type, 'button'); assert.equal(node.textContent, label);
    assert.ok(node.getAttribute('aria-describedby'));
  }
  typeAll(h); const before = draft(h); h.update(fresh(h, { session: { ...h.context.session, version: 5 } })); assert.deepEqual(draft(h), before); assert.equal(h.calls.length, 0);
  action(h.root, 'members-load').dispatch(); assert.equal(h.calls.length, 1); assert.equal(h.calls[0].path, '/v1/workspaces/tenant-a/members?page_size=20&after=0');
  assert.equal(h.calls[0].method, undefined); assert.equal(h.calls[0].body, undefined); assert.equal(h.calls[0].idempotencyKey, undefined);
  assert.equal(h.root.getAttribute('aria-busy'), 'true'); assert.equal(section(h.root, 'members').getAttribute('aria-busy'), 'true');
  assert.equal(action(h.root, 'roles-load').disabled, true); gate.resolve(page(h.calls[0].path)); await flush();
  assert.equal(h.root.getAttribute('aria-busy'), 'false'); assert.equal(section(h.root, 'members').getAttribute('aria-busy'), 'false');
  assert.equal(rowText(h, 'members').length, 20); assert.deepEqual(draft(h), before); assert.equal(action(h.root, 'members-save').disabled, false);
});

test('02 members Next/Previous pin and Previous0 preserve all fields without retaining pages', async () => {
  const h = harness({ respond: responder }); typeAll(h); const before = draft(h);
  await click(h, 'members-load'); const first = rowText(h, 'members'); assert.match(first[0], /<img onerror=x>/u);
  await click(h, 'members-next'); assert.equal(h.calls[1].path, '/v1/workspaces/tenant-a/members?page_size=20&after=59&directory_version=' + PIN);
  assert.equal(rowText(h, 'members').length, 20); assert.match(rowText(h, 'members')[0], /^user-21 /u); assert.deepEqual(draft(h), before);
  await click(h, 'members-next'); assert.equal(rowText(h, 'members').length, 17); assert.equal(action(h.root, 'members-next').disabled, true);
  await click(h, 'members-previous'); assert.equal(rowText(h, 'members').length, 20);
  await click(h, 'members-previous'); assert.equal(h.calls.at(-1).path, '/v1/workspaces/tenant-a/members?page_size=20&after=0&directory_version=' + PIN);
  assert.deepEqual(rowText(h, 'members'), first); assert.equal(action(h.root, 'members-previous').disabled, true); assert.deepEqual(draft(h), before);
});

test('03 role flips and stable polling preserve member role revoked inputs and only current20rows', async () => {
  const h = harness({ respond: responder }); typeAll(h); const before = draft(h);
  await click(h, 'roles-load'); assert.equal(h.calls[0].path, '/v1/sessions/session-a/roles?page_size=20&after=0');
  for (let count = 0; count < 3; count++) { await click(h, 'roles-next'); assert.ok(rowText(h, 'roles').length <= 20); assert.deepEqual(draft(h), before); }
  assert.equal(rowText(h, 'roles').length, 7);
  for (let version = 3; version < 9; version++) h.update(fresh(h, { session: { ...h.context.session, version, state: 'live', tracks: [{ state: 'active' }] } }));
  assert.equal(h.calls.length, 4); assert.deepEqual(draft(h), before);
  for (let count = 0; count < 3; count++) await click(h, 'roles-previous');
  assert.equal(h.calls.at(-1).path, '/v1/sessions/session-a/roles?page_size=20&after=0&directory_version=' + PIN); assert.deepEqual(draft(h), before);
});

test('04 every explicit Load discards old pin and starts first20after0 for either card', async () => {
  let pin = PIN; const h = harness({ respond: path => page(path, { pin }) }); typeAll(h); const before = draft(h);
  for (const kind of ['members', 'roles']) {
    await click(h, kind + '-load'); await click(h, kind + '-next'); pin = PIN2;
    await click(h, kind + '-load'); assert.match(h.calls.at(-1).path, /\?page_size=20&after=0$/u);
    assert.equal(rowText(h, kind).length, 20); await click(h, kind + '-next'); assert.ok(h.calls.at(-1).path.endsWith('&directory_version=' + PIN2)); pin = PIN;
  }
  assert.deepEqual(draft(h), before);
});

test('05 successful member removal validates expected+1 then invalidates every baseline and keeps one readonly receipt', async () => {
  const h = harness({ respond: responder }); await click(h, 'members-load');
  put(h, 'member-id', 'user-2'); put(h, 'member-role', 'removed'); const before = draft(h); await click(h, 'members-save');
  assert.deepEqual(h.calls[1].body, { user_id: 'user-2', role: 'removed', expected_version: 8 });
  assert.equal(h.calls[1].path, '/v1/workspaces/tenant-a/members'); assert.equal(rowText(h, 'members').length, 0); blocked(h, 'members');
  assert.equal(receiptOf(h, 'members').hidden, false); assert.match(receiptOf(h, 'members').textContent, /只读保存回执：user-2.*已移除.*版本 9/u);
  assert.deepEqual(draft(h), before); await click(h, 'members-save'); await click(h, 'members-next'); assert.equal(h.calls.length, 2); assert.equal(h.changes.length, 0);
  await click(h, 'members-load'); assert.match(h.calls[2].path, /after=0$/u); assert.equal(receiptOf(h, 'members').hidden, true); assert.equal(action(h.root, 'members-save').disabled, false);
  await click(h, 'members-save'); assert.equal(all(section(h.root, 'members')).filter(node => node.id === 'management-members-receipt').length, 1);
});

test('06 offpage previously visited member uses expected0 and409 keeps draft plus valid current rows until Load', async () => {
  const h = harness({ respond: (path, options) => { if (options.method === 'POST') throw failure(409); return page(path); } });
  await click(h, 'members-load'); await click(h, 'members-next'); put(h, 'member-id', 'user-2'); put(h, 'member-role', 'org_admin');
  const before = rowText(h, 'members'), typed = draft(h); await click(h, 'members-save');
  assert.equal(h.calls.at(-1).body.expected_version, 0); assert.deepEqual(rowText(h, 'members'), before); assert.deepEqual(draft(h), typed); blocked(h, 'members');
  assert.match(byId(h.root, 'members-status').textContent, /当前页外.*版本.*加载|当前页外.*冲突.*加载/u); assert.doesNotMatch(h.root.textContent, /raw-private/u);
  const calls = h.calls.length; await click(h, 'members-save'); await click(h, 'members-previous'); assert.equal(h.calls.length, calls);
  await click(h, 'members-load'); assert.match(h.calls.at(-1).path, /after=0$/u); assert.equal(action(h.root, 'members-save').disabled, false);
});

test('07 role CAS uses current user-plus-role tuple and actual Boolean receipt never optimistic permissions or automatic callback', async () => {
  const h = harness({ respond: responder }); await click(h, 'roles-load'); put(h, 'role-user-id', 'user-1'); put(h, 'session-role', 'collector'); byId(h.root, 'role-revoked').checked = true;
  const before = draft(h), contextBefore = clone(h.context); await click(h, 'roles-save');
  assert.deepEqual(h.calls[1].body, { user_id: 'user-1', role: 'collector', expected_version: 18, revoked: true });
  assert.equal(rowText(h, 'roles').length, 0); blocked(h, 'roles'); assert.deepEqual(draft(h), before); assert.deepEqual(h.context, contextBefore);
  assert.match(receiptOf(h, 'roles').textContent, /user-1.*采集者.*已撤销.*版本 19/u); assert.equal(h.changes.length, 0); assert.equal(h.calls.length, 2);
});

test('08 role key missing from current page uses expected0 even if same user and role were visited earlier', async () => {
  const h = harness({ respond: responder }); await click(h, 'roles-load'); await click(h, 'roles-next');
  put(h, 'role-user-id', 'user-1'); put(h, 'session-role', 'controller'); await click(h, 'roles-save');
  assert.equal(h.calls.at(-1).body.expected_version, 0); assert.equal(h.calls.at(-1).body.role, 'controller'); blocked(h, 'roles'); assert.equal(rowText(h, 'roles').length, 0);
});

test('09 all malformed page completions are atomic, keep prior rows and typed fields, block both navigation and Save', async () => {
  const mutators = [v => { delete v.directory_page; }, v => { v.directory_page.tenant_id = 'other'; }, v => { v.directory_page.version = PIN2; },
    v => { v.directory_page.page_size = 19; }, v => { v.directory_page.row_cursors[19] = v.directory_page.row_cursors[0]; },
    v => { v.members[19].user_id = v.members[0].user_id; }, v => { v.members[19].version = 0; }, v => { v.members[19].display_name = null; }];
  for (const mutate of mutators) {
    const h = harness({ respond: path => { const v = page(path); if (path.includes('directory_version')) mutate(v); return v; } });
    await click(h, 'members-load'); typeAll(h); const before = rowText(h, 'members'), typed = draft(h); await click(h, 'members-next');
    assert.deepEqual(rowText(h, 'members'), before); assert.deepEqual(draft(h), typed); blocked(h, 'members'); assert.equal(h.errors.length, 1); assert.equal(h.calls.length, 2);
  }
  for (const mutate of [v => { v.directory_page.session_id = 'other'; }, v => { v.roles[19].revoked = true; }, v => { v.roles[19] = v.roles[0]; }]) {
    const h = harness({ respond: path => { const v = page(path); if (path.includes('directory_version')) mutate(v); return v; } });
    await click(h, 'roles-load'); typeAll(h); const before = rowText(h, 'roles'); await click(h, 'roles-next'); assert.deepEqual(rowText(h, 'roles'), before); blocked(h, 'roles');
  }
});

test('10 page HTTP conflicts failures and failed explicit Reload retain current rows and never retry or fall back legacy', async () => {
  for (const status of [409, 401, 403, 404, 410, 413, 422, 500, undefined]) {
    let rejectRead = false; const h = harness({ respond: path => { if (rejectRead) throw failure(status); return page(path); } });
    await click(h, 'roles-load'); typeAll(h); const before = rowText(h, 'roles'), typed = draft(h); rejectRead = true;
    await click(h, 'roles-next'); assert.deepEqual(rowText(h, 'roles'), before); assert.deepEqual(draft(h), typed); blocked(h, 'roles');
    await click(h, 'roles-load'); assert.match(h.calls.at(-1).path, /after=0$/u); assert.deepEqual(rowText(h, 'roles'), before); assert.deepEqual(draft(h), typed); blocked(h, 'roles');
    assert.equal(h.calls.length, 3); assert.doesNotMatch(h.root.textContent, /raw-private/u); assert.equal(h.root.getAttribute('aria-busy'), 'false');
    rejectRead = false; await click(h, 'roles-load'); assert.equal(action(h.root, 'roles-save').disabled, false);
  }
});

test('11 wrong member identity version and field receipts are uncertain with prior rows kept and Save blocked', async () => {
  for (const patch of [{ user_id: 'another' }, { version: 8 }, { version: 10 }, { version: '9' }, { role: 'org_admin' }, { status: 'removed' }]) {
    const h = harness({ respond: (path, options) => options.method === 'POST' ? { member: { ...success(path, options.body).member, ...patch } } : page(path) });
    await click(h, 'members-load'); put(h, 'member-id', 'user-2'); put(h, 'member-role', 'member'); const before = rowText(h, 'members'), typed = draft(h);
    await click(h, 'members-save'); assert.deepEqual(rowText(h, 'members'), before); assert.deepEqual(draft(h), typed); blocked(h, 'members');
    assert.equal(receiptOf(h, 'members').hidden, true); assert.equal(h.calls.length, 2); assert.equal(h.errors.length, 1);
  }
});

test('12 role POST rejects integer/string revoked wrong tuple wrong version and wrong Boolean value receipts', async () => {
  for (const patch of [{ revoked: 0 }, { revoked: 1 }, { revoked: 'false' }, { revoked: true }, { user_id: 'other' }, { role: 'collector' }, { version: 17 }, { version: 19 }]) {
    const h = harness({ respond: (path, options) => options.method === 'POST' ? { role: { ...success(path, options.body).role, ...patch } } : page(path) });
    await click(h, 'roles-load'); put(h, 'role-user-id', 'user-1'); put(h, 'session-role', 'viewer'); const before = rowText(h, 'roles');
    await click(h, 'roles-save'); assert.deepEqual(rowText(h, 'roles'), before); blocked(h, 'roles'); assert.equal(receiptOf(h, 'roles').hidden, true); assert.equal(h.calls.length, 2); assert.equal(h.changes.length, 0);
  }
});

test('13 POST409 and uncertain network failures preserve copyable fields and rows without automatic reread or retry', async () => {
  for (const kind of ['members', 'roles']) for (const status of [409, 422, 500, undefined]) {
    const h = harness({ respond: (path, options) => { if (options.method === 'POST') throw failure(status); return page(path); } });
    await click(h, kind + '-load'); typeAll(h); const before = rowText(h, kind), typed = draft(h); await click(h, kind + '-save');
    assert.deepEqual(rowText(h, kind), before); assert.deepEqual(draft(h), typed); blocked(h, kind);
    assert.equal(byId(h.root, kind === 'members' ? 'member-id' : 'role-user-id').disabled, false); assert.equal(h.calls.length, 2); assert.equal(h.changes.length, 0);
    await click(h, kind + '-save'); await click(h, kind + '-next'); assert.equal(h.calls.length, 2);
  }
});

test('14 a fresh successful page is required before Save and malformed initial responses cannot publish partial rows', async () => {
  for (const kind of ['members', 'roles']) {
    const h = harness({ respond: path => { const value = page(path); value[kind][19].version = 0; return value; } }); typeAll(h); const before = draft(h);
    await click(h, kind + '-save'); assert.equal(h.calls.length, 0); await click(h, kind + '-load'); blocked(h, kind);
    assert.equal(rowText(h, kind).length, 0); assert.deepEqual(draft(h), before); assert.equal(h.calls.length, 1); assert.equal(action(h.root, kind + '-load').disabled, false);
  }
});

test('15 old same-scope generation completion and finally cannot replace or unlock a newer request with a broken client', async () => {
  for (const rejectOld of [false, true]) {
    const old = deferred(), newer = deferred(); let reads = 0;
    const h = harness({ useClient: false, respond: () => ++reads === 1 ? old.promise : newer.promise });
    action(h.root, 'members-load').dispatch(); h.panel.reset(); h.update(baseContext()); action(h.root, 'members-load').dispatch(); typeAll(h); const before = draft(h);
    if (rejectOld) old.reject(failure(409)); else old.resolve(page('/v1/workspaces/tenant-a/members?page_size=20&after=0', { pin: PIN2 }));
    await flush(); assert.equal(h.root.getAttribute('aria-busy'), 'true'); assert.equal(action(h.root, 'members-load').disabled, true);
    assert.equal(rowText(h, 'members').length, 0); assert.deepEqual(draft(h), before); assert.equal(h.errors.length, 0);
    newer.resolve(page(h.calls[1].path)); await flush(); assert.equal(rowText(h, 'members').length, 20); assert.equal(h.root.getAttribute('aria-busy'), 'false'); assert.deepEqual(draft(h), before);
  }
});

test('16 old account tenant selection session page success or rejection cannot touch new scope rows draft or pending controls', async () => {
  for (const patch of [{ user: { id: 'new-owner' }, session: { ...baseContext().session, owner_id: 'new-owner' } },
    { tenant: { id: 'tenant-b', name: 'B' }, session: { ...baseContext().session, tenant_id: 'tenant-b' } },
    { session: { ...baseContext().session, id: 'session-b' } }, { selection: 5 }]) {
    const gate = deferred(); let old = true; const h = harness({ useClient: false, respond: path => old ? gate.promise : page(path, { tenantId: patch.tenant?.id ?? 'tenant-a', sessionId: patch.session?.id ?? 'session-a' }) });
    action(h.root, 'roles-load').dispatch(); old = false; h.update(fresh(h, patch)); typeAll(h); const before = draft(h); await click(h, 'roles-load'); const rows = rowText(h, 'roles');
    gate.resolve(page('/v1/sessions/session-a/roles?page_size=20&after=0')); await flush(); assert.deepEqual(rowText(h, 'roles'), rows); assert.deepEqual(draft(h), before); assert.equal(h.errors.length, 0); assert.equal(h.root.getAttribute('aria-busy'), 'false');
  }
});

test('17 late mutation receipt and finally cannot revive reset page baselines or receipt even if transport ignores cancel', async () => {
  for (const kind of ['members', 'roles']) {
    const gate = deferred(); const h = harness({ useClient: false, respond: (path, options) => options.method === 'POST' ? gate.promise : page(path) });
    await click(h, kind + '-load'); put(h, kind === 'members' ? 'member-id' : 'role-user-id', 'user-1'); action(h.root, kind + '-save').dispatch(); const sent = h.calls.at(-1);
    h.update(fresh(h, { selection: 8 })); typeAll(h); const before = draft(h); gate.resolve(success(sent.path, sent.body)); await flush();
    blocked(h, kind); assert.equal(rowText(h, kind).length, 0); assert.equal(receiptOf(h, kind).hidden, true); assert.deepEqual(draft(h), before); assert.equal(h.errors.length, 0); assert.equal(h.changes.length, 0);
  }
});

test('18 external cancellation or actionBusy guard change blocks previous baseline rather than silently re-enabling Save', async () => {
  for (const mode of ['cancel', 'busy']) {
    const gate = deferred(); let delay = false; const h = harness({ respond: path => delay ? gate.promise : page(path) });
    await click(h, 'members-load'); typeAll(h); const before = rowText(h, 'members'), typed = draft(h); delay = true; action(h.root, 'members-next').dispatch();
    if (mode === 'cancel') h.client.cancel('management:members'); else h.update(fresh(h, { actionBusy: true }));
    gate.resolve(page(h.calls.at(-1).path)); await flush(); h.update(fresh(h, { actionBusy: false }));
    assert.deepEqual(rowText(h, 'members'), before); assert.deepEqual(draft(h), typed); blocked(h, 'members'); assert.equal(h.root.getAttribute('aria-busy'), 'false');
    delay = false; await click(h, 'members-load'); assert.equal(action(h.root, 'members-save').disabled, false);
  }
});

test('19 reset account teardown destroy clear drafts page receipts and old node handlers without new requests', async () => {
  const h = harness({ respond: responder }); await click(h, 'roles-load'); put(h, 'role-user-id', 'user-1'); await click(h, 'roles-save'); typeAll(h);
  const oldId = byId(h.root, 'role-user-id'), oldLoad = action(h.root, 'roles-load'); const count = h.calls.length;
  h.update(baseContext({ user: null })); assert.equal(h.root.hidden, true); assert.equal(h.root.children.length, 0); assert.equal(oldId.value, ''); assert.equal(oldId.disabled, true);
  oldLoad.dispatch(); await flush(); assert.equal(h.calls.length, count); h.update(baseContext()); blocked(h, 'roles'); assert.equal(byId(h.root, 'role-user-id').value, '');
  assert.equal(receiptOf(h, 'roles').hidden, true); h.panel.destroy(); h.update(baseContext()); assert.equal(h.root.children.length, 0); assert.equal(h.calls.length, count);
});

test('20 access guard changes hide blocked directory cards and local invalid account IDs never send POST', async () => {
  const h = harness({ respond: responder }); await click(h, 'members-load');
  for (const id of ['', 'a/b', '有字', 'bad\nID', 'x'.repeat(129)]) { put(h, 'member-id', id); await click(h, 'members-save'); }
  assert.equal(h.calls.length, 1); assert.equal(byId(h.root, 'member-id').getAttribute('aria-invalid'), 'true');
  h.update(baseContext({ workspaceRole: 'member', user: { id: 'regular' } }));
  assert.equal(section(h.root, 'members').hidden, true); assert.equal(section(h.root, 'roles').hidden, true); blocked(h, 'members'); blocked(h, 'roles');
  await click(h, 'members-load'); await click(h, 'roles-load'); assert.equal(h.calls.length, 1);
  h.update(baseContext({ viewer: true })); assert.equal(h.root.children.length, 0); assert.equal(h.root.hidden, true); assert.equal(h.calls.length, 1);
});
