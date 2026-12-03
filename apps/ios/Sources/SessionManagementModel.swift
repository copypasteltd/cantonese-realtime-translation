import Foundation
import SwiftUI
import UIKit

@MainActor struct SessionManagementContext {
    let owner: NativeAPI
    let accountGeneration: UInt64
    let session: String, tenant: String
    // Full parent API/account/tenant/SID fence: independent of operation/cancel/actor generation/canUse.
    let credentialCurrent: @MainActor () -> Bool
    let identityCurrent: @MainActor () -> Bool
    let canLoad: @MainActor (SessionManagementCard) -> Bool
    let canSave: @MainActor (SessionManagementCard) -> Bool
    let authorityFailure: @MainActor (Error) async -> Void
    let contentExpired: @MainActor () -> Void
}

@MainActor final class SessionManagementModel: ObservableObject {
    @Published private(set) var roles: SessionRolesDocument?, glossary: SessionGlossaryDocument?, retention: SessionRetentionDocument?
    @Published private(set) var savedRole: SessionRoleRow?, savedGlossary: SessionGlossaryDocument?, savedRetention: SessionRetentionDocument?
    @Published var roleUserID = "", role: SessionRole = .viewer, roleRevoked = false, roleConfirmed = false
    @Published private(set) var newRole = true
    @Published var glossaryMode: SessionGlossaryMode = .inherit, glossaryDraft = "", retentionDraft = ""
    @Published private(set) var roleRequiresReload = false, glossaryRequiresReload = false, retentionRequiresReload = false
    @Published private(set) var busy = false
    @Published private(set) var notice = "Session-owner management · explicitly Load each card. Nothing is fetched automatically."
    private var context: SessionManagementContext?
    private var roleToken: UUID?, glossaryToken: UUID?, retentionToken: UUID?
    @Published private(set) var roleExpiresAt: TimeInterval?
    private var operationSerial: UInt64 = 0
    private var busyOwner: UUID?, actorTicket: UUID?
    private var task: Task<Void, Never>?, invalidation: Task<Void, Never>?
    private func cancelRequest() {
        operationSerial &+= 1; task?.cancel(); task = nil
        let old = context, ticket = actorTicket, prior = invalidation
        actorTicket = nil; busyOwner = nil; busy = false
        if let old, let ticket {
            invalidation = Task {
                if let prior { await prior.value }
                await old.owner.invalidateManagement(ticket: ticket)
            }
        }
    }
    private func clearContentCards() {
        roles = nil; glossary = nil; savedRole = nil; savedGlossary = nil; roleToken = nil; glossaryToken = nil; roleExpiresAt = nil
        roleUserID = ""; role = .viewer; roleRevoked = false; roleConfirmed = false; newRole = true
        glossaryMode = .inherit; glossaryDraft = ""; roleRequiresReload = false; glossaryRequiresReload = false
    }
    func clearPrivate() {
        cancelRequest(); clearContentCards(); retention = nil; savedRetention = nil; retentionToken = nil
        retentionDraft = ""; retentionRequiresReload = false; context = nil
    }
    func cancel() {
        clearPrivate()
        notice = "Management cancelled · private terms, user IDs, drafts and loaded tokens released before cancellation await."
    }
    func observe(_ access: SessionAccess?) {
        // Stable polling touches no form. Only confirmed owner/read/expiry loss clears private state.
        guard access?.permissions?.owner == true, access?.permissions?.read == true else { clearPrivate(); return }
        if !SessionManagementValidation.permits(access) { contentExpired() }
    }
    private func contentExpired() {
        clearContentCards(); retentionRequiresReload = true
        notice = "Content expired or blocked · private terms and role drafts cleared. Owner retention metadata remains read-only."
    }
    func selectRole(_ row: SessionRoleRow) {
        guard !busy, !roleRequiresReload, rolePageUsable, roles?.roles.contains(where: { $0.id == row.id && $0.version == row.version }) == true else { return }
        newRole = false; roleUserID = row.userID; role = row.role; roleRevoked = row.revoked; roleConfirmed = false
    }
    func beginNewRole() {
        guard !busy, !roleRequiresReload, rolePageUsable else { return }
        newRole = true; roleUserID = ""; role = .viewer; roleRevoked = false; roleConfirmed = false
    }
    var roleExpectedVersion: Int64? {
        guard let roles else { return nil }
        if newRole { return roles.roles.contains(where: { SessionManagementValidation.sameText($0.userID, roleUserID) && $0.role == role }) ? nil : 0 }
        return roles.roles.first(where: { SessionManagementValidation.sameText($0.userID, roleUserID) && $0.role == role })?.version
    }
    var rolePageUsable: Bool { roleToken != nil && roles?.page != nil && (roleExpiresAt.map { DirectoryValidation.now < $0 } ?? false) }
    var canSaveRole: Bool { !busy && !roleRequiresReload && rolePageUsable && roleExpectedVersion != nil && roleConfirmed && context?.canSave(.roles) == true }
    var canSaveGlossary: Bool { !busy && !glossaryRequiresReload && glossaryToken != nil && glossary != nil && context?.canSave(.glossary) == true }
    var canSaveRetention: Bool { !busy && !retentionRequiresReload && retentionToken != nil && retention?.contentUnavailable == false && context?.canSave(.retention) == true }
    private func ownsResult(_ ctx: SessionManagementContext, serial: UInt64, ticket: UUID) -> Bool {
        ctx.identityCurrent() && context?.owner === ctx.owner && context?.accountGeneration == ctx.accountGeneration &&
        context?.session == ctx.session && context?.tenant == ctx.tenant && operationSerial == serial && busyOwner == ticket && !Task.isCancelled
    }
    private func begin(_ ctx: SessionManagementContext) -> (UInt64, UUID, Task<Void, Never>?) {
        operationSerial &+= 1; let ticket = UUID(); context = ctx; actorTicket = ticket; busyOwner = ticket; busy = true
        return (operationSerial, ticket, invalidation)
    }
    private func release(_ ctx: SessionManagementContext, serial: UInt64, ticket: UUID) {
        guard ctx.identityCurrent(), context?.owner === ctx.owner, operationSerial == serial, busyOwner == ticket else { return }
        busy = false; busyOwner = nil; task = nil
    }
    private func requiresReload(_ card: SessionManagementCard) {
        switch card { case .roles: roleRequiresReload = true; case .glossary: glossaryRequiresReload = true; case .retention: retentionRequiresReload = true }
    }
    private func failure(_ error: Error, ctx: SessionManagementContext, card: SessionManagementCard, serial: UInt64, ticket: UUID, saving: Bool) async {
        guard ctx.credentialCurrent() else { return } // Old parent API/account generation first.
        if let failure = error as? NativeAPI.APIError {
            switch failure {
            case .loginRequired, .rejected(401): clearPrivate(); await ctx.authorityFailure(error); return
            default: break
            }
        }
        guard ctx.identityCurrent() else { return } // Resource failures additionally need tenant/SID.
        if let failure = error as? NativeAPI.APIError {
            switch failure {
            case .rejected(403), .rejected(404), .rejected(410):
                // No nonce, Task cancellation, actor-generation or canUse check may swallow known denial.
                clearPrivate(); await ctx.authorityFailure(error); return
            default: break
            }
        }
        guard ownsResult(ctx, serial: serial, ticket: ticket) else { return }
        if saving {
            requiresReload(card)
            if let failure = error as? NativeAPI.APIError, case .rejected(409) = failure {
                notice = "Conflict · loaded CAS version and copyable draft retained. Explicit Reload (discard draft) required; no automatic GET or retry."
            } else { notice = "Save uncertain · loaded CAS version and copyable draft retained. Explicit Reload required before saving again." }
        } else { notice = "Management unavailable or invalid · bounded response rejected; prior role page/draft retained read-only after a failed flip. Explicit Load/Reload only." }
    }
    func load(_ card: SessionManagementCard, context ctx: SessionManagementContext) {
        guard !busy, ctx.identityCurrent(), ctx.canLoad(card) else { return }
        // Only this explicit Load/Reload populates its draft; caption polling never calls it.
        switch card {
        case .roles: roles = nil; savedRole = nil; roleToken = nil; roleExpiresAt = nil; roleUserID = ""; roleConfirmed = false; newRole = true; role = .viewer; roleRevoked = false; roleRequiresReload = false
        case .glossary: glossary = nil; savedGlossary = nil; glossaryToken = nil; glossaryMode = .inherit; glossaryDraft = ""; glossaryRequiresReload = false
        case .retention: retention = nil; savedRetention = nil; retentionToken = nil; retentionDraft = ""; retentionRequiresReload = false
        }
        let (serial, ticket, pending) = begin(ctx)
        notice = card == .retention ? "Loading owner retention metadata without a content snapshot." : "Checking fresh owner/read/expiry and loading one card."
        task = Task {
            defer { release(ctx, serial: serial, ticket: ticket) }
            if let pending { await pending.value }
            guard ownsResult(ctx, serial: serial, ticket: ticket), ctx.canLoad(card) else { return }
            do {
                let value = try await ctx.owner.loadSessionManagement(card, session: ctx.session, tenant: ctx.tenant, ticket: ticket)
                guard ownsResult(ctx, serial: serial, ticket: ticket), ctx.canLoad(card), value.session == ctx.session, value.tenant == ctx.tenant, value.document.card == card else { return }
                switch value.document {
                case let .roles(document):
                    guard document.page != nil, let expiresAt = value.expiresAt, DirectoryValidation.now < expiresAt else { throw SessionManagementError.reloadRequired }
                    roles = document; roleToken = value.token; roleExpiresAt = expiresAt
                case let .glossary(document):
                    glossary = document; glossaryToken = value.token; glossaryMode = document.override ? .override : .inherit
                    glossaryDraft = SessionManagementValidation.formatGlossary(document.entries ?? [])
                case let .retention(document):
                    retention = document; retentionToken = value.token; retentionDraft = String(document.retention_days)
                    if document.contentUnavailable { contentExpired(); ctx.contentExpired() }
                }
                if card != .retention || retention?.contentUnavailable == false { notice = "Loaded · Save uses this card's opaque baseline and exact CAS version. Reload discards only this card's draft." }
            } catch { await failure(error, ctx: ctx, card: card, serial: serial, ticket: ticket, saving: false) }
        }
    }
    func canPage(_ direction: RolePageDirection) -> Bool {
        guard !busy, !roleRequiresReload, rolePageUsable, let ctx = context,
              ctx.identityCurrent(), ctx.canLoad(.roles), let page = roles?.page else { return false }
        return (try? page.request(direction)) != nil
    }
    func page(_ direction: RolePageDirection) {
        guard let ctx = context else { return }; page(direction, context: ctx)
    }
    func page(_ direction: RolePageDirection, context ctx: SessionManagementContext) {
        // Validate current scope/capability/advertised edge BEFORE allocating a slot; never cancel/clear the actor here.
        guard !busy, !roleRequiresReload, rolePageUsable, ctx.identityCurrent(), ctx.canLoad(.roles),
              context?.owner === ctx.owner, context?.accountGeneration == ctx.accountGeneration,
              context?.session == ctx.session, context?.tenant == ctx.tenant,
              let loaded = roles, let token = roleToken, let oldExpiry = roleExpiresAt,
              let page = loaded.page, (try? page.request(direction)) != nil else { return }
        let (serial, ticket, pending) = begin(ctx); roleRequiresReload = true
        notice = "Loading one role page · draft preserved; Save and navigation blocked until an exact new page is accepted."
        task = Task {
            defer { release(ctx, serial: serial, ticket: ticket) }
            if let pending { await pending.value }
            guard ownsResult(ctx, serial: serial, ticket: ticket), ctx.canLoad(.roles) else { return }
            do {
                let value = try await ctx.owner.pageSessionRoles(direction, session: ctx.session, tenant: ctx.tenant, token: token, loaded: loaded, ticket: ticket)
                guard ownsResult(ctx, serial: serial, ticket: ticket), ctx.canLoad(.roles),
                      roleToken == token, roles?.receiptID == loaded.receiptID,
                      value.session == ctx.session, value.tenant == ctx.tenant,
                      case let .roles(document) = value.document, document.page != nil,
                      let expiresAt = value.expiresAt, expiresAt <= oldExpiry, DirectoryValidation.now < expiresAt else { return }
                roles = document; roleToken = value.token; roleExpiresAt = expiresAt
                // Rebind by the SAME literal current key, never by an old selected row object/version.
                newRole = !document.roles.contains(where: { SessionManagementValidation.sameText($0.userID, roleUserID) && $0.role == role })
                roleRequiresReload = false; roleConfirmed = false // Reset ONLY after successful new-page publication.
                notice = "Role page loaded · draft preserved; confirm this current key/action again before Save."
            } catch {
                await failure(error, ctx: ctx, card: .roles, serial: serial, ticket: ticket, saving: false)
            }
        }
    }
    func saveRole() {
        guard canSaveRole, let ctx = context, let token = roleToken, let expected = roleExpectedVersion else { return }
        do {
            let patch = try SessionRolePatch(userID: roleUserID, role: role, revoked: roleRevoked, expected: expected, confirmed: roleConfirmed)
            _ = try SessionManagementValidation.body(patch)
            let (serial, ticket, pending) = begin(ctx); roleRequiresReload = true
            task = Task {
                defer { release(ctx, serial: serial, ticket: ticket) }
                if let pending { await pending.value }
                guard ownsResult(ctx, serial: serial, ticket: ticket), ctx.canSave(.roles) else { return }
                do {
                    let reply = try await ctx.owner.saveSessionRole(session: ctx.session, tenant: ctx.tenant, token: token, patch: patch, ticket: ticket)
                    guard ownsResult(ctx, serial: serial, ticket: ticket), ctx.canSave(.roles) else { return }
                    try patch.validate(reply.role); savedRole = reply.role
                    notice = "Server-confirmed role row · no permissions invented. Explicit Reload required before another Save."
                } catch { await failure(error, ctx: ctx, card: .roles, serial: serial, ticket: ticket, saving: true) }
            }
        } catch { notice = "Check the user ID, explicit grant/revoke confirmation and loaded role version. Nothing sent." }
    }
    func saveGlossary() {
        guard canSaveGlossary, let ctx = context, let token = glossaryToken, let loaded = glossary else { return }
        do {
            let entries = glossaryMode == .inherit ? nil : try SessionManagementValidation.parseGlossary(glossaryDraft)
            let patch = try SessionGlossaryPatch(expected: loaded.version, entries: entries); _ = try SessionManagementValidation.body(patch)
            let (serial, ticket, pending) = begin(ctx); glossaryRequiresReload = true
            task = Task {
                defer { release(ctx, serial: serial, ticket: ticket) }
                if let pending { await pending.value }
                guard ownsResult(ctx, serial: serial, ticket: ticket), ctx.canSave(.glossary) else { return }
                do {
                    let reply = try await ctx.owner.saveSessionGlossary(session: ctx.session, tenant: ctx.tenant, token: token, patch: patch, ticket: ticket)
                    guard ownsResult(ctx, serial: serial, ticket: ticket), ctx.canSave(.glossary) else { return }
                    try patch.validate(reply); savedGlossary = reply
                    notice = "Server-confirmed glossary · future_segments only. Copyable draft retained; explicit Reload required before another Save."
                } catch { await failure(error, ctx: ctx, card: .glossary, serial: serial, ticket: ticket, saving: true) }
            }
        } catch { notice = "Check glossary rows: one TAB, 50 entries, 80 code points per term, 4000 total, no forbidden controls. Nothing sent." }
    }
    func saveRetention() {
        guard canSaveRetention, let ctx = context, let token = retentionToken, let loaded = retention else { return }
        do {
            let days = try SessionManagementValidation.retentionDays(retentionDraft)
            let patch = try SessionRetentionPatch(days: days, expected: loaded.version); _ = try SessionManagementValidation.body(patch)
            let (serial, ticket, pending) = begin(ctx); retentionRequiresReload = true
            task = Task {
                defer { release(ctx, serial: serial, ticket: ticket) }
                if let pending { await pending.value }
                guard ownsResult(ctx, serial: serial, ticket: ticket), ctx.canSave(.retention) else { return }
                do {
                    let reply = try await ctx.owner.saveSessionRetention(session: ctx.session, tenant: ctx.tenant, token: token, patch: patch, ticket: ticket)
                    guard ownsResult(ctx, serial: serial, ticket: ticket) else { return }
                    try patch.validate(reply, session: ctx.session); savedRetention = reply
                    if reply.contentUnavailable { contentExpired(); ctx.contentExpired() }
                    else { notice = "Server-confirmed retention metadata · loaded policy CAS and draft retained. Explicit Reload required before another Save." }
                } catch { await failure(error, ctx: ctx, card: .retention, serial: serial, ticket: ticket, saving: true) }
            }
        } catch { notice = "Retention days must be canonical decimal 0–365 with a loaded policy CAS version. Nothing sent." }
    }
}

@MainActor private struct SessionManagementText: UIViewRepresentable {
    @Binding var text: String
    let readOnly: Bool
    func makeUIView(context: Context) -> UITextView {
        let view = UITextView(); view.delegate = context.coordinator
        view.isSelectable = true; view.allowsEditingTextAttributes = false; view.dataDetectorTypes = []
        view.autocorrectionType = .no; view.autocapitalizationType = .none
        view.smartQuotesType = .no; view.smartDashesType = .no; view.smartInsertDeleteType = .no
        view.font = .preferredFont(forTextStyle: .body); view.adjustsFontForContentSizeCategory = true
        view.backgroundColor = .secondarySystemBackground; return view
    }
    func updateUIView(_ view: UITextView, context: Context) {
        context.coordinator.parent = self; view.isEditable = !readOnly
        if !SessionManagementValidation.sameText(view.text ?? "", text) { view.text = text }
    }
    func makeCoordinator() -> Coordinator { Coordinator(self) }
    final class Coordinator: NSObject, UITextViewDelegate {
        var parent: SessionManagementText
        init(_ parent: SessionManagementText) { self.parent = parent }
        func textViewDidChange(_ textView: UITextView) { if !parent.readOnly { parent.text = textView.text ?? "" } }
    }
}

@MainActor struct SessionManagementSection: View {
    @ObservedObject var model: SessionManagementModel
    let enabled: (SessionManagementCard) -> Bool
    let load: (SessionManagementCard) -> Void
    private var editRoles: Bool { enabled(.roles) && !model.busy && !model.roleRequiresReload && model.rolePageUsable }
    private var editGlossary: Bool { enabled(.glossary) && !model.busy && !model.glossaryRequiresReload }
    private var editRetention: Bool { enabled(.retention) && !model.busy && !model.retentionRequiresReload }
    var body: some View {
        rolesCard
        glossaryCard
        retentionCard
        Section("Management status") {
            Text("Writes require local capture idle, a fresh owner/read snapshot, idle server state and all known tracks ended. This client is stricter than the server role editor.").font(.footnote)
            if model.busy { ProgressView("Management request in progress") }
            Text(model.notice).accessibilityLabel("Management status: " + model.notice)
            Button("Cancel management · clear drafts") { model.cancel() }.frame(minHeight: 44)
        }
    }
    private var rolesCard: some View {
        Section("Session owner · roles") {
            Text("Viewer, collector and controller grants only. Session owner is implicit. Workspace membership and organization admin do not grant session ownership.").font(.footnote)
            Button("Load roles") { load(.roles) }.frame(minHeight: 44).disabled(!enabled(.roles) || model.busy || model.roles != nil)
            Button("Reload roles (discard draft)") { load(.roles) }.frame(minHeight: 44).disabled(!enabled(.roles) || model.busy)
            if let document = model.roles {
                Text("Loaded roles: \(document.roles.count) · one current page, maximum 20 · not a member directory").font(.caption)
                Button("Previous roles") { model.page(.previous) }.frame(minWidth: 44, minHeight: 44).disabled(!enabled(.roles) || !model.canPage(.previous))
                Button("Next roles") { model.page(.next) }.frame(minWidth: 44, minHeight: 44).disabled(!enabled(.roles) || !model.canPage(.next))
                Text("Only advertised edges can be opened. Save uses the current row CAS, not the directory pin; off-page keys use expected version 0 and may conflict. Explicit Reload is required after Save, a failed flip or page-cap expiry.").font(.footnote)
                ForEach(document.roles) { row in
                    Text(row.userID + " · " + row.role.rawValue + (row.revoked ? " · revoked" : " · granted") + " · version \(row.version)").textSelection(.enabled)
                    Button("Select role row · " + row.id) { model.selectRole(row) }.frame(minHeight: 44).disabled(!editRoles)
                }
                Button("New user + role · expected version 0") { model.beginNewRole() }.frame(minHeight: 44).disabled(!editRoles)
                Text("User ID · safe ASCII 1–128").font(.caption)
                TextField("User ID", text: $model.roleUserID).textInputAutocapitalization(.never).autocorrectionDisabled().disabled(!editRoles || !model.newRole)
                    .onChange(of: model.roleUserID) { _ in model.roleConfirmed = false }
                Picker("Session capability", selection: $model.role) { ForEach(SessionRole.allCases) { Text($0.rawValue).tag($0) } }.disabled(!editRoles || !model.newRole)
                    .onChange(of: model.role) { _ in model.roleConfirmed = false }
                Toggle("Revoke this capability (off = grant)", isOn: $model.roleRevoked).disabled(!editRoles)
                    .onChange(of: model.roleRevoked) { _ in model.roleConfirmed = false }
                Toggle("I explicitly confirm this user and capability grant/revoke", isOn: $model.roleConfirmed).disabled(!editRoles)
                Text("Draft · " + model.roleUserID + " · " + model.role.rawValue + (model.roleRevoked ? " · revoke" : " · grant") + " · expected CAS " + (model.roleExpectedVersion.map { String($0) } ?? "select loaded row")).textSelection(.enabled)
                Button("Save session role") { model.saveRole() }.frame(minHeight: 44).disabled(!enabled(.roles) || !model.canSaveRole)
            }
            if let row = model.savedRole { Text("Confirmed · " + row.userID + " · " + row.role.rawValue + (row.revoked ? " · revoked" : " · granted") + " · version \(row.version)").textSelection(.enabled) }
            if model.roleRequiresReload { Text("Role Save blocked · copy the draft before explicit Reload.").font(.footnote) }
        }
    }
    private func effective(_ document: SessionGlossaryDocument, label: String) -> some View {
        VStack(alignment: .leading) {
            Text(label + " · CAS \(document.version) · " + document.applies_to).font(.caption)
            Text("Effective version · " + document.effective.version).textSelection(.enabled)
            Text("Session hash · " + document.content_hash + "\nEffective hash · " + document.effective.content_hash).font(.caption).textSelection(.enabled)
            SessionManagementText(text: .constant(SessionManagementValidation.formatGlossary(document.effective.entries)), readOnly: true).frame(minHeight: 100).accessibilityLabel("Effective future segment terms")
        }
    }
    private var glossaryCard: some View {
        Section("Session glossary · inherit or override") {
            Text("Inherit sends null. Override with an empty editor sends [] and intentionally uses no terms. Original spelling is preserved; changes apply to future_segments only.").font(.footnote)
            Button("Load session glossary") { load(.glossary) }.frame(minHeight: 44).disabled(!enabled(.glossary) || model.busy || model.glossary != nil)
            Button("Reload glossary (discard draft)") { load(.glossary) }.frame(minHeight: 44).disabled(!enabled(.glossary) || model.busy)
            if let document = model.glossary {
                Picker("Session terms mode", selection: $model.glossaryMode) { Text("Inherit workspace").tag(SessionGlossaryMode.inherit); Text("Override for session").tag(SessionGlossaryMode.override) }.disabled(!editGlossary)
                Text("Draft terms · one source TAB target per line · no trailing blank line").font(.caption)
                SessionManagementText(text: $model.glossaryDraft, readOnly: !editGlossary || model.glossaryMode == .inherit).frame(minHeight: 150).accessibilityLabel("Session glossary draft")
                Text("50 entries · 80 Unicode code points per term · 4000 total. NFKC validates only; ASCII duplicate checks do not certify Python Unicode casefold parity. Server decides Unicode collisions. Hashes have syntax checks only, without authenticity verification.").font(.footnote)
                effective(document, label: "Loaded effective terms")
                Button("Save session glossary") { model.saveGlossary() }.frame(minHeight: 44).disabled(!enabled(.glossary) || !model.canSaveGlossary)
            }
            if let document = model.savedGlossary { effective(document, label: "Confirmed future terms") }
            if model.glossaryRequiresReload { Text("Glossary Save blocked · draft remains selectable for copying before explicit Reload.").font(.footnote) }
        }
    }
    private func policy(_ document: SessionRetentionDocument, label: String) -> some View {
        VStack(alignment: .leading) {
            Text(label + " · policy CAS \(document.version) · days \(document.retention_days)").textSelection(.enabled)
            Text("Expired: \(document.expired ? "yes" : "no") · blocked: \(document.blocked ? "yes" : "no") · accessible: \(document.accessible ? "yes" : "no") · completed: \(document.completed ? "yes" : "no")")
            Text("Expiry · " + (document.expires_at.map { String($0) } ?? "none")).textSelection(.enabled)
            Text("Logical local_sqlite_content only · original_audio_stored=false · separate contracts: " + document.needs_contract.joined(separator: ", ")).font(.footnote)
        }
    }
    private var retentionCard: some View {
        Section("Owner retention metadata · readable after content expiry") {
            Text("0 means completion TTL plus 60 seconds. Positive days expire from session creation and may expire immediately. SQLite content is still persisted; this does not promise physical WAL/backup erasure or recall exported copies.").font(.footnote)
            Button("Load retention metadata") { load(.retention) }.frame(minHeight: 44).disabled(!enabled(.retention) || model.busy || model.retention != nil)
            Button("Reload retention (discard draft)") { load(.retention) }.frame(minHeight: 44).disabled(!enabled(.retention) || model.busy)
            if let document = model.retention {
                policy(document, label: "Loaded policy")
                Text("Retention days draft · canonical decimal 0–365").font(.caption)
                TextField("0–365", text: $model.retentionDraft).keyboardType(.numberPad).disabled(!editRetention || document.contentUnavailable)
                Text("Draft days · " + model.retentionDraft + " · loaded policy CAS \(document.version)").textSelection(.enabled)
                Button("Save retention policy") { model.saveRetention() }.frame(minHeight: 44).disabled(!enabled(.retention) || !model.canSaveRetention)
            }
            if let document = model.savedRetention { policy(document, label: "Confirmed policy receipt") }
            if model.retentionRequiresReload { Text("Retention Save blocked · metadata remains read-only; copy the draft before explicit Reload.").font(.footnote) }
        }
    }
}
