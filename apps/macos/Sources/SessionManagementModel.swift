import Foundation
import Combine

// Explicit MainActor cards only. Polling may revoke authority but never loads/replaces a draft.
@MainActor final class SessionManagementModel: ObservableObject {
    struct Context {
        let owner: NativeAPI
        let identity: UUID
        let tenantID: String
        let sessionID: String
        let isCurrentAccount: @MainActor () -> Bool
        let isCurrent: @MainActor () -> Bool
        let canUse: @MainActor (SessionManagementCard, Bool) -> Bool
        let authorityFailure: @MainActor (Error) -> Void
        let contentExpired: @MainActor () -> Void
    }
    @Published private(set) var roles: SessionRoleDocument?
    @Published private(set) var roleReceipt: SessionRoleRow?
    @Published private(set) var glossary: SessionGlossaryDocument?
    @Published private(set) var retention: SessionRetentionDocument?
    @Published private(set) var glossaryReceipt: SessionGlossaryDocument?
    @Published private(set) var retentionReceipt: SessionRetentionDocument?
    var effectiveGlossary: SessionGlossaryDocument? { glossaryReceipt ?? glossary }
    var currentRetention: SessionRetentionDocument? { retentionReceipt ?? retention }
    @Published var roleUserID = "" { didSet { roleConfirmed = false } }
    @Published var role: SessionGrantRole = .viewer { didSet { roleConfirmed = false } }
    @Published var revoked = false { didSet { roleConfirmed = false } }
    @Published var roleConfirmed = false
    @Published private(set) var existingRole = false
    @Published var glossaryMode: SessionGlossaryMode = .inherit
    @Published var glossaryText = ""
    @Published var daysText = ""
    @Published private(set) var requiresReload = Set<SessionManagementCard>()
    @Published private(set) var busy = false
    @Published private(set) var status = "Load each card explicitly. Management is memory only."
    private struct Load {
        let token: UUID
        let expiresAt: Date
        let identity: UUID
        let tenantID: String
        let sessionID: String
    }
    private var loads: [SessionManagementCard: Load] = [:]
    private var context: Context?
    private var task: Task<Void, Never>?
    private var serial: UInt64 = 0
    private var busyOwner: UUID?

    static func hasOwnerRead(_ value: NativeSnapshot?) -> Bool {
        value?.permissions?.owner == true && value?.permissions?.read == true && value?.tenantID != nil
    }
    static func ownerReadAllowed(_ value: NativeSnapshot?) -> Bool {
        hasOwnerRead(value) && value?.expiryKnown == true && value?.expired == false
    }
    static func mutationAllowed(_ value: NativeSnapshot?, glossary: Bool = false) -> Bool {
        ownerReadAllowed(value) && value?.state == "idle" && value?.tracks.allSatisfy({ $0.state == "ended" }) == true && (!glossary || value?.completed == false)
    }
    func loaded(_ card: SessionManagementCard) -> Bool { loads[card] != nil }
    private func writableLoad(_ card: SessionManagementCard) -> Load? {
        guard !busy, !requiresReload.contains(card), let value = loads[card], Date() < value.expiresAt else { return nil }
        return value
    }
    var roleExpected: Int? {
        guard let rows = roles?.roles, (try? SessionManagementValidation.identifier(roleUserID)) != nil else { return nil }
        let found = rows.first { $0.userID == roleUserID && $0.role == role }
        if existingRole { return found?.version }
        return found == nil ? 0 : nil // New user+role is explicitly version zero only.
    }
    var canSaveRole: Bool {
        writableLoad(.roles) != nil && roleConfirmed && roleExpected.map { $0 <= SessionManagementValidation.maximumExpectedVersion } == true
    }
    var canSaveGlossary: Bool {
        writableLoad(.glossary) != nil && (glossary?.version ?? SessionManagementValidation.maximumVersion) <= SessionManagementValidation.maximumExpectedVersion && (glossaryMode == .inherit || (try? SessionManagementValidation.parseGlossaryText(glossaryText)) != nil)
    }
    var canSaveRetention: Bool {
        writableLoad(.retention) != nil && retention?.unavailable == false && (retention?.version ?? SessionManagementValidation.maximumVersion) <= SessionManagementValidation.maximumExpectedVersion && (try? SessionManagementValidation.retentionDays(daysText)) != nil
    }
    private func cancelRequest() {
        serial &+= 1; task?.cancel(); task = nil
        context?.owner.invalidateManagementRequests(); busyOwner = nil; busy = false
    }
    private func clearCard(_ card: SessionManagementCard) {
        loads.removeValue(forKey: card); requiresReload.remove(card)
        switch card {
        case .roles: roles = nil; roleReceipt = nil; roleUserID = ""; role = .viewer; revoked = false; roleConfirmed = false; existingRole = false
        case .glossary: glossary = nil; glossaryReceipt = nil; glossaryMode = .inherit; glossaryText = ""
        case .retention: retention = nil; retentionReceipt = nil; daysText = ""
        }
    }
    func clearPrivate() {
        cancelRequest()
        for card in SessionManagementCard.allCases { clearCard(card) }
        context = nil; status = "Management cleared. Load explicitly."
    }
    func contentBecameUnavailable() {
        clearCard(.roles); clearCard(.glossary); requiresReload.insert(.retention)
    }
    func observeSnapshot(_ value: NativeSnapshot) {
        if !Self.hasOwnerRead(value) { clearPrivate(); return }
        if !Self.ownerReadAllowed(value) {
            context?.owner.expireManagementContent()
            // Known expiry drops private terms/user IDs; scoped retention metadata may remain read-only.
            if busy { cancelRequest() }
            clearCard(.roles); clearCard(.glossary); requiresReload.insert(.retention)
            status = "Content expired. Retention metadata is read-only; Load retention remains explicit."
        }
    }
    func chooseRole(_ row: SessionRoleRow) {
        guard !busy, !requiresReload.contains(.roles) else { return }
        roleUserID = row.userID; role = row.role; revoked = row.revoked; existingRole = true; roleConfirmed = false
    }
    func newRole() {
        guard !busy, !requiresReload.contains(.roles) else { return }
        roleUserID = ""; role = .viewer; revoked = false; existingRole = false; roleConfirmed = false
    }
    private func begin(_ ctx: Context, message: String) -> (UInt64, UUID) {
        serial &+= 1; context = ctx; let ticket = UUID(); busyOwner = ticket; busy = true; status = message
        return (serial, ticket)
    }
    private func ownsResult(_ ctx: Context, card: SessionManagementCard, expected: UInt64, ticket: UUID) -> Bool {
        ctx.isCurrent() && context?.owner === ctx.owner && context?.identity == ctx.identity && context?.tenantID == ctx.tenantID && context?.sessionID == ctx.sessionID && serial == expected && busyOwner == ticket && !Task.isCancelled && ctx.canUse(card, false)
    }
    private func release(_ ctx: Context, expected: UInt64, ticket: UUID) {
        guard ctx.isCurrent(), serial == expected, busyOwner == ticket else { return }
        busy = false; busyOwner = nil; task = nil
    }
    private func failure(_ error: Error, ctx: Context, card: SessionManagementCard, expected: UInt64, ticket: UUID, saving: Bool) {
        guard ctx.isCurrentAccount() else { return }
        if let failure = error as? NativeFailure {
            switch failure {
            case .loginRequired, .rejected(401, _): ctx.authorityFailure(error); return
            default: break
            }
        }
        guard ctx.isCurrent() else { return } // Full parent API/account/tenant/SID fence for resource authority.
        if let failure = error as? NativeFailure {
            switch failure {
            case .rejected(403, _), .rejected(404, _), .rejected(410, _):
                ctx.authorityFailure(error); return // Before operation/token/cancel/canUse; API may already have invalidated itself.
            default: break
            }
        }
        guard ownsResult(ctx, card: card, expected: expected, ticket: ticket) else { return }
        if saving { requiresReload.insert(card); status = "Save not confirmed or conflicted. Draft and loaded version retained for copying. Reload explicitly before another Save." }
        else { status = "Load failed bounded validation. No unvalidated management content was shown." }
    }
    private func record<Value>(_ receipt: SessionManagementLoad<Value>, ctx: Context, card: SessionManagementCard) throws {
        guard receipt.sessionID == ctx.sessionID, receipt.tenantID == ctx.tenantID, Date() < receipt.expiresAt else { throw NativeFailure.invalidResponse }
        loads[card] = Load(token: receipt.token, expiresAt: receipt.expiresAt, identity: ctx.identity, tenantID: ctx.tenantID, sessionID: ctx.sessionID)
    }
    func load(_ card: SessionManagementCard, context ctx: Context, reload: Bool = false) {
        guard !busy, ctx.isCurrent(), ctx.canUse(card, false), reload || (!loaded(card) && !requiresReload.contains(card)) else { return }
        clearCard(card) // Only explicit Reload may discard a blocked draft.
        let (expected, ticket) = begin(ctx, message: "Loading selected management card…")
        task = Task {
            defer { release(ctx, expected: expected, ticket: ticket) }
            do {
                guard ownsResult(ctx, card: card, expected: expected, ticket: ticket) else { return }
                switch card {
                case .roles:
                    let receipt = try await ctx.owner.loadSessionRoles()
                    guard ownsResult(ctx, card: card, expected: expected, ticket: ticket) else { return }
                    try record(receipt, ctx: ctx, card: card); roles = receipt.document
                case .glossary:
                    let receipt = try await ctx.owner.loadSessionGlossary()
                    guard ownsResult(ctx, card: card, expected: expected, ticket: ticket) else { return }
                    try record(receipt, ctx: ctx, card: card); glossary = receipt.document
                    glossaryMode = receipt.document.isOverride ? .overrideTerms : .inherit
                    glossaryText = SessionManagementValidation.formatGlossaryText(receipt.document.entries ?? [])
                case .retention:
                    let receipt = try await ctx.owner.loadSessionRetention()
                    guard ownsResult(ctx, card: card, expected: expected, ticket: ticket) else { return }
                    try record(receipt, ctx: ctx, card: card); retention = receipt.document; daysText = String(receipt.document.retentionDays)
                    if receipt.document.unavailable { requiresReload.insert(card); ctx.contentExpired() }
                }
                status = "Card loaded. Saves use this card’s version; local idle and fresh owner checks are stricter than the server’s live role rules."
            } catch { failure(error, ctx: ctx, card: card, expected: expected, ticket: ticket, saving: false) }
        }
    }
    func canPage(_ direction: RolePages.Direction) -> Bool {
        guard let ctx = context, ctx.isCurrent(), ctx.canUse(.roles, false),
              let load = writableLoad(.roles), load.identity == ctx.identity, load.tenantID == ctx.tenantID, load.sessionID == ctx.sessionID,
              let page = roles?.page, page.tenantID == ctx.tenantID, page.sessionID == ctx.sessionID else { return false }
        return (try? page.continuation(direction)) != nil
    }
    func page(_ direction: RolePages.Direction) {
        guard let ctx = context else { return }
        page(direction, context: ctx)
    }
    func page(_ direction: RolePages.Direction, context ctx: Context) {
        guard canPage(direction), context?.owner === ctx.owner, context?.identity == ctx.identity,
              context?.tenantID == ctx.tenantID, context?.sessionID == ctx.sessionID,
              ctx.isCurrent(), ctx.canUse(.roles, false), let load = writableLoad(.roles),
              let oldPage = roles?.page, let request = try? oldPage.continuation(direction) else { return }
        // Validate current local capability and edge before begin; never cancelRequest/clearCard on a flip.
        requiresReload.insert(.roles) // Accepted attempt blocks only this page before any await.
        let (expected, ticket) = begin(ctx, message: "Loading selected role page; prior fields remain copyable…")
        task = Task {
            defer { release(ctx, expected: expected, ticket: ticket) }
            do {
                guard ownsResult(ctx, card: .roles, expected: expected, ticket: ticket), loads[.roles]?.token == load.token else { return }
                let receipt = try await ctx.owner.pageSessionRoles(token: load.token, direction: direction)
                guard ownsResult(ctx, card: .roles, expected: expected, ticket: ticket), loads[.roles]?.token == load.token else { return }
                guard receipt.expiresAt <= load.expiresAt, receipt.token != load.token, let page = receipt.document.page,
                      receipt.document.roles.count <= RolePages.pageSize else { throw NativeFailure.invalidResponse }
                try page.validate(request: request, tenantID: ctx.tenantID, sessionID: ctx.sessionID)
                try record(receipt, ctx: ctx, card: .roles)
                roles = receipt.document // Replace one page only; never retain a visited-page cache.
                existingRole = receipt.document.roles.contains { $0.userID == roleUserID && $0.role == role }
                roleConfirmed = false // Successful page alone resets confirmation. Typed action/other-card drafts stay untouched.
                requiresReload.remove(.roles)
                status = "Role page loaded. CAS uses only current-page rows; off-page user + role uses version 0, not a claim of absence."
            } catch {
                failure(error, ctx: ctx, card: .roles, expected: expected, ticket: ticket, saving: false)
                guard ownsResult(ctx, card: .roles, expected: expected, ticket: ticket), loads[.roles]?.token == load.token else { return }
                status = "Role page failed or was cancelled. Prior display and typed fields retained. Reload roles explicitly before Save or navigation."
            }
        }
    }
    func save(_ card: SessionManagementCard, context ctx: Context) {
        guard !busy, ctx.isCurrent(), ctx.canUse(card, true), let load = writableLoad(card), load.identity == ctx.identity, load.tenantID == ctx.tenantID, load.sessionID == ctx.sessionID else { return }
        switch card {
        case .roles: guard canSaveRole else { return }
        case .glossary: guard canSaveGlossary else { return }
        case .retention: guard canSaveRetention else { return }
        }
        let user = roleUserID, grant = role, revoke = revoked, roleVersion = roleExpected, confirmed = roleConfirmed
        let entries: [SessionGlossaryEntry]?
        if card != .glossary || glossaryMode == .inherit { entries = nil }
        else { guard let parsed = try? SessionManagementValidation.parseGlossaryText(glossaryText) else { return }; entries = parsed }
        let glossaryVersion = glossary?.version, policyVersion = retention?.version, days = try? SessionManagementValidation.retentionDays(daysText)
        requiresReload.insert(card) // Consume before await. Any uncertainty requires explicit Reload, never retry/autoGET.
        let (expected, ticket) = begin(ctx, message: "Saving one management compare-and-swap attempt…")
        task = Task {
            defer { release(ctx, expected: expected, ticket: ticket) }
            do {
                guard ownsResult(ctx, card: card, expected: expected, ticket: ticket), ctx.canUse(card, true) else { return }
                switch card {
                case .roles:
                    guard let roleVersion else { throw NativeFailure.invalidResponse }
                    let reply = try await ctx.owner.saveSessionRole(token: load.token, userID: user, role: grant, revoked: revoke, expected: roleVersion, confirmed: confirmed)
                    guard ownsResult(ctx, card: card, expected: expected, ticket: ticket) else { return }
                    roleReceipt = reply.role // Retain loaded version and copyable draft; no invented permissions/list refresh.
                case .glossary:
                    guard let glossaryVersion else { throw NativeFailure.invalidResponse }
                    let reply = try await ctx.owner.saveSessionGlossary(token: load.token, entries: entries, expected: glossaryVersion)
                    guard ownsResult(ctx, card: card, expected: expected, ticket: ticket) else { return }
                    glossaryReceipt = reply // Loaded baseline version and editor are never replaced here.
                case .retention:
                    guard let policyVersion, let days else { throw NativeFailure.invalidResponse }
                    let reply = try await ctx.owner.saveSessionRetention(token: load.token, days: days, expected: policyVersion)
                    guard ownsResult(ctx, card: card, expected: expected, ticket: ticket) else { return }
                    retentionReceipt = reply
                    if reply.unavailable { ctx.contentExpired() }
                }
                status = "Save confirmed by a validated server receipt. Draft retained; Reload explicitly before another Save."
            } catch { failure(error, ctx: ctx, card: card, expected: expected, ticket: ticket, saving: true) }
        }
    }
}
