import { managementScope } from './management-client.mjs';
import { historyRequest, historyQuery, validateHistory, historyBaseline, sameHistoryBaseline } from './history-page.mjs';

const TEXT_LIMIT = 20000;
const REASON_LIMIT = 1000;
const PAGE_SIZE = 50;
const MAX_OFFSET = 1000000;
const SLOTS = ['transcript-history', 'transcript-save', 'transcript-search', 'transcript-export'];
const text = value => typeof value === 'string' ? value : '';
const idOf = row => typeof (row?.segment_id ?? row?.id) === 'string' || typeof (row?.segment_id ?? row?.id) === 'number'
  ? String(row.segment_id ?? row.id) : '';
const chars = value => Array.from(value).length;
function validUnicode(value) { return !/[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/u.test(value); }
function boundedText(value, limit, label) {
  if (typeof value !== 'string' || !validUnicode(value) || chars(value) > limit ||
      /[\p{Cc}]/u.test(value.replace(/[\t\r\n]/g, '')) || !/[^\p{C}\p{Z}\s]/u.test(value)) {
    throw new Error(label + '须为非空 Unicode 文本，最多 ' + limit + ' 字，且不得含无效字符。');
  }
  return value;
}
/** HumanEdit is a partial override: never resubmit an untouched machine field. */
export function editPatch(baseline, draft) {
  const version = baseline?.edit_version;
  if (!Number.isInteger(version) || version < 0 || version > 2147483646) throw new Error('请先重新加载片段，获取可提交的人工修订版本。');
  const patch = { expected_edit_version: version };
  for (const [field, label] of [['source_text', '人工粤语原文'], ['translated_text', '人工简体中文译文']]) {
    const next = draft?.[field];
    if (next !== baseline[field]) patch[field] = boundedText(next, TEXT_LIMIT, label);
  }
  if (!Object.hasOwn(patch, 'source_text') && !Object.hasOwn(patch, 'translated_text')) throw new Error('请至少修改原文或译文；不会重复提交未改动的内容。');
  if (draft?.reason !== undefined && draft.reason !== '') patch.reason = boundedText(draft.reason, REASON_LIMIT, '修订原因');
  return patch;
}
/** Accept only a scoped session base and the documented export enum values. */
export function exportPath(sessionBase, format = 'txt', edition = 'machine') {
  const encodedId = typeof sessionBase === 'string' && sessionBase.startsWith('/v1/sessions/') ? sessionBase.slice('/v1/sessions/'.length) : '';
  let decodedId;
  try { decodedId = decodeURIComponent(encodedId); } catch { decodedId = ''; }
  if (!/^(?:[A-Za-z0-9!~*'()._-]|%[0-9A-Fa-f]{2})+$/.test(encodedId) || !decodedId || ['.', '..'].includes(decodedId)) throw new Error('导出必须使用当前会话路径。');
  if (!['txt', 'json', 'srt', 'vtt'].includes(format) || !['machine', 'reviewed'].includes(edition)) throw new Error('请选择有效的导出格式和版本。');
  return sessionBase + '/transcript/export?format=' + format + '&edition=' + edition;
}
function stamp(value) {
  const seconds = Math.floor(Math.max(0, Number(value) || 0) / 1000);
  return String(Math.floor(seconds / 3600)).padStart(2, '0') + ':' + String(Math.floor(seconds / 60) % 60).padStart(2, '0') + ':' + String(seconds % 60).padStart(2, '0');
}
/** A search page replaces, rather than silently mixes with, the session choices. */
export function selectChoices(sessionSegments = [], searchResults = null) {
  const rows = searchResults === null ? sessionSegments : Array.isArray(searchResults) ? searchResults : searchResults?.segments;
  const seen = new Set(), choices = [];
  for (const row of Array.isArray(rows) ? rows : []) {
    const id = idOf(row);
    if (!id || seen.has(id)) continue;
    seen.add(id);
    const preview = Array.from(text(row.reviewed_source_text ?? row.effective_source_text ?? row.source_text).replace(/\s+/gu, ' ')).slice(0, 72).join('');
    choices.push({ id, label: stamp(row.start_ms) + ' · ' + id + (preview ? ' · ' + preview : '') });
  }
  return choices;
}
function downloadFilename(disposition, sessionId, edition, format) {
  let candidate = '';
  const extended = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(text(disposition));
  if (extended) { try { candidate = decodeURIComponent(extended[1].trim()); } catch { /* Use the plain header or a safe fallback. */ } }
  if (!candidate) candidate = /filename\s*=\s*"([^"]*)"/i.exec(text(disposition))?.[1] ?? /filename\s*=\s*([^;]+)/i.exec(text(disposition))?.[1]?.trim() ?? '';
  const safe = value => Array.from(value.replace(/[\p{C}/\\:*?"<>|]/gu, '_').replace(/^[.\s]+|[.\s]+$/gu, '')).slice(0, 160).join('');
  candidate = safe(candidate);
  return candidate && candidate.toLowerCase().endsWith('.' + format) ? candidate : safe('transcript-' + sessionId + '-' + edition) + '.' + format;
}
function copyContext(context = {}) {
  return { ...context, user: context.user ? { ...context.user } : null, tenant: context.tenant ? { ...context.tenant } : null,
    session: context.session ? { ...context.session, permissions: { ...context.session.permissions },
      segments: Array.isArray(context.session.segments) ? context.session.segments.map(row => ({ ...row })) : [] } : null };
}

/** Owner-only, memory-only transcript tools. The shared client owns account/workspace/session cancellation. */
export function mountTranscriptManager({ root, client, onSessionChanged = () => {}, onError = () => {}, onDownload = () => {} }) {
  const document = root?.ownerDocument;
  if (!document?.createElement || typeof client?.run !== 'function' || typeof client?.isOwner !== 'function' || typeof client?.sessionPath !== 'function') throw new TypeError('字幕管理需要根节点和范围受限的管理客户端。');
  let context = null, scope = '', destroyed = false, generation = 0, selectedId = '';
  let history = null, baseline = null, conflict = false, historyConflict = false, pageInvalidated = false, historySequence = 0, draftRevision = 0, choiceSignature = '';
  let searchPage = null, searchSequence = 0, exportSequence = 0, saveSequence = 0;
  let loadingHistory = false, saving = false, searching = false, exporting = false;
  const listeners = [];
  const element = (tag, className, value) => { const node = document.createElement(tag); if (className) node.className = className; if (value !== undefined) node.textContent = value; return node; };
  const listen = (node, event, handler) => { node.addEventListener(event, handler); listeners.push(() => node.removeEventListener(event, handler)); };
  const button = (id, label, type = 'button') => { const node = element('button', 'management-button', label); node.id = id; node.type = type; return node; };
  const input = (tag, id) => { const node = element(tag, 'management-input'); node.id = id; return node; };
  const field = (label, node) => { const wrap = element('div', 'management-field'), name = element('label', '', label); name.htmlFor = node.id; wrap.append(name, node); return wrap; };
  const addOptions = (node, rows) => { for (const [value, label] of rows) { const option = element('option', '', label); option.value = value; node.append(option); } };
  root.id = 'transcript-manager'; root.classList.add('management-panel'); root.hidden = true;
  root.setAttribute('aria-labelledby', 'transcript-manager-heading');
  const heading = element('h2', 'management-heading', '字幕检索、人工修订与导出'); heading.id = 'transcript-manager-heading';
  const note = element('p', 'management-note', '仅会话所有者可管理。机器记录与人工修订分别保留；检索按输入文字逐字匹配。');
  const status = element('p', 'management-status'); status.id = 'transcript-manager-status'; status.setAttribute('role', 'status'); status.setAttribute('aria-live', 'polite'); status.setAttribute('aria-atomic', 'true');
  const captureNote = element('p', 'management-note'); captureNote.id = 'transcript-capture-note';
  const searchForm = element('form', 'management-row'); searchForm.setAttribute('aria-label', '逐字检索字幕');
  const query = input('input', 'transcript-search-query'); query.type = 'search'; query.maxLength = 1000; query.setAttribute('aria-describedby', 'transcript-search-help');
  const searchHelp = element('p', 'management-note', '输入 1–500 字；每页最多 50 个片段。% 和 _ 也按文字匹配，不是通配符。'); searchHelp.id = 'transcript-search-help';
  const searchButton = button('transcript-search-submit', '检索字幕', 'submit'), clearSearch = button('transcript-search-clear', '显示本会话片段');
  searchForm.append(field('逐字检索', query), searchButton, clearSearch);
  const pageRow = element('div', 'management-row'), previous = button('transcript-search-previous', '上一页'), next = button('transcript-search-next', '下一页');
  const pageLabel = element('p', 'management-note'); pageLabel.id = 'transcript-search-page'; pageRow.append(previous, pageLabel, next);
  const segmentSelect = input('select', 'transcript-segment');
  const reload = button('transcript-reload', '加载片段历史（放弃草稿）'), reloadRow = element('div', 'management-row'); reloadRow.append(field('选择字幕片段', segmentSelect), reload);
  const conflictBox = element('div', 'management-conflict'); conflictBox.hidden = true;
  const conflictText = element('p', '', '此片段已有新的人工修订，草稿已保留。不会自动重试或覆盖；请先复制需要保留的草稿，再主动重新加载并核对。');
  const conflictReload = button('transcript-conflict-reload', '放弃当前草稿并重新加载'); conflictBox.append(conflictText, conflictReload);
  const machineSection = element('section', 'management-history'), machineHeading = element('h3', '', '机器当前结果（只读）');
  const machineSource = input('textarea', 'transcript-machine-source'), machineTranslation = input('textarea', 'transcript-machine-translation');
  machineSource.readOnly = true; machineTranslation.readOnly = true; machineSource.rows = 3; machineTranslation.rows = 3;
  const machineVersion = element('p', 'management-note'), machineFields = element('div', 'management-grid');
  machineFields.append(field('机器粤语原文', machineSource), field('机器简体中文译文', machineTranslation)); machineSection.append(machineHeading, machineVersion, machineFields);
  const editForm = element('form', 'management-history'); editForm.setAttribute('aria-label', '保存人工修订');
  const editHeading = element('h3', '', '人工修订（独立于机器结果）'), editVersion = element('p', 'management-note'); editVersion.id = 'transcript-edit-version';
  const source = input('textarea', 'transcript-edit-source'), translation = input('textarea', 'transcript-edit-translation'), reason = input('textarea', 'transcript-edit-reason');
  source.rows = 4; translation.rows = 4; reason.rows = 2;
  source.maxLength = TEXT_LIMIT * 2; translation.maxLength = TEXT_LIMIT * 2; reason.maxLength = REASON_LIMIT * 2;
  const editHelp = element('p', 'management-note', '原文和译文每项最多 20,000 字，原因最多 1,000 字；提交的改动不能为空。仅保存改动字段。'); editHelp.id = 'transcript-edit-help';
  for (const node of [source, translation, reason]) node.setAttribute('aria-describedby', 'transcript-edit-version transcript-edit-help transcript-capture-note');
  const editFields = element('div', 'management-grid'); editFields.append(field('人工粤语原文', source), field('人工简体中文译文', translation));
  const saveButton = button('transcript-save', '保存人工修订', 'submit');
  editForm.append(editHeading, editVersion, editFields, field('修订原因（可选）', reason), editHelp, saveButton);
  const historySection = element('section', 'management-history'), machineList = element('ol', 'management-list'), humanList = element('ol', 'management-list');
  machineList.id = 'transcript-machine-history'; humanList.id = 'transcript-human-history';
  machineList.setAttribute('aria-label', '机器历史版本'); humanList.setAttribute('aria-label', '人工修订历史');
  const historyPageInfo = element('p', 'management-note'); historyPageInfo.id = 'transcript-history-page'; historyPageInfo.setAttribute('aria-live', 'polite');
  const machinePrevious = button('transcript-history-machine-previous', '机器历史上一页'), machineNext = button('transcript-history-machine-next', '机器历史下一页');
  const humanPrevious = button('transcript-history-human-previous', '人工修订上一页'), humanNext = button('transcript-history-human-next', '人工修订下一页');
  const machinePaging = element('div', 'management-row'), humanPaging = element('div', 'management-row');
  machinePaging.append(machinePrevious, machineNext); humanPaging.append(humanPrevious, humanNext);
  historySection.append(historyPageInfo, element('h3', '', '机器历史（只读）'), machineList, machinePaging, element('h3', '', '人工修订历史（只读）'), humanList, humanPaging);
  const exportSection = element('section', 'management-history'), exportRow = element('div', 'management-row');
  const format = input('select', 'transcript-export-format'), edition = input('select', 'transcript-export-edition');
  addOptions(format, [['txt', 'TXT 文本'], ['json', 'JSON 结构化数据'], ['srt', 'SRT 字幕'], ['vtt', 'WebVTT 字幕']]);
  addOptions(edition, [['machine', '机器版（原始结果）'], ['reviewed', '审校版（含人工修订）']]); format.value = 'txt'; edition.value = 'machine';
  const exportButton = button('transcript-export', '准备导出'); exportRow.append(field('导出格式', format), field('导出版本', edition), exportButton);
  exportSection.append(element('h3', '', '导出当前会话'), element('p', 'management-note', '审校版使用已保存的人工修订；尚未保存的草稿不包含在导出中。'), exportRow);
  root.replaceChildren(heading, note, status, captureNote, searchForm, searchHelp, pageRow, reloadRow, conflictBox, machineSection, editForm, historySection, exportSection);

  const owner = (ctx = context) => Boolean(!destroyed && ctx && !ctx.viewer && ctx.user?.id && ctx.session?.id && client.isOwner(ctx));
  const current = (ticket, ctx = context) => Boolean(owner(ctx) && ticket.scope === scope && managementScope(ctx) === scope);
  const segmentCurrent = (ticket, ctx = context) => current(ticket, ctx) && ticket.generation === generation && ticket.segmentId === selectedId;
  const ticket = () => ({ scope, generation, segmentId: selectedId });
  const cancel = names => { for (const name of names) client.cancel?.(name); };
  const say = (message = '', error = false) => { status.textContent = message; status.classList.toggle('management-error', error); };
  const report = error => { say(error?.message || '字幕管理操作未完成，请稍后重试。', true); onError(error); };
  const draft = () => ({ source_text: source.value, translated_text: translation.value, reason: reason.value });
  const writable = () => owner() && !context.captureBusy && !context.actionBusy && baseline && !loadingHistory && !saving && !conflict && !historyConflict;
  function controls() {
    const allowed = owner(), blocked = !allowed || context?.actionBusy;
    query.disabled = !allowed; searchButton.disabled = blocked || searching; clearSearch.disabled = blocked;
    const paging = !blocked && !searching && searchPage && query.value === searchPage.q;
    previous.disabled = !paging || searchPage.offset === 0;
    next.disabled = !paging || searchPage.segments.length < PAGE_SIZE || searchPage.offset + PAGE_SIZE > MAX_OFFSET;
    segmentSelect.disabled = blocked || !segmentSelect.children.length || !selectChoices(context?.session?.segments, searchPage).length;
    reload.disabled = blocked || !selectedId || loadingHistory || saving || conflict || historyConflict;
    conflictReload.disabled = blocked || !selectedId || loadingHistory || saving;
    for (const node of [source, translation, reason]) {
      node.disabled = blocked || context?.captureBusy || !baseline || loadingHistory || saving;
      node.readOnly = conflict || historyConflict;
    }
    saveButton.disabled = !writable();
    exportButton.disabled = blocked || exporting; format.disabled = blocked || exporting; edition.disabled = blocked || exporting;
    captureNote.textContent = context?.captureBusy ? '采集或收尾中：可查阅、检索及导出，人工写入已禁用。' : '停止采集与收尾后，才可保存人工修订。';
    conflictBox.hidden = !conflict && !historyConflict;
    conflictText.textContent = historyConflict ? '片段历史版本已改变，当前页面、修订基线与草稿已保留供复制。保存与翻页已停止；请先复制草稿，再主动重新加载。' : '此片段已有新的人工修订，草稿已保留。不会自动重试或覆盖；请先复制需要保留的草稿，再主动重新加载并核对。';
    const page = history?.history_page, canPage = !blocked && page && !loadingHistory && !saving && !conflict && !historyConflict && !pageInvalidated;
    machinePaging.hidden = humanPaging.hidden = !page;
    for (const [node, key] of [[machinePrevious, 'machine_previous'], [machineNext, 'machine_next'], [humanPrevious, 'human_previous'], [humanNext, 'human_next']]) node.disabled = !canPage || page[key] === null;
    root.setAttribute('aria-busy', String(loadingHistory || saving || searching || exporting));
  }
  function renderPage() {
    if (!searchPage) pageLabel.textContent = '正在显示本会话片段。';
    else pageLabel.textContent = searchPage.segments.length ? '检索结果第 ' + (searchPage.offset + 1) + '–' + (searchPage.offset + searchPage.segments.length) + ' 条；每页最多 50 条。' : '本页未找到匹配片段。';
  }
  function clearDetail() {
    history = null; baseline = null; conflict = false; historyConflict = false; pageInvalidated = false; draftRevision = 0; historySequence++;
    for (const node of [machineSource, machineTranslation, source, translation, reason]) node.value = '';
    machineVersion.textContent = ''; editVersion.textContent = '尚未加载人工修订版本。'; machineList.replaceChildren(); humanList.replaceChildren();
    conflictBox.hidden = true; historyPageInfo.textContent = '';
  }
  function renderHistory() {
    machineList.replaceChildren(); humanList.replaceChildren();
    const renderRows = (list, rows, human) => {
      for (const row of rows) {
        const item = element('li', 'management-history');
        const meta = human ? '人工版本 ' + row.edit_version + ' · 作者 ' + text(row.author_id) + ' · ' + text(row.created_at)
          : '机器版本 ' + row.revision + ' / 原文版本 ' + row.source_revision + ' · ' + text(row.captured_at);
        item.append(element('p', 'management-note', meta));
        item.append(element('p', '', (human ? '人工原文：' : '机器原文：') + (row.source_text == null ? '未覆盖，沿用机器结果' : text(row.source_text))));
        item.append(element('p', '', (human ? '人工译文：' : '机器译文：') + (row.translated_text == null ? (human ? '未覆盖，沿用机器结果' : '尚无译文') : text(row.translated_text))));
        if (human && row.reason) item.append(element('p', 'management-note', '原因：' + text(row.reason)));
        list.append(item);
      }
      if (!rows.length) list.append(element('li', 'management-note', human ? '尚无人工修订。' : '尚无机器历史记录。'));
    };
    if (history) { renderRows(machineList, history.history, false); renderRows(humanList, history.human_edits, true); }
    const page = history?.history_page;
    historyPageInfo.textContent = page ? '历史版本：' + page.version + '；每页最多 20 条；机器游标：' + page.machine_after + '（本页 ' + history.history.length + ' 条）；人工游标：' + page.human_after + '（本页 ' + history.human_edits.length + ' 条）。' + (pageInvalidated ? ' 已保存新修订，请主动重新加载后翻页。' : '') : history ? '兼容完整历史（最多 200 条），无分页。' : '';
  }
  function renderBaseline() {
    editVersion.textContent = '当前人工修订版本：' + baseline.edit_version + '；保存时使用此实际版本校验。';
  }
  async function loadHistory(pageOptions = {}, navigation = false) {
    if (!owner() || !selectedId || context.actionBusy || saving || loadingHistory || navigation && (conflict || historyConflict || pageInvalidated)) return;
    const requested = historyRequest(pageOptions), before = history;
    const pending = { ...ticket(), history: ++historySequence }, revisionAtStart = draftRevision;
    const allowed = (ctx = context) => segmentCurrent(pending, ctx) && pending.history === historySequence;
    loadingHistory = true; say(navigation ? '正在读取同一历史版本的页面；草稿保持不变…' : '正在读取所选片段的机器历史与人工修订…'); controls();
    let applied = false;
    try {
      await client.run('transcript-history', allowed,
        (request, ctx) => request(client.sessionPath(ctx) + '/segments/' + encodeURIComponent(pending.segmentId) + '/history' + historyQuery(requested)),
        (result, ctx) => {
          if (!allowed(ctx) || revisionAtStart !== draftRevision) return;
          const validated = validateHistory(result, context.session.id, pending.segmentId, requested);
          if (navigation && !sameHistoryBaseline(before, validated)) throw new Error('同一历史版本的修订基线不一致，请保留草稿并主动重新加载。');
          const nextBaseline = historyBaseline(validated);
          // Publish only after whole-response and same-pin baseline validation.
          history = validated; baseline = nextBaseline;
          machineSource.value = text(validated.machine.source_text); machineTranslation.value = text(validated.machine.translated_text);
          machineVersion.textContent = '机器版本：' + validated.machine.revision + ' / 原文版本：' + validated.machine.source_revision;
          if (!navigation) { source.value = baseline.source_text; translation.value = baseline.translated_text; reason.value = ''; }
          conflict = false; historyConflict = false; pageInvalidated = false;
          renderBaseline(); renderHistory(); applied = true; say(navigation ? '历史页面已更新；人工修订草稿与保存基线保持不变。' : '片段已加载；机器结果只读，人工修订单独保存。');
        });
    } catch (error) {
      if (allowed()) {
        if (error?.status === 409 && error?.code === 'history_version_conflict') {
          historyConflict = true; say('片段历史版本已改变：草稿已保留；不会自动重试或重新读取。请复制草稿后主动重新加载。', true); onError(error);
        } else report(error);
      }
    } finally {
      if (allowed()) { loadingHistory = false; if (!applied && !status.classList.contains('management-error')) say('未更新片段内容；请主动重新加载。'); controls(); }
    }
  }
  function chooseSegment(id) {
    generation++; saveSequence++; cancel(['transcript-history', 'transcript-save']); loadingHistory = false; saving = false;
    selectedId = id; segmentSelect.value = id; clearDetail(); controls();
    say(selectedId ? '已选择片段；请点击“加载片段历史”后再查阅或修订。' : '暂无可管理的字幕片段。');
  }
  function renderChoices() {
    const choices = selectChoices(context?.session?.segments, searchPage), signature = JSON.stringify(choices);
    if (signature !== choiceSignature) {
      choiceSignature = signature; segmentSelect.replaceChildren();
      if (!choices.length) addOptions(segmentSelect, [['', '暂无字幕片段']]);
      else addOptions(segmentSelect, choices.map(row => [row.id, row.label]));
    }
    if (!choices.some(row => row.id === selectedId)) chooseSegment(choices[0]?.id ?? '');
    else segmentSelect.value = selectedId;
  }
  async function save() {
    if (!writable()) return;
    const pending = { ...ticket(), save: ++saveSequence, revision: draftRevision };
    let patch;
    try { patch = editPatch(baseline, draft()); } catch (error) { if (segmentCurrent(pending)) report(error); return; }
    saving = true; say('正在保存人工修订；不会改写机器记录…'); controls();
    let applied = false;
    const allowed = ctx => segmentCurrent(pending, ctx) && !ctx.captureBusy && !ctx.actionBusy && pending.save === saveSequence;
    try {
      await client.run('transcript-save', allowed,
        (request, ctx) => request(client.sessionPath(ctx) + '/segments/' + encodeURIComponent(pending.segmentId) + '/edits', { method: 'POST', body: patch }),
        (result, ctx) => {
          if (!allowed(ctx)) return;
          if (result?.session_id !== context.session.id || result?.segment_id !== pending.segmentId || result?.edit_version !== patch.expected_edit_version + 1 ||
              result?.human_edit?.segment_id !== pending.segmentId || result.human_edit.edit_version !== result.edit_version) throw new Error('未能确认人工修订版本，请保留草稿并重新加载核对。');
          const row = result.human_edit;
          baseline = { edit_version: result.edit_version, source_text: text(row.source_text ?? history.machine.source_text), translated_text: text(row.translated_text ?? history.machine.translated_text) };
          // A successful mutation invalidates the server pin; never fabricate a post-save page.
          pageInvalidated = true;
          if (pending.revision === draftRevision) { source.value = baseline.source_text; translation.value = baseline.translated_text; reason.value = ''; }
          conflict = false; renderBaseline(); renderHistory(); applied = true; say('人工修订已保存；机器记录未更改。');
          if (segmentCurrent(pending, ctx)) onSessionChanged();
        });
    } catch (error) {
      if (allowed(context)) {
        if (error?.status === 409 || error?.code === 'edit_version_conflict') {
          conflict = true; say('人工修订版本冲突：草稿已保留，请主动重新加载核对；不会自动重试或覆盖。', true);
          onError(error);
        } else report(error);
      }
    } finally {
      if (segmentCurrent(pending) && pending.save === saveSequence) {
        saving = false; if (!applied && !status.classList.contains('management-error')) say('尚未确认保存；草稿已保留，请核对状态后重试。'); controls();
      }
    }
  }
  async function search(offset = 0) {
    if (!owner() || context.actionBusy || !Number.isInteger(offset) || offset < 0 || offset > MAX_OFFSET) return;
    const q = query.value;
    if (!validUnicode(q) || chars(q) < 1 || chars(q) > 500 || !q.trim()) { report(new Error('逐字检索须为 1–500 字的有效文字，不能只含空白。')); return; }
    const pending = { ...ticket(), search: ++searchSequence };
    const allowed = ctx => current(pending, ctx) && pending.search === searchSequence;
    searching = true; say('正在逐字检索字幕…'); controls();
    try {
      await client.run('transcript-search', allowed,
        (request, ctx) => request(client.sessionPath(ctx) + '/search?q=' + encodeURIComponent(q) + '&limit=50&offset=' + offset),
        (result, ctx) => {
          if (!allowed(ctx)) return;
          if (result?.session_id !== context.session.id || result?.q !== q || result?.offset !== offset || result?.limit !== PAGE_SIZE || !Array.isArray(result.segments) || result.segments.length > PAGE_SIZE) throw new Error('检索响应无效，请重新检索。');
          searchPage = { q, offset, segments: result.segments }; renderPage(); say('逐字检索完成，本页 ' + result.segments.length + ' 个片段。'); renderChoices();
        });
    } catch (error) { if (allowed(context)) report(error); }
    finally { if (allowed(context)) { searching = false; controls(); } }
  }
  async function exportTranscript() {
    if (!owner() || context.actionBusy || exporting) return;
    const pending = { ...ticket(), export: ++exportSequence }, selectedFormat = format.value, selectedEdition = edition.value;
    const allowed = ctx => current(pending, ctx) && pending.export === exportSequence;
    exporting = true; say('正在准备所选版本的导出文件…'); controls();
    try {
      await client.run('transcript-export', allowed,
        (request, ctx) => request(exportPath(client.sessionPath(ctx), selectedFormat, selectedEdition), { download: 'metadata' }),
        (result, ctx) => {
          if (!allowed(ctx)) return;
          if (!result?.blob || typeof result.blob.arrayBuffer !== 'function') throw new Error('导出文件响应无效，请重新导出。');
          onDownload(result.blob, { filename: downloadFilename(result.contentDisposition, context.session.id, selectedEdition, selectedFormat), sessionId: context.session.id,
            edition: selectedEdition, format: selectedFormat, resultVersion: result.resultVersion ?? null });
          if (allowed(ctx)) say('导出文件已准备；' + (selectedEdition === 'machine' ? '机器版' : '审校版') + ' ' + selectedFormat.toUpperCase() + (result.resultVersion ? ' · 结果版本：' + result.resultVersion : ' · 服务未提供结果版本。'));
        });
    } catch (error) { if (allowed(context)) report(error); }
    finally { if (allowed(context)) { exporting = false; controls(); } }
  }
  listen(searchForm, 'submit', event => { event.preventDefault(); return search(0); });
  listen(query, 'input', () => { searchSequence++; cancel(['transcript-search']); searching = false; controls(); });
  listen(clearSearch, 'click', () => {
    if (!owner() || context.actionBusy) return;
    searchSequence++; cancel(['transcript-search']); searching = false; query.value = ''; searchPage = null; renderPage(); renderChoices(); controls();
  });
  listen(previous, 'click', () => { if (!previous.disabled) return search(Math.max(0, searchPage.offset - PAGE_SIZE)); });
  listen(next, 'click', () => { if (!next.disabled) return search(searchPage.offset + PAGE_SIZE); });
  listen(segmentSelect, 'change', () => { if (owner() && !context.actionBusy && selectChoices(context.session.segments, searchPage).some(row => row.id === segmentSelect.value) && selectedId !== segmentSelect.value) chooseSegment(segmentSelect.value); });
  listen(reload, 'click', () => { if (!reload.disabled) { generation++; cancel(['transcript-history', 'transcript-save']); clearDetail(); return loadHistory(); } });
  listen(conflictReload, 'click', () => { if (!conflictReload.disabled) { generation++; cancel(['transcript-history', 'transcript-save']); clearDetail(); return loadHistory(); } });
  for (const [node, collection, direction] of [[machinePrevious, 'machine', 'previous'], [machineNext, 'machine', 'next'], [humanPrevious, 'human', 'previous'], [humanNext, 'human', 'next']]) listen(node, 'click', () => {
    if (node.disabled) return;
    const page = history?.history_page;
    if (!page || pageInvalidated || historyConflict || conflict || saving || loadingHistory) return;
    return loadHistory({ machine_after: page.machine_after, human_after: page.human_after, history_version: page.version, [collection + '_after']: page[collection + '_' + direction] }, true);
  });
  listen(editForm, 'submit', event => { event.preventDefault(); return save(); });
  for (const node of [source, translation, reason]) listen(node, 'input', () => { if (writable()) { draftRevision++; say('人工修订草稿尚未保存。'); } });
  listen(exportButton, 'click', exportTranscript);
  function clearPrivate() {
    generation++; saveSequence++; searchSequence++; exportSequence++; cancel(SLOTS);
    selectedId = ''; searchPage = null; choiceSignature = ''; loadingHistory = false; saving = false; searching = false; exporting = false;
    query.value = ''; format.value = 'txt'; edition.value = 'machine'; segmentSelect.replaceChildren(); clearDetail(); say(''); renderPage();
  }
  function reset() {
    if (destroyed) return;
    clearPrivate(); context = null; scope = ''; root.hidden = true; controls();
  }
  function update(nextContext = {}) {
    if (destroyed) return;
    const nextContextCopy = copyContext(nextContext), nextScope = managementScope(nextContextCopy);
    if (nextScope !== scope) clearPrivate();
    context = nextContextCopy; scope = nextScope;
    root.hidden = !owner();
    if (root.hidden) { clearPrivate(); controls(); return; }
    renderPage(); renderChoices(); controls();
  }
  function destroy() {
    if (destroyed) return;
    reset(); destroyed = true; for (const remove of listeners) remove(); listeners.length = 0; root.replaceChildren();
  }
  controls();
  return { update, reset, destroy };
}
