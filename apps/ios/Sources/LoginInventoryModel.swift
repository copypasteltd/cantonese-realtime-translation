import Foundation
import SwiftUI
import UIKit

@MainActor struct LoginInventoryContext {
    let owner: NativeAPI
    let accountGeneration: UInt64
    // Parent API/account only. Selection, canUse and operation cancellation are not credential authority.
    let credentialCurrent: @MainActor () -> Bool
    let canUse: @MainActor () -> Bool
    let accountInvalidated: @MainActor () -> Void
}

// Only the native secure field owns its editing value. No plaintext property is kept by the model.
@MainActor final class LoginInventorySecureInput {
    private weak var field: UITextField?
    func attach(_ field: UITextField) { clear(); self.field = field; field.text = "" }
    func clear() { field?.text = "" }
    func take() -> String {
        let literal = field?.text ?? ""
        field?.text = "" // Synchronous clear before validation, Task creation or any await.
        return literal
    }
}

@MainActor final class LoginInventoryModel: ObservableObject {
    @Published private(set) var page: LoginInventoryPage?
    @Published private(set) var selected: LoginInventoryRow?
    @Published var confirmed = false
    @Published private(set) var busy = false, requiresRefresh = false
    @Published private(set) var notice = "Login credentials, not physical devices · explicitly Load. Nothing is fetched automatically."
    let secureInput = LoginInventorySecureInput()
    private var context: LoginInventoryContext?
    private var loadToken: UUID?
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
                await old.owner.invalidateLoginInventory(ticket: ticket)
            }
        }
    }
    func clearPrivate() {
        secureInput.clear(); page = nil; selected = nil; confirmed = false; loadToken = nil; requiresRefresh = false
        cancelRequest(); context = nil
    }
    func cancel() {
        clearPrivate()
        notice = "Cancelled · private list, target, confirmation and password cleared. An already-sent revoke may have committed; explicitly Refresh."
    }
    func select(_ row: LoginInventoryRow) {
        guard !busy, !requiresRefresh, context?.credentialCurrent() == true,
              let loaded = page?.logins.first(where: { $0.loginID == row.loginID }) else { return }
        secureInput.clear(); selected = loaded; confirmed = false
    }
    var canNext: Bool { !busy && !requiresRefresh && page?.nextAfter != nil && loadToken != nil && context?.canUse() == true }
    var canRevoke: Bool { !busy && !requiresRefresh && selected != nil && confirmed && loadToken != nil && context?.canUse() == true }
    private func ownsResult(_ ctx: LoginInventoryContext, serial: UInt64, ticket: UUID) -> Bool {
        ctx.credentialCurrent() && context?.owner === ctx.owner && context?.accountGeneration == ctx.accountGeneration &&
        operationSerial == serial && busyOwner == ticket && !Task.isCancelled
    }
    private func begin(_ ctx: LoginInventoryContext) -> (UInt64, UUID, Task<Void, Never>?) {
        operationSerial &+= 1; let ticket = UUID(); context = ctx; actorTicket = ticket; busyOwner = ticket; busy = true
        return (operationSerial, ticket, invalidation)
    }
    private func release(_ ctx: LoginInventoryContext, serial: UInt64, ticket: UUID) {
        guard ctx.credentialCurrent(), context?.owner === ctx.owner, context?.accountGeneration == ctx.accountGeneration,
              operationSerial == serial, busyOwner == ticket else { return }
        busyOwner = nil; busy = false; task = nil
    }
    private func failure(_ error: Error, ctx: LoginInventoryContext, serial: UInt64, ticket: UUID, saving: Bool) {
        guard ctx.credentialCurrent() else { return } // Old account first, independent of canUse and cancellation.
        if let failure = error as? NativeAPI.APIError, case .loginRequired = failure {
            clearPrivate(); ctx.accountInvalidated(); return
        }
        guard ownsResult(ctx, serial: serial, ticket: ticket) else { return }
        secureInput.clear(); confirmed = false
        if saving { requiresRefresh = true; loadToken = nil }
        switch error as? LoginInventoryError {
        case .wrongPassword?: notice = "Current password is incorrect · account preserved. Explicit Refresh and re-enter password; no retry."
        case .notFound?: notice = "Selected login was not found · account preserved. Explicit Refresh required."
        case .conflict?: notice = "Account security changed · revoke frozen until explicit Refresh. No retry."
        default: notice = saving ? "Revoke uncertain · account preserved, password discarded. Explicit Refresh required; no retry." : "Login inventory unavailable or invalid · explicitly Load/Refresh."
        }
    }
    func load(_ ctx: LoginInventoryContext) {
        guard !busy, ctx.credentialCurrent(), ctx.canUse() else { return }
        secureInput.clear(); page = nil; selected = nil; confirmed = false; loadToken = nil; requiresRefresh = false
        let (serial, ticket, pending) = begin(ctx)
        notice = "Loading one account-credential page · no workspace or selected session required."
        task = Task {
            defer { release(ctx, serial: serial, ticket: ticket) }
            if let pending { await pending.value }
            guard ownsResult(ctx, serial: serial, ticket: ticket), ctx.canUse() else { return }
            do {
                let value = try await ctx.owner.loadLoginInventory(ticket: ticket)
                guard ownsResult(ctx, serial: serial, ticket: ticket), ctx.canUse() else { return }
                page = value.page; loadToken = value.token
                notice = "Loaded one page · select a row and confirm its exact target. Refresh resolves changes between pages."
            } catch { failure(error, ctx: ctx, serial: serial, ticket: ticket, saving: false) }
        }
    }
    func next() {
        guard canNext, let ctx = context, ctx.credentialCurrent(), let token = loadToken else { return }
        secureInput.clear(); page = nil; selected = nil; confirmed = false; loadToken = nil
        let (serial, ticket, pending) = begin(ctx)
        task = Task {
            defer { release(ctx, serial: serial, ticket: ticket) }
            if let pending { await pending.value }
            guard ownsResult(ctx, serial: serial, ticket: ticket), ctx.canUse() else { return }
            do {
                let value = try await ctx.owner.nextLoginInventory(loadToken: token, ticket: ticket)
                guard ownsResult(ctx, serial: serial, ticket: ticket), ctx.canUse() else { return }
                page = value.page; loadToken = value.token // Replaces, never accumulates private rows.
                notice = "Next page loaded · row selection and confirmation reset. Refresh starts a new inventory view."
            } catch { failure(error, ctx: ctx, serial: serial, ticket: ticket, saving: false) }
        }
    }
    func revokeSelected(currentPassword: String) {
        // The View already took and cleared its native secure field; this is a send-only local argument.
        secureInput.clear()
        guard canRevoke, let ctx = context, ctx.credentialCurrent(), let row = selected, let token = loadToken else { return }
        let encodedBody: Data
        do { encodedBody = try LoginInventoryValidation.body(loginID: row.loginID, currentPassword: currentPassword, confirmed: confirmed) }
        catch { notice = "Enter the literal current password: 1–1024 Unicode scalars, at most 4096 UTF-8 bytes, nonblank and no control characters."; return }
        let (serial, ticket, pending) = begin(ctx)
        confirmed = false; requiresRefresh = true; loadToken = nil
        notice = "Revoking only the confirmed loaded credential · no automatic retry."
        task = Task {
            defer { release(ctx, serial: serial, ticket: ticket) }
            if let pending { await pending.value }
            guard ownsResult(ctx, serial: serial, ticket: ticket), ctx.canUse() else { return }
            do {
                let value = try await ctx.owner.revokeLoadedLogin(loadToken: token, loginID: row.loginID,
                                                                encodedBody: encodedBody, ticket: ticket)
                // Actor verified the receipt against its actual loaded row. Current self-success wins
                // over a Cancel/local replacement, never over a new parent API/account generation.
                guard ctx.credentialCurrent() else { return }
                if value.requiresLogin { clearPrivate(); ctx.accountInvalidated(); return }
                guard ownsResult(ctx, serial: serial, ticket: ticket), ctx.canUse() else { return }
                page = nil; selected = nil; confirmed = false
                notice = "Selected credential revoked · current login preserved. Explicit Refresh required before another revoke."
            } catch { failure(error, ctx: ctx, serial: serial, ticket: ticket, saving: true) }
        }
    }
}

// A native secure field: no plaintext SwiftUI Binding, clipboard hook, custom cache or save path.
@MainActor struct LoginInventoryPasswordField: UIViewRepresentable {
    let input: LoginInventorySecureInput
    let enabled: Bool
    func makeUIView(context: Context) -> UITextField {
        let field = UITextField()
        field.isSecureTextEntry = true; field.textContentType = .password
        field.autocorrectionType = .no; field.autocapitalizationType = .none
        field.placeholder = "Literal current password"
        field.accessibilityLabel = "Current password for selected login credential"
        field.borderStyle = .roundedRect
        input.attach(field); return field
    }
    func updateUIView(_ field: UITextField, context: Context) { field.isEnabled = enabled }
    static func dismantleUIView(_ field: UITextField, coordinator: ()) { field.text = ""; field.resignFirstResponder() }
}

@MainActor struct LoginInventorySection: View {
    @ObservedObject var model: LoginInventoryModel
    let enabled: Bool
    let load: () -> Void
    var body: some View {
        Section("Account login credentials · not physical devices") {
            Text("Cookie/bearer credentials only. Device identity is not attested. No IP, hardware, location or active session inference.").font(.footnote)
            Button("Load / Refresh login credentials", action: load).frame(minHeight: 44).disabled(!enabled || model.busy)
            Button("Next login page") { model.next() }.frame(minHeight: 44).disabled(!enabled || !model.canNext)
            if model.busy { ProgressView("Account credential request in progress") }
            if let page = model.page {
                Text("Loaded page: \(page.logins.count) of at most 50 credentials. Pages replace, not accumulate.").font(.footnote)
                ForEach(page.logins) { row in
                    Button { model.select(row) } label: {
                        VStack(alignment: .leading, spacing: 8) {
                            Text(row.loginID).font(.body.monospaced())
                            Text(row.kind.rawValue + (row.isCurrent ? " · CURRENT credential" : " · other credential"))
                            Text(row.createdAt.map { "Created (Unix seconds): " + String($0) } ?? "Created: unknown (legacy credential)").font(.footnote)
                            Text("Expires (Unix seconds): " + String(row.expiresAt)).font(.footnote)
                            if model.selected?.loginID == row.loginID { Text("Selected target").font(.footnote.bold()) }
                        }.frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                    }.buttonStyle(.plain).disabled(!enabled || model.busy || model.requiresRefresh)
                     .accessibilityLabel("Select login credential " + row.loginID + (row.isCurrent ? ", current" : ", not current"))
                }
            }
            if let selected = model.selected {
                Text("Confirmed target must be this loaded ID: " + selected.loginID).font(.body.monospaced())
                Text(selected.isCurrent ? "CURRENT credential: successful revoke clears this app's account and private state." : "Other credential: successful revoke preserves this app's login and unrelated tracks.").font(.footnote)
                Toggle("Confirm only " + selected.loginID + (selected.isCurrent ? " · current credential" : " · not current"), isOn: $model.confirmed)
                    .disabled(!enabled || model.busy || model.requiresRefresh)
            }
            Text("Current password · not saved").font(.caption)
            LoginInventoryPasswordField(input: model.secureInput, enabled: enabled && !model.busy && !model.requiresRefresh && model.selected != nil)
                .frame(minHeight: 44)
            Button("Revoke selected login credential", role: .destructive) {
                let literal = model.secureInput.take() // Clear native secure text before Task allocation or await.
                model.revokeSelected(currentPassword: literal)
            }.frame(minHeight: 44).disabled(!enabled || !model.canRevoke)
            Button("Cancel login inventory") { model.cancel() }.frame(minHeight: 44)
            Text(model.notice).accessibilityLabel("Login inventory status: " + model.notice)
            Text("No automatic retry. A failed or cancelled POST may have committed; explicitly Refresh. Only this loaded target is in scope, never revoke-all.").font(.footnote)
        }.privacySensitive()
    }
}
