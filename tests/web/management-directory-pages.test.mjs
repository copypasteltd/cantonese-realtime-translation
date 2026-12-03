import test from 'node:test';
import assert from 'node:assert/strict';
import { MANAGEMENT_DIRECTORY_PAGE_SIZE, managementDirectoryPath, parseManagementDirectoryPage } from '../../apps/web/src/management-directory-pages.mjs';

const PIN = 'a'.repeat(64), PIN2 = 'b'.repeat(64);
const clone = value => structuredClone(value);
const member = (index = 1) => ({ user_id: 'u-' + index, role: 'member', status: 'active', version: index, display_name: '成员 ' + index });
const role = (index = 1) => ({ user_id: 'u-' + index, role: 'viewer', revoked: index % 2, version: index });
const expected = (kind = 'members', extra = {}) => ({ kind, tenantId: 'tenant-a', sessionId: kind === 'members' ? null : 'session-a', ...extra });
function page(kind = 'members', { count = 20, after = '0', version = PIN, next = count === 20 ? String(Number(after) + count * 3) : null, previous = after === '0' ? null : '0' } = {}) {
  const rows = Array.from({ length: count }, (_, index) => (kind === 'members' ? member : role)(index + 1));
  return { [kind]: rows, directory_page: { kind, tenant_id: 'tenant-a', session_id: kind === 'members' ? null : 'session-a',
    version, page_size: 20, after, next, previous, row_cursors: rows.map((_, index) => String(Number(after) + (index + 1) * 3)) } };
}
const parse = (document, request = {}) => parseManagementDirectoryPage(document, expected('members', request));

test('01 paths always expose deterministic opt-in20 queries, pinned Previous0 and MAXSAFE cursor', () => {
  assert.equal(MANAGEMENT_DIRECTORY_PAGE_SIZE, 20);
  assert.equal(managementDirectoryPath('/v1/workspaces/tenant-a/members'), '/v1/workspaces/tenant-a/members?page_size=20&after=0');
  assert.equal(managementDirectoryPath('/v1/sessions/session_a/roles', { after: '0', version: PIN }), '/v1/sessions/session_a/roles?page_size=20&after=0&directory_version=' + PIN);
  assert.equal(managementDirectoryPath('/v1/sessions/session_a/roles', { after: '9007199254740991', version: PIN, pageSize: 20 }), '/v1/sessions/session_a/roles?page_size=20&after=9007199254740991&directory_version=' + PIN);
});

test('02 path helper refuses generic URLs, hidden queries, bad scopes and nonfixed request options', () => {
  for (const base of ['/v1/workspaces/a/members?secret=x', '/v1/workspaces/a/members#x', '//host/v1/workspaces/a/members', 'https://host/v1/sessions/a/roles',
    '/v1/workspaces/a/roles', '/v1/sessions/a/members', '/v1/workspaces/a/members/', '/v1/workspaces/a/members\n', '/v1/workspaces/%61/members', '/v1/workspaces/t%2Fnew/members',
    '/v1/workspaces/../members', '/v1/workspaces/é/members', '/v1/workspaces/' + 'x'.repeat(129) + '/members']) assert.throws(() => managementDirectoryPath(base));
  for (const options of [{ after: 0 }, { after: '01' }, { after: '1' }, { after: '1', version: '' }, { version: undefined }, { version: PIN.toUpperCase() },
    { pageSize: 1 }, { pageSize: '20' }, { pageSize: 21 }, { page_size: 20 }, { after: '0', arbitrary: 'x' }, null]) assert.throws(() => managementDirectoryPath('/v1/workspaces/a/members', options));
});

test('03 member projection is public-only detached frozen data with literal safe Unicode display text', () => {
  const raw = page('members', { count: 2 }); raw.members[0].display_name = '<img onerror=x>\n\u0000粤語😀';
  raw.members[0].password = 'do not retain'; raw.members[1].status = 'removed';
  const parsed = parse(raw);
  assert.equal(parsed.rows[0].display_name, raw.members[0].display_name); assert.equal(parsed.rows[1].status, 'removed');
  assert.deepEqual(Object.keys(parsed.rows[0]).sort(), ['display_name', 'role', 'status', 'user_id', 'version']);
  raw.members[0].display_name = 'changed'; raw.directory_page.row_cursors[0] = '999';
  assert.match(parsed.rows[0].display_name, /<img onerror=x>/u); assert.equal(parsed.page.row_cursors[0], '3');
  for (const value of [parsed, parsed.rows, parsed.rows[0], parsed.page, parsed.page.row_cursors]) assert.ok(Object.isFrozen(value));
});

test('04 roles retain three independently versioned tuples for one user and integer GET revocation', () => {
  const raw = page('roles', { count: 3 });
  raw.roles = ['viewer', 'collector', 'controller'].map((name, index) => ({ user_id: 'same-user', role: name, revoked: index % 2, version: Number.MAX_SAFE_INTEGER - index, private_field: 'discard' }));
  const parsed = parseManagementDirectoryPage(raw, expected('roles'));
  assert.deepEqual(parsed.rows.map(row => row.role), ['viewer', 'collector', 'controller']);
  assert.equal(parsed.rows[1].revoked, 1); assert.equal(typeof parsed.rows[1].revoked, 'number');
  assert.equal(Object.hasOwn(parsed.rows[0], 'private_field'), false);
});

test('05 exact metadata and typed arrays are mandatory with no missing-metadata legacy fallback', () => {
  const raw = page(); assert.throws(() => parse({ members: raw.members }));
  for (const key of Object.keys(raw.directory_page)) { const changed = clone(raw); delete changed.directory_page[key]; assert.throws(() => parse(changed), key); }
  for (const mutate of [v => { v.directory_page.extra = true; }, v => { v.directory_page = []; }, v => { v.members = {}; }, v => { v.directory_page.row_cursors = {}; },
    v => { v.directory_page.page_size = '20'; }, v => { v.directory_page.page_size = 19; }, v => { delete v.members; }]) {
    const changed = clone(raw); mutate(changed); assert.throws(() => parse(changed));
  }
});

test('06 actual selected kind tenant session and required expected scopes must all match', () => {
  for (const patch of [{ kind: 'roles' }, { tenant_id: 'other-tenant' }, { session_id: 'session-a' }]) {
    const changed = page(); Object.assign(changed.directory_page, patch); assert.throws(() => parse(changed));
  }
  const roles = page('roles'); roles.directory_page.session_id = 'other-session'; assert.throws(() => parseManagementDirectoryPage(roles, expected('roles')));
  for (const patch of [{ kind: 'unknown' }, { tenantId: '' }, { tenantId: 'a/b' }, { tenantId: '组织' }, { tenantId: 'x'.repeat(129) }, { sessionId: undefined }, { extra: true }]) {
    assert.throws(() => parseManagementDirectoryPage(page(), { ...expected(), ...patch }));
  }
  assert.throws(() => parseManagementDirectoryPage(page('roles'), expected('roles', { sessionId: null })));
});

test('07 navigation pins must match while explicit first unpinned Load may accept a new valid pin', () => {
  assert.equal(parse(page('members', { version: PIN2 })).page.version, PIN2);
  assert.throws(() => parse(page('members', { version: PIN2 }), { version: PIN }));
  for (const version of ['', 'a'.repeat(63), 'a'.repeat(65), PIN + '\n', PIN.toUpperCase(), 'g'.repeat(64), 1, null]) {
    const raw = page(); raw.directory_page.version = version; assert.throws(() => parse(raw));
  }
  assert.equal(parse(page(), { version: PIN }).page.version, PIN);
});

test('08 request and echoed after reject coercion, noncanonical decimals and values beyond MAXSAFE', () => {
  for (const after of [0, 1, '', '00', '01', '-0', '-1', '+1', '1.0', '1e2', ' 1', '1\n', '１', '9007199254740992']) {
    assert.throws(() => parse(page(), { after, version: PIN }));
    const raw = page(); raw.directory_page.after = after; assert.throws(() => parse(raw));
  }
  assert.throws(() => parse(page('members', { after: '5' }), { after: '5' }));
  assert.equal(parse(page('members', { count: 0, after: '9007199254740991' }), { after: '9007199254740991', version: PIN }).page.after, '9007199254740991');
});

test('09 aligned row cursors strictly increase after anchor, allow gaps and preserve MAXSAFE exactly', () => {
  const raw = page('members', { count: 2, after: '7' }); raw.directory_page.row_cursors = ['11', '9007199254740991'];
  assert.deepEqual(parse(raw, { after: '7', version: PIN }).page.row_cursors, ['11', '9007199254740991']);
  for (const cursors of [['7', '8'], ['8', '8'], ['10', '9'], ['0', '9'], ['8'], ['8', '9', '10'], ['8', '09'], ['8', '9007199254740992'], ['8', 9]]) {
    const changed = clone(raw); changed.directory_page.row_cursors = cursors; assert.throws(() => parse(changed, { after: '7', version: PIN }));
  }
  const sparse = clone(raw); delete sparse.directory_page.row_cursors[1]; assert.throws(() => parse(sparse, { after: '7', version: PIN }));
});

test('10 next requires full nonempty page last cursor and previous iff after positive even on empty tails', () => {
  for (const patch of [{ next: '59' }, { next: '61' }, { next: '0' }, { next: 60 }, { previous: '0' }]) {
    const raw = page(); Object.assign(raw.directory_page, patch); assert.throws(() => parse(raw));
  }
  assert.throws(() => parse(page('members', { count: 19, next: '57' })));
  assert.throws(() => parse(page('members', { count: 0, next: '1' })));
  for (const previous of [null, '5', '6', '-1', '00', 0]) assert.throws(() => parse(page('members', { after: '5', previous }), { after: '5', version: PIN }));
  const empty = parse(page('members', { count: 0 })); assert.equal(empty.page.next, null); assert.equal(empty.page.previous, null);
  const tail = parse(page('members', { count: 0, after: '60', previous: '0' }), { after: '60', version: PIN }); assert.equal(tail.page.previous, '0');
});

test('11 all member rows validate before return: bounded count, required names, safe IDs, versions and duplicate users', () => {
  for (const patch of [{ user_id: '' }, { user_id: 'a/b' }, { user_id: 'x'.repeat(129) }, { role: 'removed' }, { role: 'owner' }, { status: true },
    { version: 0 }, { version: '1' }, { version: Number.MAX_SAFE_INTEGER + 1 }, { display_name: null }, { display_name: '\uD800' }, { display_name: '😀'.repeat(1001) }]) {
    const raw = page(); Object.assign(raw.members[19], patch); assert.throws(() => parse(raw));
  }
  const missing = page(); delete missing.members[19].display_name; assert.throws(() => parse(missing));
  const duplicate = page(); duplicate.members[19].user_id = duplicate.members[0].user_id; assert.throws(() => parse(duplicate));
  const sparse = page(); delete sparse.members[19]; assert.throws(() => parse(sparse));
  assert.throws(() => parse(page('members', { count: 21 })));
  const largeName = page('members', { count: 1 }); largeName.members[0].display_name = '😀'.repeat(1000); assert.equal(parse(largeName).rows[0].display_name, largeName.members[0].display_name);
});

test('12 role GET rejects Boolean revoked, invalid versions, malformed last row and duplicate compound tuples', () => {
  for (const patch of [{ revoked: true }, { revoked: false }, { revoked: '0' }, { revoked: 2 }, { revoked: null }, { role: 'owner' }, { version: 0 }, { user_id: 'a|b' }]) {
    const raw = page('roles'); Object.assign(raw.roles[19], patch); assert.throws(() => parseManagementDirectoryPage(raw, expected('roles')));
  }
  const duplicate = page('roles'); duplicate.roles[19] = clone(duplicate.roles[0]); assert.throws(() => parseManagementDirectoryPage(duplicate, expected('roles')));
  const sparse = page('roles'); delete sparse.roles[19]; assert.throws(() => parseManagementDirectoryPage(sparse, expected('roles')));
  assert.throws(() => parseManagementDirectoryPage(page('roles', { count: 21 }), expected('roles')));
});
