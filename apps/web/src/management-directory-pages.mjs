/** Pure, fail-closed projection for the opt-in management directory wire. No I/O or legacy fallback. */
export const MANAGEMENT_DIRECTORY_PAGE_SIZE = 20;
const pageKeys = ['kind', 'tenant_id', 'session_id', 'version', 'page_size', 'after', 'next', 'previous', 'row_cursors'];
const optionKeys = ['after', 'version', 'pageSize'];
const record = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const exact = (value, keys) => record(value) && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
const id = value => typeof value === 'string' && value.length >= 1 && value.length <= 128 && !/[^A-Za-z0-9_-]/u.test(value);
const pin = value => typeof value === 'string' && value.length === 64 && !/[^a-f0-9]/u.test(value);
const cursor = value => typeof value === 'string' && value.length >= 1 && value.length <= 16 &&
  !/[^0-9]/u.test(value) && Number.isSafeInteger(Number(value)) && Number(value) >= 0 && String(Number(value)) === value;
const versionNumber = value => Number.isSafeInteger(value) && value > 0;
const fail = () => { throw new Error('目录页响应无效。请保留填写内容并点击加载；未自动重试。'); };

function requestOptions(value) {
  if (!record(value) || Object.keys(value).some(key => !optionKeys.includes(key))) fail();
  const after = Object.hasOwn(value, 'after') ? value.after : '0';
  const version = Object.hasOwn(value, 'version') ? value.version : null;
  const pageSize = Object.hasOwn(value, 'pageSize') ? value.pageSize : MANAGEMENT_DIRECTORY_PAGE_SIZE;
  if (pageSize !== MANAGEMENT_DIRECTORY_PAGE_SIZE || !cursor(after) || version !== null && !pin(version) || after !== '0' && version === null) fail();
  return { after, version, pageSize };
}

/** Only the two observed same-origin directory endpoints; never hides or merges existing queries. */
export function managementDirectoryPath(base, options = {}) {
  if (typeof base !== 'string') fail();
  const match = /^\/v1\/(workspaces|sessions)\/([^/?#]+)\/(members|roles)$/u.exec(base);
  if (!match || match[0] !== base || (match[1] === 'workspaces' ? match[3] !== 'members' : match[3] !== 'roles')) fail();
  let scopeId;
  try { scopeId = decodeURIComponent(match[2]); } catch { fail(); }
  if (!id(scopeId) || scopeId === '.' || scopeId === '..' || encodeURIComponent(scopeId) !== match[2]) fail();
  const { after, version } = requestOptions(options);
  return base + '?page_size=20&after=' + after + (version === null ? '' : '&directory_version=' + version);
}

function displayName(value) {
  if (typeof value !== 'string' || value.length > 2000 || /[\p{Cs}]/u.test(value)) return false;
  let count = 0;
  for (const _character of value) if (++count > 1000) return false;
  return true;
}

function publicRow(value, kind) {
  if (!record(value) || !id(value.user_id) || !versionNumber(value.version)) fail();
  if (kind === 'members') {
    if (!['member', 'org_admin'].includes(value.role) || !['active', 'removed'].includes(value.status) || !displayName(value.display_name)) fail();
    return Object.freeze({ user_id: value.user_id, role: value.role, status: value.status, version: value.version, display_name: value.display_name });
  }
  if (!['viewer', 'collector', 'controller'].includes(value.role) || ![0, 1].includes(value.revoked)) fail();
  return Object.freeze({ user_id: value.user_id, role: value.role, revoked: value.revoked, version: value.version });
}

/**
 * parseManagementDirectoryPage(document, {kind, tenantId, sessionId, after='0', version=null, pageSize=20})
 * Returns a detached, frozen {rows, page}; validates every row and exact metadata before publication.
 * The directory SHA pin is neither row CAS nor an authorization credential.
 */
export function parseManagementDirectoryPage(document, expected) {
  if (!record(expected) || Object.keys(expected).some(key => !['kind', 'tenantId', 'sessionId', ...optionKeys].includes(key))) fail();
  const { kind, tenantId, sessionId } = expected;
  if (!['members', 'roles'].includes(kind) || !id(tenantId) || (kind === 'members' ? sessionId !== null : !id(sessionId))) fail();
  const requested = requestOptions(Object.fromEntries(optionKeys.filter(key => Object.hasOwn(expected, key)).map(key => [key, expected[key]])));
  if (!record(document)) fail();
  const page = document.directory_page, values = document[kind];
  if (!exact(page, pageKeys) || page.kind !== kind || page.tenant_id !== tenantId || page.session_id !== sessionId ||
      !pin(page.version) || requested.version !== null && page.version !== requested.version ||
      page.page_size !== requested.pageSize || page.after !== requested.after ||
      !Array.isArray(values) || values.length > requested.pageSize || !Array.isArray(page.row_cursors) || page.row_cursors.length !== values.length) fail();
  if (page.after === '0' ? page.previous !== null : !cursor(page.previous) || Number(page.previous) >= Number(page.after)) fail();
  const rows = [], rowCursors = [], seen = new Set();
  let last = Number(page.after);
  for (let index = 0; index < values.length; index++) {
    if (!Object.hasOwn(values, index) || !Object.hasOwn(page.row_cursors, index)) fail();
    const rowCursor = page.row_cursors[index];
    if (!cursor(rowCursor) || Number(rowCursor) <= last) fail();
    last = Number(rowCursor);
    const row = publicRow(values[index], kind);
    const key = kind === 'members' ? row.user_id : JSON.stringify([row.user_id, row.role]);
    if (seen.has(key)) fail();
    seen.add(key); rows.push(row); rowCursors.push(rowCursor);
  }
  if (page.next !== null && (!cursor(page.next) || rows.length !== requested.pageSize || page.next !== rowCursors.at(-1))) fail();
  return Object.freeze({ rows: Object.freeze(rows), page: Object.freeze({ kind, tenant_id: tenantId, session_id: sessionId,
    version: page.version, page_size: requested.pageSize, after: requested.after, next: page.next, previous: page.previous,
    row_cursors: Object.freeze(rowCursors) }) });
}
