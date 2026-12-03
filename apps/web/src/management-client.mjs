/** Scope-bound UI requests. No cookies/tokens are stored by this controller. */
const object = value => value && typeof value === 'object' ? value : {};
function snapshot(context = {}) {
  const session = context.session ? { ...context.session, permissions: { ...object(context.session.permissions) },
    tracks: (context.session.tracks ?? []).map(row => ({ ...row })), segments: (context.session.segments ?? []).map(row => ({ ...row })) } : null;
  return { ...context, viewer: context.viewer === true, user: context.user ? { ...context.user } : null,
    tenant: context.tenant ? { ...context.tenant } : null, session,
    captureBusy: context.captureBusy === true, actionBusy: context.actionBusy === true };
}
export function managementScope(context = {}) {
  const permissions = object(context.session?.permissions);
  return JSON.stringify([context.viewer === true, context.user?.id ?? '', context.tenant?.id ?? '', context.session?.id ?? '',
    context.selection ?? 0, context.workspaceRole ?? '', context.session?.owner_id ?? '',
    ['owner','read','capture','control','export','edit'].map(key => permissions[key] ?? null)]);
}
export function isSessionOwner(context = {}) {
  return Boolean(!context.viewer && context.user?.id && context.tenant?.id && context.session?.id &&
    context.session.owner_id === context.user.id && context.session.tenant_id === context.tenant.id &&
    context.session.permissions?.owner !== false);
}
export function isWorkspaceAdmin(context = {}) {
  return Boolean(!context.viewer && context.user?.id && context.tenant?.id && context.workspaceRole === 'org_admin');
}
export class ManagementClient {
  constructor(api) {
    if (typeof api !== 'function') throw new TypeError('管理接口未配置。');
    this.api = api; this.context = snapshot(); this.scope = managementScope(this.context); this.slots = new Map(); this.destroyed = false;
  }
  setContext(context) {
    if (this.destroyed) return;
    const next = snapshot(context), scope = managementScope(next);
    if (scope !== this.scope) { this.reset(); this.scope = scope; }
    this.context = next;
  }
  isOwner(context = this.context) { return isSessionOwner(context); }
  isAdmin(context = this.context) { return isWorkspaceAdmin(context); }
  sessionPath(context = this.context) {
    if (!context.session?.id) throw new Error('请先选择会话。');
    return '/v1/sessions/' + encodeURIComponent(context.session.id);
  }
  cancelExcept(slot) { for (const key of [...this.slots.keys()]) if (key !== slot) this.cancel(key); }
  cancel(slot) {
    const current = this.slots.get(slot);
    if (current) { current.abort.abort(); this.slots.delete(slot); }
  }
  reset() { for (const slot of [...this.slots.keys()]) this.cancel(slot); }
  destroy() { this.reset(); this.destroyed = true; this.context = snapshot(); this.scope = managementScope(this.context); }
  async run(slot, guard, operation, apply) {
    if (this.destroyed || (this.switching && slot !== 'workspace-switch') || (this.securityBusy && !['account-password', 'account-revokeall'].includes(slot)) || typeof guard !== 'function' || !guard(this.context)) return undefined;
    if (typeof slot !== 'string' || !slot || slot.length > 100 || typeof operation !== 'function') throw new TypeError('管理操作格式无效。');
    this.cancel(slot);
    const ticket = { abort: new AbortController(), scope: this.scope };
    const context = snapshot(this.context);
    this.slots.set(slot, ticket);
    const current = () => !this.destroyed && !ticket.abort.signal.aborted && this.scope === ticket.scope && this.slots.get(slot) === ticket;
    const allowed = () => current() && Boolean(guard(this.context));
    const stale = () => Object.assign(new Error('管理操作范围已改变。'), { name: 'AbortError' });
    const request = async (path, options = {}) => {
      if (!allowed()) throw stale();
      const response = await this.api(path, { ...options, signal: ticket.abort.signal });
      if (!allowed()) throw stale();
      return response;
    };
    try {
      const result = await operation(request, context);
      if (!allowed()) return undefined;
      if (typeof apply === 'function') await apply(result, context);
      return result;
    } catch (error) {
      if (!allowed() || ticket.abort.signal.aborted) return undefined;
      throw error;
    } finally {
      if (this.slots.get(slot) === ticket) this.slots.delete(slot);
    }
  }
}
