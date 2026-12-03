import { mergeSegments, segmentKey, providerIsReady, recordingGate, sessionDeletionGate, permissionMessage, microphoneErrorState, CaptureController } from './core.mjs';
import { createApiClient, ApiError } from './api.mjs';
import { prepareMicrophoneStream } from './capture-stream.mjs';
import { ManagementClient } from './management-client.mjs';
import { mountManagementPanel } from './management-panel.mjs';
import { mountTranscriptManager } from './transcript-manager.mjs';
import { SessionEventFeed, partialSegments, translationDrafts } from './shared/event-feed.mjs';
import { CreationOperation } from './shared/creation-key.mjs';
import { mountAccountSecurity } from './account-security.mjs';

const $ = id => document.getElementById(id);
const setText = (id, value) => { const element = $(id); if (element && element.textContent !== String(value)) element.textContent = String(value); };
const inputDiagnosticsIdle = '未采集；仅在明确授权并开始后观察处理后PCM，不回听、不保存原音。';
const state = { diagnostics: null, viewer: ['/view', '/view/'].includes(location.pathname), user: null, csrf: '', viewerToken: '', sessionId: '', session: null, sessions: [], invites: [], capabilities: null, segments: [], partialSegments: [], translationDrafts: [], phase: 'idle', permission: 'idle', authMode: 'login', controller: null, polling: null, selection: 0, pollFailures: 0, actionBusy: false, tenant: null, workspaceRole: '', workspaces: [], workspaceSwitching: false, workspaceTicket: null, authGeneration: 0, pollRequest: 0, securityBusy: false, securityTicket: null };
/** Fixed local copy only: never render report metadata, device labels, or arbitrary states. */
function inputDiagnosticsLabel(report) {
  if (!report || typeof report !== 'object' || Array.isArray(report)) return null;
  const labels = {
    inactive: inputDiagnosticsIdle,
    warming_up: '正在观察处理后PCM；短窗口尚未稳定',
    no_frames: '尚未收到处理后PCM；不能据此确定权限或设备故障',
    stalled: '处理后PCM暂未到达；请核对来源/音频上下文，不自动重启',
    clipping: '观察到接近满幅样本（候选阈值）',
    all_zero: '收到全零数据；不能据此确定权限或设备故障',
    near_silence: '处理后电平接近静音（候选阈值），不代表没有语音',
    low_level: '处理后电平较低（候选阈值），不代表没有语音',
    signal_present: '存在电平，不代表有效语音'
  };
  try {
    const mode = report.state;
    const limitations = ['post_conversion_only', 'not_speech_detection', 'not_permission_diagnosis'];
    if (report.schema_version !== 1 || typeof mode !== 'string' || !Object.prototype.hasOwnProperty.call(labels, mode)
      || !Array.isArray(report.limitations) || report.limitations.length !== limitations.length
      || !limitations.every((value, index) => report.limitations[index] === value)) return null;
    const numeric = ['elapsed_ms', 'window_audio_ms', 'observed_frames', 'observed_samples', 'rms', 'peak', 'zero_ratio', 'clip_ratio'];
    if (report.processed_sample_rate !== 16000
      || !numeric.every(key => typeof report[key] === 'number' && Number.isFinite(report[key]) && report[key] >= 0 && report[key] <= Number.MAX_SAFE_INTEGER)
      || !Number.isSafeInteger(report.observed_frames) || !Number.isSafeInteger(report.observed_samples)
      || report.window_audio_ms > 4000 || report.observed_frames > 256 || report.observed_samples > 64000
      || !['rms', 'peak', 'zero_ratio', 'clip_ratio'].every(key => report[key] <= 1)
      || report.rms > report.peak || report.zero_ratio + report.clip_ratio > 1) return null;
    if (mode === 'inactive') return report.active === false && report.source === null && report.input_sample_rate === null
      && numeric.every(key => report[key] === 0) ? inputDiagnosticsIdle : null;
    const rate = report.input_sample_rate;
    if (report.active !== true || report.source !== 'mic'
      || (rate !== null && (!Number.isFinite(rate) || rate < 8000 || rate > 384000))) return null;
    if (report.observed_samples === 0) {
      if (!['warming_up', 'no_frames', 'stalled'].includes(mode)
        || !numeric.filter(key => key !== 'elapsed_ms').every(key => report[key] === 0)) return null;
    } else if (report.observed_frames < 1 || report.observed_samples < report.observed_frames
      || report.observed_samples > report.observed_frames * 3200 || report.window_audio_ms !== report.observed_samples / 16) return null;
    return labels[mode] + ' · 音频上下文率 ' + (rate === null ? '未知' : Math.round(rate) + ' Hz') + ' → 16000 Hz'
      + ' · 窗口 ' + Math.round(report.window_audio_ms) + ' 毫秒 / ' + report.observed_frames + ' 帧 / ' + report.observed_samples + ' 样本'
      + ' · 已观察 ' + Math.round(report.elapsed_ms) + ' 毫秒'
      + ' · RMS ' + report.rms.toFixed(4) + ' / 峰值 ' + report.peak.toFixed(4)
      + ' · 全零 ' + (report.zero_ratio * 100).toFixed(1) + '% / 近满幅 ' + (report.clip_ratio * 100).toFixed(1) + '%';
  } catch { return null; }
}
function renderInputDiagnostics() {
  if (state.viewer) return;
  setText('input-diagnostics', state.diagnostics ?? inputDiagnosticsIdle);
}
function clearInputDiagnostics() { state.diagnostics = null; renderInputDiagnostics(); }
function receiveInputDiagnostics(report) {
  // Guard before reading even a field: viewer grants/snapshots are not diagnostic sources.
  if (state.viewer || !state.user || !state.sessionId || !state.controller?.run?.active
    || !['requesting', 'connecting', 'recording'].includes(state.phase)) return;
  state.diagnostics = inputDiagnosticsLabel(report);
  renderInputDiagnostics();
}
const api = createApiClient({ getCsrf: () => state.csrf, getViewerToken: () => state.viewerToken });
const management = new ManagementClient(api);
// Credential lifetime is independent of selected workspace/session and ordinary metadata polls.
let accountCredentialGeneration = 0;
const currentLoginAccount = captured => !state.viewer && state.user?.id === captured.userId && accountCredentialGeneration === captured.generation;
const loginInventoryOptions = {
  getAccount: () => !state.viewer && state.user?.id ? { userId: state.user.id, generation: accountCredentialGeneration, csrf: state.csrf } : null,
  beginAccountSecurity: () => management.beginAccountSecurity?.() ?? null,
  onInvalidated(error, captured) { if (currentLoginAccount(captured)) { expireIdentity(); notice(error.message); } },
  onSelfRevoked(_result, captured) {
    if (!currentLoginAccount(captured)) return;
    expireIdentity();
    notice('所选当前登录凭据及其音轨已撤销，请重新登录；其他登录、密码与观看邀请保留。');
  }
};
const sessionCreation = new CreationOperation(), trackCreation = new CreationOperation();
let captureInstance = crypto.randomUUID();
let eventMetadataAt = 0;
const eventFeed = new SessionEventFeed({
  onSnapshot(snapshot, info) {
    if (snapshot.id !== state.sessionId) return;
    if (info.reason === 'resync') clearSegments();
    applySnapshot(snapshot);
    setText('snapshot-status', info.reason === 'events' ? '增量同步 · 游标 ' + info.cursor : '会话快照已同步');
  },
  onInvalidate(error) { if (!state.viewer && error?.status === 401) expireIdentity(); else clearSelectedContent(); report(error); }
});
function prepareEventFeed() {
  const scope = identityStamp() + ':' + state.selection + ':' + state.viewer;
  if (eventFeed.sessionId !== state.sessionId || eventFeed.scope !== scope) { eventFeed.reset({ sessionId: state.sessionId, scope }); eventMetadataAt = 0; }
}
let managementPanel, transcriptManager, accountSecurity;
let captureGateBusy = false, captureGateTicket = null;
const identityStamp = () => JSON.stringify([state.authGeneration, state.user?.id ?? '', state.tenant?.id ?? '']);
function managementContext() { return { viewer: state.viewer, user: state.user, tenant: state.tenant, session: state.session, selection: state.selection, workspaceRole: state.workspaceRole, workspaces: state.workspaces, phase: state.phase, captureBusy: captureBusy(), managementBusy: management.slots?.size > 0, actionBusy: state.actionBusy || state.workspaceSwitching || state.securityBusy || captureGateBusy }; }
function syncManagement() { const context = managementContext(); management.setContext(context); managementPanel?.update(context); transcriptManager?.update(context); accountSecurity?.update(context); }
function downloadTranscript(blob, metadata) {
  if (!management.isOwner(managementContext()) || metadata.sessionId !== state.sessionId || state.workspaceSwitching || state.securityBusy) return;
  const format = ['txt', 'json', 'srt', 'vtt'].includes(metadata.format) ? metadata.format : 'txt';
  const url = URL.createObjectURL(blob), link = document.createElement('a');
  link.href = url; link.download = '字幕-' + state.sessionId.replace(/[^a-zA-Z0-9_-]/g, '') + '.' + format;
  document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function captureGateContext() {
  return { ...managementContext(), lifecycleGeneration: state.authGeneration,
    actionBusy: state.actionBusy || state.workspaceSwitching || state.securityBusy, managementBusy: management.slots?.size > 0 };
}
const captureGateOptions = {
  clientOptions: {
    getContext: captureGateContext,
    getAccount: () => !state.viewer && state.user ? { userId: state.user.id, generation: accountCredentialGeneration, backend: location.origin, csrf: state.csrf } : null,
    beginOperation() {
      if (captureGateBusy || state.actionBusy || state.workspaceSwitching || state.securityBusy || captureBusy() || management.slots?.size) return null;
      const ticket = {}; captureGateTicket = ticket; captureGateBusy = true; updateControls();
      return () => { if (captureGateTicket !== ticket) return; captureGateTicket = null; captureGateBusy = false; updateControls(); };
    },
    onUnauthorized(error, captured) { if (currentLoginAccount(captured)) { expireIdentity(); notice(error.message); } },
    onResourceInvalidated(error) { clearSelectedContent(); notice(error.message); updateControls(); }
  },
  onConfirmed(document) {
    if (state.session?.id !== document.session_id) return;
    // A gate receipt is admission policy, not an authorization grant. Resume never sets capture=true.
    if (document.paused) state.session = { ...state.session, capture_paused: true, permissions: { ...state.session.permissions, capture: false } };
    else state.session = { ...state.session, permissions: { ...state.session.permissions, capture: false } };
    updateControls(); return pollSnapshot();
  }
};
function mountManagement() {
  const runManagement = management.run.bind(management);
  management.run = async (...args) => {
    if (captureGateBusy) return undefined;
    const result = runManagement(...args); updateControls();
    try { return await result; } finally { updateControls(); }
  };
  const onError = error => { if (error?.status === 401) expireIdentity(); else if ([403, 404, 410].includes(error?.status)) clearSelectedContent(); report(error); };
  managementPanel = mountManagementPanel({ root: $('management-panel'), client: management, gateOptions: captureGateOptions, onWorkspaceSelected: workspaceSelected, onSessionChanged: () => { void pollSnapshot(); }, onError });
  transcriptManager = mountTranscriptManager({ root: $('transcript-manager'), client: management, onSessionChanged: () => { void pollSnapshot(); }, onError, onDownload: downloadTranscript });
  accountSecurity = mountAccountSecurity({ root: $('account-security'), client: management, loginOptions: loginInventoryOptions,
    onLoginError(error) { if (error?.status !== 401) notice(error.message); },
    onRevoked() { expireIdentity(); notice('账户安全操作已完成：全部登录和本人创建的观看邀请已撤销，请重新登录。'); },
    onError(error) { if (error?.status === 401) expireIdentity(); report(error); }
  });
  management.beginAccountSecurity = () => {
    if (state.viewer || !state.user || state.securityBusy || state.workspaceSwitching || state.actionBusy || captureGateBusy || captureBusy() || management.slots?.size) return null;
    const ticket = {}; state.securityTicket = ticket; state.securityBusy = true; management.securityBusy = true;
    management.reset(); updateControls();
    return () => { if (state.securityTicket !== ticket) return; state.securityTicket = null; state.securityBusy = false; management.securityBusy = false; updateControls(); };
  };
  management.beginWorkspaceSwitch = () => {
    if (state.viewer || !state.user || state.workspaceSwitching || state.securityBusy || state.actionBusy || captureGateBusy || captureBusy() || management.slots?.size) return null;
    const ticket = {}; state.workspaceTicket = ticket;
    state.workspaceSwitching = true; management.switching = true; state.authGeneration++;
    management.reset(); clearSelectedContent(true);
    return () => {
      if (state.workspaceTicket !== ticket) return;
      state.workspaceTicket = null; state.workspaceSwitching = false; management.switching = false; updateControls();
      if (state.user) { const stamp = identityStamp(); void loadOwnerData().catch(error => { if (stamp === identityStamp()) report(error); }); }
    };
  };
}
function clearSelectedContent(clearList = false) {
  managementPanel?.captureGate?.reset();
  clearInputDiagnostics();
  state.controller?.releaseImmediately(); stopPolling(); state.selection++; eventFeed.reset(); eventMetadataAt = 0;
  sessionCreation.reset(); trackCreation.reset(); captureInstance = crypto.randomUUID();
  if (state.viewer) { state.viewerToken = ''; state.sessionId = ''; state.session = null; clearSegments(); renderSegments(); setText('snapshot-status', '观看内容已清除'); return; }
  state.sessionId = ''; state.session = null; state.invites = []; state.phase = 'idle';
  $('session-title').value = ''; $('session-scenario').value = 'conversation';
  if (clearList) state.sessions = [];
  clearInviteLink(); clearSegments(); renderSegments(); renderInvites(); renderSessions();
  setText('session-heading', '请选择或创建会话'); setText('session-state', '尚未选择');
  setText('session-meta', '旧会话内容已清除。'); setText('track-label', '尚未建立'); setText('snapshot-status', '等待会话');
  syncManagement();
}
function acceptIdentity(result, newCredential = true) {
  if (!result?.user?.id || !result?.tenant?.id || typeof result.csrf !== 'string') throw new ApiError('invalid_identity', '身份响应不完整。', 0);
  clearInputDiagnostics();
  if (newCredential || state.user?.id !== result.user.id || state.csrf !== result.csrf) { accountCredentialGeneration++; accountSecurity?.clearLogins?.(); }
  state.authGeneration++; management.reset(); state.actionBusy = false;
  state.user = result.user; state.tenant = result.tenant; state.csrf = result.csrf; state.workspaces = []; state.workspaceRole = '';
  clearSelectedContent(true); renderIdentity();
}
function workspaceSelected(result) {
  if (!state.user || result?.user?.id !== state.user.id) return;
  acceptIdentity(result, false);
  // The switch release hook reloads workspace data after unlocking the shell.
}
async function loadWorkspaces() {
  const stamp = identityStamp(); const result = await api('/v1/workspaces');
  if (stamp !== identityStamp() || !state.user) return;
  state.workspaces = Array.isArray(result.workspaces) ? result.workspaces : [];
  const active = state.workspaces.find(row => row.id === result.active_tenant_id);
  if (!active) throw new ApiError('membership_required', '当前工作区不在有效成员列表中，请重新登录。', 403);
  // A timed-out switch may already have committed, or another tab may change this cookie's workspace.
  // Reconcile identity scope before fetching any new workspace content.
  if (active.id !== state.tenant?.id) acceptIdentity({ user: state.user, csrf: state.csrf, tenant: { id: active.id, name: active.name } }, false);
  state.workspaces = result.workspaces; state.workspaceRole = active.role;
  state.tenant = { id: active.id, name: active.name }; syncManagement();
  return true;
}
async function loadOwnerData() {
  const account = state.user?.id;
  const loaded = await loadWorkspaces();
  if (!loaded || !account || state.user?.id !== account) return;
  const stamp = identityStamp(), selection = state.selection;
  await Promise.all([loadSessions(), refreshCapabilities()]);
  if (stamp === identityStamp() && selection === state.selection && !state.workspaceSwitching && !state.sessionId && state.sessions[0]) await selectSession(String(state.sessions[0].id));
}
const sessionPath = (id = state.sessionId) => '/v1/sessions/' + encodeURIComponent(id);
const stateNames = { idle: '待开始', active: '进行中', recording: '进行中', live: '进行中', draining: '处理中', complete: '已完成', completed: '已完成', failed: '处理失败' };
const phaseNames = { idle: '未采集', requesting: '申请权限', connecting: '建立音轨', recording: '正在采集', draining: '麦克风已释放 · 处理中', released: '麦克风已释放', error: '音源已停止' };
let sharedPromise;
function notice(message = '') { setText('notice', message); $('notice').hidden = !message; }
function report(error) {
  const message = error instanceof ApiError ? error.message + '（' + error.code + '）' : error?.name === 'NotAllowedError' ? permissionMessage('denied') : error?.name === 'NotFoundError' ? permissionMessage('not-found') : '操作未完成。请检查权限、网络或模型状态后重试。';
  notice(message);
}
function captureBusy() { return Boolean(state.controller?.run); }
function updateControls() {
  if (state.viewer) return;
  const gate = recordingGate({ ...state, secure: window.isSecureContext, supported: Boolean(navigator.mediaDevices?.getUserMedia) });
  $('start-mic').disabled = !gate.allowed || captureBusy() || state.actionBusy || state.workspaceSwitching || state.securityBusy || captureGateBusy;
  $('stop-mic').disabled = !['requesting', 'connecting', 'recording'].includes(state.phase);
  setText('recording-reason', gate.reason);
  setText('capture-state', phaseNames[state.phase] ?? '音源状态待确认');
  $('capture-state').classList.toggle('live', state.phase === 'recording');
  const selected = management.isOwner(managementContext());
  const completed = state.session?.completed === true || ['complete', 'completed', 'draining', 'failed'].includes(state.session?.state);
  const canControl = selected || state.session?.permissions?.control === true;
  $('complete-session').disabled = !canControl || captureBusy() || completed || state.actionBusy || state.workspaceSwitching || state.securityBusy || captureGateBusy;
  $('export-session').disabled = !selected || state.actionBusy || state.workspaceSwitching || state.securityBusy || captureGateBusy;
  $('invite-viewer').disabled = !selected || state.actionBusy || state.workspaceSwitching || state.securityBusy || captureGateBusy;
  const deletion = sessionDeletionGate({ ...state, busy: captureBusy() });
  $('delete-session').disabled = !deletion.allowed || state.actionBusy || state.workspaceSwitching || state.securityBusy || captureGateBusy;
  setText('delete-reason', deletion.reason);
  for (const button of $('invite-list').querySelectorAll('button')) button.disabled = !selected || state.actionBusy || state.workspaceSwitching || state.securityBusy || captureGateBusy;
  $('create-session').disabled = !state.user || captureBusy() || state.actionBusy || state.workspaceSwitching || state.securityBusy || captureGateBusy;
  $('refresh-sessions').disabled = !state.user || state.actionBusy || state.workspaceSwitching || state.securityBusy || captureGateBusy;
  $('logout').disabled = false; // Security teardown remains available while a form request is pending.
  for (const item of $('session-list').querySelectorAll('button')) item.disabled = captureBusy() || state.actionBusy || state.workspaceSwitching || state.securityBusy || captureGateBusy;
  syncManagement();
}
function renderModel() {
  const ready = providerIsReady(state.capabilities);
  $('model-card')?.classList.toggle('ready', ready);
  setText('model-status', state.capabilities?.streaming_asr === true ? '在线配置 · 实际粤语未验证；原文实时更新，定稿后等待翻译。' : ready ? '模型已就绪 · 分句识别，原文先显示，译文随后补齐。' : '模型未就绪 · 可创建会话；当前为代码构建阶段，不自动启动模型或录音。');
  updateControls();
}
function renderIdentity() {
  if (state.viewer) return;
  const loggedIn = Boolean(state.user);
  $('auth-panel').hidden = loggedIn;
  $('owner-workspace').hidden = !loggedIn;
  $('transcript-panel').hidden = !loggedIn;
  $('logout').hidden = !loggedIn;
  setText('identity-label', state.user?.display_name || state.user?.email || '未登录');
  updateControls();
}
function renderSessions() {
  const fragment = document.createDocumentFragment();
  for (const session of state.sessions) {
    const item = document.createElement('li');
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'session-item'; button.dataset.sessionId = String(session.id);
    button.setAttribute('aria-current', String(String(session.id) === state.sessionId));
    button.textContent = typeof session.title === 'string' ? session.title : '未命名会话';
    const meta = document.createElement('span'); meta.textContent = stateNames[session.state] ?? '会话'; button.append(meta);
    button.addEventListener('click', () => { void selectSession(String(session.id)).catch(report); });
    item.append(button); fragment.append(item);
  }
  $('session-list').replaceChildren(fragment);
  $('session-list-empty').hidden = state.sessions.length > 0;
  updateControls();
}
function clearInviteLink() {
  $('invite-result').hidden = true; $('invite-link').value = ''; setText('copy-invite', '复制链接');
}
function renderInvites() {
  const fragment = document.createDocumentFragment();
  for (const invite of state.invites.filter(item => item.sessionId === state.sessionId)) {
    const row = document.createElement('li');
    const label = document.createElement('span'); label.textContent = '本页创建的邀请 · ' + invite.id;
    const revoke = document.createElement('button'); revoke.type = 'button'; revoke.className = 'button danger'; revoke.textContent = '撤销此邀请';
    revoke.setAttribute('aria-label', '撤销观看邀请 ' + invite.id);
    revoke.addEventListener('click', () => { void ownerAction('revoke-invite', async current => {
      if (!state.session || state.session.owner_id !== state.user?.id || invite.sessionId !== state.sessionId) return;
      await api(sessionPath(invite.sessionId) + '/invites/' + encodeURIComponent(invite.id), { method: 'DELETE' });
      if (!current()) return;
      state.invites = state.invites.filter(item => item !== invite); clearInviteLink(); renderInvites();
      notice('观看邀请已撤销；该链接及已兑换的观看授权均已失效。');
    }); });
    row.append(label, revoke); fragment.append(row);
  }
  $('invite-list').replaceChildren(fragment);
  $('invite-list').hidden = !$('invite-list').children.length;
  updateControls();
}
function timeLabel(ms) {
  const seconds = Math.floor(Math.max(0, Number(ms) || 0) / 1000);
  return String(Math.floor(seconds / 60)).padStart(2, '0') + ':' + String(seconds % 60).padStart(2, '0');
}
const segmentElements = new Map();
function clearSegments() { state.segments = []; state.partialSegments = []; state.translationDrafts = []; segmentElements.clear(); $('segments').replaceChildren(); }
function renderSegments() {
  const durableKeys = new Set(state.segments.map(segmentKey));
  const visible = [...state.segments, ...state.partialSegments.filter(row => !durableKeys.has(segmentKey(row)))].sort((a, b) => a.start_ms - b.start_ms || segmentKey(a).localeCompare(segmentKey(b)));
  const visibleKeys = new Set(visible.map(segmentKey));
  for (const [key, row] of segmentElements) if (!visibleKeys.has(key)) { row.remove(); segmentElements.delete(key); }
  $('transcript-empty').hidden = visible.length > 0;
  for (const [index, segment] of visible.entries()) {
    const key = segmentKey(segment);
    let row = segmentElements.get(key);
    if (!row) {
      row = document.createElement('li'); row.className = 'segment'; row.dataset.segmentId = segment.segment_id;
      const meta = document.createElement('div'); meta.className = 'segment-meta';
      const texts = document.createElement('div'); texts.className = 'segment-text';
      const source = document.createElement('p'); source.className = 'segment-source'; source.lang = 'zh-Hant-HK';
      texts.append(source);
      const translation = document.createElement('p'); translation.className = 'segment-translation'; translation.lang = 'zh-CN'; texts.append(translation);
      row.append(meta, texts); segmentElements.set(key, row);
    }
    const meta = timeLabel(segment.start_ms) + ' — ' + timeLabel(segment.end_ms) + (segment.track_id ? ' · 音轨 ' + segment.track_id.slice(0, 8) : '');
    if (row.firstChild.textContent !== meta) row.firstChild.textContent = meta;
    const source = row.querySelector('.segment-source');
    if (source.textContent !== segment.source_text) source.textContent = segment.source_text;
    const translated = row.querySelector('.segment-translation');
    const live = state.partialSegments.includes(segment);
    row.classList.toggle('partial', live);
    const value = live ? '识别中…' : segment.translated_text || '等待翻译…';
    if (translated.textContent !== value) translated.textContent = value;
    let reviewed = row.querySelector('.segment-reviewed');
    if (segment.human_edit_version > 0) {
      if (!reviewed) { reviewed = document.createElement('p'); reviewed.className = 'segment-reviewed small'; row.querySelector('.segment-text').append(reviewed); }
      const human = '人工稿 v' + segment.human_edit_version + ' · 原文：' + (segment.reviewed_source_text ?? segment.source_text) + ' · 译文：' + (segment.reviewed_translated_text ?? segment.translated_text ?? '');
      if (reviewed.textContent !== human) reviewed.textContent = human;
    } else reviewed?.remove();
    translated.classList.toggle('translation-pending', !segment.translated_text);
    const draft = live ? state.translationDrafts.find(candidate => segmentKey(candidate) === key) : null;
    let candidate = row.querySelector('.segment-translation-draft');
    if (draft) {
      if (!candidate) { candidate = document.createElement('p'); candidate.className = 'segment-translation-draft small'; candidate.lang = 'zh-CN'; row.querySelector('.segment-text').append(candidate); }
      const text = '机器快译草稿·可修订 · 候选依据：' + (draft.source_basis === 'observed-prefix' ? '观察前缀' : '最长等待') + '；非定稿 · ' + draft.translated_text;
      if (candidate.textContent !== text) candidate.textContent = text;
    } else candidate?.remove();
    // Keep nodes stable so a one-second poll does not repeat unchanged live announcements.
    const ordered = $('segments').children[index];
    if (ordered !== row) $('segments').insertBefore(row, ordered ?? null);
  }
}
function draftProjection(value, partials, durable, tracks) {
  // Empty/absent optional projections also keep legacy no-draft VM fixtures usable.
  if (value === undefined || (Array.isArray(value) && value.length === 0)) return [];
  return translationDrafts(value, state.sessionId, partials, durable, tracks);
}
const unsafeContent = error => /^(invalid_|missing_event_snapshot$|event_history_limit$|event_cursor_regression$)/.test(error?.code ?? '');
function applySnapshot(snapshot) {
  if (!snapshot || String(snapshot.id) !== state.sessionId || !Array.isArray(snapshot.segments) || snapshot.segments.some(row => !row || row.is_final === false)) throw new ApiError('invalid_snapshot', '会话快照格式不完整。', 0);
  const incomingPartials = partialSegments(snapshot.partial_segments, state.sessionId, snapshot.tracks);
  const durable = mergeSegments(state.segments, snapshot.segments);
  const incomingDrafts = draftProjection(snapshot.translation_drafts, incomingPartials, durable, snapshot.tracks);
  // A socket source may advance while a metadata/initial poll is in flight. Preserve
  // only a newer same-key source, never an absent server row or an old source's draft.
  const currentPartials = new Map(state.partialSegments.map(row => [segmentKey(row), row]));
  const partials = incomingPartials.map(row => {
    const current = currentPartials.get(segmentKey(row));
    return current && current.source_revision > row.source_revision ? current : row;
  });
  const attachedDrafts = draftProjection(incomingDrafts, partials, durable, snapshot.tracks);
  // Compare revisions only while the server still supplies an attached candidate.
  // Empty/omitted projections must clear, and a newer draft must pass source binding again.
  const currentDrafts = new Map(state.translationDrafts.map(row => [segmentKey(row), row]));
  const drafts = attachedDrafts.map(row => {
    const current = currentDrafts.get(segmentKey(row));
    if (!current || current.source_revision !== row.source_revision || current.revision <= row.revision) return row;
    const [attached] = draftProjection([current], partials, durable, snapshot.tracks);
    return attached ?? row;
  });
  // Validate all projections before mutation; neither live view is transcript/history input.
  state.session = snapshot;
  state.segments = durable;
  const durableKeys = new Set(durable.map(segmentKey));
  state.partialSegments = partials.filter(row => !durableKeys.has(segmentKey(row)));
  state.translationDrafts = drafts;
  if (state.viewer) state.session = { id: snapshot.id, title: snapshot.title, state: snapshot.state };
  else {
    if (snapshot.capabilities) state.capabilities = snapshot.capabilities;
    setText('session-heading', snapshot.title || '未命名会话');
    setText('session-state', snapshot.completed === true ? '已完成' : stateNames[snapshot.state] ?? '待开始');
    setText('session-meta', '会话 ' + snapshot.id + ' · 版本 ' + (snapshot.version ?? 0));
    const tracks = Array.isArray(snapshot.tracks) ? snapshot.tracks : [];
    const active = tracks.find(track => ['active', 'recording', 'draining'].includes(track.state));
    if (!state.controller?.run && active) setText('track-label', active.id + ' · ' + (active.source_type === 'mic' ? '麦克风' : active.source_type === 'tab' ? '浏览器标签页' : '系统音频'));
    renderModel();
  }
  renderSegments();
  state.pollFailures = 0;
  setText('snapshot-status', '每秒同步 · 刚刚更新');
}
function stopPolling() { clearTimeout(state.polling); state.polling = null; }
function schedulePoll() { stopPolling(); if (state.sessionId) state.polling = setTimeout(() => { void pollEvents(); }, 1000); }
async function pollSnapshot() {
  const id = state.sessionId, selection = state.selection, request = ++state.pollRequest;
  if (!id) return;
  stopPolling();
  try {
    prepareEventFeed();
    await eventFeed.refreshSnapshot(path => api(path, { viewer: state.viewer }));
    if (request === state.pollRequest && selection === state.selection) eventMetadataAt = Date.now();
  } catch (error) {
    if (request !== state.pollRequest || selection !== state.selection) return;
    state.pollFailures++;
    setText('snapshot-status', '同步失败 · 已保留现有字幕');
    if (unsafeContent(error) || [403, 404, 410].includes(error.status) || (state.viewer && error.status === 401)) { clearSelectedContent(); report(error); return; }
    if (!state.viewer && error.status === 401) { expireIdentity(); report(error); return; }
    if (state.pollFailures === 1) report(error);
  } finally { if (request === state.pollRequest && selection === state.selection) schedulePoll(); }
}
async function pollEvents() {
  const id = state.sessionId, selection = state.selection;
  if (!id) return;
  stopPolling(); prepareEventFeed();
  try {
    await eventFeed.poll((path, options) => api(path, { ...options, viewer: state.viewer }));
    if (selection === state.selection && id === state.sessionId && Date.now() - eventMetadataAt >= 15000) {
      await eventFeed.refreshSnapshot(path => api(path, { viewer: state.viewer })); eventMetadataAt = Date.now();
    }
  } catch (error) {
    if (selection === state.selection) { if (unsafeContent(error)) clearSelectedContent(); setText('snapshot-status', '增量同步暂不可用 · 等待重试'); report(error); }
  } finally { if (selection === state.selection) schedulePoll(); }
}
async function selectSession(id) {
  if (state.viewer || captureBusy() || state.actionBusy || state.workspaceSwitching || state.securityBusy || captureGateBusy || !state.user) return;
  clearInputDiagnostics();
  stopPolling(); state.selection++; eventFeed.reset(); trackCreation.reset(); captureInstance = crypto.randomUUID(); state.sessionId = id; state.session = null; clearSegments();
  clearInviteLink(); renderInvites();
  setText('track-label', '尚未建立'); setText('backlog-status', '尚未开始');
  renderSessions(); renderSegments(); await pollSnapshot();
}
async function loadSessions() {
  const stamp = identityStamp(); const result = await api('/v1/sessions');
  if (stamp !== identityStamp() || !state.user) return;
  state.sessions = Array.isArray(result) ? result : Array.isArray(result.sessions) ? result.sessions : [];
  renderSessions();
}
async function refreshCapabilities() {
  const stamp = identityStamp();
  try { const result = await api('/v1/capabilities'); if (stamp !== identityStamp()) return; state.capabilities = result; renderModel(); }
  catch (error) { if (stamp !== identityStamp()) return; state.capabilities = null; renderModel(); throw error; }
}
function expireIdentity() {
  accountCredentialGeneration++; accountSecurity?.clearLogins?.();
  clearInputDiagnostics();
  state.authGeneration++; management.reset(); managementPanel?.reset(); transcriptManager?.reset(); accountSecurity?.reset();
  state.workspaceTicket = null; state.securityTicket = null; state.securityBusy = false; management.securityBusy = false; state.workspaceSwitching = false; state.actionBusy = false; management.switching = false;
  state.csrf = ''; state.user = null; state.tenant = null; state.workspaceRole = ''; state.workspaces = [];
  clearSelectedContent(true); renderIdentity();
}
function setPermission(value) { state.permission = value; setText('mic-permission', permissionMessage(value)); }
function streamState(value) {
  if (state.viewer) return;
  const info = typeof value === 'string' ? { state: value } : value ?? {};
  const backlog = info.queued_ms ?? info.backlog_ms ?? info.buffered_ms;
  if (Number.isFinite(Number(backlog))) setText('backlog-status', Math.round(Number(backlog)) + ' 毫秒待发送');
  else if (['connecting', 'authenticating'].includes(info.state)) setText('backlog-status', '正在连接');
  else if (['ready', 'connected'].includes(info.state)) setText('backlog-status', '连接就绪 · 等待确认');
  else if (['closed', 'ended'].includes(info.state)) setText('backlog-status', '传输已结束');
}
function streamEvent(event) {
  if (state.viewer || (event.session_id && String(event.session_id) !== state.sessionId)) return;
  if (event.type === 'audio.ack') setText('backlog-status', '已接收至 ' + timeLabel(Number(event.accepted_pts_end) / 16) + ' · 信用 ' + (Number(event.credit_ms) || 0) + ' 毫秒');
  if (event.type === 'asr.partial') {
    let partial;
    try { [partial] = partialSegments([event], state.sessionId); } catch { return; }
    if (state.segments.some(row => segmentKey(row) === segmentKey(partial))) return;
    const previous = state.partialSegments.find(row => row.track_id === partial.track_id);
    if (previous && segmentKey(previous) === segmentKey(partial) && (partial.revision <= previous.revision || partial.source_revision < previous.source_revision)) return;
    const next = state.partialSegments.filter(row => row.track_id !== partial.track_id);
    if (next.length >= 64) return;
    state.partialSegments = [...next, partial]; state.translationDrafts = state.translationDrafts.filter(row => row.track_id !== partial.track_id); renderSegments();
  }
  if (event.type === 'translation.partial') {
    let draft;
    try { [draft] = translationDrafts([event], state.sessionId, state.partialSegments, state.segments, state.session?.tracks); } catch { return; }
    if (!draft) return;
    const previous = state.translationDrafts.find(row => row.track_id === draft.track_id);
    if (previous && segmentKey(previous) === segmentKey(draft) && previous.source_revision === draft.source_revision && draft.revision <= previous.revision) return;
    state.translationDrafts = [...state.translationDrafts.filter(row => row.track_id !== draft.track_id), draft]; renderSegments();
  }
  if (['asr.final', 'translation.final'].includes(event.type)) {
    state.segments = mergeSegments(state.segments, [{ ...event, is_final: true }]);
    state.partialSegments = state.partialSegments.filter(row => event.type === 'asr.final' ? row.track_id !== event.track_id : segmentKey(row) !== segmentKey(event));
    state.translationDrafts = state.translationDrafts.filter(row => event.type === 'asr.final' ? row.track_id !== event.track_id : segmentKey(row) !== segmentKey(event));
    renderSegments();
  }
  if (event.type === 'warning') notice('音频服务提示：' + (event.message || event.code || '请检查音源及传输状态。'));
  if (event.type === 'stream.ended') { setText('capture-feedback', '音源已释放，服务端已完成该音轨处理。'); setText('backlog-status', '已处理完毕'); }
}
async function ensureController() {
  sharedPromise ??= Promise.all([import('./shared/audio.mjs'), import('./shared/stream-client.mjs')]);
  const [{ captureMicrophone }, { AudioStreamClient }] = await sharedPromise;
  state.controller = new CaptureController({
    captureMicrophone,
    prepareStream: ({ isCurrent }) => prepareMicrophoneStream({
      api, AudioStreamClient, sessionId: state.sessionId, clientInstance: captureInstance,
      idempotencyKey: trackCreation.begin(identityStamp() + ':' + state.selection + ':' + state.sessionId, { source_type: 'mic', client_instance: captureInstance }).key,
      onGrant: () => trackCreation.reset(), origin: location.origin, isCurrent,
      onTrack: track => setText('track-label', track.id + ' · 麦克风'), onEvent: streamEvent, onState: streamState,
      onError: error => { report(error); void state.controller.stop().catch(() => {}); }
    }),
    onDiagnostics: receiveInputDiagnostics,
    onState: (phase, audioState) => {
      if (['draining', 'released', 'error'].includes(phase) || (phase === 'requesting' && state.phase !== phase)) clearInputDiagnostics();
      state.phase = phase;
      if (phase === 'requesting') setPermission('requesting');
      if (['connecting', 'recording'].includes(phase)) setPermission('granted');
      if (['draining', 'released'].includes(phase)) setPermission('released');
      const native = typeof audioState === 'string' ? audioState : audioState?.state;
      if (['denied', 'revoked', 'ended', 'error', 'interrupted'].includes(native)) { setPermission(native === 'ended' ? 'released' : ['error', 'interrupted'].includes(native) ? 'busy' : native); }
      setText('capture-feedback', ({ requesting: '请在浏览器权限窗口选择是否允许。', connecting: '已授权，正在建立音轨；请等待连接就绪后开始说话。', recording: '正在采集本机麦克风；可随时停止。', draining: '麦克风已释放，正在等待已接收音频完成处理。', released: '麦克风已释放，当前不再采集。', error: '采集已停止，请检查提示后重试。' })[phase] ?? '');
      updateControls();
      if (['released', 'error'].includes(phase)) queueMicrotask(updateControls);
    },
    onError: error => { clearInputDiagnostics(); if (['NotAllowedError', 'SecurityError', 'NotFoundError', 'NotReadableError'].includes(error?.name)) setPermission(microphoneErrorState(error)); report(error); }
  });
}
async function startMicrophone() {
  if (state.viewer || $('start-mic').disabled || state.workspaceSwitching || state.securityBusy || captureGateBusy) return;
  managementPanel?.captureGate?.reset();
  accountSecurity?.clearLogins?.();
  const stamp = identityStamp(), selection = state.selection;
  notice(); state.actionBusy = true; updateControls();
  try {
    await refreshCapabilities();
    if (stamp !== identityStamp() || selection !== state.selection || state.workspaceSwitching || state.securityBusy) return;
    const gate = recordingGate({ ...state, secure: window.isSecureContext, supported: Boolean(navigator.mediaDevices?.getUserMedia) });
    if (!gate.allowed) { notice(gate.reason); return; }
    if (!state.controller) await ensureController();
    if (stamp !== identityStamp() || selection !== state.selection || state.workspaceSwitching || state.securityBusy) return;
    state.actionBusy = false;
    await state.controller.start();
  } catch (error) { if (stamp === identityStamp()) report(error); }
  finally { if (stamp === identityStamp()) state.actionBusy = false; updateControls(); }
}
async function stopMicrophone() {
  managementPanel?.captureGate?.reset();
  if (state.viewer) return;
  accountSecurity?.clearLogins?.();
  clearInputDiagnostics();
  const stamp = identityStamp(), selection = state.selection;
  const stopped = state.controller?.stop(); // Native tracks release inside this call, before awaiting.
  updateControls();
  try { await stopped; if (stamp === identityStamp() && selection === state.selection) await pollSnapshot(); } catch (error) { if (stamp === identityStamp()) report(error); }
  finally { updateControls(); }
}
async function ownerAction(buttonId, action) {
  if (state.viewer || state.actionBusy || state.workspaceSwitching || state.securityBusy || captureGateBusy || !state.user) return;
  const stamp = identityStamp(), selection = state.selection;
  state.actionBusy = true; updateControls(); notice();
  try { await action(() => stamp === identityStamp() && selection === state.selection && Boolean(state.user)); }
  catch (error) { if (stamp !== identityStamp()) return; if (error.status === 401) expireIdentity(); report(error); }
  finally { if (stamp === identityStamp()) state.actionBusy = false; updateControls(); }
}
// Fixed local source disclosure only; not supplied by diagnostics, grants, or session data.
const captureProcessingSummary = '输出格式 cav1-pcm16le-mono16k-v1：16000 Hz · 单声道 PCM16LE，仅约定输出，不证明硬件采样率、音源身份、识别就绪或音质。本地处理（源码说明，未运行验证）：声道算术平均 → 加权面积重采样 browser-weighted-area-v1；无校准抗混叠保证。麦克风采集请求 AEC/NS、禁用 AGC，浏览器实际应用未验证；无应用语音检测。';
function mountCaptureProcessingLabel() {
  if (state.viewer || $('capture-processing-summary')) return;
  const label = document.createElement('p');
  label.id = 'capture-processing-summary'; label.className = 'small muted'; label.textContent = captureProcessingSummary;
  $('mic-permission-card')?.append(label);
}
function bindOwner() {
  mountCaptureProcessingLabel();
  const authMode = mode => { state.authMode = mode; const register = mode === 'register'; $('display-name-field').hidden = !register; $('display-name').required = register; $('registration-note').hidden = !register; $('password').autocomplete = register ? 'new-password' : 'current-password'; $('login-tab').classList.toggle('active', !register); $('register-tab').classList.toggle('active', register); $('login-tab').setAttribute('aria-pressed', String(!register)); $('register-tab').setAttribute('aria-pressed', String(register)); setText('auth-form-heading', register ? '创建本机试用账户' : '登录工作台'); setText('auth-submit', register ? '注册并进入工作台' : '登录'); setText('auth-error', ''); };
  $('login-tab').addEventListener('click', () => authMode('login')); $('register-tab').addEventListener('click', () => authMode('register'));
  $('auth-form').addEventListener('submit', async event => {
    event.preventDefault(); if ($('auth-submit').disabled) return; $('auth-submit').disabled = true; setText('auth-error', '');
    const attempt = ++state.authGeneration; let acceptedStamp = null;
    const current = () => acceptedStamp ? acceptedStamp === identityStamp() : attempt === state.authGeneration;
    try {
      const body = { email: $('email').value.trim(), password: $('password').value, ...(state.authMode === 'register' ? { display_name: $('display-name').value.trim() } : {}) };
      const result = await api('/v1/auth/' + state.authMode, { method: 'POST', body });
      if (attempt !== state.authGeneration) return;
      acceptIdentity(result); acceptedStamp = identityStamp(); $('password').value = ''; notice(); await loadOwnerData();
    } catch (error) { if (current()) setText('auth-error', error instanceof ApiError ? error.message : '登录或注册未完成，请检查输入后重试。'); }
    finally { if (current()) $('auth-submit').disabled = false; }
  });
  $('logout').addEventListener('click', () => {
    clearInputDiagnostics();
    const pending = api('/v1/auth/logout', { method: 'POST', body: {} });
    expireIdentity(); // Clear private text and abort forms before waiting for network logout.
    $('auth-submit').disabled = false;
    const stamp = identityStamp(); void pending.catch(error => { if (stamp === identityStamp()) report(error); });
  });
  $('create-session-form').addEventListener('submit', event => { event.preventDefault(); void ownerAction('create-session', async current => {
    if (captureBusy()) return;
    const body = { title: $('session-title').value.trim(), scenario: $('session-scenario').value, language_pair: 'yue-zh-CN' };
    const operation = sessionCreation.begin(identityStamp(), body);
    const result = await api('/v1/sessions', { method: 'POST', body, idempotencyKey: operation.key });
    if (!current()) return;
    const session = result.session ?? result;
    if (!session.id) throw new ApiError('invalid_session', '新会话响应不完整。', 0);
    sessionCreation.succeed(operation);
    $('session-title').value = ''; await loadSessions();
    if (!current()) return;
    state.actionBusy = false; await selectSession(String(session.id)); $('session-heading').focus?.();
  }); });
  $('refresh-sessions').addEventListener('click', () => { void ownerAction('refresh-sessions', loadSessions); });
  $('refresh-capabilities').addEventListener('click', () => { void refreshCapabilities().catch(report); });
  $('start-mic').addEventListener('click', () => { void startMicrophone(); }); $('stop-mic').addEventListener('click', () => { void stopMicrophone(); });
  $('complete-session').addEventListener('click', () => { void ownerAction('complete-session', async current => {
    if (!state.session || captureBusy()) return;
    const result = await api(sessionPath() + '/complete', { method: 'POST', body: { expected_version: state.session.version } });
    if (!current()) return;
    if (result.id || result.session?.id) applySnapshot(result.session ?? result); await pollSnapshot(); if (current()) await loadSessions();
  }); });
  $('delete-session').addEventListener('click', () => { void ownerAction('delete-session', async current => {
    const deletion = sessionDeletionGate({ ...state, busy: captureBusy() });
    if (!deletion.allowed) { notice(deletion.reason); return; }
    const id = state.sessionId;
    if (!window.confirm('确定永久删除“' + (state.session.title || '未命名会话') + '”？此操作无法恢复。')) return;
    await api(sessionPath(id), { method: 'DELETE' });
    if (!current() || id !== state.sessionId) return;
    clearInputDiagnostics(); stopPolling(); state.selection++; state.sessionId = ''; state.session = null;
    state.invites = state.invites.filter(invite => invite.sessionId !== id); clearInviteLink(); renderInvites(); clearSegments(); renderSegments();
    setText('session-heading', '请选择或创建会话'); setText('session-state', '尚未选择'); setText('session-meta', '会话已删除。'); setText('track-label', '尚未建立'); setText('snapshot-status', '等待会话');
    await loadSessions(); if (current()) notice('空闲会话已删除。');
  }); });
  $('export-session').addEventListener('click', () => { void ownerAction('export-session', async current => {
    if (!state.session) return;
    const format = $('export-format').value === 'json' ? 'json' : 'txt';
    const id = state.sessionId;
    const blob = await api(sessionPath(id) + '/export?format=' + format, { download: true });
    if (current()) downloadTranscript(blob, { sessionId: id, format });
  }); });
  $('invite-viewer').addEventListener('click', () => { void ownerAction('invite-viewer', async current => {
    if (!state.session || state.session.owner_id !== state.user?.id) return;
    const result = await api(sessionPath() + '/invites', { method: 'POST', body: { ttl_seconds: 3600 } });
    if (!current()) return;
    if (!result.invite_secret || !result.invite_id) throw new ApiError('invalid_invite', '邀请响应不完整。', 0);
    state.invites.push({ id: String(result.invite_id), sessionId: state.sessionId }); renderInvites();
    const link = new URL('/view', location.origin); link.hash = new URLSearchParams({ invite: result.invite_secret }).toString(); $('invite-link').value = link.href; $('invite-result').hidden = false; $('invite-link').focus();
  }); });
  $('copy-invite').addEventListener('click', async () => { try { await navigator.clipboard.writeText($('invite-link').value); setText('copy-invite', '已复制'); } catch { $('invite-link').focus(); $('invite-link').select(); notice('请手动复制已选中的邀请链接。'); } });
}
async function bootViewer() {
  document.body.classList.add('viewer'); $('owner-workspace').remove(); $('auth-panel').remove(); $('logout').remove(); $('management-panel').remove(); $('transcript-manager').remove(); $('account-security').remove();
  $('viewer-banner').hidden = false; $('transcript-panel').hidden = false; $('viewer-refresh-note').hidden = false;
  setText('identity-label', '只读观看'); setText('transcript-eyebrow', '获邀会话 · 原文先行，译文随后补齐');
  let secret = new URLSearchParams(location.hash.slice(1)).get('invite');
  // Erase the fragment before networking; only the local variable survives the exchange.
  history.replaceState(null, '', '/view');
  if (!secret) { notice('请重新打开有效的观看邀请链接。刷新后，原有观看授权不会保留。'); setText('snapshot-status', '等待邀请授权'); return; }
  const stamp = identityStamp(), selection = state.selection;
  try {
    const result = await api('/v1/invites/redeem', { method: 'POST', body: { invite_secret: secret } });
    secret = '';
    if (stamp !== identityStamp() || selection !== state.selection) return;
    if (!result.viewer_token || !result.session_id) throw new ApiError('invalid_grant', '观看授权响应不完整。', 0);
    state.viewerToken = result.viewer_token; state.sessionId = String(result.session_id); await pollSnapshot();
  } catch (error) { secret = ''; if (stamp === identityStamp() && selection === state.selection) report(error); }
}
async function bootOwner() {
  mountManagement(); bindOwner(); renderIdentity();
  if (!window.isSecureContext) setPermission('insecure'); else if (!navigator.mediaDevices?.getUserMedia) setPermission('unsupported');
  const bootStamp = identityStamp(); let acceptedStamp = null;
  try { const result = await api('/v1/auth/me'); if (bootStamp !== identityStamp()) return; acceptIdentity(result); acceptedStamp = identityStamp(); await loadOwnerData(); }
  catch (error) { if ((acceptedStamp ?? bootStamp) !== identityStamp()) return; if (error.status !== 401) report(error); renderIdentity(); }
  if (navigator.permissions?.query) {
    try { const permission = await navigator.permissions.query({ name: 'microphone' }); if (state.permission === 'idle') setPermission(permission.state); permission.addEventListener('change', () => { if (permission.state === 'denied') { setPermission('revoked'); void state.controller?.stop().catch(() => {}); } else if (!captureBusy()) setPermission(permission.state); }); } catch { /* Permission queries are optional; capture still requires an explicit click. */ }
  }
}
window.addEventListener('visibilitychange', () => { if (document.hidden) accountSecurity?.clearLogins?.(); });
window.addEventListener('pagehide', () => { accountCredentialGeneration++; managementPanel?.captureGate?.reset(); clearInputDiagnostics(); state.authGeneration++; state.selection++; eventFeed.destroy(); state.workspaceTicket = null; state.securityTicket = null; management.destroy(); managementPanel?.destroy(); transcriptManager?.destroy(); accountSecurity?.destroy(); state.controller?.releaseImmediately(); stopPolling(); clearSegments(); state.viewerToken = ''; state.csrf = ''; const invitation = $('invite-link'); if (invitation) invitation.value = ''; });
void (state.viewer ? bootViewer() : bootOwner()).catch(report);
