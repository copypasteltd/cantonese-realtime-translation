const own = (object, field) => Object.prototype.hasOwnProperty.call(object, field);
const revision = value => Number.isSafeInteger(Number(value)) && Number(value) >= 0 ? Number(value) : 0;
const text = value => typeof value === 'string' ? value : '';
export function segmentKey(segment) {
  const id = segment?.segment_id ?? segment?.id;
  return typeof id === 'string' || typeof id === 'number' ? String(segment.track_id ?? '') + ':' + id : null;
}
/** Merge only documented text fields. A newer source invalidates its old translation. */
export function mergeSegments(previous = [], incoming = []) {
  const rows = new Map(previous.filter(row => segmentKey(row)).map(row => [segmentKey(row), { ...row }]));
  for (const next of Array.isArray(incoming) ? incoming : []) {
    const key = segmentKey(next);
    if (!key) continue;
    const current = rows.get(key);
    const sourceRevision = revision(next.source_revision ?? next.revision);
    const nextRevision = revision(next.revision);
    if (current && (sourceRevision < current.source_revision || (sourceRevision === current.source_revision && nextRevision < current.revision))) continue;
    const changedSource = !current || sourceRevision > current.source_revision;
    const row = { ...current, segment_id: String(next.segment_id ?? next.id), track_id: text(next.track_id),
      source_revision: sourceRevision, revision: nextRevision,
      start_ms: Number.isFinite(Number(next.start_ms)) ? Math.max(0, Number(next.start_ms)) : current?.start_ms ?? 0,
      end_ms: Number.isFinite(Number(next.end_ms)) ? Math.max(0, Number(next.end_ms)) : current?.end_ms ?? 0,
      source_text: own(next, 'source_text') ? text(next.source_text) : current?.source_text ?? '',
      translated_text: changedSource ? '' : current?.translated_text ?? '',
      is_final: next.is_final ?? current?.is_final ?? false };
    if (own(next, 'translated_text') && sourceRevision === row.source_revision) row.translated_text = text(next.translated_text);
    // Human editions have their own monotonic clock, independent of model revisions.
    const humanVersion = revision(next.human_edit_version);
    if (humanVersion > 0 && humanVersion >= revision(current?.human_edit_version)) {
      row.human_edit_version = humanVersion;
      if (own(next, 'reviewed_source_text')) row.reviewed_source_text = text(next.reviewed_source_text);
      if (own(next, 'reviewed_translated_text')) row.reviewed_translated_text = text(next.reviewed_translated_text);
    }
    if (own(next, 'translation_state')) row.translation_state = text(next.translation_state);
    rows.set(key, row);
  }
  return [...rows.values()].sort((a, b) => a.start_ms - b.start_ms || segmentKey(a).localeCompare(segmentKey(b)));
}
export function providerIsReady(capabilities) {
  if (!capabilities || capabilities.ready === false || capabilities.status === 'not_ready') return false;
  if (capabilities.ready === true) return true;
  if (capabilities.provider_ready === true || capabilities.inference_ready === true) return true;
  const provider = capabilities.inference ?? capabilities.provider;
  return provider?.ready === true && provider?.status !== 'not_ready';
}
export function recordingGate({ viewer = false, user, session, capabilities, secure, supported, phase = 'idle' }) {
  if (viewer) return { allowed: false, reason: '观看模式不提供录音控制。' };
  if (!user) return { allowed: false, reason: '请先登录。' };
  if (!session) return { allowed: false, reason: '请先创建或选择会话。' };
  if (own(session, 'capture_paused') && typeof session.capture_paused !== 'boolean') return { allowed: false, reason: '会话准入状态无效，请刷新后核对。' };
  if (session.capture_paused === true) return { allowed: false, reason: '新音轨准入已暂停；恢复准入后仍需明确开始新的音轨。' };
  if (session.permissions?.capture === false) return { allowed: false, reason: '当前会话未授予您采集音轨的权限。' };
  if (session.expires_at != null && Number(session.expires_at) * 1000 <= Date.now()) return { allowed: false, reason: '当前会话内容已到期，请创建新会话。' };
  if (session.completed === true || ['complete', 'completed', 'draining', 'deleted', 'failed'].includes(session.state)) return { allowed: false, reason: '当前会话已完成或正在收尾，请创建新会话。' };
  if (!providerIsReady(capabilities)) return { allowed: false, reason: '模型未就绪。可以创建会话，但暂不能开始录音。' };
  if (!secure) return { allowed: false, reason: '麦克风需要 HTTPS 或本机安全上下文。' };
  if (!supported) return { allowed: false, reason: '当前浏览器不支持麦克风采集。' };
  if (!['idle', 'released', 'error'].includes(phase)) return { allowed: false, reason: '请等待当前音源释放或处理结束。' };
  return { allowed: true, reason: '开始后仅采集您授权的本机麦克风。' };
}
/** UI gate mirrors DELETE's owner + strictly idle precondition; API remains authoritative. */
export function sessionDeletionGate({ viewer = false, user, session, busy = false }) {
  if (viewer || !user?.id || !session?.id || session.owner_id !== user.id) return { allowed: false, reason: '仅会话所有者可删除会话。' };
  if (session.state !== 'idle' || busy || session.tracks?.some(track => track.state !== 'ended')) return { allowed: false, reason: '只能删除空闲会话；采集或收尾中不可删除。' };
  return { allowed: true, reason: '删除后无法恢复，请先确认所选会话。' };
}
export function permissionMessage(state) {
  return ({ idle: '尚未申请 · 点击开始后由浏览器询问', prompt: '尚未申请 · 点击开始后由浏览器询问', requesting: '正在请求麦克风权限', granted: '已授权', denied: '权限被拒绝 · 请在站点权限中允许麦克风后重试', revoked: '权限已撤销 · 音源已停止', 'not-found': '未找到麦克风 · 请连接设备后重试', busy: '麦克风不可用 · 请检查设备是否被占用', insecure: '需要 HTTPS 或本机安全上下文', unsupported: '当前浏览器不支持麦克风采集', released: '已释放麦克风 · 当前不采集' })[state] ?? '麦克风状态待确认';
}
export function microphoneErrorState(error) {
  if (error?.name === 'NotAllowedError' || error?.name === 'SecurityError') return 'denied';
  if (error?.name === 'NotFoundError' || error?.name === 'DevicesNotFoundError') return 'not-found';
  return 'busy';
}
/** Native stop is synchronous; final PCM flush precedes end/drain/close. */
export class CaptureController {
  constructor({ captureMicrophone, prepareStream, onState = () => {}, onError = () => {}, onDiagnostics = () => {} }) {
    Object.assign(this, { captureMicrophone, prepareStream, onState, onError, onDiagnostics });
    this.run = null;
    this.phase = 'idle';
  }
  isCurrent(run) { return this.run === run && !run.invalidated; }
  setPhase(phase, run) {
    if (run && !this.isCurrent(run)) return;
    this.phase = phase; this.onState(phase);
  }
  closeStream(run) {
    run.streamReady = false;
    if (run.stream && !run.streamClosed) { run.streamClosed = true; run.stream.close(); }
  }
  release(run) {
    const microphone = run.microphone; run.microphone = null;
    if (microphone) {
      try { run.releasing = Promise.resolve(microphone.stop()).finally(() => { run.accepting = false; }); }
      catch (error) { run.accepting = false; run.releasing = Promise.reject(error); }
    }
    return run.releasing ?? Promise.resolve();
  }
  flushPending(run) {
    if (!this.isCurrent(run) || !run.streamReady) return;
    while (run.pending.length) {
      const samples = run.pending.shift(); run.pendingSamples -= samples.length;
      run.stream.sendSamples(samples);
    }
  }
  drain(run) {
    if (run.invalidated) { this.closeStream(run); return run.releasing ?? Promise.resolve(); }
    if (!run.stream) return run.releasing ?? Promise.resolve();
    if (!run.draining) run.draining = (async () => {
      try {
        await run.releasing; await run.connecting;
        if (run.invalidated) return;
        this.flushPending(run); await run.stream.end();
      } finally { this.closeStream(run); }
    })();
    return run.draining;
  }
  async start() {
    if (this.run) return false;
    const run = { active: true, invalidated: false, accepting: true, microphone: null, stream: null, streamReady: false, streamClosed: false,
      connecting: null, releasing: null, draining: null, starting: true, pending: [], pendingSamples: 0, failure: null };
    this.run = run;
    this.setPhase('requesting', run);
    try {
      run.microphone = await this.captureMicrophone({
        // Authorized native capture may report before WebSocket preflight completes.
        onDiagnostics: report => {
          if (!this.isCurrent(run) || !run.active || !['requesting', 'connecting', 'recording'].includes(this.phase)) return;
          this.onDiagnostics(report);
        },
        onSamples: samples => {
          if (!this.isCurrent(run) || !run.accepting) return;
          try {
            if (run.streamReady) run.stream.sendSamples(samples);
            else {
              if (!(samples instanceof Int16Array) || samples.length > 3200) throw new Error('麦克风输出格式不正确，已停止采集。');
              if (run.pendingSamples + samples.length > 32000) throw Object.assign(new Error('音频连接等待超过两秒缓冲上限，已停止采集。请检查连接后重新开始；本次音频不完整。'), { code: 'preflight_overflow' });
              run.pending.push(samples.slice()); run.pendingSamples += samples.length;
              this.onState(this.phase, { state: 'preflight', buffered_ms: run.pendingSamples / 16 });
            }
          } catch (error) {
            if (!run.failure) { run.failure = error; this.onError(error); }
            run.accepting = false;
            if (this.isCurrent(run)) void this.stop().catch(() => {});
          }
        },
        onState: value => {
          if (!this.isCurrent(run) || !run.active) return;
          this.onState(this.phase, value);
          const native = typeof value === 'string' ? value : value?.state;
          if (['interrupted', 'ended', 'error', 'denied', 'revoked'].includes(native) && run.active) {
            this.onError(value?.error ?? Object.assign(new Error('麦克风音源已中断，已停止采集并处理已接收音频。'), { code: 'source_interrupted' }));
            if (this.isCurrent(run)) void this.stop().catch(() => {});
          }
        }
      });
      if (!this.isCurrent(run) || !run.active) { await this.release(run); if (run.failure && this.isCurrent(run)) throw run.failure; return false; }
      this.setPhase('connecting', run);
      if (!this.isCurrent(run) || !run.active) return false;
      run.stream = await this.prepareStream({ isCurrent: () => this.isCurrent(run) });
      // Hard release detaches this run synchronously; never connect a late prepared stream.
      if (!this.isCurrent(run)) { this.closeStream(run); return false; }
      run.connecting = Promise.resolve(run.stream.connect()).then(() => {
        if (!this.isCurrent(run)) { this.closeStream(run); return; }
        run.streamReady = true; this.flushPending(run);
      });
      await run.connecting;
      if (!this.isCurrent(run)) { this.closeStream(run); return false; }
      if (run.failure) throw run.failure;
      if (!run.active) { await this.drain(run); return false; }
      this.setPhase('recording', run);
      return true;
    } catch (error) {
      run.active = false;
      if (this.isCurrent(run)) this.setPhase('error', run);
      this.release(run);
      try { await this.drain(run); } catch { /* Keep the original failure. */ }
      if (this.isCurrent(run) && run.failure !== error) this.onError(error);
      return false;
    } finally {
      run.starting = false;
      if (!run.active && this.run === run) { this.run = null; if (this.phase !== 'error') this.setPhase('released'); }
    }
  }
  stop() {
    const run = this.run;
    if (!run) return Promise.resolve();
    run.active = false;
    this.release(run);
    this.setPhase(run.stream ? 'draining' : 'released', run);
    return this.drain(run).catch(error => {
      if (this.isCurrent(run)) { this.setPhase('error', run); this.onError(error); }
      throw error;
    }).finally(() => {
      if (!run.starting && this.run === run) { this.run = null; if (this.phase !== 'error') this.setPhase('released'); }
    });
  }
  releaseImmediately() {
    const run = this.run;
    if (!run) return;
    // Invalidate before any native stop/stream close callback can fire (logout/pagehide).
    this.run = null; run.invalidated = true; run.active = false; run.accepting = false;
    run.pending = []; run.pendingSamples = 0;
    this.setPhase('released');
    void this.release(run).catch(() => {});
    try { this.closeStream(run); } catch { /* The detached run must never block a new one. */ }
  }
}
