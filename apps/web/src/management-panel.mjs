import { mountCaptureGatePanel } from './capture-gate.mjs';
import { parseManagementDirectoryPage, managementDirectoryPath } from './management-directory-pages.mjs';

/** Explicit-action management UI. The lead owns client context, transport and cancellation. */
const text = value => typeof value === 'string' ? value : '';
const chars = value => [...value].length;
const unsafeTerm = /[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}]/u;
const validVersion = (value, minimum = 0) => Number.isSafeInteger(value) && value >= minimum;
const memberRoles = new Map([['member', '成员'], ['org_admin', '工作区管理员'], ['removed', '移除成员']]);
const sessionRoles = new Map([['viewer', '观看者 · 读取'], ['collector', '采集者 · 读取与采集'], ['controller', '控制者 · 读取与完成']]);

/** Default Unicode caseless collision key, after NFKC; never used as saved spelling. */
export function glossarySourceKey(value) {
  return [...value.normalize('NFKC').trim()].map(character => character === '\u0131' ? character :
    character.toUpperCase().toLowerCase().replaceAll('\u00df', 'ss').replaceAll('\u03c2', '\u03c3')).join('');
}

function validateEntries(entries) {
  if (!Array.isArray(entries) || entries.length > 50) throw new Error('术语最多 50 条。');
  const seen = new Set();
  let total = 0;
  return entries.map(entry => {
    if (!entry || Object.keys(entry).sort().join(',') !== 'source,target') throw new Error('每条术语必须包含原词与译词。');
    for (const value of [entry.source, entry.target]) {
      if (typeof value !== 'string' || chars(value) < 1 || chars(value) > 80 ||
          !value.normalize('NFKC').trim() || chars(value.normalize('NFKC')) > 80 || unsafeTerm.test(value)) {
        throw new Error('原词与译词各需 1–80 个字符，不能包含控制字符或空白词。');
      }
    }
    const key = glossarySourceKey(entry.source);
    if (seen.has(key)) throw new Error('原词重复：按 NFKC、首尾空白与大小写归一后不能重复。');
    seen.add(key);
    total += chars(entry.source) + chars(entry.target);
    if (total > 4000) throw new Error('原词与译词合计不能超过 4000 个字符。');
    return { source: entry.source, target: entry.target };
  });
}

export function parseGlossaryText(value) {
  if (typeof value !== 'string' || value.length > 8192) throw new Error('术语文本过长。');
  const entries = [];
  for (const line of value.split(/\r\n|\n|\r/u)) {
    if (!line.trim() && !line.includes('\t')) continue;
    const columns = line.split('\t');
    if (columns.length !== 2) throw new Error('每行使用一个制表符分隔原词与译词。');
    entries.push({ source: columns[0], target: columns[1] });
  }
  return validateEntries(entries);
}

export function formatGlossaryText(entries) {
  return validateEntries(entries).map(entry => entry.source + '\t' + entry.target).join('\n');
}

export function parseRetentionDays(value) {
  if (typeof value !== 'string' || !/^\d{1,3}$/u.test(value.trim())) throw new Error('保留天数必须是 0–365 的整数。');
  const days = Number(value.trim());
  if (days > 365) throw new Error('保留天数必须是 0–365 的整数。');
  return days;
}

/** Fail closed if a track snapshot is unavailable or any track has not ended. */
export function retentionIsEditable(context) {
  return Boolean(context?.session?.state === 'idle' && !context.captureBusy && !context.actionBusy &&
    Array.isArray(context.session.tracks) && context.session.tracks.every(track => track?.state === 'ended'));
}

function glossaryDocument(result, session = false) {
  if (!validVersion(result?.version) || (result.entries === null && !session)) throw new Error('术语响应缺少有效版本，请重新加载。');
  return { version: result.version, entries: result.entries === null ? null : validateEntries(result.entries) };
}

function policyDocument(result, sessionId) {
  if (result?.session_id !== sessionId || !validVersion(result?.version, 1) ||
      !Number.isInteger(result.retention_days) || result.retention_days < 0 || result.retention_days > 365) {
    throw new Error('保留策略响应不属于当前会话或缺少有效版本，请重新加载。');
  }
  return { version: result.version, days: result.retention_days, expired: result.expired === true || result.accessible === false };
}

function safeError(error) {
  if (error?.status === 409) return '版本或会话状态已改变。请点击本区的加载按钮核对后再保存；未自动重试。';
  return ({ 401: '登录已失效，请重新登录。', 403: '当前账户无权执行此操作。', 404: '资源不存在或当前账户无权访问。',
    410: '会话内容已到期，不能继续修改。', 422: '信息格式不正确，请检查填写内容。' })[error?.status] ??
    (error?.localValidation ? error.message : '操作未完成，请检查权限与连接后手动重试。');
}

/**
 * mountManagementPanel({root, client, onWorkspaceSelected, onSessionChanged, onError})
 * Client: run(slot, guard, operation(request, ctx), apply(result, ctx)), isOwner/isAdmin/sessionPath.
 * update never fetches or overwrites a loaded form version. Call reset on account teardown.
 */
function mountManagementControls({ root, client, onWorkspaceSelected = () => {}, onSessionChanged = () => {}, onError = () => {} }) {
  if (root?.id !== 'management-panel' || !root.ownerDocument?.createElement) throw new TypeError('需要专用 #management-panel 根节点。');
  if (!client || ['run', 'isOwner', 'isAdmin', 'sessionPath'].some(name => typeof client[name] !== 'function')) throw new TypeError('需要带作用域保护的管理客户端。');
  const document = root.ownerDocument;
  let context = null;
  let scope = null;
  let generation = 0;
  let serial = 0;
  let destroyed = false;
  let model = emptyModel();
  let view = null;
  let cleanups = [];
  let controls = [];
  const pending = new Map();
  const tickets = new Map();
  root.classList.add('management-panel');

  function emptyDirectory() {
    return { scope: null, rows: new Map(), page: null, usable: false, receipt: null };
  }
  function emptyModel() {
    return { workspaces: [], members: emptyDirectory(), roles: emptyDirectory(), tenantTerms: null, sessionTerms: null, policy: null };
  }
  function identity(next) {
    return JSON.stringify([Boolean(next?.viewer), next?.user?.id ?? null, next?.tenant?.id ?? null,
      next?.session?.id ?? null, next?.selection ?? null, next?.workspaceRole ?? null,
      next?.session?.owner_id ?? null, next?.session?.tenant_id ?? null,
      ['owner', 'read', 'capture', 'control', 'export', 'edit'].map(key => next?.session?.permissions?.[key] ?? null),
      Boolean(client.isOwner(next)), Boolean(client.isAdmin(next))]);
  }
  const signedIn = next => Boolean(next && !next.viewer && next.user?.id);
  const member = next => Boolean(signedIn(next) && next.tenant?.id && ['member', 'org_admin'].includes(next.workspaceRole));
  const admin = next => Boolean(member(next) && client.isAdmin(next));
  const owner = next => Boolean(member(next) && next.session?.id && client.isOwner(next));
  const available = next => !next?.actionBusy;
  const canSwitch = next => signedIn(next) && available(next) && !next.captureBusy;
  const workspacePath = next => '/v1/workspaces/' + encodeURIComponent(next.tenant.id);
  const roleKey = row => JSON.stringify([row.user_id, row.role]);
  const sameForm = form => Boolean(form && form.scope === scope);

  function element(tag, className, value) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (value !== undefined) node.textContent = value;
    return node;
  }
  function setText(node, value) { if (node.textContent !== value) node.textContent = value; }
  function listen(node, event, handler) {
    const builtAt = generation;
    const wrapped = eventObject => {
      if (destroyed || generation !== builtAt || !context || node.disabled) return;
      handler(eventObject);
    };
    node.addEventListener(event, wrapped);
    cleanups.push(() => node.removeEventListener(event, wrapped));
  }
  function control(node, allowed) { controls.push({ node, allowed }); return node; }
  function syncControls() {
    if (!context || !view) return;
    for (const { node, allowed } of controls) node.disabled = pending.size > 0 || !allowed(context);
    root.setAttribute('aria-busy', String(pending.size > 0));
    setText(view.current, '当前工作区：' + (text(context.tenant?.name) || '尚未选择') +
      (context.session?.id ? ' · 当前会话：' + (text(context.session.title) || '未命名会话') : ' · 尚未选择会话'));
    for (const card of view.cards) card.node.setAttribute('aria-busy', String(pending.has(card.name)));
  }
  function message(card, value, error = false) {
    card.status.textContent = value;
    card.status.classList.toggle('management-error', error);
    if (error) card.status.focus();
  }
  function clearInvalid(card) {
    for (const field of card.fields) field.removeAttribute('aria-invalid');
  }
  function validation(card, field, error) {
    if (field) field.setAttribute('aria-invalid', 'true');
    error.localValidation = true;
    message(card, safeError(error), true);
  }
  function validated(card, field, operation) {
    clearInvalid(card);
    try { return operation(); } catch (error) { validation(card, field, error); return undefined; }
  }

  async function execute(slot, card, guard, operation, apply, onConflict) {
    if (destroyed || !context || pending.size || !guard(context)) return;
    const startedAt = generation;
    const startedScope = scope;
    const ticket = ++serial;
    tickets.set(slot, ticket);
    pending.set(card.name, ticket);
    const locallyCurrent = () => !destroyed && generation === startedAt && scope === startedScope && tickets.get(slot) === ticket;
    const current = next => locallyCurrent() && identity(next) === startedScope && guard(next);
    const clientSlot = slot === 'workspace-switch' ? slot : 'management:' + slot;
    clearInvalid(card);
    message(card, '正在处理，请稍候。');
    syncControls();
    try {
      await client.run(clientSlot, current,
        (request, next) => current(next) ? operation(request, next) : undefined,
        (result, next) => { if (current(next)) apply(result, next); });
    } catch (error) {
      if (!locallyCurrent()) return;
      if (error?.status === 409 && onConflict) onConflict();
      message(card, safeError(error), true);
      onError(error);
    } finally {
      if (locallyCurrent()) { pending.delete(card.name); syncControls(); }
    }
  }

  function card(name, title, description, allowed) {
    const node = element('section', 'management-section');
    node.hidden = !allowed(context);
    const heading = element('h3', 'management-heading', title);
    heading.id = 'management-' + name + '-heading';
    node.setAttribute('aria-labelledby', heading.id);
    const note = element('p', 'management-note', description);
    note.id = 'management-' + name + '-note';
    const status = element('p', 'management-status', '尚未加载。请使用本区按钮读取最新数据。');
    status.id = 'management-' + name + '-status';
    status.setAttribute('role', 'status');
    status.setAttribute('aria-live', 'polite');
    status.setAttribute('aria-atomic', 'true');
    status.tabIndex = -1;
    node.append(heading, note, status);
    const result = { name, node, note, status, fields: [] };
    view.cards.push(result);
    view.grid.append(node);
    return result;
  }
  function field(card, name, labelText, tag = 'input', type = 'text') {
    const wrapper = element('label', type === 'checkbox' ? 'management-check management-field' : 'management-field');
    const label = element('span', 'management-label', labelText);
    const input = element(tag, 'management-input');
    input.id = 'management-' + name;
    input.name = name;
    if (tag === 'input') input.type = type;
    if (tag === 'input' || tag === 'textarea') input.autocomplete = 'off';
    input.setAttribute('aria-describedby', card.note.id + ' ' + card.status.id);
    wrapper.setAttribute('for', input.id);
    if (type === 'checkbox') wrapper.append(input, label); else wrapper.append(label, input);
    card.node.append(wrapper);
    card.fields.push(input);
    return input;
  }
  function options(input, rows, selected) {
    input.replaceChildren();
    for (const [value, label] of rows) {
      const option = element('option', '', label);
      option.value = value;
      input.append(option);
    }
    input.value = selected;
  }
  function button(card, action, title, allowed, handler) {
    const node = element('button', 'management-button', title);
    node.type = 'button';
    node.dataset.action = action;
    node.setAttribute('aria-describedby', card.status.id);
    control(node, allowed);
    listen(node, 'click', handler);
    return node;
  }
  function actions(card, ...buttons) {
    const row = element('div', 'management-row');
    row.append(...buttons);
    card.node.append(row);
  }
  function list(card, label) {
    const node = element('ul', 'management-list');
    node.setAttribute('aria-label', label);
    card.node.append(node);
    return node;
  }
  function renderRows(node, rows, describe) {
    node.replaceChildren();
    for (const row of rows) node.append(element('li', 'management-list-item', describe(row)));
  }
  function accountId(value) {
    const id = value.trim();
    if (!id || id.length > 128 || /[^A-Za-z0-9_-]/u.test(id)) throw new Error('账户 ID 需为 1–128 个 ASCII 字母、数字、下划线或连字符。');
    return id;
  }
  function membershipReceipt(row, body) {
    const role = body.role === 'removed' ? 'member' : body.role;
    const status = body.role === 'removed' ? 'removed' : 'active';
    if (!row || row.user_id !== body.user_id || row.role !== role || row.status !== status ||
        !validVersion(row.version, 1) || row.version !== body.expected_version + 1) throw new Error('成员保存回执无效。');
    return Object.freeze({ user_id: row.user_id, role: row.role, status: row.status, version: row.version });
  }
  function sessionRoleReceipt(row, body) {
    if (!row || row.user_id !== body.user_id || row.role !== body.role || typeof row.revoked !== 'boolean' ||
        row.revoked !== body.revoked || !validVersion(row.version, 1) || row.version !== body.expected_version + 1) throw new Error('角色保存回执无效。');
    return Object.freeze({ user_id: row.user_id, role: row.role, revoked: row.revoked, version: row.version });
  }
  const directoryReady = state => sameForm(state) && state.usable && state.page !== null;
  function invalidateDirectory(state) { state.usable = false; state.page = null; }

  /** Directory-only runner: even a malformed/uncertain completion consumes the pin, never the draft. */
  async function executeDirectory(kind, card, guard, operation, apply) {
    if (destroyed || !context || pending.size || !guard(context)) return;
    const startedAt = generation, startedScope = scope, state = model[kind], ticket = ++serial;
    tickets.set(kind, ticket); pending.set(card.name, ticket);
    const locallyCurrent = () => !destroyed && generation === startedAt && scope === startedScope &&
      model[kind] === state && tickets.get(kind) === ticket;
    const current = next => locallyCurrent() && identity(next) === startedScope && guard(next);
    const failed = error => {
      invalidateDirectory(state);
      const label = error?.status === 409 ? '目录或行版本已改变；当前页外已有账户或角色也可能冲突。请点击加载核对；未自动重读或重试。' :
        '目录操作未完成或响应无效。已保留填写内容与先前有效行；请点击加载后再保存或翻页，未自动重试。';
      message(card, label, true);
      onError(Object.assign(new Error(label), { status: error?.status }));
    };
    clearInvalid(card); message(card, '正在处理，请稍候。'); syncControls();
    try {
      let applied = false;
      await client.run('management:' + kind, current,
        (request, next) => current(next) ? operation(request, next) : undefined,
        (result, next) => { if (current(next)) { apply(result, next); applied = true; } });
      // A client-cancelled run may resolve without apply; its old row baselines are no longer usable.
      if (locallyCurrent() && !applied) failed();
    } catch (error) {
      if (locallyCurrent()) failed(error);
    } finally {
      if (locallyCurrent()) { pending.delete(card.name); syncControls(); }
    }
  }

  function buildWorkspaces() {
    const section = card('workspaces', '工作区', '仅在点击按钮后读取或保存。采集或其他操作进行中不能切换工作区。创建不会自动切换。', signedIn);
    const select = field(section, 'workspace', '可用工作区', 'select');
    control(select, next => canSwitch(next) && model.workspaces.length > 0);
    const name = field(section, 'workspace-name', '新工作区名称');
    name.maxLength = 100;
    control(name, canSwitch);
    const render = selected => options(select, model.workspaces.length ? model.workspaces.map(row =>
      [row.id, row.name + (row.role === 'org_admin' ? ' · 管理员' : ' · 成员')]) : [['', '请先刷新工作区']], selected);
    render('');
    const refresh = button(section, 'workspace-refresh', '刷新工作区', next => signedIn(next) && available(next), () => {
      void execute('workspaces', section, next => signedIn(next) && available(next), request => request('/v1/workspaces'), (result, next) => {
        if (!Array.isArray(result?.workspaces) || result.workspaces.some(row => !text(row.id) || !text(row.name) || !['member', 'org_admin'].includes(row.role))) throw new Error('工作区响应无效。');
        model.workspaces = result.workspaces.map(row => ({ id: row.id, name: row.name, role: row.role }));
        render(model.workspaces.some(row => row.id === next.tenant?.id) ? next.tenant.id : model.workspaces[0]?.id ?? '');
        message(section, model.workspaces.length ? '工作区已刷新，请选择后点击切换。' : '当前没有可用工作区。');
      });
    });
    const switchWorkspace = button(section, 'workspace-select', '切换工作区', next => canSwitch(next) && model.workspaces.some(row => row.id === select.value), () => {
      const target = select.value;
      if (!canSwitch(context) || pending.size || !model.workspaces.some(row => row.id === target)) return;
      void (async () => {
        // The lead's synchronous hook may clear the session and rebuild this whole panel.
        // Capture only the selected ID; obtain the new generation/card before starting run.
        const release = client.beginWorkspaceSwitch?.(context);
        if (client.beginWorkspaceSwitch && typeof release !== 'function') return;
        try {
          const currentCard = view?.cards.find(item => item.name === 'workspaces');
          if (!currentCard) return;
          await execute('workspace-switch', currentCard, next => signedIn(next) && Boolean(next.tenant?.id) && !next.captureBusy,
            request => request('/v1/workspaces/' + encodeURIComponent(target) + '/select', { method: 'POST', body: {} }),
            result => { onWorkspaceSelected(result); });
        } finally { release?.(); }
      })().catch(error => { if (!destroyed) onError(error); });
    });
    const create = button(section, 'workspace-create', '创建工作区', canSwitch, () => {
      const value = validated(section, name, () => {
        const value = name.value.trim();
        if (!value || chars(value) > 100 || unsafeTerm.test(value)) throw new Error('工作区名称需 1–100 个字符，不能包含控制字符。');
        return value;
      });
      if (value === undefined) return;
      void execute('workspace-create', section, canSwitch, request => request('/v1/workspaces', { method: 'POST', body: { name: value } }), result => {
        if (!text(result?.workspace?.id) || !text(result.workspace.name)) throw new Error('工作区响应无效。');
        const row = { id: result.workspace.id, name: result.workspace.name, role: 'org_admin' };
        model.workspaces = [...model.workspaces.filter(item => item.id !== row.id), row];
        name.value = ''; render(row.id);
        message(section, '工作区已创建；点击“切换工作区”后进入。');
      });
    });
    listen(select, 'change', syncControls);
    actions(section, refresh, switchWorkspace, create);
  }

  /** One current page Map per card; no visited-page cache or navigation history. */
  function directoryView(kind, section, allowed, path, describe) {
    const state = model[kind];
    const rows = list(section, kind === 'members' ? '已加载的工作区成员' : '已加载的会话角色');
    const receipt = element('p', 'management-note');
    receipt.id = 'management-' + kind + '-receipt'; receipt.hidden = true; section.node.append(receipt);
    const render = () => renderRows(rows, state.rows.values(), describe);
    const canLoad = next => allowed(next) && available(next);
    const canSave = next => canLoad(next) && directoryReady(state);
    const loadPage = (options, navigation = false) => {
      const guard = next => canLoad(next) && (!navigation || directoryReady(state));
      void executeDirectory(kind, section, guard, async (request, next) => {
        const expected = { kind, tenantId: next.tenant.id, sessionId: kind === 'members' ? null : next.session.id, ...options };
        const result = await request(managementDirectoryPath(path(next), options));
        return parseManagementDirectoryPage(result, expected);
      }, value => {
        // Full row/metadata validation completed before any state or DOM publication.
        state.rows = new Map(value.rows.map(row => [kind === 'members' ? row.user_id : roleKey(row), row]));
        state.scope = scope; state.page = value.page; state.usable = true; state.receipt = null;
        receipt.textContent = ''; receipt.hidden = true; render();
        message(section, '当前目录页已加载（最多 20 行）。保存仅使用当前页匹配行的版本；当前页外账户或角色使用版本 0，可能冲突，请翻页核对或点击加载。');
      });
    };
    const load = button(section, kind + '-load', kind === 'members' ? '加载成员' : '加载会话角色', canLoad,
      () => loadPage({ after: '0' }));
    const previous = button(section, kind + '-previous', 'Previous', next => canSave(next) && state.page.previous !== null,
      () => loadPage({ after: state.page.previous, version: state.page.version }, true));
    const next = button(section, kind + '-next', 'Next', next => canSave(next) && state.page.next !== null,
      () => loadPage({ after: state.page.next, version: state.page.version }, true));
    const saved = row => {
      invalidateDirectory(state); state.rows.clear(); rows.replaceChildren();
      state.receipt = row; receipt.hidden = false;
      receipt.textContent = '只读保存回执：' + describe(row) + '。不是当前目录页或可保存的版本基线。';
      message(section, '已保存 · 版本 ' + row.version + '。填写内容已保留；目录页与全部行版本已失效，请明确点击加载后再保存或翻页。');
    };
    return { state, load, previous, next, canSave, saved };
  }

  function buildMembers() {
    const section = card('members', '工作区成员', '管理员可使用现有账户 ID 直接设置成员关系。这不是已验证的邀请或新用户接收流程；工作区成员身份不自动授予会话内容权限。需先加载当前目录页；每页最多 20 行。', admin);
    const id = field(section, 'member-id', '现有账户 ID');
    id.maxLength = 128;
    const role = field(section, 'member-role', '工作区成员角色', 'select');
    options(role, memberRoles, 'member');
    control(id, admin); control(role, admin);
    const directory = directoryView('members', section, admin, next => workspacePath(next) + '/members',
      row => row.user_id + (row.display_name ? ' · ' + row.display_name : '') + ' · ' + memberRoles.get(row.role) +
        (row.status === 'removed' ? ' · 已移除' : ' · 有效') + ' · 版本 ' + row.version);
    const save = button(section, 'members-save', '保存成员关系', directory.canSave, () => {
      const userId = validated(section, id, () => accountId(id.value));
      if (userId === undefined || !memberRoles.has(role.value)) return;
      const body = { user_id: userId, role: role.value, expected_version: directory.state.rows.get(userId)?.version ?? 0 };
      void executeDirectory('members', section, directory.canSave, (request, next) => request(workspacePath(next) + '/members',
        { method: 'POST', body }), result => directory.saved(membershipReceipt(result?.member, body)));
    });
    actions(section, directory.load, directory.previous, directory.next, save);
  }

  function buildRoles() {
    const section = card('roles', '会话独立权限', '仅会话所有者可管理。观看者=读取，采集者=读取+采集，控制者=读取+完成但不含采集。各角色独立授予/撤销；工作区管理员不自动拥有会话权限。目标账户须为当前工作区有效成员。需先加载当前目录页；每页最多 20 行。', owner);
    const id = field(section, 'role-user-id', '成员账户 ID');
    id.maxLength = 128;
    const role = field(section, 'session-role', '授予或撤销的独立角色', 'select');
    options(role, sessionRoles, 'viewer');
    const revoked = field(section, 'role-revoked', '撤销所选角色（不影响其他独立角色）', 'input', 'checkbox');
    for (const input of [id, role, revoked]) control(input, owner);
    const directory = directoryView('roles', section, owner, next => client.sessionPath(next) + '/roles',
      row => row.user_id + ' · ' + sessionRoles.get(row.role) + (row.revoked ? ' · 已撤销' : ' · 有效') + ' · 版本 ' + row.version);
    const save = button(section, 'roles-save', '保存独立角色', directory.canSave, () => {
      const userId = validated(section, id, () => accountId(id.value));
      if (userId === undefined || !sessionRoles.has(role.value)) return;
      const body = { user_id: userId, role: role.value,
        expected_version: directory.state.rows.get(roleKey({ user_id: userId, role: role.value }))?.version ?? 0, revoked: revoked.checked };
      void executeDirectory('roles', section, directory.canSave, (request, next) => request(client.sessionPath(next) + '/roles',
        { method: 'POST', body }), result => directory.saved(sessionRoleReceipt(result?.role, body)));
      // No permission projection or callback-triggered reread; the server remains authoritative.
    });
    actions(section, directory.load, directory.previous, directory.next, save);
  }

  function buildGlossary(session) {
    const name = session ? 'session-glossary' : 'tenant-glossary';
    const key = session ? 'sessionTerms' : 'tenantTerms';
    const allowed = session ? owner : member;
    const section = card(name, session ? '会话术语' : '工作区术语',
      '每行“原词 + 制表符 + 译词”；最多 50 条、合计 4000 字符，每个词 1–80 字符。归一化重复原词不允许；存储保留原始写法。必须先加载本作用域版本再保存，版本冲突不自动重试。' +
      (session ? '仅所有者可操作；变更只用于后续片段。' : '有效成员可读，工作区管理员可写。'), allowed);
    const inherit = session ? field(section, 'glossary-inherit', '继承工作区术语（发送 null）；取消后空白文本表示显式空列表 []', 'input', 'checkbox') : null;
    const input = field(section, name + '-entries', '术语原词与译词（制表符分隔）', 'textarea');
    input.rows = 6; input.maxLength = 8192; input.spellcheck = false;
    const active = session ? field(section, 'glossary-allow-active', '我确认在运行中修改：仅影响之后入队的片段（allow_active）', 'input', 'checkbox') : null;
    const loaded = () => sameForm(model[key]);
    const writable = next => (session ? owner(next) : admin(next)) && available(next) && loaded();
    const mutableSession = next => !next.session?.completed && (next.session?.state === 'idle' ||
      (['live', 'active'].includes(next.session?.state) && active.checked));
    input.readOnly = !session && !admin(context);
    control(input, next => session ? writable(next) && !inherit.checked : member(next) && available(next) && loaded());
    if (inherit) {
      inherit.checked = true;
      control(inherit, writable); control(active, writable);
      listen(inherit, 'change', syncControls); listen(active, 'change', syncControls);
    }
    const path = next => session ? client.sessionPath(next) + '/glossary' : '/v1/glossary';
    const applyDocument = (result, saved) => {
      const value = glossaryDocument(result, session);
      model[key] = { scope, version: value.version };
      input.value = value.entries === null ? '' : formatGlossaryText(value.entries);
      if (inherit) { inherit.checked = value.entries === null; active.checked = false; }
      message(section, (saved ? '术语已保存' : '术语已加载') + ' · 版本 ' + value.version + (session && value.entries === null ? ' · 继承工作区术语。' : '。'));
    };
    const load = button(section, name + '-load', '加载' + (session ? '会话' : '工作区') + '术语', next => allowed(next) && available(next), () => {
      model[key] = null;
      void execute(name, section, next => allowed(next) && available(next), (request, next) => request(path(next)), result => applyDocument(result, false));
    });
    const save = button(section, name + '-save', '保存' + (session ? '会话' : '工作区') + '术语', next => writable(next) && (!session || mutableSession(next)), () => {
      const entries = session && inherit.checked ? null : validated(section, input, () => parseGlossaryText(input.value));
      if (entries === undefined) return;
      const version = model[key].version;
      const body = { expected_version: version, entries, ...(session ? { allow_active: active.checked } : {}) };
      void execute(name, section, next => writable(next) && (!session || mutableSession(next)), (request, next) => request(path(next), { method: 'POST', body }), result => {
        applyDocument(result, true);
        if (session) onSessionChanged(result);
      }, () => { model[key] = null; });
    });
    actions(section, load, save);
  }

  function buildRetention() {
    const section = card('retention', '会话内容保留', '此策略仅覆盖本机 SQLite 内容，不代表云备份或下载副本删除，也不保证 WAL/空闲页物理擦除。0 天是会话完成后 TTL + 60 秒宽限，不是纯内存（RAM-only）或零落盘。仅空闲且全部音轨已结束时可编辑。', owner);
    const days = field(section, 'retention-days', '内容保留天数（0–365）', 'input', 'number');
    days.min = '0'; days.max = '365'; days.step = '1';
    const editable = next => owner(next) && retentionIsEditable(next) && sameForm(model.policy) && !model.policy.expired;
    control(days, editable);
    const applyDocument = (result, next, saved) => {
      const value = policyDocument(result, next.session.id);
      model.policy = { scope, ...value };
      days.value = String(value.days);
      message(section, (saved ? '保留策略已保存' : '保留策略已加载') + ' · 版本 ' + value.version +
        (value.expired ? ' · 内容已到期，不能修改。' : ' · 仅本机 SQLite 内容。'));
    };
    const load = button(section, 'retention-load', '加载保留策略', next => owner(next) && available(next), () => {
      model.policy = null;
      void execute('retention', section, next => owner(next) && available(next), (request, next) => request(client.sessionPath(next) + '/retention'), (result, next) => applyDocument(result, next, false));
    });
    const save = button(section, 'retention-save', '保存保留策略', editable, () => {
      const value = validated(section, days, () => parseRetentionDays(days.value));
      if (value === undefined) return;
      const version = model.policy.version;
      void execute('retention', section, editable, (request, next) => request(client.sessionPath(next) + '/retention',
        { method: 'POST', body: { retention_days: value, expected_version: version } }), (result, next) => {
        applyDocument(result, next, true);
        onSessionChanged(result);
      }, () => { model.policy = null; });
    });
    actions(section, load, save);
  }

  function build() {
    root.hidden = false;
    const heading = element('h2', 'management-heading', '工作区与会话设置');
    heading.id = 'management-heading';
    root.setAttribute('aria-labelledby', heading.id);
    const current = element('p', 'management-note');
    const grid = element('div', 'management-grid');
    view = { current, grid, cards: [] };
    root.append(heading, current, grid);
    buildWorkspaces(); buildMembers(); buildRoles(); buildGlossary(false); buildGlossary(true); buildRetention();
    syncControls();
  }

  function wipe(node) {
    for (const child of [...node.children]) wipe(child);
    if (['INPUT', 'TEXTAREA', 'SELECT', 'OPTION'].includes(node.tagName)) { node.value = ''; node.checked = false; node.disabled = true; }
    node.textContent = '';
  }
  function reset() {
    generation += 1;
    for (const cleanup of cleanups) cleanup();
    for (const slot of tickets.keys()) client.cancel?.(slot === 'workspace-switch' ? slot : 'management:' + slot);
    cleanups = []; controls = []; pending.clear(); tickets.clear();
    for (const state of [model.members, model.roles]) { state.rows.clear(); state.page = null; state.receipt = null; state.usable = false; }
    model.workspaces.length = 0;
    model = emptyModel(); context = null; scope = null; view = null;
    wipe(root); root.replaceChildren(); root.hidden = true; root.setAttribute('aria-busy', 'false');
  }
  function update(next) {
    if (destroyed) return;
    const nextScope = identity(next);
    if (scope !== nextScope) { reset(); context = next; scope = nextScope; if (signedIn(next)) build(); }
    else { context = next; syncControls(); }
  }
  function destroy() { if (!destroyed) { reset(); destroyed = true; } }
  reset();
  return { update, reset, destroy };
}

/** Optional controller sibling stays outside owner-only cards and needs no new HTML fixture ID. */
export function mountManagementPanel(options) {
  const panel = mountManagementControls(options);
  if (!options.gateOptions) return panel;
  const document = options.root?.ownerDocument;
  let captureGate = null, createdRoot = null;
  if (options.gateOptions && document?.getElementById('owner-workspace') && options.root?.parentNode) {
    const root = options.gateOptions.root ?? document.createElement('section');
    if (!options.gateOptions.root) {
      root.id = 'capture-gate-panel'; root.hidden = true; createdRoot = root;
      options.root.parentNode.append(root);
    }
    captureGate = mountCaptureGatePanel({ ...options.gateOptions, root });
  }
  return {
    captureGate,
    update(context) { panel.update(context); captureGate?.update(context); },
    reset() { panel.reset(); captureGate?.reset(); },
    destroy() { panel.destroy(); captureGate?.destroy(); createdRoot?.remove(); }
  };
}
