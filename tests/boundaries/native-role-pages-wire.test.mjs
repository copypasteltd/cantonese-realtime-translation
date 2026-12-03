/** Two actual no-socket ASGI wire tests; no C#/Swift/Kotlin execution or native parser claim.
 * Existing Web helper checks ordinary JSON projection; Python supplies independent finite
 * protocol/lifecycle facts. No service, browser, network, provider, model or lifespan runs.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {managementDirectoryPath, parseManagementDirectoryPage} from '../../apps/web/src/management-directory-pages.mjs';

const root = fileURLToPath(new URL('../../', import.meta.url));
const python = process.env.CANTO_PYTHON || path.join(root, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
const ROW_KEYS = ['user_id', 'role', 'revoked', 'version'];
const PAGE_KEYS = ['kind', 'tenant_id', 'session_id', 'version', 'page_size', 'after', 'next', 'previous', 'row_cursors'];
const MAX_BYTES = 1024 * 1024;
let cached;

function fixture() {
  if (cached) return cached;
  let raw;
  try {
    raw = execFileSync(python, ['-X', 'utf8', '-B', 'tests/boundaries/native_role_pages_wire_fixture.py'], {
      cwd: root, encoding: 'utf8', timeout: 30000, maxBuffer: MAX_BYTES,
      stdio: ['ignore', 'pipe', 'pipe'],
    });
  } catch (problem) {
    // Never reflect child stderr/response/SQL: failures can include private factory data.
    const status = Number.isInteger(problem.status) ? problem.status : 'unavailable';
    throw new Error('Native finite-oracle actual-wire fixture failed (status ' + status + '); captured output withheld.');
  }
  assert.ok(Buffer.byteLength(raw, 'utf8') < MAX_BYTES, 'Fixture output budget exceeded; output withheld.');
  assert.ok(!/fixture-(?:owner|viewer|collector|controller|foreign)|@example\.test|not-a-password/u.test(raw), 'Private fixture value rejected; output withheld.');
  assert.ok(!/"(?:email|password(?:_hash)?|auth_hash|token_hash|csrf|created|directory_row_id)"\s*:/u.test(raw), 'Private fixture field rejected; output withheld.');
  assert.ok(!/\b(?:SELECT|INSERT|UPDATE|DELETE)\s+(?:FROM|INTO|SET|[a-z_]+\s+SET)\b/iu.test(raw), 'SQL output rejected; output withheld.');
  try { cached = JSON.parse(raw); } catch { throw new Error('Fixture JSON invalid; captured output withheld.'); }
  return cached;
}

function ordinary(pack, record, document = record.document) {
  return parseManagementDirectoryPage(document, {kind: 'roles', ...pack.scope, ...record.request});
}

// This is deliberately just a representation bridge, not a native parser/lifecycle implementation.
function finiteProjection(value) {
  return {rows: value.rows.map(row => ({...row, revoked: row.revoked === 1})), page: structuredClone(value.page)};
}

function readOnly(record) {
  const proof = record.read_proof;
  assert.equal(proof.total_changes_after, proof.total_changes_before);
  assert.equal(proof.begin_count, 1);
  assert.equal(proof.rollback_count, 1);
  assert.ok(proof.statement_count >= 3);
  assert.ok(proof.verbs.every(verb => ['SELECT', 'BEGIN', 'COMMIT', 'ROLLBACK'].includes(verb)));
  assert.equal(record.headers.has_set_cookie, false);
}

function expectedTuple(page, user, role) {
  return page.rows.find(row => row.user_id === user && row.role === role)?.version ?? 0;
}

test('actual role-page wire: sparse first/next/pinned Previous 0, 20 bound, public types, tuple CAS and read-only denial paths', {timeout: 30000}, () => {
  const pack = fixture();
  assert.equal(pack.mode, 'actual-factory-memory-no-socket-ASGI');
  assert.deepEqual(pack.scope, {tenantId: 'team', sessionId: 'session'});
  assert.deepEqual(pack.guards, {socket_calls: 0, provider_calls: 0, lifespan_calls: 0, http_scopes: 25});
  assert.equal(pack.request_count, 25);
  assert.ok(pack.request_count <= 30);
  assert.equal(pack.page_read_count, 22);
  assert.ok(pack.response_bytes > 0 && pack.response_bytes < MAX_BYTES);
  assert.equal(pack.seed.extra_users, 205);
  assert.equal(pack.seed.member_count, 209);
  assert.equal(pack.seed.role_count, 210);
  assert.equal(pack.seed.created_ties, true);
  assert.equal(pack.seed.deleted_cursors.length, 23);
  assert.equal(pack.seed.foreign_cursors.length, 23);
  assert.equal(Object.keys(pack.pages).length, 9);
  assert.equal(Object.keys(pack.errors).length, 13);
  for (const record of [...Object.values(pack.pages), ...Object.values(pack.errors)]) readOnly(record);
  for (const record of Object.values(pack.pages)) {
    assert.equal(record.status, 200);
    assert.equal(record.headers.cache_control, 'no-store');
    assert.equal(managementDirectoryPath('/v1/sessions/session/roles', record.request), record.path);
    assert.deepEqual(Object.keys(record.document).sort(), ['directory_page', 'roles']);
    assert.deepEqual(Object.keys(record.document.directory_page).sort(), [...PAGE_KEYS].sort());
    const page = ordinary(pack, record);
    assert.deepEqual(finiteProjection(page), record.oracle);
    assert.ok(Object.isFrozen(page) && Object.isFrozen(page.rows) && Object.isFrozen(page.page));
    assert.ok(Object.isFrozen(page.page.row_cursors) && page.rows.every(Object.isFrozen));
    assert.notStrictEqual(page.rows, record.document.roles);
    assert.notStrictEqual(page.page, record.document.directory_page);
    assert.ok(page.rows.length <= 20);
    let prior = BigInt(page.page.after);
    for (const [index, row] of page.rows.entries()) {
      assert.deepEqual(Object.keys(row).sort(), [...ROW_KEYS].sort());
      assert.equal(typeof row.revoked, 'number');
      assert.ok(row.revoked === 0 || row.revoked === 1);
      assert.ok(Number.isSafeInteger(row.version) && row.version > 0);
      assert.equal(typeof record.oracle.rows[index].revoked, 'boolean');
      assert.notStrictEqual(row, record.document.roles[index]);
      const cursor = page.page.row_cursors[index];
      assert.ok(/^[1-9][0-9]*$/u.test(cursor) && Number.isSafeInteger(Number(cursor)));
      assert.ok(BigInt(cursor) > prior);
      assert.equal(pack.seed.deleted_cursors.includes(cursor), false);
      assert.equal(pack.seed.foreign_cursors.includes(cursor), false);
      prior = BigInt(cursor);
    }
    assert.equal(new Set(page.rows.map(row => JSON.stringify([row.user_id, row.role]))).size, page.rows.length);
  }
  const first = ordinary(pack, pack.pages.first), next = ordinary(pack, pack.pages.next);
  assert.equal(first.rows.length, 20);
  assert.ok(BigInt(first.page.next) > 20n, 'A sparse anchor is not a row offset.');
  assert.equal(first.page.previous, null);
  assert.equal(next.page.after, first.page.next);
  assert.equal(next.page.previous, '0');
  assert.equal(pack.pages.previous.request.after, '0');
  assert.equal(pack.pages.previous.request.version, first.page.version);
  assert.deepEqual(ordinary(pack, pack.pages.previous), first);
  assert.notEqual(pack.pages.previous.path, pack.pages.first.path);
  assert.equal(pack.pages.tail.document.roles.length, 10);
  assert.equal(pack.pages.tail.document.directory_page.next, null);
  assert.equal(pack.pages.empty.document.roles.length, 0);
  assert.deepEqual(ordinary(pack, pack.pages.empty).rows, []);
  assert.equal(pack.pages.empty.document.directory_page.next, null);
  const target = pack.seed.compound_user_id;
  assert.equal(first.rows.filter(row => row.user_id === target).length, 3);
  assert.deepEqual(Object.fromEntries(first.rows.filter(row => row.user_id === target).map(row => [row.role, row.version])), pack.seed.compound_versions);
  assert.deepEqual(['viewer', 'collector', 'controller'].map(role => expectedTuple(next, target, role)), [0, 0, 0]);
  assert.deepEqual(pack.saved.request_body, {user_id: target, role: 'collector', expected_version: 7, revoked: true});
  assert.deepEqual(pack.saved.document.role, {user_id: target, role: 'collector', revoked: true, version: 8});
  assert.ok(pack.saved.db_changes > 0);
  for (const record of [pack.stale_cas, pack.offpage_cas]) {
    assert.equal(record.status, 409);
    assert.equal(record.document.error.code, 'version_conflict');
    assert.equal(record.db_changes, 0);
    assert.equal(Object.hasOwn(record.document, 'role'), false);
  }
  assert.equal(pack.offpage_cas.request_body.expected_version, expectedTuple(next, target, 'collector'));
  assert.equal(pack.errors.stale_pin.status, 409);
  assert.equal(pack.errors.stale_pin.document.error.code, 'directory_version_conflict');
  const fresh = ordinary(pack, pack.pages.fresh_first);
  assert.notEqual(fresh.page.version, first.page.version);
  assert.deepEqual(fresh.rows.filter(row => row.user_id === target).map(row => [row.role, row.version, row.revoked]),
    [['viewer', 3, 0], ['collector', 8, 1], ['controller', 11, 1]]);
  assert.throws(() => ordinary(pack, pack.pages.next, pack.pages.fresh_next.document));
  assert.equal(pack.errors.max_anchor.request.after, String(Number.MAX_SAFE_INTEGER));
  for (const label of ['deleted_anchor', 'foreign_anchor', 'max_anchor']) {
    assert.equal(pack.errors[label].status, 422);
    assert.equal(pack.errors[label].document.error.code, 'directory_cursor_not_found');
  }
  assert.equal(pack.errors.unsafe_anchor.status, 422);
  assert.equal(pack.errors.unsafe_anchor.document.error.code, 'invalid_directory_cursor');
  assert.equal(pack.errors.unresolved.status, 409);
  assert.equal(pack.errors.unresolved.document.error.code, 'directory_retention_unresolved');
  for (const [label, status] of Object.entries({nonowner: 404, foreign_identity: 404, admin_not_owner: 404,
    selected_tenant: 404, membership: 403, credential: 401, expired: 410})) assert.equal(pack.errors[label].status, status);
  for (const record of Object.values(pack.errors)) {
    assert.equal(Object.hasOwn(record.document, 'roles'), false);
    assert.equal(Object.hasOwn(record.document, 'directory_page'), false);
    assert.throws(() => ordinary(pack, record));
  }
  assert.deepEqual(ordinary(pack, pack.pages.fresh_previous), fresh);
  assert.deepEqual(ordinary(pack, pack.pages.derived_expiry), fresh);
});

test('actual pages vs finite native oracle: atomic malformed rejection, loaded-object pre-I/O, original deadline, failure blocking and tuple rebind', {timeout: 30000}, () => {
  const pack = fixture(), finite = pack.lifecycle;
  assert.equal(finite.kind, 'finite-Python-native-lifecycle-oracle-not-native-execution');
  const first = ordinary(pack, pack.pages.first), saved = JSON.stringify(first);
  const before = structuredClone(pack.pages.first.document);
  assert.equal(pack.malformed.length, 31);
  for (const record of pack.malformed) {
    assert.equal(record.oracle_rejected, true, record.name);
    let published = first;
    assert.throws(() => { published = ordinary(pack, record); }, undefined, record.name);
    assert.strictEqual(published, first, 'Invalid late data must not partially publish.');
    assert.equal(JSON.stringify(first), saved);
    assert.deepEqual(pack.pages.first.document, before);
  }
  const extra = ordinary(pack, pack.pages.first, pack.row_extra.document);
  assert.deepEqual(finiteProjection(extra), pack.row_extra.oracle);
  assert.deepEqual(extra, first);
  assert.ok(!JSON.stringify(extra).includes('discarded-synthetic-row-field'));
  const copied = structuredClone(pack.row_extra.document);
  const detached = ordinary(pack, pack.pages.first, copied);
  copied.roles[0].user_id = 'changed-after-admission';
  copied.directory_page.row_cursors[0] = '99';
  assert.deepEqual(detached, first);

  assert.deepEqual(finite.pre_io_rejections, ['copied-object', 'arbitrary-direction', 'unadvertised-previous']);
  for (const key of ['accepted_transition_blocks_before_io', 'old_object_did_not_clear_successor',
    'rotated_loaded_object', 'expired_without_new_request', 'reset_fenced_old_operation']) assert.equal(finite[key], true);
  const states = finite.states;
  assert.deepEqual(Object.keys(states), ['initial', 'next', 'previous', 'failed', 'reload', 'shorter']);
  for (const state of Object.values(states)) {
    const page = ordinary(pack, pack.pages[state.source]);
    assert.equal(state.row_count, page.rows.length);
    assert.ok(state.row_count <= 20);
    assert.equal(state.after, page.page.after);
    assert.equal(state.pin, page.page.version);
    assert.deepEqual(state.draft, {user: pack.seed.compound_user_id, role: 'collector', revoked: true});
    if (state.expected !== null) {
      assert.deepEqual(state.expected, Object.fromEntries(['viewer', 'collector', 'controller'].map(role =>
        [role, expectedTuple(page, state.draft.user, role)])));
    }
  }
  assert.equal(states.initial.deadline, 301000);
  assert.equal(states.next.deadline, states.initial.deadline);
  assert.equal(states.previous.deadline, states.initial.deadline);
  assert.equal(states.initial.confirm, true);
  assert.equal(states.next.confirm, false);
  assert.equal(states.previous.confirm, false);
  assert.equal(states.failed.confirm, true);
  assert.equal(states.failed.blocked, true);
  assert.equal(states.failed.expected, null);
  assert.equal(states.failed.deadline, states.initial.deadline);
  assert.deepEqual(states.initial.expected, {viewer: 3, collector: 7, controller: 11});
  assert.deepEqual(states.next.expected, {viewer: 0, collector: 0, controller: 0});
  assert.deepEqual(states.previous.expected, states.initial.expected);
  assert.equal(states.reload.deadline, 5000);
  assert.equal(states.reload.blocked, false);
  assert.deepEqual(states.reload.expected, {viewer: 3, collector: 8, controller: 11});
  assert.equal(states.shorter.deadline, 4500);
  assert.ok(states.shorter.deadline < states.reload.deadline);
  assert.equal(finite.failures.length, 5);
  for (const failure of finite.failures) {
    const realDenial = pack.errors[failure.label];
    assert.equal(failure.status, realDenial.status);
    assert.throws(() => ordinary(pack, realDenial));
    assert.equal(failure.blocked, true);
    assert.equal(failure.display_preserved, true);
    assert.equal(failure.draft_preserved, true);
    assert.equal(failure.confirm_preserved, true);
  }
});
