/** Real memory/no-socket ASGI pages through the Web parser; no browser/native execution. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {
  parseManagementDirectoryPage,
  managementDirectoryPath,
} from '../../apps/web/src/management-directory-pages.mjs';

const root = fileURLToPath(new URL('../../', import.meta.url));
const python = process.env.CANTO_PYTHON || path.join(root, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
const rowKeys = {
  members: ['user_id', 'role', 'status', 'version', 'display_name'],
  roles: ['user_id', 'role', 'revoked', 'version'],
};
const pageKeys = ['kind', 'tenant_id', 'session_id', 'version', 'page_size', 'after', 'next', 'previous', 'row_cursors'];
let cached;
function fixture() {
  if (cached) return cached;
  let raw;
  try {
    raw = execFileSync(python, ['-X', 'utf8', '-B', 'tests/boundaries/management_directory_pages_wire_fixture.py'], {
      cwd: root, encoding: 'utf8', timeout: 30000, maxBuffer: 1024 * 1024,
      stdio: ['ignore', 'pipe', 'pipe'],
    });
  } catch (error) {
    // Child failures may contain auth SQL or response bodies: never echo captured stdout/stderr.
    throw new Error('No-socket management page fixture failed (status ' + (Number.isInteger(error.status) ? error.status : 'unavailable') + '); captured output withheld.');
  }
  assert.ok(Buffer.byteLength(raw, 'utf8') < 1024 * 1024);
  assert.ok(!/fixture-(?:owner|viewer|collector|controller|foreign)|@example\.test|not-a-password/u.test(raw), 'Fixture output rejected; captured output withheld.');
  assert.ok(!/"(?:email|password(?:_hash)?|auth_hash|token_hash|csrf|created|directory_row_id)"\s*:/u.test(raw), 'Nonpublic fixture field rejected; captured output withheld.');
  try { cached = JSON.parse(raw); } catch { throw new Error('Fixture JSON invalid; captured output withheld.'); }
  return cached;
}
function expected(pack, kind, record) {
  return {kind, tenantId: pack.scope.tenantId, sessionId: kind === 'roles' ? pack.scope.sessionId : null, ...record.request};
}
function parse(pack, kind, record, document = record.document) {
  return parseManagementDirectoryPage(document, expected(pack, kind, record));
}
const successful = directory => [
  ...Object.values(directory.initial), ...Object.values(directory.fresh), directory.unrelated_change,
];
const failed = directory => [directory.stale_next, directory.foreign_anchor, ...directory.unauthorized];
function readOnly(record) {
  const proof = record.read_proof;
  assert.equal(proof.total_changes_before, proof.total_changes_after);
  assert.equal(proof.begin_count, 1);
  assert.equal(proof.rollback_count, 1);
  assert.ok(proof.statement_count >= 3);
  assert.ok(proof.verbs.every(verb => ['SELECT', 'BEGIN', 'COMMIT', 'ROLLBACK'].includes(verb)));
  assert.equal(record.headers.has_set_cookie, false);
}
function isCursor(value, positive = false) {
  return typeof value === 'string' && value.length > 0 && !/[^0-9]/u.test(value) &&
    Number.isSafeInteger(Number(value)) && String(Number(value)) === value && Number(value) >= (positive ? 1 : 0);
}


test('actual member and compound-role pages keep rowid gaps, scope, pinned Previous, fresh CAS rows and read-only snapshots', {timeout: 30000}, () => {
  const pack = fixture();
  assert.equal(pack.mode, 'synthetic-memory-no-socket-ASGI');
  assert.deepEqual(pack.scope, {tenantId: 'team', sessionId: 'session'});
  assert.equal(pack.seed.seed_user_count, 205);
  assert.equal(pack.seed.member_count, 209); // Four team profiles in the delegated five-profile fixture.
  assert.equal(pack.seed.role_count, 210);
  assert.deepEqual(pack.seed.created_ties, {members: true, roles: true});
  assert.equal(pack.request_count, 28);
  assert.ok(pack.request_count <= 30);
  assert.equal(pack.read_count, 24);
  let reads = 0;
  for (const kind of ['members', 'roles']) {
    const directory = pack.directories[kind];
    for (const record of successful(directory)) {
      reads++;
      readOnly(record);
      assert.equal(record.status, 200);
      assert.equal(record.headers.cache_control, 'no-store');
      assert.equal(managementDirectoryPath(directory.base, record.request), record.path);
      const value = parse(pack, kind, record);
      assert.deepEqual(Object.keys(value).sort(), ['page', 'rows']);
      assert.deepEqual(Object.keys(value.page).sort(), [...pageKeys].sort());
      assert.deepEqual(value.rows, record.expected_rows);
      assert.deepEqual(value.page.row_cursors, record.expected_row_cursors);
      assert.equal(value.rows.length, 20);
      assert.equal(value.page.kind, kind);
      assert.equal(value.page.tenant_id, 'team');
      assert.equal(value.page.session_id, kind === 'members' ? null : 'session');
      assert.ok(value.page.version.length === 64 && !/[^0-9a-f]/u.test(value.page.version));
      assert.ok(Object.isFrozen(value) && Object.isFrozen(value.rows) && Object.isFrozen(value.page) && Object.isFrozen(value.page.row_cursors));
      assert.notStrictEqual(value.rows, record.document[kind]);
      assert.notStrictEqual(value.page, record.document.directory_page);
      let last = BigInt(value.page.after);
      for (const [index, row] of value.rows.entries()) {
        assert.ok(Object.isFrozen(row));
        assert.notStrictEqual(row, record.document[kind][index]);
        assert.deepEqual(Object.keys(row).sort(), [...rowKeys[kind]].sort());
        assert.ok(row.user_id.length <= 128 && !/[^A-Za-z0-9_-]/u.test(row.user_id));
        assert.ok(isCursor(value.page.row_cursors[index], true));
        assert.ok(BigInt(value.page.row_cursors[index]) > last);
        last = BigInt(value.page.row_cursors[index]);
        if (kind === 'roles') assert.ok(Number.isInteger(row.revoked) && [0, 1].includes(row.revoked));
      }
      assert.equal(value.page.next, value.page.row_cursors.at(-1));
    }
    for (const group of [directory.initial, directory.fresh]) {
      const first = parse(pack, kind, group.first), next = parse(pack, kind, group.next), previous = parse(pack, kind, group.previous);
      assert.equal(group.first.request.version, null);
      assert.equal(next.page.version, first.page.version);
      assert.equal(next.page.after, first.page.next);
      assert.equal(next.page.previous, '0');
      assert.equal(group.previous.request.version, first.page.version); // Previous first MUST keep the pin.
      assert.deepEqual(previous, first);
      const rowKey = row => kind === 'members' ? row.user_id : JSON.stringify([row.user_id, row.role]);
      const firstKeys = new Set(first.rows.map(rowKey));
      assert.ok(next.rows.every(row => !firstKeys.has(rowKey(row))));
      assert.ok(Number(first.page.next) > 20); // Internal anchors, never the page offset.
      assert.ok(first.page.row_cursors.some((cursor, index, cursors) => index > 0 && Number(cursor) > Number(cursors[index - 1]) + 1));
      for (const cursor of first.page.row_cursors) {
        assert.ok(!pack.seed.deleted_cursors[kind].includes(cursor));
        assert.notEqual(cursor, pack.seed.foreign_anchors[kind]);
      }
    }
    assert.equal(directory.saved.status, 200);
    assert.ok(directory.saved.db_changes > 0);
    assert.equal(directory.stale_cas.status, 409);
    assert.equal(directory.stale_cas.document.error.code, 'version_conflict');
    assert.equal(directory.stale_cas.db_changes, 0);
    assert.notEqual(directory.fresh.first.document.directory_page.version, directory.initial.first.document.directory_page.version);
    for (const record of failed(directory)) { reads++; readOnly(record); }
  }
  assert.equal(reads, pack.read_count);
  const members = pack.directories.members;
  const roles = pack.directories.roles;
  const target = pack.seed.target_user_id;
  const before = parse(pack, 'members', members.initial.first).rows.find(row => row.user_id === target);
  const current = parse(pack, 'members', members.fresh.previous).rows.find(row => row.user_id === target);
  assert.equal(before.role, 'member');
  assert.deepEqual(current, {...before, role: 'org_admin', version: 2});
  assert.equal(current.display_name, pack.seed.literal_display_name); // Plain text stays literal; no HTML sink exists here.
  assert.equal(Object.hasOwn(current, 'html'), false);
  assert.equal(members.saved.document.member.user_id, target);
  assert.equal(members.saved.document.member.version, 2);
  const grants = parse(pack, 'roles', roles.initial.first).rows.filter(row => row.user_id === target);
  assert.deepEqual(grants.map(row => row.role), ['viewer', 'collector', 'controller']);
  const freshGrants = parse(pack, 'roles', roles.fresh.previous).rows.filter(row => row.user_id === target);
  assert.deepEqual(freshGrants, grants.map(row => row.role === 'viewer' ? {...row, revoked: 1, version: 2} : row));
  assert.equal(roles.saved.document.role.revoked, true); // POST boolean is distinct from paged GET integer.
  assert.equal(roles.saved.document.role.version, 2);
  assert.equal(roles.unrelated_change.document.directory_page.version, roles.initial.first.document.directory_page.version);
  assert.equal(members.unrelated_change.document.directory_page.version, members.fresh.first.document.directory_page.version);
});


test('actual stale and unauthorized pages never parse; copied late-row, cursor, scope and pin faults publish nothing atomically', {timeout: 30000}, () => {
  const pack = fixture();
  for (const kind of ['members', 'roles']) {
    const directory = pack.directories[kind];
    const record = directory.initial.next;
    const good = parse(pack, kind, record);
    const goodJSON = JSON.stringify(good);
    for (const failure of failed(directory)) {
      assert.ok([404, 409, 422].includes(failure.status));
      for (const field of ['members', 'roles', 'directory_page']) assert.equal(Object.hasOwn(failure.document, field), false);
      assert.throws(() => parse(pack, kind, failure));
    }
    assert.equal(directory.stale_next.status, 409);
    assert.equal(directory.stale_next.document.error.code, 'directory_version_conflict');
    assert.equal(directory.foreign_anchor.status, 422);
    assert.equal(directory.foreign_anchor.document.error.code, 'directory_cursor_not_found');
    for (const unauthorized of directory.unauthorized) {
      assert.equal(unauthorized.status, 404); // Old pin and malformed cursor do NOT bypass auth-first.
      assert.equal(unauthorized.read_proof.directory_select_count, 0);
    }
    const mutations = [
      document => { document[kind].at(-1).version = 0; },
      document => { document[kind].at(-1).user_id = 'not safe'; },
      document => { document[kind].at(-1).user_id += '\n'; },
      document => { document[kind].at(-1).user_id = '用户'; },
      document => { document[kind][19] = {...document[kind][0]}; },
      document => { document.directory_page.row_cursors[19] = '9007199254740992'; },
      document => { document.directory_page.row_cursors[19] = '01'; },
      document => { document.directory_page.row_cursors[19] += '\n'; },
      document => { document.directory_page.row_cursors[19] = document.directory_page.row_cursors[0]; },
      document => { document.directory_page.row_cursors.pop(); },
      document => { document.directory_page.next = '0'; },
      document => { document.directory_page.previous = document.directory_page.after; },
      document => { document.directory_page.previous = null; },
      document => { document.directory_page.after = '0'; },
      document => { document.directory_page.tenant_id = 'foreign'; },
      document => { document.directory_page.session_id = kind === 'roles' ? 'foreign-session' : 'session'; },
      document => { document.directory_page.kind = kind === 'roles' ? 'members' : 'roles'; },
      document => { document.directory_page.version = (document.directory_page.version[0] === 'a' ? 'b' : 'a') + document.directory_page.version.slice(1); },
      document => { document.directory_page.version += '\n'; },
      document => { document.directory_page.page_size = 21; },
      document => { document.directory_page.unexpected = 'synthetic-extra'; },
      document => { document[kind].push({...document[kind][0]}); },
      document => { delete document.directory_page; },
      document => { if (kind === 'roles') document[kind].at(-1).revoked = true; else document[kind].at(-1).display_name = '\ud800'; },
    ];
    for (const mutate of mutations) {
      const document = structuredClone(record.document);
      mutate(document);
      const copiedJSON = JSON.stringify(document);
      let visible = good;
      assert.throws(() => { visible = parse(pack, kind, record, document); });
      assert.strictEqual(visible, good); // No partial return: even row 20 cannot publish a prefix.
      assert.equal(JSON.stringify(good), goodJSON);
      assert.equal(JSON.stringify(document), copiedJSON); // Validation never repairs or rewrites wire data.
    }
    const copied = structuredClone(record.document);
    copied[kind].at(-1).synthetic_private_marker = 'ignored-not-a-credential';
    copied.synthetic_private_marker = 'ignored-not-a-credential';
    const projected = parse(pack, kind, record, copied);
    assert.equal(Object.hasOwn(projected.rows.at(-1), 'synthetic_private_marker'), false);
    assert.equal(Object.hasOwn(projected, 'synthetic_private_marker'), false);
    copied[kind][0].version = 99;
    copied.directory_page.row_cursors[0] = '999';
    assert.deepEqual(projected, good); // Whitelisted publication is detached from subsequent document mutation.
    assert.throws(() => parseManagementDirectoryPage(record.document, {...expected(pack, kind, record), tenantId: 'team\n'}));
    assert.throws(() => parseManagementDirectoryPage(record.document, {...expected(pack, kind, record), pageSize: '20'}));
  }
  const base = pack.directories.members.base;
  for (const after of ['', '01', '-1', '+1', '1.0', '1\n', '１', '9007199254740992']) {
    assert.throws(() => managementDirectoryPath(base, {after, version: 'a'.repeat(64), pageSize: 20}));
  }
  for (const options of [{after: '1'}, {pageSize: 21}, {pageSize: '20'}, {version: 'A'.repeat(64)}, {version: 'a'.repeat(64) + '\n'}, {unexpected: 'x'}]) {
    assert.throws(() => managementDirectoryPath(base, options));
  }
  for (const badBase of ['https://example.test/v1/workspaces/team/members', '//example.test/v1/workspaces/team/members', base + '?page_size=20', base + '#fragment', '/v1/workspaces/team%2Fforeign/members', '/v1/sessions/session/members', '/v1/sessions/session\n/roles', '/v1/workspaces/../members']) {
    assert.throws(() => managementDirectoryPath(badBase, {after: '0', pageSize: 20}));
  }
});
