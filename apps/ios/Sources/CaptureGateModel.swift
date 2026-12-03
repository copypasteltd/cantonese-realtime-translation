import Foundation
import SwiftUI

@MainActor struct CaptureGateContext {
    let owner: NativeAPI
    let accountGeneration: UInt64
    let session: String, tenant: String
    // Parent authority intentionally survives API self-invalidation and render cancellation.
    let credentialCurrent: @MainActor () -> Bool
    let identityCurrent: @MainActor () -> Bool
    let canLoad: @MainActor () -> Bool
    let canSave: @MainActor () -> Bool
    let authorityFailure: @MainActor (Error) async -> Void
    let captureAuthorityInvalidated: @MainActor () -> Void
}
enum CaptureGateAction: String, CaseIterable, Identifiable {
    case pause, resume
    var id: String { rawValue }
    var paused: Bool { self == .pause }
    var label: String { self == .pause ? "Pause NEW tracks" : "Resume admission only" }
}
@MainActor final class CaptureGateModel: ObservableObject {
    @Published private(set) var loaded: CaptureGateLoad?
    @Published private(set) var receipt: CaptureGateDocument?
    @Published var action: CaptureGateAction = .pause { didSet { if action != oldValue { confirmed = false } } }
    @Published var confirmed = false
    @Published private(set) var requiresReload = false, busy = false
    @Published private(set) var notice = "Stop-first NEW-track admission only · explicitly Load; nothing is fetched automatically."
    private var context: CaptureGateContext?
    private var operationSerial: UInt64 = 0
    private var busyOwner: UUID?, actorTicket: UUID?
    private var task: Task<Void, Never>?, invalidation: Task<Void, Never>?
    private func cancelRequest() {
        operationSerial &+= 1; task?.cancel(); task = nil
        let old = context, ticket = actorTicket, prior = invalidation
        actorTicket = nil; busyOwner = nil; busy = false
        if let old, let ticket {
            invalidation = Task<Void, Never> {
                if let prior { await prior.value }
                await old.owner.invalidateCaptureGate(ticket: ticket)
            }
        }
    }
    func clearPrivate() {
        loaded = nil; receipt = nil; confirmed = false; requiresReload = false; action = .pause
        cancelRequest(); context = nil
    }
    func cancel() {
        clearPrivate()
        notice = "Gate cancelled · loaded object, version and confirmation cleared before cancellation await."
    }
    func observe(_ access: SessionAccess?) {
        // Normal unchanged metadata does NOT rebase the loaded gate version/action/confirmation.
        if !CaptureGateValidation.permits(access) { clearPrivate() }
    }
    var canSave: Bool {
        guard !busy, !requiresReload, let loaded, confirmed, context?.canSave() == true,
              DirectoryValidation.now < loaded.expiresAt, loaded.document.version <= CaptureGateValidation.maximumExpectedVersion,
              action.paused != loaded.document.paused else { return false }
        return true // Version zero is a valid, independently loaded gate generation.
    }
    private func ownsResult(_ ctx: CaptureGateContext, serial: UInt64, ticket: UUID) -> Bool {
        ctx.identityCurrent() && context?.owner === ctx.owner && context?.accountGeneration == ctx.accountGeneration &&
        context?.session == ctx.session && context?.tenant == ctx.tenant && operationSerial == serial && busyOwner == ticket && !Task.isCancelled
    }
    private func begin(_ ctx: CaptureGateContext) -> (UInt64, UUID, Task<Void, Never>?) {
        operationSerial &+= 1; let ticket = UUID(); context = ctx; actorTicket = ticket; busyOwner = ticket; busy = true
        return (operationSerial, ticket, invalidation)
    }
    private func release(_ ctx: CaptureGateContext, serial: UInt64, ticket: UUID) {
        guard ctx.identityCurrent(), context?.owner === ctx.owner, context?.accountGeneration == ctx.accountGeneration,
              operationSerial == serial, busyOwner == ticket else { return }
        busy = false; busyOwner = nil; task = nil
    }
    private func failure(_ error: Error, ctx: CaptureGateContext, serial: UInt64, ticket: UUID, saving: Bool) async {
        // Credential/API/account FIRST; no SID, canUse, operation nonce or Task cancellation here.
        guard ctx.credentialCurrent() else { return }
        if let failure = error as? CaptureGateError, case .loginRequired = failure {
            clearPrivate(); await ctx.authorityFailure(error); return
        }
        guard ctx.identityCurrent() else { return }
        if error is CaptureGateResourceError {
            // Full resource authority BEFORE ownsResult, including after API self-cleanup.
            clearPrivate(); await ctx.authorityFailure(error); return
        }
        guard ownsResult(ctx, serial: serial, ticket: ticket) else { return }
        confirmed = false
        if saving {
            requiresReload = true
            if let failure = error as? CaptureGateError, case .conflict = failure {
                notice = "Gate conflict · loaded version retained read-only. Explicit Load/Reload required; no automatic GET or retry."
            } else { notice = "Gate Save uncertain · loaded version retained read-only. Explicit Load/Reload required; no automatic retry." }
        } else { notice = "Gate unavailable or invalid · check current read + control and expiry, then explicitly Load. No response body displayed." }
    }
    func load(context ctx: CaptureGateContext) {
        guard !busy, ctx.identityCurrent(), ctx.canLoad() else { return }
        loaded = nil; receipt = nil; confirmed = false; requiresReload = false
        let (serial, ticket, pending) = begin(ctx)
        notice = "Loading small admission policy only · no transcript, model or owner preflight."
        task = Task<Void, Never> {
            defer { release(ctx, serial: serial, ticket: ticket) }
            if let pending { await pending.value }
            guard ownsResult(ctx, serial: serial, ticket: ticket), ctx.canLoad() else { return }
            do {
                let value = try await ctx.owner.loadCaptureGate(session: ctx.session, tenant: ctx.tenant, ticket: ticket)
                guard ownsResult(ctx, serial: serial, ticket: ticket), ctx.canLoad(), value.session == ctx.session,
                      value.tenant == ctx.tenant, value.document.sessionID == ctx.session else { return }
                loaded = value; action = value.document.paused ? .resume : .pause; confirmed = false
                notice = "Loaded independent gate version · completed sessions are read-only. Stop and settle ALL tracks before a change."
            } catch { await failure(error, ctx: ctx, serial: serial, ticket: ticket, saving: false) }
        }
    }
    func save() {
        guard canSave, let ctx = context, let loaded else { return }
        let target = action.paused, confirmation = confirmed, expected = loaded.document.version
        do {
            let patch = try CaptureGatePatch(loaded: loaded.document, expected: expected, paused: target, confirmed: confirmation)
            _ = try CaptureGateValidation.body(patch) // Exact UTF8 byte bound before scheduling HTTP.
        } catch { notice = "Choose a different action and explicitly confirm against the loaded gate version. Nothing sent."; return }
        let (serial, ticket, pending) = begin(ctx)
        requiresReload = true; confirmed = false
        ctx.captureAuthorityInvalidated() // Conservative until a real GET, even if POST result is cancelled/uncertain.
        task = Task<Void, Never> {
            defer { release(ctx, serial: serial, ticket: ticket) }
            if let pending { await pending.value }
            guard ownsResult(ctx, serial: serial, ticket: ticket), ctx.canSave() else { return }
            do {
                let value = try await ctx.owner.saveCaptureGate(loaded: loaded, session: ctx.session, tenant: ctx.tenant,
                    expectedVersion: expected, paused: target, confirmed: confirmation, ticket: ticket)
                guard ownsResult(ctx, serial: serial, ticket: ticket) else { return }
                let patch = try CaptureGatePatch(loaded: loaded.document, expected: expected, paused: target, confirmed: confirmation)
                try patch.validate(value, session: ctx.session)
                receipt = value; requiresReload = true; confirmed = false
                ctx.captureAuthorityInvalidated()
                notice = "Verified policy receipt · explicit Load required before another Save. Resume never starts audio; fresh real session Refresh is required before Start."
            } catch { await failure(error, ctx: ctx, serial: serial, ticket: ticket, saving: true) }
        }
    }
}

// Plain native controls, outside the session-owner management context. No appearance-triggered load.
@MainActor struct CaptureGateSection: View {
    @ObservedObject var model: CaptureGateModel
    let enabled: Bool
    let load: () -> Void
    var body: some View {
        Section("NEW-track admission · stop first") {
            Text("Pause only prevents NEW tracks after ALL existing tracks have ended. Not live pause, handoff, or resuming a stream. Resume never starts a source.").font(.footnote)
            Text("Requires session read + control; ownership and model readiness are not required. Completed sessions may be loaded read-only.").font(.footnote)
            Button("Load / Reload gate · discard confirmation", action: load).frame(minHeight: 44).disabled(!enabled || model.busy)
            if let loaded = model.loaded {
                Text("Loaded version: \(loaded.document.version) · paused: \(loaded.document.paused ? "true" : "false")")
                    .textSelection(.enabled).monospacedDigit().accessibilityLabel("Loaded independent gate version and paused state")
                Text("Scope: " + loaded.document.scope + " · explicit NEW Start required · after all tracks ended").textSelection(.enabled)
                Picker("Admission action", selection: $model.action) {
                    ForEach(CaptureGateAction.allCases) { action in Text(action.label).tag(action) }
                }.disabled(!enabled || model.busy || model.requiresReload)
                Toggle("I explicitly confirm this stop-first NEW-track change", isOn: $model.confirmed)
                    .frame(minHeight: 44).disabled(!enabled || model.busy || model.requiresReload)
                Button("Save admission policy") { model.save() }.frame(minHeight: 44).disabled(!model.canSave)
            }
            if let receipt = model.receipt {
                Text("Verified receipt version: \(receipt.version) · paused: \(receipt.paused ? "true" : "false")")
                    .textSelection(.enabled).monospacedDigit()
            }
            Text(model.notice).accessibilityLabel("Admission policy status: " + model.notice)
            if model.busy { ProgressView("Gate request pending · Cancel, Stop and Logout stay available") }
            Button("Cancel gate") { model.cancel() }.frame(minHeight: 44)
        }
    }
}
