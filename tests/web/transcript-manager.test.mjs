import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { ManagementClient, isSessionOwner } from '../../apps/web/src/management-client.mjs';
import { editPatch, exportPath, selectChoices, mountTranscriptManager } from '../../apps/web/src/transcript-manager.mjs';

// Deliberately tiny DOM: no HTML parser, browser, network, storage, or audio runtime.
class TinyNode {
  constructor(tag, ownerDocument) {
    this.tagName = tag.toUpperCase(); this.ownerDocument = ownerDocument; this.children = []; this.parentNode = null;
    this.id = ''; this.className = ''; this.attributes = new Map(); this.listeners = new Map(); this._text = ''; this._value = '';
    this.disabled = false; this.hidden = false; this.readOnly = false;
    this.classList = {
      contains: name => this.className.split(/\s+/).includes(name),
      add: name => { if (!this.classList.contains(name)) this.className = (this.className + ' ' + name).trim(); },
      toggle: (name, force = !this.classList.contains(name)) => {
        this.className = this.className.split(/\s+/).filter(value => value && value !== name).join(' ');
        if (force) this.classList.add(name); return force;
      }
    };
  }
  get textContent() { return this._text + this.children.map(child => child.textContent).join(''); }
  set textContent(value) { this.replaceChildren(); this._text = String(value); }
  get value() {
    if (this.tagName !== 'SELECT') return this._value;
    return this.children.some(child => child.value === this._value) ? this._value : this.children[0]?.value ?? '';
  }
  set value(value) { this._value = String(value); }
  append(...children) { for (const child of children) { child.parentNode = this; this.children.push(child); } }
  replaceChildren(...children) { for (const child of this.children) child.parentNode = null; this.children = []; this._text = ''; this._value = this.tagName === 'SELECT' ? '' : this._value; this.append(...children); }
  setAttribute(key, value) { this.attributes.set(key, String(value)); }
  getAttribute(key) { return this.attributes.get(key) ?? null; }
  addEventListener(name, handler) { if (!this.listeners.has(name)) this.listeners.set(name, new Set()); this.listeners.get(name).add(handler); }
  removeEventListener(name, handler) { this.listeners.get(name)?.delete(handler); }
  async fire(name) { for (const handler of [...this.listeners.get(name) ?? []]) await handler({ target: this, preventDefault() {} }); }
  all() { return [this, ...this.children.flatMap(child => child.all())]; }
}
class TinyDocument {
  createElement(tag) { return new TinyNode(tag, this); }
}
const settle = () => new Promise(resolve => setImmediate(resolve));
function deferred() {
  let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}
function context(overrides = {}) {
  return { viewer: false, user: { id: 'owner-a' }, tenant: { id: 'tenant-a' }, selection: 1, workspaceRole: 'org_admin',
    captureBusy: false, actionBusy: false,
    session: { id: 'session-a', owner_id: 'owner-a', tenant_id: 'tenant-a', version: 1, segments: [
      { segment_id: 'one', source_text: 'snapshot one', translated_text: 'snapshot translation', edit_version: 99, start_ms: 1000 },
      { segment_id: 'two', source_text: 'snapshot two', start_ms: 2000 }
    ] }, ...overrides };
}
function historyResult(segmentId = 'one', version = 3, sessionId = 'session-a') {
  const machine = { segment_id: segmentId, source_text: 'machine ' + segmentId, translated_text: 'translation ' + segmentId, revision: 9, source_revision: 8 };
  return { session_id: sessionId, segment_id: segmentId, machine, history: [{ ...machine, source_text: 'old machine', revision: 1 }],
    human_edits: Array.from({ length: version }, (_, index) => ({ segment_id: segmentId, session_id: sessionId, edit_version: index + 1, source_text: 'human ' + segmentId, translated_text: null, author_id: 'author-id', reason: 'prior review' })), edit_version: version };
}
function defaultResponse(path, options) {
  if (path.includes('/history?')) return historyResult(decodeURIComponent(path.split('/').at(-2)), 3, decodeURIComponent(path.split('/')[3]));
  if (path.endsWith('/edits')) return { session_id: decodeURIComponent(path.split('/')[3]), segment_id: decodeURIComponent(path.split('/').at(-2)), edit_version: options.body.expected_edit_version + 1,
    human_edit: { session_id: decodeURIComponent(path.split('/')[3]), segment_id: decodeURIComponent(path.split('/').at(-2)), edit_version: options.body.expected_edit_version + 1,
      source_text: options.body.source_text ?? 'human one', translated_text: options.body.translated_text ?? null, author_id: 'owner-a', reason: options.body.reason ?? null } };
  if (path.includes('/search?')) {
    const params = new URL('https://fixture.invalid' + path).searchParams;
    return { session_id: 'session-a', q: params.get('q'), limit: 50, offset: Number(params.get('offset')), segments: [] };
  }
  if (path.includes('/transcript/export?')) return { blob: new Blob(['fixture only']), resultVersion: 'result-hash', contentDisposition: 'attachment; filename="transcript.txt"' };
  throw new Error('unexpected test request: ' + path);
}
function harness({ api = defaultResponse, lax = false, callbacks = {} } = {}) {
  const document = new TinyDocument(), root = document.createElement('section'), calls = [], errors = [], downloads = [], mutations = [];
  const request = async (path, options = {}) => { calls.push({ path, options }); return api(path, options); };
  // A deliberately uncancelled client exercises the manager's OWN local-generation checks.
  const client = lax ? {
    context: {}, setContext(ctx) { this.context = ctx; }, cancel() {}, isOwner: isSessionOwner,
    sessionPath: ctx => '/v1/sessions/' + encodeURIComponent(ctx.session.id),
    async run(slot, guard, operation, apply) { const ctx = this.context; if (!guard(ctx)) return; const result = await operation(request, ctx); await apply?.(result, ctx); return result; }
  } : new ManagementClient(request);
  const manager = mountTranscriptManager({ root, client, onError: error => errors.push(error), onDownload: (blob, metadata) => downloads.push({ blob, metadata }), onSessionChanged: () => mutations.push(true), ...callbacks });
  const get = id => { const node = root.all().find(node => node.id === id); assert.ok(node, 'missing node ' + id); return node; };
  const update = ctx => { client.setContext(ctx); manager.update(ctx); };
  const edit = async (id, value) => { get(id).value = value; await get(id).fire('input'); };
  const save = () => get('transcript-save').parentNode.fire('submit');
  const search = () => get('transcript-search-submit').parentNode.fire('submit');
  const load = () => get('transcript-reload').fire('click');
  return { document, root, calls, errors, downloads, mutations, client, manager, get, update, edit, save, search, load };
}

test('editPatch includes actual CAS version and only changed human fields, with no mutation', () => {
  const base = Object.freeze({ edit_version: 7, source_text: 'original', translated_text: '' });
  const draft = Object.freeze({ source_text: 'reviewed', translated_text: '', reason: '', machine_revision: 999 });
  assert.deepEqual(editPatch(base, draft), { expected_edit_version: 7, source_text: 'reviewed' });
  assert.deepEqual(editPatch(base, { source_text: 'original', translated_text: 'human translation', reason: 'reviewed terms' }),
    { expected_edit_version: 7, translated_text: 'human translation', reason: 'reviewed terms' });
  assert.deepEqual(editPatch({ ...base, edit_version: 0 }, { source_text: 'other', translated_text: '', reason: undefined }), { expected_edit_version: 0, source_text: 'other' });
});
test('editPatch rejects no-op/reason-only, invalid versions, blank/invalid Unicode and schema overflow', () => {
  const base = { edit_version: 0, source_text: 'original', translated_text: '' };
  for (const edit_version of [-1, 2147483647, 1.1, '1', undefined, null, NaN]) assert.throws(() => editPatch({ ...base, edit_version }, { source_text: 'changed', translated_text: '' }));
  assert.throws(() => editPatch(base, { ...base, reason: 'reason only' }));
  for (const source_text of ['', ' \t\r\n', '\u200B\u200D', '\uD800', '\uDC00', '\u0000text', '\u007Ftext', null, 42, '文'.repeat(20001)]) {
    assert.throws(() => editPatch(base, { source_text, translated_text: '' }), String(source_text));
  }
  for (const reason of [' '.repeat(2), '\u200B', '\uD800', '\u0000reason', null, '由'.repeat(1001)]) assert.throws(() => editPatch(base, { source_text: 'changed', translated_text: '', reason }));
});
test('editPatch preserves literal text, line breaks and Unicode code-point limits from HumanEdit', () => {
  const base = { edit_version: 2147483646, source_text: '', translated_text: '' };
  const source_text = '😀'.repeat(20000), reason = '😀'.repeat(1000);
  assert.deepEqual(editPatch(base, { source_text, translated_text: '', reason }), { expected_edit_version: 2147483646, source_text, reason });
  const literal = '<script>alert("fixture")</script>\t\r\n文';
  assert.equal(editPatch(base, { source_text: literal, translated_text: '' }).source_text, literal);
});
test('exportPath whitelists all four formats and both editions without a legacy export endpoint', () => {
  for (const format of ['txt', 'json', 'srt', 'vtt']) for (const edition of ['machine', 'reviewed']) {
    assert.equal(exportPath('/v1/sessions/a%2Fb', format, edition), '/v1/sessions/a%2Fb/transcript/export?format=' + format + '&edition=' + edition);
  }
  assert.equal(exportPath('/v1/sessions/s'), '/v1/sessions/s/transcript/export?format=txt&edition=machine');
  for (const path of ['', null, '/v1/sessions/', '/v1/sessions/s/export', '/v1/sessions/s?q=x', '/v1/sessions/s#x', 'https://outside.invalid/v1/sessions/s', '/v1/sessions/..', '/v1/sessions/%2e%2e', '/v1/sessions/s\\..', '/v1/sessions/%', '/v1/sessions/%ED%A0%80']) assert.throws(() => exportPath(path));
  for (const format of ['TXT', 'html', 'txt&edition=reviewed', '', null]) assert.throws(() => exportPath('/v1/sessions/s', format));
  for (const edition of ['human', 'reviewed&format=json', '', null]) assert.throws(() => exportPath('/v1/sessions/s', 'txt', edition));
});
test('selectChoices uses session or search page, deduplicates IDs and retains literal labels', () => {
  const rows = [{ segment_id: 'one', source_text: '<img onerror=fixture>\n文', start_ms: 61000 }, { id: 'two', reviewed_source_text: 'reviewed', source_text: 'machine' }, { id: 'two' }, {}, null];
  assert.deepEqual(selectChoices(rows), [{ id: 'one', label: '00:01:01 · one · <img onerror=fixture> 文' }, { id: 'two', label: '00:00:00 · two · reviewed' }]);
  assert.deepEqual(selectChoices(rows, []), []);
  assert.deepEqual(selectChoices(rows, { segments: [{ id: 'search-only', source_text: 'match' }] }), [{ id: 'search-only', label: '00:00:00 · search-only · match' }]);
  assert.equal(rows.length, 5); assert.equal(selectChoices([{ id: 0, source_text: '😀'.repeat(80) }])[0].id, '0');
  assert.equal(Array.from(selectChoices([{ id: 'x', source_text: '😀'.repeat(80) }])[0].label.split(' · ')[2]).length, 72);
});

test('viewer/logged-out/nonowner/wrong-tenant contexts keep dedicated root hidden and issue no request', async () => {
  const h = harness(); assert.equal(h.root.id, 'transcript-manager'); assert.equal(h.root.hidden, true);
  const owner = context();
  for (const ctx of [context({ viewer: true }), context({ user: null }), context({ tenant: null }), context({ user: { id: 'other' } }), context({ tenant: { id: 'other-tenant' } }), context({ session: null })]) {
    h.update(ctx); await h.get('transcript-export').fire('click'); await h.search(); await h.save(); assert.equal(h.root.hidden, true);
  }
  assert.equal(h.calls.length, 0); h.update(owner); await settle(); assert.equal(h.root.hidden, false); assert.equal(h.calls.length, 0);
  assert.equal(h.get('transcript-save').disabled, true); await h.save(); assert.equal(h.calls.length, 0);
  await h.load(); assert.equal(h.calls.length, 1);
});
test('history precedes save and shows readonly machine current/history separate from human edits and true version', async () => {
  const h = harness({ api: path => path.includes('/history?') ? historyResult('one', 7) : defaultResponse(path, {}) }); h.update(context()); await h.load(); await settle();
  assert.equal(h.calls[0].path, '/v1/sessions/session-a/segments/one/history?page_size=20&machine_after=0&human_after=0');
  assert.equal(h.get('transcript-machine-source').value, 'machine one'); assert.equal(h.get('transcript-machine-source').readOnly, true);
  assert.equal(h.get('transcript-edit-source').value, 'human one'); assert.equal(h.get('transcript-edit-translation').value, 'translation one');
  assert.match(h.get('transcript-edit-version').textContent, /版本：7/); assert.doesNotMatch(h.get('transcript-edit-version').textContent, /99/);
  assert.match(h.get('transcript-machine-history').textContent, /old machine/); assert.doesNotMatch(h.get('transcript-machine-history').textContent, /human one/);
  assert.match(h.get('transcript-human-history').textContent, /human one/); assert.match(h.get('transcript-human-history').textContent, /author-id/);
  assert.equal(h.get('transcript-manager-status').getAttribute('role'), 'status');
  for (const node of h.root.all().filter(node => ['INPUT', 'SELECT', 'TEXTAREA'].includes(node.tagName))) {
    assert.ok(h.root.all().some(label => label.tagName === 'LABEL' && label.htmlFor === node.id), node.id + ' visible label');
    assert.equal(node.classList.contains('management-input'), true);
  }
});
test('poll updates preserve draft and saving uses history version/changed fields only then current mutation hook', async () => {
  const h = harness(); const ctx = context(); h.update(ctx); await h.load(); await settle();
  await h.edit('transcript-edit-source', 'my human correction'); await h.edit('transcript-edit-reason', 'term check');
  h.update({ ...ctx, session: { ...ctx.session, version: 200, segments: [{ ...ctx.session.segments[0], source_text: 'new live machine', edit_version: 99 }, ctx.session.segments[1]] } });
  assert.equal(h.get('transcript-edit-source').value, 'my human correction'); assert.equal(h.calls.length, 1);
  await h.save(); const mutation = h.calls.find(call => call.options.method === 'POST');
  assert.equal(mutation.path, '/v1/sessions/session-a/segments/one/edits');
  assert.deepEqual(mutation.options.body, { expected_edit_version: 3, source_text: 'my human correction', reason: 'term check' });
  assert.equal(h.get('transcript-machine-source').value, 'machine one'); assert.match(h.get('transcript-edit-version').textContent, /版本：4/);
  assert.equal(h.get('transcript-edit-reason').value, ''); assert.equal(h.mutations.length, 1); assert.equal(h.errors.length, 0);
});
test('409 preserves copyable draft and reason, never retries or overwrites, explicit reload obtains new version', async () => {
  let historyCalls = 0;
  const conflict = Object.assign(new Error('fixture conflict'), { status: 409, code: 'edit_version_conflict' });
  const h = harness({ api: (path, options) => {
    if (path.includes('/history?')) return historyResult('one', ++historyCalls === 1 ? 3 : 8);
    if (options.method === 'POST') throw conflict; return defaultResponse(path, options);
  } }); h.update(context()); await h.load(); await settle();
  await h.edit('transcript-edit-source', 'private conflict draft'); await h.edit('transcript-edit-reason', 'keep reason'); await h.save();
  assert.equal(h.get('transcript-edit-source').value, 'private conflict draft'); assert.equal(h.get('transcript-edit-reason').value, 'keep reason');
  assert.equal(h.get('transcript-edit-source').readOnly, true); assert.equal(h.get('transcript-edit-source').disabled, false);
  assert.equal(h.get('transcript-save').disabled, true); assert.equal(h.get('transcript-conflict-reload').parentNode.hidden, false);
  assert.match(h.get('transcript-manager-status').textContent, /草稿已保留.*不会自动重试/); await h.save();
  assert.equal(h.calls.filter(call => call.options.method === 'POST').length, 1); assert.equal(historyCalls, 1); assert.equal(h.mutations.length, 0);
  await h.get('transcript-conflict-reload').fire('click');
  assert.equal(historyCalls, 2); assert.match(h.get('transcript-edit-version').textContent, /版本：8/); assert.equal(h.get('transcript-edit-source').value, 'human one');
  assert.equal(h.get('transcript-edit-source').readOnly, false); assert.equal(h.errors.length, 1);
});
test('captureBusy/actionBusy disables and guards writes while capture can still read/export', async () => {
  const h = harness(); const ctx = context(); h.update(ctx); await h.load(); await settle(); await h.edit('transcript-edit-source', 'draft before capture');
  h.update({ ...ctx, captureBusy: true }); assert.equal(h.get('transcript-save').disabled, true); assert.equal(h.get('transcript-edit-source').disabled, true);
  await h.save(); assert.equal(h.calls.some(call => call.options.method === 'POST'), false);
  await h.get('transcript-export').fire('click'); assert.equal(h.downloads.length, 1); assert.match(h.get('transcript-capture-note').textContent, /写入已禁用/);
  h.update({ ...ctx, actionBusy: true }); await h.save(); assert.equal(h.get('transcript-export').disabled, true); assert.equal(h.calls.some(call => call.options.method === 'POST'), false);
  h.update(ctx); assert.equal(h.get('transcript-edit-source').value, 'draft before capture'); await h.save(); assert.equal(h.mutations.length, 1);
});
test('local selected-segment generation blocks uncancelled old history success and failure even returning to same ID', async () => {
  for (const rejectOld of [false, true]) {
    const old = deferred(); let first = true;
    const h = harness({ lax: true, api: (path, options) => { if (first) { first = false; return old.promise; } return defaultResponse(path, options); } });
    h.update(context()); const oldLoad = h.load(); h.get('transcript-segment').value = 'two'; await h.get('transcript-segment').fire('change'); await h.load();
    h.get('transcript-segment').value = 'one'; await h.get('transcript-segment').fire('change'); await h.load(); await h.edit('transcript-edit-source', 'new one draft');
    if (rejectOld) old.reject(new Error('old segment failure')); else old.resolve({ ...historyResult(), machine: { ...historyResult().machine, source_text: 'outdated machine' } });
    await oldLoad; await settle(); assert.equal(h.get('transcript-edit-source').value, 'new one draft'); assert.equal(h.get('transcript-machine-source').value, 'machine one'); assert.equal(h.errors.length, 0);
  }
});
test('local selected-segment generation blocks old save success/conflict from changing a newer segment draft', async () => {
  for (const rejectOld of [false, true]) {
    const pending = deferred(); let post;
    const h = harness({ lax: true, api: (path, options) => { if (options.method === 'POST') { post = { path, options }; return pending.promise; } return defaultResponse(path, options); } });
    h.update(context()); await h.load(); await settle(); await h.edit('transcript-edit-source', 'saving old one'); const save = h.save();
    h.get('transcript-segment').value = 'two'; await h.get('transcript-segment').fire('change'); await h.load(); await h.edit('transcript-edit-source', 'new two draft');
    if (rejectOld) pending.reject(Object.assign(new Error('stale conflict'), { status: 409 })); else pending.resolve(defaultResponse(post.path, post.options));
    await save; assert.equal(h.get('transcript-edit-source').value, 'new two draft'); assert.equal(h.get('transcript-machine-source').value, 'machine two');
    assert.equal(h.errors.length, 0); assert.equal(h.mutations.length, 0); assert.equal(h.get('transcript-conflict-reload').parentNode.hidden, true);
  }
});
test('account/workspace/session/selection/role scope changes clear drafts and private history before next response', async () => {
  const h = harness(); const initial = context(); h.update(initial); await h.load(); await settle();
  const changes = [
    { ...initial, user: { id: 'owner-b' }, session: { ...initial.session, owner_id: 'owner-b' } },
    { ...initial, tenant: { id: 'tenant-b' }, session: { ...initial.session, tenant_id: 'tenant-b' } },
    { ...initial, session: { ...initial.session, id: 'session-b', segments: [] } },
    { ...initial, selection: 2, session: { ...initial.session, segments: [] } },
    { ...initial, workspaceRole: 'member', session: { ...initial.session, segments: [] } }
  ];
  for (const next of changes) {
    h.update(initial); await h.load(); await settle(); await h.edit('transcript-edit-source', 'private must disappear'); await h.edit('transcript-search-query', 'private query');
    h.update(next); assert.equal(h.get('transcript-edit-source').value, ''); assert.equal(h.get('transcript-search-query').value, '');
    assert.equal(h.get('transcript-human-history').textContent, ''); await settle();
  }
  h.update({ ...initial, user: null }); assert.equal(h.root.hidden, true); assert.equal(h.get('transcript-machine-source').value, ''); assert.equal(h.get('transcript-edit-source').value, '');
});
test('search uses literal encoded query, bounded 50-row pages and offset previous/next, not session snapshot guesses', async () => {
  const h = harness({ api: (path, options) => {
    if (path.includes('/search?')) { const params = new URL('https://fixture.invalid' + path).searchParams; const offset = Number(params.get('offset'));
      return { session_id: 'session-a', q: params.get('q'), offset, limit: 50, segments: Array.from({ length: offset === 0 ? 50 : 1 }, (_, index) => ({ segment_id: 'match-' + (offset + index), source_text: '<b>literal</b>', start_ms: index * 1000 })) }; }
    return defaultResponse(path, options);
  } }); h.update(context()); await h.load(); await settle();
  for (const q of ['', ' ', 'a'.repeat(501), '\uD800']) { await h.edit('transcript-search-query', q); await h.search(); }
  assert.equal(h.calls.filter(call => call.path.includes('/search?')).length, 0);
  const q = '%_!粤语 &?'; await h.edit('transcript-search-query', q); await h.search(); await settle();
  assert.equal(h.calls.find(call => call.path.includes('/search?')).path, '/v1/sessions/session-a/search?q=' + encodeURIComponent(q) + '&limit=50&offset=0');
  assert.equal(h.get('transcript-segment').children.length, 50); assert.equal(h.get('transcript-segment').value, 'match-0');
  assert.equal(h.get('transcript-search-previous').disabled, true); assert.equal(h.get('transcript-search-next').disabled, false);
  await h.get('transcript-search-next').fire('click'); assert.equal(h.get('transcript-search-previous').disabled, false); assert.equal(h.get('transcript-search-next').disabled, true);
  assert.match(h.get('transcript-search-page').textContent, /51–51/); assert.match(h.calls.filter(call => call.path.includes('/search?')).at(-1).path, /offset=50$/);
  await h.get('transcript-search-previous').fire('click'); assert.match(h.calls.filter(call => call.path.includes('/search?')).at(-1).path, /offset=0$/);
  await h.get('transcript-search-clear').fire('click'); assert.equal(h.get('transcript-segment').value, 'one'); assert.equal(h.get('transcript-search-query').value, '');
});
test('new search/clear invalidates old search responses and errors without surfacing stale data', async () => {
  for (const fail of [false, true]) {
    const old = deferred(); const h = harness({ lax: true, api: (path, options) => path.includes('/search?') ? old.promise : defaultResponse(path, options) }); h.update(context()); await h.load(); await settle();
    await h.edit('transcript-search-query', 'private old search'); const search = h.search(); await h.get('transcript-search-clear').fire('click');
    if (fail) old.reject(new Error('old search error')); else old.resolve({ session_id: 'session-a', q: 'private old search', limit: 50, offset: 0, segments: [{ segment_id: 'old' }] });
    await search; assert.equal(h.get('transcript-segment').value, 'one'); assert.equal(h.errors.length, 0);
  }
});
test('exports request metadata and pass blob, safe filename, edition/format/resultVersion only while current', async () => {
  for (const selectedFormat of ['txt', 'json', 'srt', 'vtt']) for (const selectedEdition of ['machine', 'reviewed']) {
    const blob = new Blob(['fixture export']), h = harness({ api: (path, options) => path.includes('/transcript/export?') ? { blob, resultVersion: 'version-' + selectedFormat, contentDisposition: 'attachment; filename="../../fixture.' + selectedFormat + '"' } : defaultResponse(path, options) });
    h.update(context()); await h.load(); await settle(); h.get('transcript-export-format').value = selectedFormat; h.get('transcript-export-edition').value = selectedEdition;
    await h.get('transcript-export').fire('click'); const call = h.calls.at(-1), downloaded = h.downloads[0];
    assert.equal(call.path, '/v1/sessions/session-a/transcript/export?format=' + selectedFormat + '&edition=' + selectedEdition); assert.equal(call.options.download, 'metadata');
    assert.equal(downloaded.blob, blob); assert.equal(downloaded.metadata.sessionId, 'session-a'); assert.equal(downloaded.metadata.edition, selectedEdition); assert.equal(downloaded.metadata.format, selectedFormat);
    assert.equal(downloaded.metadata.resultVersion, 'version-' + selectedFormat); assert.doesNotMatch(downloaded.metadata.filename, /[\/\\]/); assert.ok(downloaded.metadata.filename.endsWith('.' + selectedFormat));
  }
});
test('export honors encoded Unicode filename and safely falls back for malformed headers/absent version', async () => {
  for (const disposition of ["attachment; filename*=UTF-8''%E5%AD%97%E5%B9%95.vtt", "attachment; filename*=UTF-8''%FF", 'attachment; filename="wrong.html"', '']) {
    const h = harness({ api: (path, options) => path.includes('/transcript/export?') ? { blob: new Blob(['fixture']), contentDisposition: disposition } : defaultResponse(path, options) }); h.update(context()); await h.load(); await settle();
    h.get('transcript-export-format').value = 'vtt'; await h.get('transcript-export').fire('click');
    assert.equal(h.downloads[0].metadata.filename, disposition.includes('%E5%AD%97') ? '字幕.vtt' : 'transcript-session-a-machine.vtt'); assert.equal(h.downloads[0].metadata.resultVersion, null);
  }
});
test('stale export and mutation account/session responses never download, refresh, surface errors, or restore drafts', async () => {
  for (const kind of ['export', 'save']) for (const fail of [false, true]) {
    const pending = deferred(); let outgoing;
    const h = harness({ lax: true, api: (path, options) => { if (kind === 'export' ? path.includes('/transcript/export?') : options.method === 'POST') { outgoing = { path, options }; return pending.promise; } return defaultResponse(path, options); } });
    h.update(context()); await h.load(); await settle(); let operation;
    if (kind === 'save') { await h.edit('transcript-edit-source', 'private outgoing draft'); operation = h.save(); } else operation = h.get('transcript-export').fire('click');
    h.update(context({ user: null, selection: 2 }));
    if (fail) pending.reject(new Error('stale operation')); else pending.resolve(defaultResponse(outgoing.path, outgoing.options));
    await operation; assert.equal(h.downloads.length, 0); assert.equal(h.mutations.length, 0); assert.equal(h.errors.length, 0); assert.equal(h.get('transcript-edit-source').value, ''); assert.equal(h.root.hidden, true);
  }
});
test('reset/destroy invalidate uncancelled work, clear private values and remove event listeners', async () => {
  for (const destroy of [false, true]) {
    const pending = deferred(), h = harness({ lax: true, api: () => pending.promise }); h.update(context()); const loading = h.load();
    const exportButton = h.get('transcript-export'), savedSource = h.get('transcript-edit-source');
    if (destroy) h.manager.destroy(); else h.manager.reset();
    pending.resolve(historyResult()); await loading; await settle(); assert.equal(h.root.hidden, true); assert.equal(savedSource.value, ''); assert.equal(h.downloads.length, 0); assert.equal(h.errors.length, 0);
    if (destroy) { assert.equal(h.root.children.length, 0); assert.equal(exportButton.listeners.get('click').size, 0); h.manager.update(context()); assert.equal(h.root.children.length, 0); }
    else { h.update(context()); await h.load(); await settle(); assert.equal(h.root.hidden, false); }
  }
});
test('shared client abort signals and stale errors integrate without a browser or service', async () => {
  const first = deferred(); let pendingCall;
  const h = harness({ api: (path, options) => { if (!pendingCall) { pendingCall = options; return first.promise; } return defaultResponse(path, options); } });
  h.update(context()); const loading = h.load(); assert.ok(pendingCall.signal instanceof AbortSignal); h.update(context({ user: null, selection: 2 })); assert.equal(pendingCall.signal.aborted, true);
  first.reject(new Error('cancelled account failure')); await loading; await settle(); assert.equal(h.errors.length, 0); assert.equal(h.root.hidden, true);
});
test('manager uses text-only DOM and has no injection, storage or actual browser download side effects', async () => {
  const source = await readFile(new URL('../../apps/web/src/transcript-manager.mjs', import.meta.url), 'utf8');
  assert.doesNotMatch(source, /innerHTML|outerHTML|insertAdjacentHTML|document\.write|localStorage|sessionStorage|createObjectURL|fetch\s*\(|setInterval|window\.|navigator\.|audio|iframe/);
  const literal = '<script>fixture</script><img src=x onerror=fixture>';
  const h = harness({ api: () => ({ ...historyResult('one', 0), machine: { ...historyResult('one', 0).machine, source_text: literal }, history: [{ ...historyResult('one', 0).machine, source_text: literal }] }) }); h.update(context()); await h.load(); await settle();
  assert.equal(h.get('transcript-machine-source').value, literal); assert.match(h.get('transcript-machine-history').textContent, /<script>fixture/);
  assert.equal(h.root.all().some(node => ['SCRIPT', 'IMG', 'IFRAME'].includes(node.tagName)), false);
});
