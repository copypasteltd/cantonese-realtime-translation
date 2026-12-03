/** Pure JS + memory DOM/fetch fixtures only. No browser, server, model, device, or SDK. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { historyRequest, historyQuery, validateHistory, historyBaseline, sameHistoryBaseline } from '../../apps/web/src/history-page.mjs';
import { mountTranscriptManager } from '../../apps/web/src/transcript-manager.mjs';
import { ManagementClient, isSessionOwner } from '../../apps/web/src/management-client.mjs';
const PIN = 'a'.repeat(64), PIN2 = 'b'.repeat(64), SID = 'session-a', SEG = 'one';
const machine = { id: SEG, segment_id: SEG, session_id: SID, source_text: 'machine current', translated_text: 'machine translation', revision: 300, source_revision: 150 };
const machines = Array.from({ length: 237 }, (_, index) => ({ ...machine, id: 2 * index + 3, source_text: 'machine row ' + (index + 1) }));
const humans = Array.from({ length: 245 }, (_, index) => ({ id: 3 * index + 7, session_id: SID, segment_id: SEG, edit_version: index + 1,
  source_text: 'human row ' + (index + 1), translated_text: null, author_id: 'owner-a', machine_revision: 300, source_revision: 150, reason: null, created_at: '2026-12-02 08:00:00' }));
const clone = value => structuredClone(value);
function slice(rows, after) {
  const remaining = rows.filter(row => row.id > Number(after)), result = remaining.slice(0, 20), earlier = rows.filter(row => row.id <= Number(after));
  return { rows: result, next: remaining.length > 20 ? String(result.at(-1).id) : null,
    previous: after === '0' ? null : earlier.length > 20 ? String(earlier.at(-21).id) : '0' };
}
function page(request = {}, options = {}) {
  const r = historyRequest(request), m = slice(options.machines ?? machines, r.machine_after), h = slice(options.humans ?? humans, r.human_after);
  const latest = (options.humans ?? humans).at(-1) ?? null;
  return clone({ session_id: SID, segment_id: SEG, machine, history: m.rows, human_edits: h.rows, edit_version: latest?.edit_version ?? 0, latest_human_edit: clone(latest),
    history_page: { version: options.pin ?? PIN, page_size: 20, machine_after: r.machine_after, human_after: r.human_after,
      machine_next: m.next, human_next: h.next, machine_previous: m.previous, human_previous: h.previous } });
}
function requestOf(path) {
  const q = new URL('https://fixture.invalid' + path).searchParams;
  return { page_size: Number(q.get('page_size')), machine_after: q.get('machine_after'), human_after: q.get('human_after'), ...(q.has('history_version') ? { history_version: q.get('history_version') } : {}) };
}
function legacy(count = 2) {
  return { session_id: SID, segment_id: SEG, machine: clone(machine), history: clone(machines.slice(0, count)), human_edits: clone(humans.slice(0, count)), edit_version: count };
}
function deferred() { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no; }); return { promise, resolve, reject }; }
class Node {
  constructor(tag, doc) { this.tagName = tag.toUpperCase(); this.ownerDocument = doc; this.children = []; this.listeners = new Map(); this._text = ''; this.value = ''; this.className = ''; this.attributes = new Map(); this.disabled = false; this.hidden = false; this.readOnly = false;
    this.classList = { add: value => { this.className += ' ' + value; }, contains: value => this.className.split(' ').includes(value), toggle: (value, enabled) => { this.className = this.className.split(' ').filter(x => x !== value).join(' '); if (enabled) this.className += ' ' + value; } }; }
  append(...nodes) { for (const node of nodes) { node.parentNode = this; this.children.push(node); if (this.tagName === 'SELECT' && this.children.length === 1) this.value = node.value; } }
  replaceChildren(...nodes) { this.children.forEach(node => { node.parentNode = null; }); this.children = []; this._text = ''; this.append(...nodes); }
  set textContent(value) { this.replaceChildren(); this._text = String(value); }
  get textContent() { return this._text + this.children.map(node => node.textContent).join(''); }
  setAttribute(name, value) { this.attributes.set(name, String(value)); }
  addEventListener(name, fn) { const set = this.listeners.get(name) ?? new Set(); set.add(fn); this.listeners.set(name, set); }
  removeEventListener(name, fn) { this.listeners.get(name)?.delete(fn); }
  async fire(name) { for (const fn of this.listeners.get(name) ?? []) await fn({ target: this, preventDefault() {} }); }
  all() { return [this, ...this.children.flatMap(node => node.all())]; }
}
const ctx = () => ({ viewer: false, user: { id: 'owner-a' }, tenant: { id: 'tenant-a' }, selection: 1, workspaceRole: 'org_admin', captureBusy: false, actionBusy: false,
  session: { id: SID, owner_id: 'owner-a', tenant_id: 'tenant-a', permissions: { owner: true, read: true, edit: true }, segments: [{ segment_id: SEG }, { segment_id: 'two' }] } });
function harness(api = path => page(requestOf(path)), lax = false) {
  const doc = { createElement: tag => new Node(tag, doc) }, root = doc.createElement('section'), calls = [], errors = [];
  const request = (path, options = {}) => { calls.push({ path, options }); return api(path, options); };
  const client = lax ? { setContext(value) { this.context = value; }, cancel() {}, isOwner: isSessionOwner, sessionPath: context => '/v1/sessions/' + encodeURIComponent(context.session.id),
    async run(slot, guard, operation, apply) { const context = this.context; if (!guard(context)) return; const result = await operation(request, context); return apply(result, context); } } : new ManagementClient(request);
  const manager = mountTranscriptManager({ root, client, onError: error => errors.push(error) });
  const get = id => { const node = root.all().find(node => node.id === id); assert.ok(node, id); return node; };
  const update = value => { client.setContext(value); manager.update(value); };
  const click = id => get(id).fire('click');
  const type = async (kind, value) => { get('transcript-edit-' + kind).value = value; await get('transcript-edit-' + kind).fire('input'); };
  const save = () => get('transcript-save').parentNode.fire('submit');
  update(ctx());
  return { root, get, calls, errors, update, click, type, save, manager, load: () => click('transcript-reload'), next: kind => click('transcript-history-' + kind + '-next'), previous: kind => click('transcript-history-' + kind + '-previous') };
}
const listText = h => [h.get('transcript-machine-history').textContent, h.get('transcript-human-history').textContent];
const draftText = h => ['source', 'translation', 'reason'].map(kind => h.get('transcript-edit-' + kind).value);

test('request allowlist fixes initial page20 and validates canonical safe numeric cursors and lowerhex pins', () => {
  assert.equal(historyQuery(), '?page_size=20&machine_after=0&human_after=0');
  const r = { machine_after: String(Number.MAX_SAFE_INTEGER), human_after: '0', history_version: PIN };
  assert.equal(historyQuery(r), '?page_size=20&machine_after=9007199254740991&human_after=0&history_version=' + PIN);
  for (const value of ['', '-1', '+1', '00', '01', ' 1', '1.0', '1e2', '9007199254740992', '1\n', '0\n', 1, null]) assert.throws(() => historyRequest({ machine_after: value, history_version: PIN }));
  for (const value of [null, [], { page_size: 1 }, { page_size: null }, { machine_after: '1' }, { human_after: '1' }, { extra: 'x' }, { history_version: PIN.toUpperCase() }, { history_version: PIN + '\n' }, { history_version: '' }]) assert.throws(() => historyRequest(value));
});
test('237 machine and 245 human rows traverse all forward and backward pages without retained accumulation', () => {
  for (const kind of ['machine', 'human']) {
    let request = historyRequest(), seen = [], offsets = ['0'], current;
    do {
      current = validateHistory(page(request), SID, SEG, request);
      assert.ok(current.history.length <= 20 && current.human_edits.length <= 20);
      seen.push(...current[kind === 'machine' ? 'history' : 'human_edits'].map(row => row.id));
      const next = current.history_page[kind + '_next']; if (next === null) break;
      offsets.push(next); request = historyRequest({ ...request, [kind + '_after']: next, history_version: PIN });
    } while (true);
    assert.deepEqual(seen, (kind === 'machine' ? machines : humans).map(row => row.id));
    while (offsets.length > 1) {
      offsets.pop(); const previous = current.history_page[kind + '_previous']; assert.equal(previous, offsets.at(-1));
      request = historyRequest({ ...request, [kind + '_after']: previous }); current = validateHistory(page(request), SID, SEG, request);
    }
    assert.equal(current.history_page[kind + '_previous'], null);
  }
});
test('mid-page versions start above1 and latest baseline is used even when latest row is absent from page', () => {
  const r = { machine_after: '0', human_after: String(humans[39].id), history_version: PIN }, value = validateHistory(page(r), SID, SEG, r);
  assert.equal(value.human_edits[0].edit_version, 41); assert.equal(value.human_edits.at(-1).edit_version, 60);
  assert.deepEqual(historyBaseline(value), { edit_version: 245, source_text: 'human row 245', translated_text: 'machine translation' });
  const nullSource = clone(humans); nullSource.at(-1).source_text = null; nullSource.at(-1).translated_text = 'latest translation';
  assert.deepEqual(historyBaseline(validateHistory(page({}, { humans: nullSource }), SID, SEG)), { edit_version: 245, source_text: 'machine current', translated_text: 'latest translation' });
});
test('empty history has nullable latest and machine baseline, never confuses current string ID with numeric DB IDs', () => {
  const valid = validateHistory(page({}, { machines: [], humans: [] }), SID, SEG);
  assert.equal(valid.latest_human_edit, null); assert.equal(historyBaseline(valid).source_text, 'machine current');
  for (const mutate of [v => { v.machine.id = 3; }, v => { v.history[0].id = SEG; }, v => { v.history[0].segment_id = 'other'; }, v => { v.machine.session_id = 'other'; }]) { const v = page(); mutate(v); assert.throws(() => validateHistory(v, SID, SEG)); }
});
test('wrong pins sizes requested cursors unknown keys and partial metadata failclosed', () => {
  const r = { machine_after: '0', human_after: '0', history_version: PIN };
  const mutations = [v => { v.history_page.version = PIN2; }, v => { v.history_page.version = 'A'.repeat(64); }, v => { v.history_page.page_size = 19; },
    v => { v.history_page.machine_after = '3'; }, v => { v.history_page.human_after = 0; }, v => { v.history_page.extra = true; }, v => { delete v.history_page.machine_previous; }, v => { v.history_page = null; }];
  for (const mutate of mutations) { const v = page(); mutate(v); assert.throws(() => validateHistory(v, SID, SEG, r)); }
});
test('wrong next previous and empty lookahead cursors reject before page publication', () => {
  const mutations = [v => { v.history_page.machine_next = '3'; }, v => { v.history_page.human_next = 64; }, v => { v.history_page.machine_previous = '0'; },
    v => { v.history_page.human_next = '9007199254740992'; }, v => { v.history = []; }, v => { v.history = v.history.slice(0, 1); v.history_page.machine_next = '3'; }];
  for (const mutate of mutations) { const v = page(); mutate(v); assert.throws(() => validateHistory(v, SID, SEG)); }
  const r = { machine_after: '41', human_after: '0', history_version: PIN };
  for (const previous of [null, '41', '42', '-1', '00']) { const v = page(r); v.history_page.machine_previous = previous; assert.throws(() => validateHistory(v, SID, SEG, r)); }
});
test('oversized sparse unordered duplicate cross-scope arrays and unsafe IDs are rejected', () => {
  for (const field of ['history', 'human_edits']) for (const mutate of [a => { a.push(clone(a[0])); }, a => { delete a[2]; }, a => { a[2] = clone(a[1]); }, a => { a.reverse(); }, a => { a[0].id = Number.MAX_SAFE_INTEGER + 1; }, a => { a[0].session_id = 'other'; }]) {
    const v = page(); mutate(v[field]); assert.throws(() => validateHistory(v, SID, SEG));
  }
  const r = { machine_after: '3', human_after: '0', history_version: PIN }, v = page(r); v.history[0].id = 3; assert.throws(() => validateHistory(v, SID, SEG, r));
});
test('human page versions contiguous locally <=latest and first page begins1; latest row must cohere', () => {
  const mutations = [v => { v.human_edits[0].edit_version = 2; }, v => { v.human_edits[5].edit_version = 7; }, v => { v.human_edits[5].edit_version = 246; },
    v => { v.latest_human_edit.edit_version--; }, v => { v.latest_human_edit.session_id = 'other'; }, v => { v.latest_human_edit.segment_id = 'other'; }, v => { v.latest_human_edit = null; }, v => { delete v.latest_human_edit; }];
  for (const mutate of mutations) { const v = page(); mutate(v); assert.throws(() => validateHistory(v, SID, SEG)); }
  const r = { human_after: String(humans[239].id), history_version: PIN }, v = page(r); v.human_edits.at(-1).source_text = 'not latest'; assert.throws(() => validateHistory(v, SID, SEG, r));
});
test('strict page revisions text budgets latest full row and trailing LF are rejected before use or HTTP', () => {
  const mutations = [v => { v.machine.revision = 0; }, v => { v.machine.source_revision = 0; }, v => { v.machine.source_revision = 301; },
    v => { v.history[0].revision = 0; }, v => { v.history[0].source_revision = 301; }, v => { v.history[0].source_text = 'x'.repeat(20001); },
    v => { v.latest_human_edit.source_text = '\uD800'; }, v => { delete v.latest_human_edit.created_at; }, v => { v.history_page.version += '\n'; }, v => { v.history_page.machine_next += '\n'; }];
  for (const mutate of mutations) { const v = page(); mutate(v); assert.throws(() => validateHistory(v, SID, SEG)); }
  let calls = 0; const request = value => { const query = historyQuery(value); calls++; return query; };
  for (const value of [{ history_version: PIN + '\n' }, { machine_after: '1\n', history_version: PIN }, { human_after: '0\n' }]) assert.throws(() => request(value));
  assert.equal(calls, 0);
});
test('legacy is bounded200 complete-history initial-only and never fallback for a pinned request', () => {
  assert.equal(validateHistory(legacy(200), SID, SEG).human_edits.length, 200);
  assert.throws(() => validateHistory(legacy(201), SID, SEG));
  const missing = legacy(); missing.human_edits.shift(); assert.throws(() => validateHistory(missing, SID, SEG));
  assert.throws(() => validateHistory(legacy(), SID, SEG, { history_version: PIN }));
});
test('validated projection clones and freezes rows; same pin cannot change latest or machine baseline', () => {
  const raw = page(), validated = validateHistory(raw, SID, SEG); raw.human_edits[0].source_text = 'later mutation'; raw.machine.source_text = 'later current';
  assert.equal(validated.human_edits[0].source_text, 'human row 1'); assert.equal(validated.machine.source_text, 'machine current'); assert.ok(Object.isFrozen(validated.human_edits));
  assert.equal(sameHistoryBaseline(validated, validateHistory(page({ human_after: String(humans[19].id), history_version: PIN }), SID, SEG, { human_after: String(humans[19].id), history_version: PIN })), true);
  const changed = page(); changed.machine.source_text = 'smuggled'; assert.equal(sameHistoryBaseline(validated, validateHistory(changed, SID, SEG)), false);
});
test('manager initial paged URL and independent controls preserve all edited bytes and baseline CAS after paging', async () => {
  const h = harness((path, options) => options.method === 'POST' ? { session_id: SID, segment_id: SEG, edit_version: 246, human_edit: { ...humans.at(-1), edit_version: 246, source_text: options.body.source_text } } : page(requestOf(path)));
  await h.load(); assert.equal(h.calls[0].path, '/v1/sessions/session-a/segments/one/history?page_size=20&machine_after=0&human_after=0');
  assert.equal(h.get('transcript-edit-source').value, 'human row 245'); assert.equal(h.get('transcript-history-machine-previous').disabled, true);
  await h.type('source', '粤语\n保留 😀'); await h.type('translation', '翻译\r\n'); await h.type('reason', '原因\t不变'); const draft = draftText(h);
  const firstHuman = h.get('transcript-human-history').textContent; await h.next('machine'); assert.deepEqual(draftText(h), draft); assert.equal(h.get('transcript-human-history').textContent, firstHuman);
  const machineAfter = requestOf(h.calls.at(-1).path).machine_after; await h.next('human'); assert.deepEqual(draftText(h), draft); assert.equal(requestOf(h.calls.at(-1).path).machine_after, machineAfter);
  assert.match(h.get('transcript-history-page').textContent, new RegExp(PIN)); assert.equal(h.get('transcript-machine-history').children.length, 20);
  await h.previous('machine'); assert.equal(requestOf(h.calls.at(-1).path).machine_after, '0'); assert.notEqual(requestOf(h.calls.at(-1).path).human_after, '0');
  await h.save(); assert.equal(h.calls.at(-1).options.body.expected_edit_version, 245); assert.equal(h.errors.length, 0);
});
test('manager visits all245 human rows replacing each page rather than appending and retaining only20 DOM rows', async () => {
  const h = harness(); await h.load(); let pages = 1;
  while (!h.get('transcript-history-human-next').disabled) { await h.next('human'); pages++; assert.ok(h.get('transcript-human-history').children.length <= 20); }
  assert.equal(pages, 13); assert.match(h.get('transcript-human-history').textContent, /human row 245/); assert.doesNotMatch(h.get('transcript-human-history').textContent, /human row 1 ·/);
});
test('history409 keeps copyable draft current page and baseline, blocks save/next, explicit reload only resets0/0 without pin', async () => {
  let changed = false; const h = harness(path => { const r = requestOf(path); if (r.history_version) throw Object.assign(new Error('fixture history conflict'), { status: 409, code: 'history_version_conflict' }); return page(r, { pin: changed ? PIN2 : PIN }); });
  await h.load(); await h.type('source', 'keep private draft'); await h.type('reason', 'keep reason'); const before = listText(h); const baseline = h.get('transcript-edit-version').textContent;
  changed = true; await h.next('human'); assert.deepEqual(listText(h), before); assert.deepEqual(draftText(h), ['keep private draft', 'machine translation', 'keep reason']); assert.equal(h.get('transcript-edit-version').textContent, baseline);
  assert.equal(h.get('transcript-edit-source').readOnly, true); assert.equal(h.get('transcript-edit-source').disabled, false); await h.save(); await h.next('machine'); assert.equal(h.calls.length, 2);
  assert.match(h.get('transcript-manager-status').textContent, /历史版本已改变/); assert.doesNotMatch(h.get('transcript-manager-status').textContent, /人工修订版本冲突/);
  await h.click('transcript-conflict-reload'); assert.deepEqual(requestOf(h.calls.at(-1).path), { page_size: 20, machine_after: '0', human_after: '0' }); assert.match(h.get('transcript-history-page').textContent, new RegExp(PIN2));
});
test('paged legacy/wrongpin/baseline/cursor responses cannot partially replace UI or drafts and never retry GET', async () => {
  for (const mutate of [() => legacy(), v => { v.history_page.version = PIN2; return v; }, v => { v.machine.source_text = 'evil current'; return v; }, v => { v.history_page.human_after = '0'; return v; }]) {
    const h = harness(path => { const r = requestOf(path), value = page(r); return r.history_version ? mutate(value) : value; }); await h.load(); await h.type('source', 'keep bytes'); const before = listText(h);
    await h.next('human'); assert.deepEqual(listText(h), before); assert.equal(h.get('transcript-edit-source').value, 'keep bytes'); assert.equal(h.calls.length, 2); assert.equal(h.errors.length, 1);
  }
});
test('save pending disables page navigation; successful save invalidates pin without fake appended history or implicit GET', async () => {
  const pending = deferred(); const h = harness((path, options) => options.method === 'POST' ? pending.promise : page(requestOf(path))); await h.load(); await h.type('source', 'saved correction'); const before = listText(h);
  const save = h.save(); assert.equal(h.get('transcript-history-human-next').disabled, true); await h.next('human'); assert.equal(h.calls.length, 2);
  pending.resolve({ session_id: SID, segment_id: SEG, edit_version: 246, human_edit: { ...humans.at(-1), edit_version: 246, source_text: 'saved correction' } }); await save;
  assert.deepEqual(listText(h), before); assert.match(h.get('transcript-edit-version').textContent, /246/); assert.match(h.get('transcript-history-page').textContent, /重新加载后翻页/); await h.next('human'); assert.equal(h.calls.length, 2);
});
test('loading page disables editor but preserves drafts on completion and cannot be unlocked by old scope response', async () => {
  const old = deferred(), newer = deferred(); let initial = true; const h = harness(path => { if (initial) { initial = false; return page(); } return requestOf(path).history_version ? old.promise : newer.promise; }, true);
  await h.load(); await h.type('source', 'copy me'); const loadingOld = h.next('human'); assert.equal(h.get('transcript-edit-source').disabled, true);
  const next = ctx(); next.selection = 2; h.update(next); const loadingNew = h.load(); old.resolve(page({ human_after: String(humans[19].id), history_version: PIN })); await loadingOld;
  assert.equal(h.get('transcript-save').disabled, true); assert.equal(h.get('transcript-reload').disabled, true); assert.equal(h.get('transcript-edit-source').value, '');
  newer.resolve(page()); await loadingNew; assert.equal(h.get('transcript-edit-source').disabled, false); assert.equal(h.get('transcript-edit-source').value, 'human row 245');
});
test('logout and permission loss clear page pins draft values and late page success/conflict cannot revive them', async () => {
  for (const revoke of ['logout', 'permission']) for (const fail of [false, true]) {
    const pending = deferred(); const h = harness(path => requestOf(path).history_version ? pending.promise : page(), true); await h.load(); await h.type('reason', 'private reason'); const loading = h.next('human');
    const next = ctx(); if (revoke === 'logout') next.user = null; else next.session.permissions.owner = false; h.update(next);
    assert.equal(h.get('transcript-history-page').textContent, ''); assert.deepEqual(draftText(h), ['', '', '']);
    if (fail) pending.reject(Object.assign(new Error('late'), { status: 409, code: 'history_version_conflict' })); else pending.resolve(page({ human_after: String(humans[19].id), history_version: PIN })); await loading;
    assert.equal(h.root.hidden, true); assert.deepEqual(draftText(h), ['', '', '']); assert.equal(h.errors.length, 0);
  }
});
test('initial legacy UI has no page buttons and HTTP history errors never fallback to unpaged GET', async () => {
  const h = harness(() => legacy()); await h.load(); assert.equal(h.get('transcript-history-human-next').parentNode.hidden, true); assert.equal(h.get('transcript-history-human-next').disabled, true);
  const bad = harness(() => { throw Object.assign(new Error('fixture422'), { status: 422 }); }); await bad.load(); assert.equal(bad.calls.length, 1); assert.equal(bad.get('transcript-save').disabled, true); assert.equal(bad.errors.length, 1);
});
test('same-scope permission/capture updates during page read preserve draft; shared cancellation aborts logout page request', async () => {
  const pending = deferred(); let options; const h = harness((path, opts) => requestOf(path).history_version ? (options = opts, pending.promise) : page()); await h.load(); await h.type('source', 'unsaved safe'); const loading = h.next('machine');
  assert.ok(options.signal instanceof AbortSignal); h.update({ ...ctx(), captureBusy: true }); pending.resolve(page({ machine_after: String(machines[19].id), history_version: PIN })); await loading;
  assert.equal(h.get('transcript-edit-source').value, 'unsaved safe'); assert.equal(h.get('transcript-save').disabled, true); h.update(ctx()); assert.equal(h.get('transcript-edit-source').disabled, false);
  const late = deferred(); const h2 = harness((path, opts) => requestOf(path).history_version ? (options = opts, late.promise) : page()); await h2.load(); const reading = h2.next('human'); h2.update({ ...ctx(), user: null }); assert.equal(options.signal.aborted, true); late.reject(new Error('cancelled')); await reading; assert.equal(h2.errors.length, 0);
});
