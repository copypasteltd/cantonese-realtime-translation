/** Actual no-socket ASGI documents through app-local parser and real memory-only management.
 * Mocked fetch streams only fixture bytes: no Chrome runtime, service, browser or network.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {validateRolePage, rolePagePath} from '../../apps/chrome-extension/src/role-pages.mjs';
import {createSessionManagement, validManagementRequest} from '../../apps/chrome-extension/src/session-management.mjs';
import {message, validMessage} from '../../apps/chrome-extension/src/messages.mjs';

const root = fileURLToPath(new URL('../../', import.meta.url));
const python = process.env.CANTO_PYTHON || path.join(root, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
const rowKeys = ['user_id', 'role', 'revoked', 'version'];
const pageKeys = ['kind', 'tenant_id', 'session_id', 'version', 'page_size', 'after', 'next', 'previous', 'row_cursors'];
const clone = structuredClone;
let cached;
function fixture() {
  if (cached) return cached;
  let raw;
  try {
    raw = execFileSync(python, ['-X', 'utf8', '-B', 'tests/boundaries/extension_role_pages_wire_fixture.py'], {
      cwd: root, encoding: 'utf8', timeout: 30000, maxBuffer: 1024 * 1024,
      stdio: ['ignore', 'pipe', 'pipe'],
    });
  } catch (problem) {
    // A child failure may contain auth SQL or response text; captured output is never reflected.
    throw new Error('No-socket extension role fixture failed (status ' + (Number.isInteger(problem.status) ? problem.status : 'unavailable') + '); captured output withheld.');
  }
  assert.ok(Buffer.byteLength(raw, 'utf8') < 1024 * 1024, 'Fixture exceeded output budget; output withheld.');
  assert.ok(!/fixture-(?:owner|viewer|collector|controller|foreign)|@example\.test|not-a-password/u.test(raw), 'Private fixture value rejected; output withheld.');
  assert.ok(!/"(?:email|password(?:_hash)?|auth_hash|token_hash|csrf|created|directory_row_id)"\s*:/u.test(raw), 'Private fixture field rejected; output withheld.');
  assert.ok(!/\b(?:SELECT|INSERT|UPDATE|DELETE)\s+(?:FROM|INTO|SET|[a-z_]+\s+SET)\b/iu.test(raw), 'SQL fixture output rejected; output withheld.');
  try { cached = JSON.parse(raw); } catch { throw new Error('Fixture JSON invalid; captured output withheld.'); }
  return cached;
}
function expected(pack, record) { return {...pack.scope, ...record.request}; }
function parse(pack, record, document = record.document) { return validateRolePage(document, expected(pack, record)); }
function readOnly(record) {
  const proof = record.read_proof;
  assert.equal(proof.total_changes_after, proof.total_changes_before);
  assert.equal(proof.begin_count, 1);
  assert.equal(proof.rollback_count, 1);
  assert.ok(proof.statement_count >= 3);
  assert.ok(proof.verbs.every(verb => ['SELECT', 'BEGIN', 'COMMIT', 'ROLLBACK'].includes(verb)));
  assert.equal(record.headers.has_set_cookie, false);
}
function frozenPage(value) {
  assert.ok(Object.isFrozen(value) && Object.isFrozen(value.roles) && Object.isFrozen(value.directory_page));
  assert.ok(Object.isFrozen(value.directory_page.row_cursors));
  assert.ok(value.roles.every(Object.isFrozen));
  assert.ok(value.roles.length <= 20);
  assert.ok(value.roles.every(row => Object.keys(row).length === 4 && [0, 1].includes(row.revoked)));
}

test('actual ASGI role pages retain sparse cursors/compound tuples, reject copied malformed metadata/late rows atomically, and pin CAS changes', {timeout: 30000}, () => {
  const pack = fixture();
  assert.equal(pack.mode, 'synthetic-memory-no-socket-ASGI');
  assert.deepEqual(pack.scope, {tenantId: 'team', sessionId: 'session'});
  assert.deepEqual(pack.guards, {socket_calls: 0, provider_calls: 0, lifespan_calls: 0});
  assert.equal(pack.request_count, 12);
  assert.equal(pack.page_read_count, 7);
  assert.equal(pack.seed.synthetic_members, 205);
  assert.equal(pack.seed.member_count, 209);
  assert.equal(pack.seed.role_count, 210);
  assert.equal(pack.seed.created_ties, true);
  assert.ok(pack.seed.deleted_cursors.length > 0);
  const records = [...Object.values(pack.initial), ...Object.values(pack.fresh)];
  for (const record of records) {
    readOnly(record);
    assert.equal(record.status, 200);
    assert.equal(record.headers.cache_control, 'no-store');
    assert.equal(rolePagePath(pack.scope.sessionId, record.request), record.path);
    const page = parse(pack, record);
    assert.deepEqual(Object.keys(page).sort(), ['directory_page', 'roles']);
    assert.deepEqual(Object.keys(page.directory_page).sort(), [...pageKeys].sort());
    assert.deepEqual(page.roles, record.expected_roles);
    assert.deepEqual(page.directory_page.row_cursors, record.expected_cursors);
    frozenPage(page);
    assert.notStrictEqual(page.roles, record.document.roles);
    assert.notStrictEqual(page.directory_page, record.document.directory_page);
    let previous = BigInt(record.request.after);
    for (const [index, row] of page.roles.entries()) {
      assert.deepEqual(Object.keys(row).sort(), [...rowKeys].sort());
      assert.notStrictEqual(row, record.document.roles[index]);
      assert.equal(typeof row.revoked, 'number');
      const cursor = page.directory_page.row_cursors[index];
      assert.ok(/^[1-9][0-9]*$/u.test(cursor) && Number.isSafeInteger(Number(cursor)));
      assert.ok(BigInt(cursor) > previous);
      assert.equal(pack.seed.deleted_cursors.includes(cursor), false);
      previous = BigInt(cursor);
    }
  }
  const first = parse(pack, pack.initial.first), next = parse(pack, pack.initial.next), back = parse(pack, pack.initial.previous);
  assert.equal(first.roles.length, 20);
  assert.ok(BigInt(first.directory_page.next) > 20n, 'Do not mistake a sparse native anchor for an offset.');
  assert.equal(next.directory_page.previous, '0');
  assert.deepEqual(back, first);
  assert.equal(pack.initial.previous.request.version, first.directory_page.version);
  assert.notEqual(rolePagePath('session', pack.initial.previous.request), rolePagePath('session'));
  assert.equal(new Set(first.roles.map(row => row.user_id + '|' + row.role)).size, first.roles.length);
  const compound = first.roles.filter(row => row.user_id === pack.seed.compound_user_id);
  assert.equal(compound.length, 3);
  assert.deepEqual(Object.fromEntries(compound.map(row => [row.role, row.version])), pack.seed.compound_versions);

  const original = clone(pack.initial.first.document), snapshot = JSON.stringify(first);
  const damaged = [
    value => { delete value.directory_page; },
    value => { value.extra = true; },
    value => { value.directory_page.extra = true; },
    value => { delete value.directory_page.previous; },
    value => { value.directory_page.kind = 'members'; },
    value => { value.directory_page.tenant_id = 'foreign'; },
    value => { value.directory_page.session_id = 'foreign-session'; },
    value => { value.directory_page.version = 'A'.repeat(64); },
    value => { value.directory_page.page_size = 19; },
    value => { value.directory_page.after = '00'; },
    value => { value.directory_page.after = 0; },
    value => { value.directory_page.previous = '0'; },
    value => { value.directory_page.next = '9007199254740992'; },
    value => { value.directory_page.next = value.directory_page.row_cursors.at(-2); },
    value => { value.directory_page.row_cursors.pop(); },
    value => { value.directory_page.row_cursors[19] = value.directory_page.row_cursors[18]; },
    value => { value.directory_page.row_cursors[19] = '+' + value.directory_page.row_cursors[19]; },
    value => { delete value.directory_page.row_cursors[19]; },
    value => { value.roles[19].revoked = false; },
    value => { value.roles[19].version = 0; },
    value => { value.roles[19].version = Number.MAX_SAFE_INTEGER + 1; },
    value => { value.roles[19].role = 'owner'; },
    value => { value.roles[19].user_id += '\n'; },
    value => { value.roles[19] = clone(value.roles[0]); },
    value => { delete value.roles[19]; },
    value => { value.roles.push({...value.roles[19], user_id: 'extra-twenty-first'}); value.directory_page.row_cursors.push('99'); },
  ];
  for (const damage of damaged) {
    const copied = clone(original);
    damage(copied);
    let published = first;
    assert.throws(() => { published = parse(pack, pack.initial.first, copied); }, {code: 'manage_invalid_response'});
    assert.strictEqual(published, first, 'A malformed final row must not partially publish.');
    assert.equal(JSON.stringify(first), snapshot);
    assert.deepEqual(pack.initial.first.document, original);
  }
  const extraPrivate = clone(original);
  extraPrivate.roles[19].private_note = 'must-not-leave-parser';
  const detached = parse(pack, pack.initial.first, extraPrivate);
  assert.deepEqual(detached, first);
  extraPrivate.roles[0].user_id = 'changed-after-validation';
  extraPrivate.directory_page.row_cursors[0] = '99';
  assert.deepEqual(detached, first);
  assert.ok(!JSON.stringify(detached).includes('must-not-leave-parser'));

  readOnly(pack.stale_next);
  assert.equal(pack.stale_next.status, 409);
  assert.equal(pack.stale_next.document.error.code, 'directory_version_conflict');
  assert.equal(Object.hasOwn(pack.stale_next.document, 'roles'), false);
  assert.throws(() => parse(pack, pack.stale_next), {code: 'manage_invalid_response'});
  assert.throws(() => parse(pack, pack.initial.next, pack.fresh.next.document), {code: 'manage_invalid_response'});
  assert.notEqual(pack.fresh.first.document.directory_page.version, first.directory_page.version);
  const freshCompound = pack.fresh.first.document.roles.filter(row => row.user_id === pack.seed.compound_user_id);
  assert.deepEqual(freshCompound.map(row => [row.role, row.version, row.revoked]), [['viewer', 3, 0], ['collector', 8, 1], ['controller', 11, 1]]);
  assert.equal(typeof pack.saved.document.role.revoked, 'boolean');
  assert.deepEqual(pack.saved.request_body, {user_id: pack.seed.compound_user_id, role: 'collector', expected_version: 7, revoked: true});
  assert.equal(pack.saved.document.role.version, 8);
  for (const record of [pack.stale_cas, pack.offpage_cas]) {
    assert.equal(record.status, 409);
    assert.equal(record.document.error.code, 'version_conflict');
    assert.equal(record.db_changes, 0);
  }
});

function streamed(record) {
  const bytes = new TextEncoder().encode(JSON.stringify(record.document));
  const chunks = [];
  for (let offset = 0; offset < bytes.length; offset += 23) chunks.push(bytes.slice(offset, offset + 23));
  const metrics = {read: 0, json: 0, cancel: 0, release: 0, chunks: chunks.length};
  let index = 0;
  const reader = {
    async read() { metrics.read++; return index < chunks.length ? {done: false, value: chunks[index++]} : {done: true}; },
    async cancel() { metrics.cancel++; },
    releaseLock() { metrics.release++; },
  };
  const headers = new Map([['content-type', 'application/json; charset=utf-8'], ['content-length', String(bytes.length)]]);
  return {status: record.status, ok: record.status === 200, metrics,
    headers: {get(name) { return headers.get(name.toLowerCase()) ?? null; }},
    body: {getReader() { return reader; }, async cancel() { metrics.cancel++; }},
    async json() { metrics.json++; throw new Error('response.json is forbidden: use bounded streaming.'); },
  };
}
function worker(pack, records) {
  const base = 'https://extension.invalid', credential = 'synthetic-memory-credential';
  const context = {base, tenantId: pack.scope.tenantId, sessionId: pack.scope.sessionId,
    auth: {base, token: credential, generation: 'wire-auth-generation', expiresAt: Date.now() + 600000,
      userId: pack.preflight.snapshot.document.owner_id, tenantId: pack.scope.tenantId}};
  const queue = [...records], log = [], responses = [], effects = {capture: 0, guard: 0, unauthorized: 0, denied: 0, expired: 0};
  let controller;
  const same = value => value.base === context.base && value.auth.token === context.auth.token &&
    value.auth.generation === context.auth.generation && value.auth.userId === context.auth.userId &&
    value.auth.expiresAt === context.auth.expiresAt && value.tenantId === context.tenantId && value.sessionId === context.sessionId;
  const fetcher = async (url, options) => {
    const parsed = new URL(url), requested = parsed.pathname + parsed.search;
    assert.equal(parsed.origin, base);
    assert.ok(options.headers.Authorization === 'Bearer ' + credential, 'Memory credential must stay in the mocked header.');
    assert.equal(options.credentials, 'omit');
    assert.equal(options.redirect, 'error');
    assert.equal(options.cache, 'no-store');
    const entry = {path: requested, method: options.method, ...(options.body === undefined ? {} : {body: JSON.parse(options.body)})};
    log.push(entry);
    let record;
    if (requested === pack.preflight.workspaces.path || requested === pack.preflight.snapshot.path) {
      assert.equal(options.method, 'GET');
      assert.equal(options.body, undefined);
      record = requested === pack.preflight.workspaces.path ? pack.preflight.workspaces : pack.preflight.snapshot;
    } else {
      record = queue.shift();
      assert.ok(record, 'Unexpected role request: scripted fixture queue exhausted.');
      assert.equal(requested, options.method === 'POST' ? '/v1/sessions/session/roles' : record.path);
      assert.equal(options.method, record.request_body ? 'POST' : 'GET');
      if (record.request_body) assert.deepEqual(entry.body, record.request_body);
      else assert.equal(options.body, undefined);
    }
    const response = streamed(record);
    responses.push(response);
    return response;
  };
  controller = createSessionManagement({fetcher,
    async capture() { effects.capture++; return clone(context); },
    async guard(value) { effects.guard++; if (!same(value)) throw Object.assign(new Error('scope'), {code: 'manage_scope_changed'}); },
    async identity(value) { return same(value); },
    async credentialIdentity(value) { return same(value); },
    async syncWorkspace(value, read) {
      const document = await read('/v1/workspaces');
      assert.equal(document.active_tenant_id, value.tenantId);
      assert.ok(document.workspaces.some(row => row.id === value.tenantId));
    },
    async unauthorized() { effects.unauthorized++; controller.invalidate(); return true; },
    async denied() { effects.denied++; controller.invalidate(); return true; },
    async expired() { effects.expired++; controller.invalidate(); },
  });
  return {controller, context, log, responses, effects, queue,
    request(type, fields) {
      const value = message('worker', type, fields);
      assert.equal(validMessage(value, 'worker'), true);
      assert.equal(validManagementRequest(value), true);
      return controller.handle(value);
    }};
}
const requestId = index => 'extension-wire-request-' + String(index).padStart(4, '0');
const load = (h, index) => h.request('manage.roles.load', {clientRequestId: requestId(index), pageSize: 20, after: '0'});
function continuation(h, loaded, edge, index, overrides = {}) {
  return h.request('manage.roles.load', {clientRequestId: requestId(index), pageSize: 20,
    after: loaded.document.directory_page[edge], directoryVersion: loaded.document.directory_page.version,
    loadToken: loaded.loadToken, ...overrides});
}
function save(h, loaded, index, expectedVersion, role = 'collector') {
  return h.request('manage.roles.save', {clientRequestId: requestId(index), loadToken: loaded.loadToken,
    userId: fixture().seed.compound_user_id, role, revoked: true, expectedVersion, confirmed: true});
}
function flow(h, start, record) {
  assert.deepEqual(h.log.slice(start).map(entry => [entry.method, entry.path]), [
    ['GET', '/v1/workspaces'], ['GET', '/v1/sessions/session'],
    [record.request_body ? 'POST' : 'GET', record.request_body ? '/v1/sessions/session/roles' : record.path],
    ['GET', '/v1/workspaces'], ['GET', '/v1/sessions/session'],
  ]);
}
async function localReject(h, action, code = 'manage_reload_required') {
  const calls = h.log.length, captures = h.effects.capture;
  await assert.rejects(action(), {code});
  assert.equal(h.log.length, calls, 'Rejected token/tuple must issue no extra HTTP.');
  assert.equal(h.effects.capture, captures, 'Rejected token/tuple must not begin another capability.');
}
function allStreamsUsed(h) {
  assert.equal(h.queue.length, 0);
  assert.ok(h.responses.every(response => response.metrics.json === 0));
  assert.ok(h.responses.filter(response => response.status === 200).every(response => response.metrics.read === response.metrics.chunks + 1 && response.metrics.release === 1));
  assert.deepEqual([h.effects.unauthorized, h.effects.denied, h.effects.expired], [0, 0, 0]);
}

test('real createSessionManagement streams actual page wire, rotates pinned navigation caps without renewal, binds current tuple CAS, and stops at409', {timeout: 30000}, async t => {
  const pack = fixture(), h = worker(pack, [pack.initial.first, pack.initial.next, pack.initial.previous, pack.saved]);
  t.after(() => h.controller.invalidate());
  const initialFields = {clientRequestId: requestId(1), pageSize: 20, after: '0'};
  const initialMessage = message('worker', 'manage.roles.load', initialFields);
  assert.deepEqual(Object.keys(initialMessage).sort(), ['after', 'channel', 'clientRequestId', 'pageSize', 'target', 'type']);
  for (const patch of [{pageSize: 19}, {after: 0}, {directoryVersion: undefined}, {loadToken: null}]) {
    const bad = {...initialMessage, ...patch};
    assert.equal(validMessage(bad, 'worker'), false);
    await localReject(h, () => h.controller.handle(bad), 'manage_invalid_request');
  }
  const first = await h.request('manage.roles.load', initialFields);
  flow(h, 0, pack.initial.first);
  assert.deepEqual(first.document, pack.initial.first.document);
  assert.equal(first.clientRequestId, requestId(1));
  assert.equal(first.tenantId, 'team');
  assert.equal(first.sessionId, 'session');
  assert.equal(h.controller.loadedCard, 'roles');
  assert.equal(h.controller.busy, false);
  frozenPage(first.document);
  const firstToken = first.loadToken, originalExpiry = first.expiresAtMs;
  assert.ok(/^[A-Za-z0-9_-]{16,128}$/u.test(firstToken));
  assert.ok(originalExpiry > Date.now() && originalExpiry <= h.context.auth.expiresAt);
  const compound = first.document.roles.filter(row => row.user_id === pack.seed.compound_user_id);
  assert.deepEqual(compound.map(row => row.version), [3, 7, 11]);

  await localReject(h, () => continuation(h, first, 'next', 2, {loadToken: 'wrong-capability-token-0001'}));
  await localReject(h, () => continuation(h, first, 'next', 3, {directoryVersion: '0'.repeat(64)}));
  await localReject(h, () => continuation(h, first, 'next', 4, {after: '1'}));
  await localReject(h, () => save(h, first, 5, 3)); // Viewer version cannot authorize the collector tuple.
  assert.equal(h.controller.loadedCard, 'roles', 'Bad local requests cannot erase the valid baseline.');
  let start = h.log.length;
  const next = await continuation(h, first, 'next', 6);
  flow(h, start, pack.initial.next);
  assert.deepEqual(next.document, pack.initial.next.document);
  frozenPage(next.document);
  assert.notEqual(next.loadToken, firstToken);
  assert.ok(next.expiresAtMs <= originalExpiry);
  assert.equal(next.document.directory_page.previous, '0');
  assert.equal(next.document.roles.some(row => row.user_id === pack.seed.compound_user_id), false);
  await localReject(h, () => continuation(h, first, 'next', 7));
  await localReject(h, () => save(h, first, 8, 7));
  const noCancelIO = h.log.length;
  assert.deepEqual(await h.request('manage.cancel', {clientRequestId: first.clientRequestId, loadToken: firstToken}), {cancelled: false});
  assert.equal(h.log.length, noCancelIO);
  assert.equal(h.controller.loadedCard, 'roles');
  await localReject(h, () => save(h, next, 9, 7)); // Off-page known version is not a current-page baseline.
  start = h.log.length;
  const previous = await continuation(h, next, 'previous', 10);
  flow(h, start, pack.initial.previous);
  assert.deepEqual(previous.document, first.document);
  assert.notEqual(previous.loadToken, next.loadToken);
  assert.notEqual(previous.loadToken, firstToken);
  assert.ok(previous.expiresAtMs <= next.expiresAtMs && previous.expiresAtMs <= originalExpiry);
  assert.equal(h.log[start + 2].path, pack.initial.previous.path); // Includes after=0 AND the pin.
  await localReject(h, () => continuation(h, next, 'previous', 11));
  await localReject(h, () => save(h, previous, 12, 11)); // Controller version also cannot authorize collector.
  start = h.log.length;
  const saved = await save(h, previous, 13, 7);
  flow(h, start, pack.saved);
  assert.deepEqual(saved.document, pack.saved.document);
  assert.deepEqual(h.log[start + 2].body, pack.saved.request_body);
  assert.equal(saved.document.role.revoked, true);
  assert.equal(saved.document.role.version, 8);
  assert.deepEqual(first.document, pack.initial.first.document, 'A receipt must not mutate/append the old GET page.');
  assert.deepEqual(previous.document, pack.initial.previous.document);
  await localReject(h, () => continuation(h, previous, 'next', 14));
  await localReject(h, () => save(h, previous, 15, 8));
  allStreamsUsed(h);

  // The stale pin document was produced by a real server CAS, not a fabricated409 body.
  const conflict = worker(pack, [pack.initial.first, pack.stale_next, pack.fresh.first, pack.fresh.next, pack.offpage_cas]);
  t.after(() => conflict.controller.invalidate());
  const loaded = await load(conflict, 21), retained = clone(loaded.document);
  start = conflict.log.length;
  await assert.rejects(continuation(conflict, loaded, 'next', 22), {code: 'manage_conflict'});
  assert.deepEqual(conflict.log.slice(start).map(entry => [entry.method, entry.path]), [
    ['GET', '/v1/workspaces'], ['GET', '/v1/sessions/session'], ['GET', pack.stale_next.path],
  ], 'Current pinned409 must stop before the after-auth GET and may not retry.');
  assert.equal(conflict.controller.loadedCard, null);
  assert.equal(conflict.controller.busy, false);
  assert.deepEqual(loaded.document, retained);
  await localReject(conflict, () => continuation(conflict, loaded, 'next', 23));
  await localReject(conflict, () => save(conflict, loaded, 24, 7));
  start = conflict.log.length;
  const fresh = await load(conflict, 25); // Only an explicit new initial Load recovers.
  flow(conflict, start, pack.fresh.first);
  assert.deepEqual(fresh.document, pack.fresh.first.document);
  assert.notEqual(fresh.document.directory_page.version, loaded.document.directory_page.version);
  assert.notEqual(fresh.loadToken, loaded.loadToken);
  await localReject(conflict, () => continuation(conflict, loaded, 'next', 26));
  start = conflict.log.length;
  const freshNext = await continuation(conflict, fresh, 'next', 27);
  flow(conflict, start, pack.fresh.next);
  assert.equal(freshNext.document.roles.some(row => row.user_id === pack.seed.compound_user_id), false);
  await localReject(conflict, () => save(conflict, freshNext, 28, 8));
  start = conflict.log.length;
  await assert.rejects(save(conflict, freshNext, 29, 0), {code: 'manage_conflict'});
  assert.deepEqual(conflict.log.slice(start).map(entry => [entry.method, entry.path]), [
    ['GET', '/v1/workspaces'], ['GET', '/v1/sessions/session'], ['POST', '/v1/sessions/session/roles'],
  ]);
  assert.deepEqual(conflict.log.at(-1).body, pack.offpage_cas.request_body);
  assert.equal(conflict.log.at(-1).body.expected_version, 0, 'Unknown off-page key uses0, never the prior page tuple version.');
  await localReject(conflict, () => save(conflict, freshNext, 30, 0));
  await localReject(conflict, () => continuation(conflict, freshNext, 'previous', 31));
  allStreamsUsed(conflict);
});
