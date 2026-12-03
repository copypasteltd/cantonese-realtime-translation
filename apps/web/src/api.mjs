export class ApiError extends Error {
  constructor(code, message, status) { super(message); this.name = 'ApiError'; this.code = code; this.status = status; }
}
const errorMessages = {
  invalid_current_password: '当前密码不正确；账户尚未退出，请核对后重试。', account_security_conflict: '账户安全状态已改变，请重新登录后再操作。', password_unchanged: '新密码不能与当前密码相同。', invalid_password: '密码格式无效，请检查长度和字符。',
  invalid_auth: '登录已失效，请重新登录。', authentication_required: '请先登录。', invalid_credentials: '邮箱或密码不正确。',
  csrf_invalid: '操作授权已失效，请重新登录后重试。', origin_forbidden: '当前页面来源未获授权，请使用配置的安全入口。',
  forbidden: '无权执行此操作。', session_not_found: '会话不存在或无权访问，请刷新会话列表。',
  session_not_idle: '会话并非空闲状态，不能删除；请等待采集与收尾结束。', session_completed_or_draining: '会话已完成或正在收尾，请创建新会话。',
  version_conflict: '会话已更新，请刷新后重试。', track_not_found: '音轨已不存在，请重新开始采集。', track_limit: '当前会话音轨已满，请先停止其他音轨。',
  stream_scope_mismatch: '音轨授权不属于当前登录或页面，请重新开始采集。', stream_ending: '音轨正在结束，不能继续续签。',
  session_duration_exceeded: '本次会话已达到时长上限，请创建新会话。', inference_not_ready: '模型未就绪，暂不能开始采集。',
  owner_track_capacity: '当前账户的采集音轨已满，请先停止其他采集。', global_track_capacity: '服务的采集容量已满，请稍后重试。',
  invite_invalid: '观看邀请已过期或已撤销，请向所有者获取新邀请。', invite_not_found: '观看邀请不存在或已移除。',
  rate_limited: '操作过于频繁，请稍后重试。', registration_disabled: '当前入口未开放注册。',
  registration_unavailable: '暂时无法注册此账户，请检查输入或稍后重试。', invalid_identity: '账户资料格式不正确，请检查输入。',
  membership_required: '当前工作区成员资格已失效，请切回个人工作区。', workspace_changed: '工作区已切换，请刷新后重试。', workspace_admin_required: '此操作仅限工作区管理员。',
  content_unavailable: '会话内容已到期或不可访问，已清除当前页面内容。', edit_version_conflict: '人工稿已被更新，请先重载版本；当前草稿未自动覆盖。',
  glossary_version_conflict: '术语表已被更新，请先重新加载再保存。', glossary_active_confirmation_required: '会话正在采集，请明确确认后续片段使用新术语。',
  idempotency_conflict: '同一创建操作键的内容已改变，请核对原操作。', idempotency_result_unavailable: '原音轨已经连接、结束或过期；不会自动创建第二条音轨，请刷新并核对。', idempotency_resource_deleted: '原创建资源已删除，不会通过重试重新创建。',
  last_admin_required: '工作区必须保留至少一名管理员。', transcript_too_large: '字幕记录过大，当前单次导出超过上限。'
};
export function apiErrorMessage(code, message, status) {
  if (typeof message === 'string' && /[\u3400-\u9fff]/u.test(message)) return message;
  return errorMessages[code] ?? ({ 401: '登录或观看授权已失效，请重新授权。', 403: '无权执行此操作。', 404: '请求的资源不存在或无权访问。', 409: '资源状态已改变，请刷新后重试。', 422: '提交的信息格式不正确，请检查输入。', 429: '操作过于频繁，请稍后重试。', 503: '服务暂未就绪，请稍后重试。' })[status] ?? '请求未完成，请稍后重试。';
}
export function createApiClient({ fetchImpl = globalThis.fetch, getCsrf = () => '', getViewerToken = () => '' } = {}) {
  return async function request(path, { method = 'GET', body, viewer = false, download = false, signal, idempotencyKey } = {}) {
    if (!path.startsWith('/v1/')) throw new Error('仅允许同源版本化 API。');
    if (viewer) {
      const allowedSnapshot = new RegExp('^/v1/sessions/[A-Za-z0-9_-]{1,128}$').test(path);
      const eventPath = path.split('?');
      const allowedEvents = eventPath.length === 2 && new RegExp('^/v1/sessions/[A-Za-z0-9_-]{1,128}/events$').test(eventPath[0]) && /^(after=)(0|[1-9][0-9]{0,18})&limit=100$/.test(eventPath[1]);
      if (method !== 'GET' || (!allowedSnapshot && !allowedEvents)) throw new Error('观看授权仅可读取会话快照和有界事件。');
    }
    const headers = { Accept: download ? 'text/plain, application/json' : 'application/json' };
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    if (idempotencyKey !== undefined) {
      const creation = path === '/v1/sessions' || new RegExp('^/v1/sessions/[A-Za-z0-9_-]{1,128}/tracks$').test(path);
      if (viewer || method !== 'POST' || !creation || typeof idempotencyKey !== 'string' || !/^[A-Za-z0-9_-]{16,128}$/.test(idempotencyKey)) throw new Error('创建操作键格式或作用域无效。');
      headers['Idempotency-Key'] = idempotencyKey;
    }
    if (viewer) {
      const token = getViewerToken();
      if (!token) throw new ApiError('viewer_missing', '观看授权已清除，请重新打开邀请链接。', 401);
      headers.Authorization = 'Bearer ' + token;
    } else if (!['GET', 'HEAD'].includes(method) && getCsrf()) headers['X-CSRF-Token'] = getCsrf();
    const abort = new AbortController();
    let timedOut = false;
    const cancel = () => abort.abort();
    signal?.addEventListener('abort', cancel, { once: true });
    if (signal?.aborted) cancel();
    const timer = setTimeout(() => { timedOut = true; abort.abort(); }, 15000);
    try {
      if (abort.signal.aborted) throw Object.assign(new Error('请求已取消。'), { name: 'AbortError' });
      const response = await fetchImpl(path, { method, headers, credentials: viewer ? 'omit' : 'same-origin', cache: 'no-store', signal: abort.signal, ...(body !== undefined ? { body: JSON.stringify(body) } : {}) });
      if (!response.ok) {
        const payload = await response.json().catch(() => ({}));
        const code = typeof payload?.error?.code === 'string' && /^[a-z][a-z0-9_]{0,79}$/.test(payload.error.code) ? payload.error.code : 'request_failed';
        throw new ApiError(code, apiErrorMessage(code, payload?.error?.message, response.status), response.status);
      }
      if (download) {
        const blob = await response.blob();
        if (abort.signal.aborted) throw Object.assign(new Error('请求已取消。'), { name: 'AbortError' });
        if (download === 'metadata') {
          const version = response.headers?.get?.('X-Result-Version') ?? '';
          return { blob, resultVersion: /^[a-f0-9]{64}$/i.test(version) ? version : '', contentDisposition: response.headers?.get?.('Content-Disposition') ?? '' };
        }
        return blob;
      }
      if (response.status === 204) return {};
      return await response.json();
    } catch (error) {
      if (error?.name === 'AbortError') throw new ApiError(timedOut ? 'request_timeout' : 'request_cancelled', timedOut ? '请求超时，请检查连接后重试。' : '请求已取消。', 0);
      if (error instanceof TypeError) throw new ApiError('network_error', '无法连接服务，请检查本机服务是否启动。', 0);
      throw error;
    } finally { clearTimeout(timer); signal?.removeEventListener('abort', cancel); }
  };
}
export function streamUrl(path, origin) {
  const base = new URL(origin);
  const url = new URL(path, base);
  const isLoopback = ['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname);
  const expected = base.protocol === 'https:' ? 'wss:' : 'ws:';
  if (url.protocol === 'https:' || url.protocol === 'http:') url.protocol = expected;
  if (url.host !== base.host || url.protocol !== expected || url.username || url.password || url.search || url.hash || (url.protocol === 'ws:' && !isLoopback)) throw new Error('音频连接必须使用同源安全地址，且不得在地址中携带凭据。');
  return url.href;
}
