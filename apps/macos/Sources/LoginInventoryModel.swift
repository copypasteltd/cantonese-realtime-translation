import Foundation
import Combine

// Independent account operation ownership. No SID, workspace, password or bearer in UI tickets.
@MainActor final class LoginInventoryModel: ObservableObject {
    struct Context {
        let owner: NativeAPI
        let accountIdentity: UUID
        let credentialIdentity: UUID
        let isCurrentAccount: @MainActor () -> Bool
        let canUse: @MainActor () -> Bool
        let accountInvalidated: @MainActor () -> Void
    }
    @Published private(set) var rows: [LoginCredentialRow] = []
    @Published private(set) var nextAfter: String?
    @Published var selectedLoginID = "" { didSet { confirmed = false; clearSecureInput?() } }
    @Published var confirmed = false
    @Published private(set) var busy = false
    @Published private(set) var requiresRefresh = false
    @Published private(set) var status = "Load login credentials explicitly. This is not a physical-device inventory."
    // A clearing callback only, never a password binding or retained draft.
    var clearSecureInput: (() -> Void)?
    var submitSecureInput: (() -> Void)?
    private struct Loaded {
        let token: UUID
        let accountIdentity: UUID
        let credentialIdentity: UUID
        let expiresAt: Date
    }
    private var loaded: Loaded?
    private var context: Context?
    private var serial: UInt64 = 0
    private var busyOwner: UUID?
    private var task: Task<Void, Never>?
    // Cancel clears the display but does not cancel an issued POST's receipt observer.
    private var observingRevocation = false
    var selectedRow: LoginCredentialRow? { rows.first { $0.loginID == selectedLoginID } }
    var canRevoke: Bool { !busy && !requiresRefresh && confirmed && selectedRow != nil && loaded.map { Date() < $0.expiresAt } == true }
    func clearPrivate() {
        clearSecureInput?() // Clear secure field and private rows synchronously before cancellation/await.
        rows = []; nextAfter = nil; selectedLoginID = ""; confirmed = false; loaded = nil
        serial &+= 1
        context?.owner.invalidateLoginInventoryRequests()
        if !observingRevocation { task?.cancel() }
        task = nil; observingRevocation = false; context = nil; busyOwner = nil; busy = false; requiresRefresh = false
        status = "Login inventory cleared. Load explicitly."
    }
    private func begin(_ ctx: Context, message: String, revoking: Bool = false) -> (UInt64, UUID) {
        clearSecureInput?(); serial &+= 1; context = ctx; let ticket = UUID()
        busyOwner = ticket; busy = true; observingRevocation = revoking; status = message
        return (serial, ticket)
    }
    private func ownsResult(_ ctx: Context, expected: UInt64, ticket: UUID) -> Bool {
        ctx.isCurrentAccount() && ctx.owner.loginInventoryCredentialIdentity == ctx.credentialIdentity &&
            context?.owner === ctx.owner && context?.accountIdentity == ctx.accountIdentity &&
            serial == expected && busyOwner == ticket && !Task.isCancelled && ctx.canUse()
    }
    private func release(_ ctx: Context, expected: UInt64, ticket: UUID) {
        guard ctx.isCurrentAccount(), serial == expected, busyOwner == ticket else { return }
        busy = false; busyOwner = nil; task = nil; observingRevocation = false
    }
    private func failure(_ error: Error, ctx: Context, expected: UInt64, ticket: UUID, revoking: Bool) {
        guard ctx.isCurrentAccount() else { return } // Parent API/account identity first, not a selected SID/canUse.
        if let failure = error as? NativeFailure, case .loginRequired = failure {
            clearPrivate(); ctx.accountInvalidated(); return // API may already have reset its credential generation.
        }
        guard ownsResult(ctx, expected: expected, ticket: ticket) else { return }
        clearSecureInput?(); confirmed = false
        if revoking { loaded = nil; requiresRefresh = true; nextAfter = nil }
        status = (error as? LoginInventoryFailure)?.localizedDescription ?? (revoking ? LoginInventoryFailure.failed.localizedDescription : "Login list was not loaded. Refresh explicitly.")
    }
    func load(context ctx: Context, next: Bool = false) {
        guard !busy, ctx.isCurrentAccount(), ctx.canUse() else { return }
        let after: String?
        if next { guard !requiresRefresh, let cursor = nextAfter else { return }; after = cursor }
        else { after = nil }
        clearPrivate()
        let (expected, ticket) = begin(ctx, message: "Loading one page of at most 50 login credentials…")
        task = Task {
            defer { release(ctx, expected: expected, ticket: ticket) }
            do {
                let value = try await ctx.owner.loadLoginInventory(after: after)
                guard ownsResult(ctx, expected: expected, ticket: ticket) else { return }
                loaded = Loaded(token: value.token, accountIdentity: ctx.accountIdentity, credentialIdentity: ctx.credentialIdentity, expiresAt: value.expiresAt)
                rows = value.page.logins // Replace, never append pages or auto-select the first row.
                nextAfter = value.page.nextAfter; selectedLoginID = ""; confirmed = false; requiresRefresh = false
                status = "Loaded login credentials only · not attested devices. Changes between pages require explicit Refresh."
            } catch { failure(error, ctx: ctx, expected: expected, ticket: ticket, revoking: false) }
        }
    }
    func revoke(currentPassword: String, context ctx: Context) {
        clearSecureInput?() // The input is already cleared by its submit action; also cover direct callers.
        guard canRevoke, ctx.isCurrentAccount(), ctx.canUse(), let selected = selectedRow, let baseline = loaded,
              baseline.accountIdentity == ctx.accountIdentity, baseline.credentialIdentity == ctx.credentialIdentity else { return }
        do { try LoginInventoryValidation.password(currentPassword) }
        catch { confirmed = false; status = LoginInventoryFailure.invalidRequest.localizedDescription; return }
        loaded = nil; requiresRefresh = true; nextAfter = nil; confirmed = false
        let (expected, ticket) = begin(ctx, message: "Revoking only the selected login credential once…", revoking: true)
        let transport: Task<LoginInventoryRevocationResult, Error>
        do {
            transport = try ctx.owner.revokeLoginInventory(token: baseline.token, loginID: selected.loginID,
                isCurrent: selected.isCurrent, currentPassword: currentPassword, confirmed: true)
        } catch {
            failure(error, ctx: ctx, expected: expected, ticket: ticket, revoking: true)
            release(ctx, expected: expected, ticket: ticket); return
        }
        task = Task { // Retains only the transport result, not the password or request body.
            defer { release(ctx, expected: expected, ticket: ticket) }
            do {
                let result = try await transport.value
                guard ctx.isCurrentAccount() else { return } // An old login can never clear a replacement account.
                if result.receipt.requiresLogin, let cleared = result.clearedCredentialGeneration,
                   cleared == ctx.credentialIdentity, ctx.owner.acceptsClearedLoginInventoryGeneration(cleared) {
                    clearPrivate(); ctx.accountInvalidated(); return // Before ordinary operation nonce/cancel/canUse.
                }
                guard ownsResult(ctx, expected: expected, ticket: ticket) else { return }
                rows.removeAll { $0.loginID == selected.loginID }; selectedLoginID = ""
                status = "Selected login credential revoked. Other logins preserved. Refresh explicitly before another revoke."
            } catch { failure(error, ctx: ctx, expected: expected, ticket: ticket, revoking: true) }
        }
    }
}
