/** Read-only history-page-v1 projection. Cursors are DB row IDs, never segment IDs or edit versions. */
export const HISTORY_PAGE_SIZE = 20;
const MAX_VERSION = 2147483647;
const pageKeys = ['version', 'page_size', 'machine_after', 'human_after', 'machine_next', 'human_next', 'machine_previous', 'human_previous'];
const requestKeys = ['page_size', 'machine_after', 'human_after', 'history_version'];
const record = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const integer = (value, min = 0, max = Number.MAX_SAFE_INTEGER) => Number.isSafeInteger(value) && value >= min && value <= max;
const pin = value => typeof value === 'string' && value.length === 64 && !/[^a-f0-9]/.test(value);
const cursor = value => typeof value === 'string' && value.length > 0 && value.length <= 16 && !/[^0-9]/.test(value) && integer(Number(value)) && String(Number(value)) === value;
const fail = () => { throw new Error('片段历史响应无效，请保留草稿并主动重新加载。'); };
const exact = (value, keys) => record(value) && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
const text = (value, max, nullable = false) => (nullable && value === null) || (typeof value === 'string' && Array.from(value).length <= max &&
  !/[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/u.test(value) && !/[\p{Cc}]/u.test(value.replace(/[\t\r\n]/g, '')));
const sameRow = (a, b) => a === b || (record(a) && record(b) && Object.keys(a).length === Object.keys(b).length && Object.keys(a).every(key => Object.hasOwn(b, key) && a[key] === b[key]));

/** Fixed allowlist: initial requests omit a pin only at 0/0; all navigation is pinned. */
export function historyRequest(value = {}) {
  if (!record(value) || Object.keys(value).some(key => !requestKeys.includes(key))) fail();
  const result = { page_size: Object.hasOwn(value, 'page_size') ? value.page_size : HISTORY_PAGE_SIZE, machine_after: Object.hasOwn(value, 'machine_after') ? value.machine_after : '0', human_after: Object.hasOwn(value, 'human_after') ? value.human_after : '0' };
  if (result.page_size !== HISTORY_PAGE_SIZE || !cursor(result.machine_after) || !cursor(result.human_after)) fail();
  if (Object.hasOwn(value, 'history_version')) { if (!pin(value.history_version)) fail(); result.history_version = value.history_version; }
  if (!result.history_version && (result.machine_after !== '0' || result.human_after !== '0')) fail();
  return Object.freeze(result);
}
export function historyQuery(value = {}) {
  const request = historyRequest(value);
  return '?page_size=20&machine_after=' + request.machine_after + '&human_after=' + request.human_after +
    (request.history_version ? '&history_version=' + request.history_version : '');
}
function scoped(row, sid, seg, required) {
  if (!record(row) || (required || Object.hasOwn(row, 'session_id')) && row.session_id !== sid ||
      (required || Object.hasOwn(row, 'segment_id')) && row.segment_id !== seg) fail();
}
function machineRow(row, sid, seg, current, paged) {
  scoped(row, sid, seg, paged && !current);
  if (current) {
    if ((row.id !== undefined && row.id !== seg) || (row.segment_id !== undefined && row.segment_id !== seg) ||
        row.id !== seg && row.segment_id !== seg || paged && row.session_id !== sid) fail();
  } else if (paged && !integer(row.id, 1)) fail();
  if (!text(row.source_text, 20000) || !text(row.translated_text, 20000, true) ||
      !integer(row.revision, paged ? 1 : 0) || !integer(row.source_revision, paged ? 1 : 0) || paged && row.source_revision > row.revision) fail();
}
function humanRow(row, sid, seg, paged) {
  scoped(row, sid, seg, paged);
  if (!integer(row.edit_version, 1, MAX_VERSION) || !text(row.source_text, 20000, true) || !text(row.translated_text, 20000, true) ||
      row.source_text === null && row.translated_text === null || !text(row.author_id, 1000) || !text(row.reason ?? null, 1000, true)) fail();
  if (paged && (!integer(row.id, 1) || !integer(row.machine_revision) || !integer(row.source_revision) || !text(row.created_at, 1000))) fail();
}
function rows(value, limit, validate) {
  if (!Array.isArray(value) || value.length > limit) fail();
  const result = [];
  for (let index = 0; index < value.length; index++) {
    if (!Object.hasOwn(value, index)) fail();
    validate(value[index], index); result.push(Object.freeze({ ...value[index] }));
  }
  return Object.freeze(result);
}
function pageRows(value, after, validate, human, latestVersion) {
  let lastId = Number(after), lastVersion = null;
  return rows(value, HISTORY_PAGE_SIZE, row => {
    validate(row);
    if (!integer(row.id, 1) || row.id <= lastId) fail();
    lastId = row.id;
    if (human) {
      if (row.edit_version > latestVersion || lastVersion !== null && row.edit_version !== lastVersion + 1 ||
          lastVersion === null && after === '0' && row.edit_version !== 1) fail();
      lastVersion = row.edit_version;
    }
  });
}
function pageCursors(page, kind, values) {
  const after = page[kind + '_after'], next = page[kind + '_next'], previous = page[kind + '_previous'];
  if (next !== null && (!cursor(next) || values.length !== HISTORY_PAGE_SIZE || next !== String(values.at(-1)?.id) || Number(next) <= Number(after))) fail();
  if (after === '0' ? previous !== null : !cursor(previous) || Number(previous) >= Number(after)) fail();
}

/** Validate the whole response before publishing any row or baseline. Legacy is initial-only and bounded. */
export function validateHistory(value, sid, seg, requested = {}) {
  const request = historyRequest(requested);
  if (!record(value) || value.session_id !== sid || value.segment_id !== seg || !integer(value.edit_version, 0, MAX_VERSION)) fail();
  const paged = Object.hasOwn(value, 'history_page');
  machineRow(value.machine, sid, seg, true, paged);
  if (!paged) {
    if (request.history_version || request.machine_after !== '0' || request.human_after !== '0' || Object.hasOwn(value, 'latest_human_edit')) fail();
    const history = rows(value.history, 200, row => machineRow(row, sid, seg, false, false));
    const edits = rows(value.human_edits, 200, (row, index) => { humanRow(row, sid, seg, false); if (row.edit_version !== index + 1) fail(); });
    if (edits.length !== value.edit_version) fail();
    return Object.freeze({ session_id: sid, segment_id: seg, machine: Object.freeze({ ...value.machine }), history, human_edits: edits, edit_version: value.edit_version });
  }
  const page = value.history_page;
  if (!exact(page, pageKeys) || !pin(page.version) || page.page_size !== request.page_size || page.machine_after !== request.machine_after ||
      page.human_after !== request.human_after || request.history_version && page.version !== request.history_version || !Object.hasOwn(value, 'latest_human_edit')) fail();
  const latest = value.latest_human_edit;
  if (value.edit_version === 0 ? latest !== null : !record(latest)) fail();
  if (latest !== null) { humanRow(latest, sid, seg, true); if (latest.edit_version !== value.edit_version || Number(request.human_after) > latest.id) fail(); }
  const history = pageRows(value.history, request.machine_after, row => machineRow(row, sid, seg, false, true), false);
  const edits = pageRows(value.human_edits, request.human_after, row => humanRow(row, sid, seg, true), true, value.edit_version);
  pageCursors(page, 'machine', history); pageCursors(page, 'human', edits);
  for (const row of edits) {
    if (row.id > latest.id || (row.id === latest.id || row.edit_version === value.edit_version) && !sameRow(row, latest)) fail();
  }
  if (page.human_next !== null && (!latest || edits.at(-1).edit_version >= value.edit_version) ||
      page.human_next === null && edits.length && !sameRow(edits.at(-1), latest) ||
      !edits.length && latest && Number(request.human_after) < latest.id || !latest && (edits.length || request.human_after !== '0')) fail();
  return Object.freeze({ session_id: sid, segment_id: seg, machine: Object.freeze({ ...value.machine }), history, human_edits: edits,
    edit_version: value.edit_version, latest_human_edit: latest === null ? null : Object.freeze({ ...latest }), history_page: Object.freeze({ ...page }) });
}
export function historyBaseline(history) {
  const latest = history.history_page ? history.latest_human_edit : history.human_edits.at(-1);
  return Object.freeze({ edit_version: history.edit_version, source_text: latest?.source_text ?? history.machine.source_text ?? '',
    translated_text: latest?.translated_text ?? history.machine.translated_text ?? '' });
}
/** A matching pin must not smuggle in a changed current machine or latest human baseline. */
export function sameHistoryBaseline(before, after) {
  return before?.history_page?.version === after?.history_page?.version && before?.edit_version === after?.edit_version &&
    sameRow(before?.machine, after?.machine) && sameRow(before?.latest_human_edit, after?.latest_human_edit);
}
