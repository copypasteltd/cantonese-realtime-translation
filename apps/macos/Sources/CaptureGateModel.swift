import Foundation
import Combine

// MainActor policy UI only. Nothing loads on mount, login, caption refresh or action change.
@MainActor final class CaptureGateModel: ObservableObject {
    struct Context {
        let owner: NativeAPI
        let identity: UUID
        let tenantID: String
        let sessionID: String
        let isCurrentAccount: @MainActor () -> Bool
        let isCurrent: @MainActor () -> Bool
        let canUse: @MainActor (Bool) -> Bool
        let authorityFailure: @MainActor (NativeFailure) -> Void
        let writeAttempt: @MainActor () -> Void
        let applyReceipt: @MainActor (CaptureGateDocument) -> Void
    }
    @Published private(set) var document: CaptureGateDocument?
    @Published private(set) var receipt: CaptureGateDocument?
    @Published var targetPaused = true { didSet { confirmed = false } }
    @Published var confirmed = false
    @Published private(set) var requiresReload = false
    @Published private(set) var busy = false
    @Published private(set) var status = "Stop first. Load the new-track policy explicitly."
    private var loaded: CaptureGateLoad?
    private var context: Context?
    private var task: Task<Void, Never>?
    private var serial: UInt64 = 0
    private var busyOwner: UUID?
    var effectiveDocument: CaptureGateDocument? { receipt ?? document }
    var canSave: Bool {
        !busy && !requiresReload && confirmed && loaded.map { Date() < $0.expiresAt } == true &&
        document.map { $0.paused != targetPaused && $0.version <= CaptureGateValidation.maximumExpectedVersion } == true
    }
    func clearPrivate() {
        serial &+= 1; task?.cancel(); task = nil
        context?.owner.invalidateCaptureGateRequests()
        busyOwner = nil; busy = false; loaded = nil; document = nil; receipt = nil
        confirmed = false; requiresReload = false; context = nil
        status = "Capture gate cleared. Load explicitly."
    }
    func observeSnapshot(_ value: NativeSnapshot, tenantID: String, sessionID: String) {
        if !CaptureGateValidation.readControl(value, tenantID: tenantID, sessionID: sessionID) { clearPrivate() }
        // An unchanged valid resource never rebases loaded.version, targetPaused or confirmed.
    }
    private func begin(_ ctx: Context, message: String) -> (UInt64, UUID) {
        serial &+= 1; context = ctx; let ticket = UUID(); busyOwner = ticket; busy = true; status = message
        return (serial, ticket)
    }
    private func ownsResult(_ ctx: Context, expected: UInt64, ticket: UUID) -> Bool {
        ctx.isCurrent() && context?.owner === ctx.owner && context?.identity == ctx.identity &&
        context?.tenantID == ctx.tenantID && context?.sessionID == ctx.sessionID && serial == expected &&
        busyOwner == ticket && !Task.isCancelled && ctx.canUse(false)
    }
    private func release(_ ctx: Context, expected: UInt64, ticket: UUID) {
        guard ctx.isCurrent(), serial == expected, busyOwner == ticket else { return }
        busy = false; busyOwner = nil; task = nil // A cancelled/old finally cannot unlock its successor.
    }
    private func failure(_ error: Error, ctx: Context, expected: UInt64, ticket: UUID, saving: Bool) {
        guard ctx.isCurrentAccount() else { return }
        if let gateError = error as? CaptureGateError, gateError == .loginRequired {
            ctx.authorityFailure(.loginRequired); return // Credential authority precedes SID/cancel/nonce/canUse.
        }
        guard ctx.isCurrent() else { return } // Parent resource identity survives API self-invalidation.
        if let gateError = error as? CaptureGateError, let authority = gateError.authorityFailure {
            ctx.authorityFailure(authority); return // Full-resource 403/404/410 BEFORE ordinary own cancellation.
        }
        guard ownsResult(ctx, expected: expected, ticket: ticket) else { return }
        if saving {
            requiresReload = true; confirmed = false
            status = "Save conflicted or uncertain. Loaded version retained read-only. Load explicitly before another Save."
        } else { status = CaptureGateError.unavailable.localizedDescription }
    }
    func load(context ctx: Context) {
        guard !busy, ctx.isCurrent(), ctx.canUse(false) else { return }
        clearPrivate() // Explicit Load is the only new baseline; reset confirmation first.
        ctx.owner.invalidateCaptureGateRequests()
        let (expected, ticket) = begin(ctx, message: "Loading new-track admission policy…")
        task = Task {
            defer { release(ctx, expected: expected, ticket: ticket) }
            do {
                guard ownsResult(ctx, expected: expected, ticket: ticket) else { return }
                let value = try await ctx.owner.loadCaptureGate()
                guard ownsResult(ctx, expected: expected, ticket: ticket) else { return }
                guard value.sessionID == ctx.sessionID, value.tenantID == ctx.tenantID, Date() < value.expiresAt else { throw CaptureGateError.unavailable }
                loaded = value; document = value.document; receipt = nil; targetPaused = !value.document.paused
                confirmed = false; requiresReload = false
                status = "Policy loaded. Stop all tracks before changing admission. Completed sessions are read-only."
            } catch { failure(error, ctx: ctx, expected: expected, ticket: ticket, saving: false) }
        }
    }
    func save(context ctx: Context) {
        guard canSave, ctx.isCurrent(), ctx.canUse(true), let loaded, let document,
              loaded.sessionID == ctx.sessionID, loaded.tenantID == ctx.tenantID else { return }
        let paused = targetPaused, expectedVersion = document.version, confirmation = confirmed
        requiresReload = true; confirmed = false // Consume locally BEFORE Task/POST; never auto retry/GET.
        let (expected, ticket) = begin(ctx, message: "Saving one new-track policy compare-and-swap…")
        ctx.writeAttempt()
        task = Task {
            defer { release(ctx, expected: expected, ticket: ticket) }
            do {
                guard ownsResult(ctx, expected: expected, ticket: ticket), ctx.canUse(true) else { return }
                let value = try await ctx.owner.saveCaptureGate(load: loaded, expected: expectedVersion, paused: paused, confirmed: confirmation)
                guard ownsResult(ctx, expected: expected, ticket: ticket) else { return }
                try value.validateReceipt(sessionID: ctx.sessionID, paused: paused, expected: expectedVersion)
                receipt = value; ctx.applyReceipt(value)
                status = "Policy Save confirmed. Load again before another Save. Resume never starts audio; refresh session permissions before explicit Start."
            } catch { failure(error, ctx: ctx, expected: expected, ticket: ticket, saving: true) }
        }
    }
}
