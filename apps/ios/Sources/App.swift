import SwiftUI
import Combine

@main struct CantoneseCaptionIOSApp: App {
    var body: some Scene { WindowGroup { Workspace() } }
}

@MainActor final class WorkspaceModel: ObservableObject {
    @Published var origin = "https://", email = "", password = ""
    @Published var status = "Not signed in", captions = CaptionProjection.emptyCaptions
    @Published var busy = false, active = false, stopping = false, signedIn = false, hasSession = false
    @Published var peak: Double = 0
    @Published var samples: UInt64 = 0
    @Published var workspaceRows: [WorkspaceRow] = []
    @Published var sessionRows: [SessionSummary] = []
    @Published var workspaceChoice = "", sessionChoice = ""
    @Published private(set) var workspaceID: String?
    @Published private(set) var directoryKnown = false, directoryBusy = false
    @Published private(set) var selectedAccess: SessionAccess?
    let transcriptExport = TranscriptExportModel()
    let transcriptContent = TranscriptContentModel()
    let sessionManagement = SessionManagementModel()
    let loginInventory = LoginInventoryModel()
    let captureGate = CaptureGateModel()
    var gateBusy: Bool { captureGate.busy }
    private var selectedAccessObservedAt: TimeInterval?
    @Published private(set) var requiresFreshCapture = true
    private var accountGeneration: UInt64 = 0
    private var childObservations = Set<AnyCancellable>()
    var resourceBusy: Bool { transcriptContent.busy || transcriptExport.busy || sessionManagement.busy }
    var scopeChangesDisabled: Bool { changesDisabled || resourceBusy || loginInventory.busy }
    var canUseContent: Bool { signedIn && directoryKnown && hasSession && api != nil && !changesDisabled && !transcriptExport.busy && !sessionManagement.busy && !loginInventory.busy && !gateBusy && TranscriptContentValidation.permits(selectedAccess) }
    var canEditContent: Bool { canUseContent && TranscriptContentValidation.permits(selectedAccess, editing: true) }
    var contentSegmentIDs: [String] { projection.durable.map { $0.id } }
    var canPrepareExport: Bool { signedIn && directoryKnown && hasSession && api != nil && !changesDisabled && !transcriptContent.busy && !sessionManagement.busy && !loginInventory.busy && !gateBusy }
    private var directorySerial: UInt64 = 0
    private var directoryBusyTicket: UInt64?
    private var directoryRequest: Task<Void, Never>?
    var changesDisabled: Bool { busy || active || stopping || directoryBusy }
    var canStartUpload: Bool { !requiresFreshCapture && directoryKnown && hasSession && selectedAccess?.captureAllowed == true }
    private var api: NativeAPI?
    private var sessionID: String?
    private let capture = NativeCapture()
    private var track: NativeTrack?
    private var ingress: PCMIngress?
    private var meter: Task<Void, Never>?
    private var polling: Task<Void, Never>?
    private var manualSnapshot: Task<Void, Never>?
    private var generation: UInt64 = 0
    private var identityGeneration: UInt64 = 0
    private var requestSerial: UInt64 = 0
    private var projection = CaptionProjection()
    private var captionChangeFeed = CaptionChangeFeed()
    private var snapshotOwner: UUID?
    private struct FinalSnapshotWaiter {
        let ticket: UUID
        let owner: NativeAPI
        let account: UInt64, identity: UInt64
        let sid: String, tenant: String
        let continuation: CheckedContinuation<Bool, Never>
    }
    private var finalSnapshotWaiter: FinalSnapshotWaiter?
    private var finalSnapshot: Task<Void, Never>?
    private var finalRefreshTicket: UUID?
    init() {
        capture.onInterruption = { [weak self] in self?.sourceInterrupted() }
        // Forward child busy changes so all mutually exclusive action controls update immediately.
        for publisher in [transcriptContent.objectWillChange, transcriptExport.objectWillChange, sessionManagement.objectWillChange, loginInventory.objectWillChange, captureGate.objectWillChange] {
            publisher.sink { [weak self] _ in self?.objectWillChange.send() }.store(in: &childObservations)
        }
    }
    // Synchronous UI invalidation precedes actor/network await, so old account data cannot reappear.
    private func invalidateIdentity() -> NativeAPI? {
        captureGate.clearPrivate()
        transcriptExport.clear(); transcriptContent.clearPrivate(); sessionManagement.clearPrivate(); loginInventory.clearPrivate()
        accountGeneration &+= 1
        identityGeneration &+= 1; generation &+= 1
        cancelSnapshotRequests(); resetCaptions(); clearDirectoryRequests(); clearDirectories()
        let old = api; api = nil; sessionID = nil; signedIn = false; hasSession = false
        return old
    }
    private func current(_ owner: NativeAPI, identity: UInt64, session: String) -> Bool {
        signedIn && api === owner && identityGeneration == identity && sessionID == session && hasSession
    }
    func login() {
        guard !changesDisabled, !resourceBusy, !loginInventory.busy, !gateBusy else { return }
        let endpoint = origin, account = email, secret = password; password = ""
        let old = invalidateIdentity(); let ticket = identityGeneration; busy = true
        Task {
            if let old { await old.logout() }
            guard identityGeneration == ticket else { return }
            do {
                let candidate = try NativeAPI(origin: endpoint); try await candidate.login(email: account, password: secret)
                guard identityGeneration == ticket, !Task.isCancelled else { await candidate.logout(); return }
                api = candidate; signedIn = true; status = "Logged in · bearer only in memory · explicitly refresh workspaces"
            } catch { if identityGeneration == ticket { status = "Login rejected · check account and HTTPS origin" } }
            if identityGeneration == ticket { busy = false }
        }
    }
    private func clearDirectories() {
        workspaceRows = []; sessionRows = []; workspaceChoice = ""; sessionChoice = ""
        workspaceID = nil; directoryKnown = false; selectedAccess = nil; selectedAccessObservedAt = nil; requiresFreshCapture = true
    }
    private func clearDirectoryRequests() {
        directorySerial &+= 1; directoryRequest?.cancel(); directoryRequest = nil
        directoryBusyTicket = nil; directoryBusy = false
    }
    // Stop first is deliberate: scope-changing controls never race an active/stopping/pending Start.
    private func beforeSwitch(workspace: Bool) {
        captureGate.clearPrivate()
        transcriptExport.clear(); transcriptContent.clearPrivate(); sessionManagement.clearPrivate(); loginInventory.clearPrivate()
        identityGeneration &+= 1; generation &+= 1
        cancelSnapshotRequests(); resetCaptions(); clearDirectoryRequests()
        sessionID = nil; hasSession = false; selectedAccess = nil; selectedAccessObservedAt = nil; requiresFreshCapture = true; sessionRows = []; sessionChoice = ""
        if workspace { workspaceRows = []; workspaceChoice = ""; workspaceID = nil; directoryKnown = false }
    }
    private func beginDirectoryRequest() -> UInt64 {
        directorySerial &+= 1; let ticket = directorySerial
        directoryBusyTicket = ticket; directoryBusy = true; return ticket
    }
    private func releaseDirectory(_ ticket: UInt64) {
        guard directoryBusyTicket == ticket else { return }
        directoryBusyTicket = nil; directoryBusy = false; directoryRequest = nil
    }
    private func currentDirectory(_ owner: NativeAPI, identity: UInt64, ticket: UInt64) -> Bool {
        signedIn && api === owner && identityGeneration == identity && directoryBusyTicket == ticket && !Task.isCancelled
    }
    private func publishWorkspaces(_ value: WorkspaceList) {
        workspaceRows = value.workspaces; workspaceID = value.active_tenant_id
        workspaceChoice = value.active_tenant_id; directoryKnown = true
        status = "Workspace confirmed by GET · select explicitly to repair a recovered home scope"
    }
    func refreshWorkspaces() {
        guard let owner = api, signedIn, !changesDisabled, !resourceBusy, !loginInventory.busy, !gateBusy else { return }
        beforeSwitch(workspace: true); let identity = identityGeneration; let ticket = beginDirectoryRequest()
        directoryRequest = Task {
            defer { releaseDirectory(ticket) }
            await owner.invalidateDirectory()
            guard currentDirectory(owner, identity: identity, ticket: ticket) else { return }
            do {
                let value = try await owner.workspaces()
                guard currentDirectory(owner, identity: identity, ticket: ticket) else { return }
                publishWorkspaces(value)
            } catch { await directoryFailed(error, owner: owner, identity: identity, ticket: ticket) }
        }
    }
    func selectWorkspace() {
        guard let owner = api, signedIn, !changesDisabled, !resourceBusy, !loginInventory.busy, !gateBusy,
              workspaceRows.contains(where: { $0.id == workspaceChoice }) else { return }
        let requested = workspaceChoice
        beforeSwitch(workspace: true); let identity = identityGeneration; let ticket = beginDirectoryRequest()
        directoryRequest = Task {
            defer { releaseDirectory(ticket) }
            await owner.invalidateDirectory()
            guard currentDirectory(owner, identity: identity, ticket: ticket) else { return }
            do {
                let value = try await owner.selectWorkspace(requested)
                guard currentDirectory(owner, identity: identity, ticket: ticket) else { return }
                publishWorkspaces(value) // Server actual active ID wins, NOT requested.
            } catch { await directoryFailed(error, owner: owner, identity: identity, ticket: ticket) }
        }
    }
    func refreshSessions() {
        guard let owner = api, signedIn, directoryKnown, let tenant = workspaceID, !changesDisabled, !resourceBusy, !loginInventory.busy, !gateBusy else { return }
        captureGate.clearPrivate()
        transcriptExport.clear(); transcriptContent.clearPrivate(); sessionManagement.clearPrivate(); loginInventory.clearPrivate()
        let identity = identityGeneration; let ticket = beginDirectoryRequest()
        directoryRequest = Task {
            defer { releaseDirectory(ticket) }
            do {
                let value = try await owner.sessions()
                guard currentDirectory(owner, identity: identity, ticket: ticket), workspaceID == tenant else { return }
                sessionRows = value.sessions
                if !sessionRows.contains(where: { $0.id == sessionChoice }) { sessionChoice = "" }
                status = "Session metadata refreshed · explicitly select a session"
            } catch { await directoryFailed(error, owner: owner, identity: identity, ticket: ticket) }
        }
    }
    func selectSession() {
        guard let owner = api, signedIn, directoryKnown, let tenant = workspaceID, !changesDisabled, !resourceBusy, !loginInventory.busy, !gateBusy,
              sessionRows.contains(where: { $0.id == sessionChoice }) else { return }
        let requested = sessionChoice
        beforeSwitch(workspace: false); let identity = identityGeneration; let ticket = beginDirectoryRequest()
        directoryRequest = Task {
            defer { releaseDirectory(ticket) }
            await owner.invalidateSessionSelection()
            guard currentDirectory(owner, identity: identity, ticket: ticket), workspaceID == tenant else { return }
            do {
                let value = try await owner.selectSession(requested)
                guard currentDirectory(owner, identity: identity, ticket: ticket), workspaceID == tenant else { return }
                sessionID = value.id; hasSession = true; selectedAccess = value.access; selectedAccessObservedAt = DirectoryValidation.now; requiresFreshCapture = false
                projection.replace(with: value); captions = projection.captions
                try? captionChangeFeed.rememberSnapshot(now: ProcessInfo.processInfo.systemUptime, volatile: !projection.live.isEmpty || !projection.drafts.isEmpty)
                status = value.access.captureAllowed ? "Session selected · Start rechecks current rights" : "Read-only session · capture unavailable"
            } catch { await directoryFailed(error, owner: owner, identity: identity, ticket: ticket) }
        }
    }
    private func directoryFailed(_ error: Error, owner: NativeAPI, identity: UInt64, ticket: UInt64) async {
        guard signedIn, api === owner, identityGeneration == identity else { return }
        if let failure = error as? NativeAPI.APIError {
            switch failure {
            case .loginRequired, .rejected(401):
                finishWithoutTrack(); _ = invalidateIdentity(); status = "Login required · private directories cleared"; return
            default: break
            }
        }
        guard !Task.isCancelled, directoryBusyTicket == ticket else { return }
        if let failure = error as? NativeAPI.APIError {
            switch failure {
            case .rejected(403):
                beforeSwitch(workspace: true); status = "Workspace uncertain · refresh then explicitly select"
                await owner.invalidateDirectory(); return
            case .rejected(404), .rejected(410):
                beforeSwitch(workspace: false); status = "Session unavailable · selection cleared"
                await owner.invalidateSessionSelection(); return
            default: break
            }
        }
        status = directoryKnown ? "Directory request unavailable · explicit retry only" : "Workspace uncertain · refresh required before session actions"
    }
    func createSession() {
        guard let owner = api, signedIn, directoryKnown, let tenant = workspaceID, !changesDisabled, !resourceBusy, !loginInventory.busy, !gateBusy else { return }
        captureGate.clearPrivate()
        transcriptExport.clear(); transcriptContent.clearPrivate(); sessionManagement.clearPrivate(); loginInventory.clearPrivate()
        identityGeneration &+= 1; generation &+= 1; let identity = identityGeneration
        cancelSnapshotRequests(); resetCaptions(); clearDirectoryRequests()
        sessionID = nil; hasSession = false; selectedAccess = nil; sessionRows = []; sessionChoice = ""
        let ticket = beginDirectoryRequest()
        directoryRequest = Task {
            defer { releaseDirectory(ticket) }
            do {
                try await owner.createSession()
                guard currentDirectory(owner, identity: identity, ticket: ticket), workspaceID == tenant else { return }
                let sid = await owner.currentSessionID()
                guard currentDirectory(owner, identity: identity, ticket: ticket), workspaceID == tenant, let sid else { return }
                // A creation ID is not capture authority: adopt only its fresh full authorized GET.
                let value = try await owner.selectSession(sid)
                guard currentDirectory(owner, identity: identity, ticket: ticket), workspaceID == tenant else { return }
                sessionID = value.id; hasSession = true; selectedAccess = value.access; selectedAccessObservedAt = DirectoryValidation.now; requiresFreshCapture = false
                projection.replace(with: value); captions = projection.captions
                try? captionChangeFeed.rememberSnapshot(now: ProcessInfo.processInfo.systemUptime, volatile: !projection.live.isEmpty || !projection.drafts.isEmpty)
                status = "Session created and selected · Start rechecks rights"
            } catch { await directoryFailed(error, owner: owner, identity: identity, ticket: ticket) }
        }
    }
    private func cancelSnapshotRequests() {
        captionChangeFeed.reset() // BEFORE cancellation or any lifecycle/network await.
        requestSerial &+= 1
        polling?.cancel(); manualSnapshot?.cancel(); finalSnapshot?.cancel()
        polling = nil; manualSnapshot = nil; finalSnapshot = nil; finalRefreshTicket = nil
        if let waiter = finalSnapshotWaiter { finalSnapshotWaiter = nil; waiter.continuation.resume(returning: false) }
        // Keep an in-flight slot until its exact owner settles; a final GET may wait for it.
    }
    private func cancelFinalSnapshotWaiter(_ ticket: UUID) {
        guard let waiter = finalSnapshotWaiter, waiter.ticket == ticket else { return }
        finalSnapshotWaiter = nil; waiter.continuation.resume(returning: false)
    }
    private func releaseSnapshot(_ ticket: UUID) {
        guard snapshotOwner == ticket else { return }
        snapshotOwner = nil
        guard let waiter = finalSnapshotWaiter else { return }
        finalSnapshotWaiter = nil
        let valid = accountGeneration == waiter.account && current(waiter.owner, identity: waiter.identity, session: waiter.sid) && workspaceID == waiter.tenant
        if valid { snapshotOwner = waiter.ticket } // Reserve BEFORE resuming; a stale poll cannot steal it.
        waiter.continuation.resume(returning: valid)
    }
    private func acquireSnapshot(_ owner: NativeAPI, account: UInt64, identity: UInt64, sid: String, tenant: String, final: Bool) async -> UUID? {
        guard !Task.isCancelled, accountGeneration == account, current(owner, identity: identity, session: sid), workspaceID == tenant else { return nil }
        let ticket = UUID()
        if snapshotOwner == nil { snapshotOwner = ticket; return ticket }
        guard final, finalSnapshotWaiter == nil else { return nil }
        let admitted: Bool = await withTaskCancellationHandler(operation: {
            await withCheckedContinuation { continuation in
                finalSnapshotWaiter = FinalSnapshotWaiter(ticket: ticket, owner: owner, account: account, identity: identity,
                    sid: sid, tenant: tenant, continuation: continuation)
            }
        }, onCancel: { [weak self] in
            Task { @MainActor in self?.cancelFinalSnapshotWaiter(ticket) }
        })
        guard admitted, !Task.isCancelled, snapshotOwner == ticket, accountGeneration == account,
              current(owner, identity: identity, session: sid), workspaceID == tenant else { releaseSnapshot(ticket); return nil }
        return ticket
    }
    private func snapshotOperationCurrent(_ owner: NativeAPI, account: UInt64, identity: UInt64, sid: String, tenant: String,
                                          serial: UInt64, slot: UUID, run: UInt64, automatic: Bool) -> Bool {
        !Task.isCancelled && accountGeneration == account && current(owner, identity: identity, session: sid) && workspaceID == tenant &&
        serial == requestSerial && snapshotOwner == slot && generation == run && (!automatic || (track != nil && active && !stopping))
    }
    private func resetCaptions() { projection.reset(); captions = CaptionProjection.emptyCaptions }
    private func dropLiveCaptions() {
        // Also fence an in-flight request so stopped/interrupted live text cannot reappear.
        cancelSnapshotRequests(); projection.clearLive(); captions = projection.captions
    }
    func refresh() {
        guard !resourceBusy, !loginInventory.busy, !gateBusy else { return }
        guard let owner = api, let sid = sessionID, signedIn, hasSession else { return }
        let identity = identityGeneration; manualSnapshot?.cancel()
        manualSnapshot = Task {
            guard !Task.isCancelled, current(owner, identity: identity, session: sid) else { return }
            await readSnapshot(owner, identity: identity, sid: sid)
        }
    }
    @discardableResult
    private func readSnapshot(_ owner: NativeAPI, identity: UInt64, sid: String, automatic: Bool = false, final: Bool = false) async -> Bool {
        guard !Task.isCancelled, current(owner, identity: identity, session: sid), let tenant = workspaceID else { return false }
        guard !automatic || (track != nil && active && !stopping) else { return false }
        let account = accountGeneration, run = generation
        guard let slot = await acquireSnapshot(owner, account: account, identity: identity, sid: sid, tenant: tenant, final: final) else { return false }
        defer { releaseSnapshot(slot) }
        guard !Task.isCancelled, current(owner, identity: identity, session: sid), accountGeneration == account,
              workspaceID == tenant, generation == run, !automatic || (track != nil && active && !stopping) else { return false }
        // Allocate only after owning the actual singleflight slot, never while merely waiting.
        requestSerial &+= 1; let serial = requestSerial
        var proposal: CaptionChangeProposal?
        defer { if let proposal { captionChangeFeed.abort(proposal) } }
        do {
            if automatic {
                let summary = try await owner.readCaptionEvents(after: captionChangeFeed.cursor)
                guard snapshotOperationCurrent(owner, account: account, identity: identity, sid: sid, tenant: tenant,
                    serial: serial, slot: slot, run: run, automatic: true) else { return false }
                let prepared = try captionChangeFeed.prepare(summary, now: ProcessInfo.processInfo.systemUptime)
                proposal = prepared
                if !prepared.needsSnapshot {
                    try captionChangeFeed.commit(prepared, now: ProcessInfo.processInfo.systemUptime)
                    return false // Quiet pages never publish metadata, captions, gate or capture authority.
                }
            }
            let snapshot = try await owner.snapshot() // Manual/preflight/final ALWAYS real GET.
            guard !Task.isCancelled, current(owner, identity: identity, session: sid),
                  serial == requestSerial, snapshot.id == sid,
                  snapshotOperationCurrent(owner, account: account, identity: identity, sid: sid, tenant: tenant,
                    serial: serial, slot: slot, run: run, automatic: automatic) else { return false }
            projection.replace(with: snapshot)
            if track == nil || !active || stopping { projection.clearLive() }
            captions = projection.captions; selectedAccess = snapshot.access
            selectedAccessObservedAt = DirectoryValidation.now; requiresFreshCapture = false; captureGate.observe(snapshot.access)
            if !TranscriptExportValidation.permits(snapshot, session: sid, tenant: tenant) { transcriptExport.clear() }
            // Existing full-snapshot publication remains the only source of card/capture authority.
            if !TranscriptContentValidation.permits(snapshot.access, editing: transcriptContent.editing) { transcriptContent.clearPrivate() }
            sessionManagement.observe(snapshot.access)
            let snapshotVolatile = !projection.live.isEmpty || !projection.drafts.isEmpty // Actual accepted/rendered projection, after the stop filter.
            if let proposal {
                try captionChangeFeed.commit(proposal, snapshotAccepted: true, snapshotVolatile: snapshotVolatile,
                                             now: ProcessInfo.processInfo.systemUptime)
            } else { try captionChangeFeed.rememberSnapshot(now: ProcessInfo.processInfo.systemUptime, volatile: snapshotVolatile) }
            if active, track != nil, !snapshot.access.captureAllowed {
                finishWithoutTrack(); status = "Capture no longer allowed · source stopped · authorized history retained"
            }
            return true
        } catch {
            await snapshotFailed(error, owner: owner, account: account, identity: identity, sid: sid, tenant: tenant, serial: serial, slot: slot)
            return false
        }
    }
    private func snapshotFailed(_ error: Error, owner: NativeAPI, account: UInt64, identity: UInt64, sid: String, tenant: String,
                                serial: UInt64, slot: UUID) async {
        // Parent ACCOUNT/API lifecycle FIRST; Stop/request serial and resource hints cannot hide a known 401.
        guard signedIn, api === owner, accountGeneration == account else { return }
        var apiFailure = error as? NativeAPI.APIError
        if let authority = error as? NativeAPI.CaptionEventAuthorityError {
            if authority.status != 401 {
                guard current(owner, identity: identity, session: sid), workspaceID == tenant else { return }
            }
            guard let status = await owner.consumeCaptionEventAuthority(authority) else { return }
            guard signedIn, api === owner, accountGeneration == account else { return }
            apiFailure = status == 401 ? .loginRequired : .rejected(status)
        }
        if let failure = apiFailure {
            switch failure {
            case .loginRequired, .rejected(401):
                finishWithoutTrack(); _ = invalidateIdentity(); status = "Login required · captions cleared"; return
            default: break
            }
        }
        // Known resource authority requires full current tenant/SID BEFORE ordinary cancellation/serial.
        guard current(owner, identity: identity, session: sid), workspaceID == tenant else { return }
        if let failure = apiFailure {
            switch failure {
            case .rejected(403), .rejected(404), .rejected(410):
                captureGate.clearPrivate()
                transcriptExport.clear(); transcriptContent.clearPrivate(); sessionManagement.clearPrivate(); loginInventory.clearPrivate()
                finishWithoutTrack(); identityGeneration &+= 1
                cancelSnapshotRequests(); resetCaptions(); sessionID = nil; hasSession = false; selectedAccess = nil
                selectedAccessObservedAt = nil; requiresFreshCapture = true
                sessionRows = []; sessionChoice = ""; clearDirectoryRequests()
                status = "Session unavailable · captions cleared"
                if case .rejected(403) = failure {
                    clearDirectories(); status = "Workspace uncertain · explicitly refresh/select workspace"
                    await owner.invalidateDirectory()
                } else { await owner.clearSelectedSession(ifMatching: sid) }
                return
            default: break
            }
        }
        guard !Task.isCancelled, serial == requestSerial, snapshotOwner == slot else { return }
        projection.clearLive(); captions = projection.captions
        status = "Snapshot unavailable · temporary captions cleared"
    }
    var canUseLoginInventory: Bool {
        signedIn && api != nil && !changesDisabled && !transcriptContent.busy && !transcriptExport.busy && !sessionManagement.busy && !gateBusy
    }
    private func loginInventoryContext() -> LoginInventoryContext? {
        guard canUseLoginInventory, let owner = api else { return nil }
        let identity = accountGeneration
        return LoginInventoryContext(owner: owner, accountGeneration: identity,
            credentialCurrent: { [weak self] in
                guard let self else { return false }
                return self.signedIn && self.api === owner && self.accountGeneration == identity
            }, canUse: { [weak self] in self?.canUseLoginInventory == true },
            accountInvalidated: { [weak self] in self?.loginInventoryAccountInvalidated(owner: owner, identity: identity) })
    }
    func loadLoginInventory() { if let context = loginInventoryContext() { loginInventory.load(context) } }
    private func loginInventoryAccountInvalidated(owner: NativeAPI, identity: UInt64) {
        // Producer-verified self receipt/current 401: never use SID, canUse, nonce or cancellation as authority.
        guard signedIn, api === owner, accountGeneration == identity else { return }
        let old = invalidateIdentity() // All account/private state cleared BEFORE owned capture cleanup await.
        password = ""; finishWithoutTrack(); status = "Login required · account credential revoked · all private state cleared"
        if let old { Task { await old.logout() } }
    }
    var canLoadCaptureGate: Bool {
        guard signedIn, api != nil, directoryKnown, hasSession, workspaceID != nil, sessionID != nil,
              !changesDisabled, !resourceBusy, !loginInventory.busy, let observed = selectedAccessObservedAt,
              DirectoryValidation.now >= observed, DirectoryValidation.now - observed <= CaptureGateValidation.hintLifetime else { return false }
        return CaptureGateValidation.permits(selectedAccess) // Read + control, NOT owner/provider/capture.
    }
    private var canSaveCaptureGate: Bool {
        canLoadCaptureGate && CaptureGateValidation.permits(selectedAccess, writing: true)
    }
    private func gateContext() -> CaptureGateContext? {
        guard canLoadCaptureGate, let owner = api, let sid = sessionID, let tenant = workspaceID else { return nil }
        let account = accountGeneration, identity = identityGeneration
        return CaptureGateContext(owner: owner, accountGeneration: account, session: sid, tenant: tenant,
            credentialCurrent: { [weak self] in
                guard let self else { return false }
                return self.signedIn && self.api === owner && self.accountGeneration == account
            }, identityCurrent: { [weak self] in
                guard let self else { return false }
                return self.accountGeneration == account && self.current(owner, identity: identity, session: sid) && self.workspaceID == tenant
            }, canLoad: { [weak self] in self?.canLoadCaptureGate == true },
            canSave: { [weak self] in self?.canSaveCaptureGate == true },
            authorityFailure: { [weak self] error in
                await self?.gateFailed(error, owner: owner, account: account, identity: identity, sid: sid, tenant: tenant)
            }, captureAuthorityInvalidated: { [weak self] in
                self?.gateCaptureInvalidated(owner: owner, account: account, identity: identity, sid: sid, tenant: tenant)
            })
    }
    func loadCaptureGate() { if let ctx = gateContext() { captureGate.load(context: ctx) } }
    private func gateCaptureInvalidated(owner: NativeAPI, account: UInt64, identity: UInt64, sid: String, tenant: String) {
        guard accountGeneration == account, current(owner, identity: identity, session: sid), workspaceID == tenant else { return }
        cancelSnapshotRequests(); requiresFreshCapture = true
        // Keep read + control for explicit gate Reload; no permissions.capture=true inference.
        status = "Admission policy changed · fresh real session Refresh required before Start · no source was started"
    }
    private func gateFailed(_ error: Error, owner: NativeAPI, account: UInt64, identity: UInt64, sid: String, tenant: String) async {
        // Parent API/account credential authority FIRST, never SID/canUse/Task/operation state.
        guard signedIn, api === owner, accountGeneration == account else { return }
        if let failure = error as? CaptureGateError, case .loginRequired = failure {
            finishWithoutTrack(); _ = invalidateIdentity(); status = "Login required · private gate/account state cleared"; return
        }
        guard current(owner, identity: identity, session: sid), workspaceID == tenant,
              let failure = error as? CaptureGateResourceError else { return }
        switch failure.status {
        case 403:
            finishWithoutTrack(); beforeSwitch(workspace: true); status = "Gate denied · workspace uncertain · explicit refresh/select required"
            await owner.invalidateDirectory()
        case 404, 410:
            finishWithoutTrack(); beforeSwitch(workspace: false); status = "Gate session unavailable or expired · selection cleared"
            await owner.clearSelectedSession(ifMatching: sid)
        default: break
        }
    }
    func canLoadManagement(_ card: SessionManagementCard) -> Bool {
        guard signedIn, directoryKnown, hasSession, api != nil, workspaceID != nil, sessionID != nil,
              !changesDisabled, !transcriptContent.busy, !transcriptExport.busy, !loginInventory.busy, !gateBusy else { return false }
        // Retention owner metadata is independent of current content access/expiry hints.
        return card == .retention || SessionManagementValidation.permits(selectedAccess)
    }
    private func canSaveManagement(_ card: SessionManagementCard) -> Bool {
        canLoadManagement(card) && SessionManagementValidation.permits(selectedAccess) && selectedAccess?.state == "idle" &&
        (card != .glossary || selectedAccess?.completed == false)
    }
    private func managementContext(_ card: SessionManagementCard) -> SessionManagementContext? {
        guard canLoadManagement(card), let owner = api, let sid = sessionID, let tenant = workspaceID else { return nil }
        let identity = identityGeneration
        return SessionManagementContext(owner: owner, accountGeneration: identity, session: sid, tenant: tenant,
            credentialCurrent: { [weak self] in
                guard let self else { return false }
                return self.signedIn && self.api === owner && self.identityGeneration == identity
            }, identityCurrent: { [weak self] in
                guard let self else { return false }
                return self.current(owner, identity: identity, session: sid) && self.workspaceID == tenant
            }, canLoad: { [weak self] card in self?.canLoadManagement(card) == true },
            canSave: { [weak self] card in self?.canSaveManagement(card) == true },
            authorityFailure: { [weak self] error in await self?.managementFailed(error, owner: owner, identity: identity, sid: sid, tenant: tenant) },
            contentExpired: { [weak self] in self?.managementContentExpired(owner: owner, identity: identity, sid: sid, tenant: tenant) })
    }
    func loadManagement(_ card: SessionManagementCard) {
        if let context = managementContext(card) { sessionManagement.load(card, context: context) }
    }
    private func managementContentExpired(owner: NativeAPI, identity: UInt64, sid: String, tenant: String) {
        guard current(owner, identity: identity, session: sid), workspaceID == tenant else { return }
        transcriptExport.clear(); transcriptContent.clearPrivate(); cancelSnapshotRequests(); resetCaptions(); selectedAccess = nil
        status = "Content expired or blocked · private content/captions/export cleared · owner retention receipt remains read-only"
    }
    private func managementFailed(_ error: Error, owner: NativeAPI, identity: UInt64, sid: String, tenant: String) async {
        // Credential generation/API first; a current 401 is independent of resource selection hints.
        guard signedIn, api === owner, identityGeneration == identity else { return }
        guard let failure = error as? NativeAPI.APIError else { return }
        switch failure {
        case .loginRequired, .rejected(401):
            finishWithoutTrack(); _ = invalidateIdentity(); status = "Login required · private management/content/captions cleared"; return
        default: break
        }
        // Resource-only authority additionally requires full current tenant/SID.
        guard current(owner, identity: identity, session: sid), workspaceID == tenant else { return }
        switch failure {
        case .rejected(403):
            finishWithoutTrack(); beforeSwitch(workspace: true); status = "Owner management denied · workspace uncertain · explicit refresh/select"
            await owner.invalidateDirectory()
        case .rejected(404), .rejected(410):
            finishWithoutTrack(); beforeSwitch(workspace: false); status = "Management session unavailable or expired · selection cleared"
            await owner.clearSelectedSession(ifMatching: sid)
        default: break
        }
    }
    private func contentContext() -> TranscriptContentContext? {
        guard canUseContent, let owner = api, let sid = sessionID, let tenant = workspaceID else { return nil }
        let identity = identityGeneration
        return TranscriptContentContext(owner: owner, accountGeneration: identity, session: sid, tenant: tenant,
            identityCurrent: { [weak self] in
                guard let self else { return false }
                // Full parent identity, never actor-generation or own operation/cancel/canUse hints.
                return self.current(owner, identity: identity, session: sid) && self.workspaceID == tenant
            }, canUse: { [weak self] in self?.canUseContent == true }, canEdit: { [weak self] in self?.canEditContent == true },
            authorityFailure: { [weak self] error in await self?.contentFailed(error, owner: owner, identity: identity, sid: sid, tenant: tenant) })
    }
    func loadContentHistory() { if let context = contentContext() { transcriptContent.load(context) } }
    func pageContentHistory(machine: Bool, next: Bool) { if let context = contentContext() { transcriptContent.pageHistory(context, machine: machine, next: next) } }
    func searchContent(_ query: String, offset: Int) { if let context = contentContext() { transcriptContent.search(context, query: query, offset: offset) } }
    private func contentFailed(_ error: Error, owner: NativeAPI, identity: UInt64, sid: String, tenant: String) async {
        guard current(owner, identity: identity, session: sid), workspaceID == tenant else { return }
        // This fence does NOT ask canUseContent: resource rejection may have invalidated actor scope already.
        guard let failure = error as? NativeAPI.APIError else { return }
        switch failure {
        case .loginRequired, .rejected(401):
            finishWithoutTrack(); _ = invalidateIdentity(); status = "Login required · private content/captions/directories cleared"
        case .rejected(403):
            finishWithoutTrack(); beforeSwitch(workspace: true); status = "Owner content denied · workspace uncertain · explicit refresh/select"
            await owner.invalidateDirectory()
        case .rejected(404), .rejected(410):
            finishWithoutTrack(); beforeSwitch(workspace: false); status = "Content session/segment unavailable or expired · selection cleared"
            await owner.clearSelectedSession(ifMatching: sid)
        default: break
        }
    }
    func prepareExport() {
        guard canPrepareExport, let owner = api, let sid = sessionID, let tenant = workspaceID else { return }
        let identity = identityGeneration
        transcriptExport.prepare(owner: owner, session: sid, tenant: tenant,
            isCurrent: { [weak self] in
                guard let self else { return false }
                return self.current(owner, identity: identity, session: sid) && self.workspaceID == tenant && self.directoryKnown
            },
            onFailure: { [weak self] error in await self?.exportFailed(error, owner: owner, identity: identity, sid: sid, tenant: tenant) })
    }
    private func exportFailed(_ error: Error, owner: NativeAPI, identity: UInt64, sid: String, tenant: String) async {
        guard current(owner, identity: identity, session: sid), workspaceID == tenant else { return }
        guard let failure = error as? NativeAPI.APIError else { return }
        switch failure {
        case .loginRequired, .rejected(401):
            finishWithoutTrack(); _ = invalidateIdentity(); status = "Login required · private export/caption/directory scope cleared"
        case .rejected(403):
            finishWithoutTrack(); beforeSwitch(workspace: true); status = "Workspace uncertain · export denied · explicitly refresh/select"
            await owner.invalidateDirectory()
        case .rejected(404), .rejected(410):
            finishWithoutTrack(); beforeSwitch(workspace: false); status = "Session unavailable · export selection cleared"
            await owner.clearSelectedSession(ifMatching: sid)
        default: break
        }
    }
    func logout() {
        captureGate.clearPrivate()
        loginInventory.clearPrivate(); sessionManagement.clearPrivate(); finishWithoutTrack()
        let old = invalidateIdentity(); password = ""; status = "Logged out"; busy = false
        if let old { Task { await old.logout() } }
    }
    func credentialsEdited() {
        captureGate.clearPrivate()
        loginInventory.clearPrivate()
        guard signedIn else { return }
        sessionManagement.clearPrivate(); finishWithoutTrack()
        let old = invalidateIdentity(); status = "Account/origin changed · private scope cleared · explicit Login required"
        if let old { Task { await old.logout() } }
    }
    private func currentRun(_ ticket: UInt64, identity: UInt64) -> Bool {
        generation == ticket && identityGeneration == identity && active && !Task.isCancelled
    }
    func start(diagnostic: Bool = false) {
        guard !active, !stopping, !busy, !directoryBusy, !resourceBusy, !loginInventory.busy, !gateBusy, diagnostic || canStartUpload else { return }
        captureGate.clearPrivate()
        transcriptExport.clear(); transcriptContent.clearPrivate(); sessionManagement.clearPrivate(); loginInventory.clearPrivate()
        // Fence pending renders before any Start network/permission work, not after begin.
        cancelSnapshotRequests(); projection.clearLive(); captions = projection.captions
        active = true; stopping = false; busy = true; generation &+= 1
        let ticket = generation, identity = identityGeneration, owner = api, sid = sessionID, tenant = workspaceID
        status = "Requesting microphone permission · no capture before user grant"
        Task {
            var candidate: NativeTrack?
            var buffer: PCMIngress?
            do {
                if !diagnostic {
                    guard let owner, let sid, let tenant, api === owner, signedIn else { throw NativeAPI.APIError.loginRequired }
                    status = "Checking selected session capture, expiry and provider readiness · no microphone permission yet"
                    let account = accountGeneration
                    guard let slot = await acquireSnapshot(owner, account: account, identity: identity, sid: sid, tenant: tenant, final: true) else { throw CancellationError() }
                    let snapshot: SessionSnapshot
                    do {
                        snapshot = try await owner.freshSelectedSnapshot() // Preflight remains an actual selected-session GET.
                    } catch { releaseSnapshot(slot); throw error }
                    guard snapshotOwner == slot, currentRun(ticket, identity: identity), current(owner, identity: identity, session: sid), workspaceID == tenant else { releaseSnapshot(slot); return }
                    selectedAccess = snapshot.access; selectedAccessObservedAt = DirectoryValidation.now; requiresFreshCapture = false
                    let snapshotVolatile = track != nil && active && !stopping && (!snapshot.partial_segments.isEmpty || !snapshot.translation_drafts.isEmpty)
                    try? captionChangeFeed.rememberSnapshot(now: ProcessInfo.processInfo.systemUptime, volatile: snapshotVolatile)
                    releaseSnapshot(slot)
                    guard snapshot.id == sid, snapshot.access.captureAllowed else { throw NativeAPI.APIError.captureNotAllowed }
                }
                let granted = await capture.permission()
                guard currentRun(ticket, identity: identity) else { return }
                guard granted else { throw NativeCapture.CaptureError.permissionDenied }
                if diagnostic {
                    guard currentRun(ticket, identity: identity), !stopping else { return }
                    try capture.start(ingress: nil) { [weak self] in Task { @MainActor in if self?.generation == ticket { self?.sourceInterrupted() } } }
                    status = "LOCAL ONLY · actual 16k mono PCM discarded"; busy = false; startMeter(); return
                }
                guard let owner, api === owner, signedIn else { throw NativeAPI.APIError.loginRequired }
                status = "Allocating track · microphone not opened"
                var lease = try await owner.createTrack()
                guard currentRun(ticket, identity: identity), api === owner else { lease.token = ""; return }
                let mailbox = PCMIngress(); buffer = mailbox
                let connection = NativeTrack(api: owner, lease: lease, ingress: mailbox,
                    onStatus: { [weak self] value in await self?.trackStatus(value, ticket: ticket) },
                    onFailure: { [weak self] in await self?.trackFailed(ticket: ticket) },
                    onEnded: { [weak self] in await self?.trackEnded(ticket: ticket) })
                lease.token = ""; candidate = connection
                guard currentRun(ticket, identity: identity), api === owner else { mailbox.abort(); await connection.abort(); return }
                ingress = mailbox; track = connection
                try await connection.connect()
                guard currentRun(ticket, identity: identity), api === owner, !stopping else { mailbox.abort(); await connection.abort(); return }
                try capture.start(ingress: mailbox) { [weak self] in Task { @MainActor in if self?.generation == ticket { self?.sourceInterrupted() } } }
                busy = false; status = "Recording → WSS · default phrase-based or configured online pilot · quality unverified"; startMeter(); startPolling(owner)
            } catch {
                buffer?.abort()
                // Current API-confirmed 401 is authority, not a display/capture serial result.
                if let owner, api === owner, identityGeneration == identity, signedIn,
                   let failure = error as? NativeAPI.APIError {
                    switch failure {
                    case .loginRequired, .rejected(401):
                        finishWithoutTrack(); _ = invalidateIdentity(); status = "Login required · private data cleared"
                        if let candidate { await candidate.abort() }; return
                    default: break
                    }
                }
                if let candidate { await candidate.abort() }
                guard currentRun(ticket, identity: identity) else { return }
                finishWithoutTrack(); status = "Start rejected · permission/device/account/session/provider readiness required"
                if let owner, api === owner, let failure = error as? NativeAPI.APIError {
                    switch failure {
                    case .rejected(403):
                        beforeSwitch(workspace: true); status = "Workspace uncertain · explicitly refresh/select"
                        await owner.invalidateDirectory()
                    case .rejected(404), .rejected(410):
                        beforeSwitch(workspace: false); status = "Session unavailable · select again"
                        if let sid { await owner.clearSelectedSession(ifMatching: sid) }
                    default: break
                    }
                }
            }
        }
    }
    // A pending Start is cancelled synchronously, regardless of current mic/track state.
    func stop() {
        captureGate.clearPrivate()
        sessionManagement.clearPrivate(); loginInventory.clearPrivate()
        guard active, !stopping else { return }
        if busy { sourceInterrupted(message: "Start cancelled · microphone not started; late permission/lease ignored"); return }
        stopping = true; dropLiveCaptions(); status = "Stopping microphone now"
        let converted = capture.stop(flush: true); meter?.cancel(); meter = nil; peak = 0; samples = capture.sampleCount
        if let track, let ingress { drain(track, buffer: ingress, converted: converted) }
        else { finishWithoutTrack(); status = "Diagnostic stopped · mic released · PCM discarded" }
    }
    private func drain(_ track: NativeTrack, buffer: PCMIngress, converted: Bool) {
        Task { await buffer.finish(); if converted { await track.endAfterSourceReleased() } else { await track.abort() } }
    }
    private func sourceInterrupted(message: String = "Audio interrupted · explicitly restart") {
        guard active else { return }
        generation &+= 1 // cancels permission, createTrack and connect continuations BEFORE any await
        let oldTrack = track; let oldIngress = ingress
        _ = capture.stop(flush: false); oldIngress?.abort(); meter?.cancel(); dropLiveCaptions()
        track = nil; ingress = nil; active = false; busy = false; stopping = false; peak = 0; status = message
        if let oldTrack { Task { await oldTrack.abort() } }
    }
    private func trackStatus(_ value: String, ticket: UInt64) { if generation == ticket { status = value } }
    private func trackFailed(ticket: UInt64) {
        guard generation == ticket else { return }
        generation &+= 1; _ = capture.stop(flush: false); meter?.cancel(); dropLiveCaptions(); ingress?.abort()
        track = nil; ingress = nil; peak = 0; samples = capture.sampleCount; active = false; busy = false; stopping = false
        status = "Track interrupted · source released · tail unconfirmed"
    }
    private func trackEnded(ticket: UInt64) {
        guard generation == ticket else { return }
        generation &+= 1; meter?.cancel(); dropLiveCaptions(); track = nil; ingress = nil; active = false; busy = false; stopping = true; peak = 0
        guard let owner = api, let sid = sessionID, let tenant = workspaceID else { stopping = false; return }
        let account = accountGeneration, identity = identityGeneration, run = generation, finalTicket = UUID()
        finalRefreshTicket = finalTicket; status = "Server drain confirmed · refreshing final captions"
        finalSnapshot = Task {
            defer {
                if finalRefreshTicket == finalTicket { finalRefreshTicket = nil; finalSnapshot = nil; stopping = false }
            }
            // One identity-owned waiter waits for an old automatic/manual read to release its exact slot.
            let accepted = await readSnapshot(owner, identity: identity, sid: sid, final: true)
            guard !Task.isCancelled, finalRefreshTicket == finalTicket, accountGeneration == account,
                  current(owner, identity: identity, session: sid), workspaceID == tenant, generation == run else { return }
            status = accepted ? "Ended · mic released · final server captions refreshed" : "Ended · final snapshot unavailable · explicit Refresh available"
        }
    }
    private func finishWithoutTrack() {
        let oldTrack = track
        generation &+= 1; _ = capture.stop(flush: false); meter?.cancel(); dropLiveCaptions(); ingress?.abort()
        track = nil; ingress = nil; active = false; busy = false; stopping = false; peak = 0
        if let oldTrack { Task { await oldTrack.abort() } }
    }
    private func startMeter() {
        meter?.cancel(); meter = Task {
            while !Task.isCancelled { capture.updateMeter(); peak = capture.peak; samples = capture.sampleCount; try? await Task.sleep(nanoseconds: 100_000_000) }
        }
    }
    private func startPolling(_ owner: NativeAPI) {
        guard let sid = sessionID else { return }; let identity = identityGeneration; let ticket = generation
        polling?.cancel(); polling = Task {
            while !Task.isCancelled, current(owner, identity: identity, session: sid), generation == ticket, active, track != nil, !stopping {
                await readSnapshot(owner, identity: identity, sid: sid, automatic: true)
                guard !Task.isCancelled, current(owner, identity: identity, session: sid), generation == ticket else { return }
                try? await Task.sleep(nanoseconds: 1_000_000_000)
            }
        }
    }
    func obscured() {
        // Back/close/background clears the projection synchronously, before any old-track await.
        captureGate.clearPrivate()
        transcriptExport.clear(); transcriptContent.clearPrivate(); sessionManagement.clearPrivate(); loginInventory.clearPrivate()
        password = ""; finishWithoutTrack(); identityGeneration &+= 1
        cancelSnapshotRequests(); resetCaptions(); clearDirectoryRequests(); clearDirectories()
        sessionID = nil; hasSession = false
        if let owner = api { Task { await owner.invalidateDirectory() } }
    }
}

@MainActor struct Workspace: View {
    @Environment(\.scenePhase) private var phase
    @StateObject private var model = WorkspaceModel()
    var body: some View {
        NavigationStack {
            Form {
                Section("Scope · honest native pilot") {
                    Text("Only this app's authorized microphone. Not telephone recording, system-wide playback, or universal cross-app capture.")
                    Text("Online partial projection is source-only; actual Cantonese quality is unverified. Not compiled or device tested.").font(.footnote)
                }
                Section("Account · memory only") {
                    Text("API origin").font(.caption)
                    TextField("HTTPS origin · debug loopback exception", text: $model.origin).textInputAutocapitalization(.never).autocorrectionDisabled().keyboardType(.URL).disabled(model.gateBusy)
                    Text("Account email").font(.caption)
                    TextField("Email", text: $model.email).textInputAutocapitalization(.never).autocorrectionDisabled().keyboardType(.emailAddress).disabled(model.gateBusy)
                    Text("Password").font(.caption)
                    SecureField("Password · not persisted", text: $model.password).disabled(model.gateBusy)
                    Button("Login") { model.login() }.frame(minHeight: 44).disabled(model.scopeChangesDisabled || model.gateBusy)
                    Button("Logout · clear private scope") { model.logout() }.frame(minHeight: 44)
                }
                LoginInventorySection(model: model.loginInventory, enabled: model.canUseLoginInventory, load: model.loadLoginInventory)
                Section("Workspace and existing sessions") {
                    Text(model.directoryKnown ? "Workspace READY · " + (model.workspaceID ?? "") : "Workspace UNCERTAIN · explicitly refresh before session actions")
                        .accessibilityLabel("Workspace confirmation status")
                    Text("Stop microphone first before changing scope. Refresh does not silently select sessions; Select also repairs a same-ID recovered home scope.").font(.footnote)
                    Button("Refresh workspaces") { model.refreshWorkspaces() }.frame(minHeight: 44)
                    Picker("Workspace", selection: $model.workspaceChoice) {
                        Text("Choose workspace").tag("")
                        ForEach(model.workspaceRows) { row in Text(row.name + " · " + row.role).tag(row.id) }
                    }
                    Button("Select workspace") { model.selectWorkspace() }.frame(minHeight: 44).disabled(model.workspaceChoice.isEmpty)
                    Button("Refresh sessions") { model.refreshSessions() }.frame(minHeight: 44).disabled(!model.directoryKnown)
                    Picker("Session", selection: $model.sessionChoice) {
                        Text("Choose session").tag("")
                        ForEach(model.sessionRows) { row in
                            Text(row.title + " · " + row.state + (row.permissions.capture ? "" : " · read only")).tag(row.id)
                        }
                    }
                    Button("Select session") { model.selectSession() }.frame(minHeight: 44).disabled(!model.directoryKnown || model.sessionChoice.isEmpty)
                    Button("Create session") { model.createSession() }.frame(minHeight: 44).disabled(!model.directoryKnown)
                    if model.hasSession { Text(model.canStartUpload ? "Selected · capture will be rechecked before Start" : "Selected read-only · capture unavailable") }
                }.disabled(!model.signedIn || model.scopeChangesDisabled || model.gateBusy)
                if model.directoryBusy { ProgressView("Directory request in progress") }
                Section("Microphone track") {
                    Text(AudioOutputProfile.processingSummary).font(.footnote)
                        .accessibilityLabel("Output format and local processing chain, source only: " + AudioOutputProfile.processingSummary)
                    Button("Start microphone → captions") { model.start() }.frame(minHeight: 44).disabled(model.scopeChangesDisabled || model.gateBusy || !model.canStartUpload)
                    Button("Local-only diagnostic · discard PCM") { model.start(diagnostic: true) }.frame(minHeight: 44).disabled(model.scopeChangesDisabled || model.gateBusy)
                    Button("Stop mic now → flush → wait ended", role: .destructive) { model.stop() }.frame(minHeight: 44).disabled(!model.active || model.stopping)
                    ProgressView(value: model.peak).accessibilityLabel("Actual microphone peak")
                    Text("Actual 16k samples: \(model.samples)").monospacedDigit()
                    Text(model.status).accessibilityLabel("Capture and network status: " + model.status)
                    if model.busy { ProgressView("Working · Stop stays available") }
                }
                TranscriptContentSection(model: model.transcriptContent, enabled: model.canUseContent, canEdit: model.canEditContent,
                                         segmentIDs: model.contentSegmentIDs, load: model.loadContentHistory,
                                         pageHistory: { machine, next in model.pageContentHistory(machine: machine, next: next) },
                                         search: { query, offset in model.searchContent(query, offset: offset) })
                TranscriptExportSection(model: model.transcriptExport, enabled: model.canPrepareExport, prepare: model.prepareExport)
                CaptureGateSection(model: model.captureGate, enabled: model.canLoadCaptureGate, load: model.loadCaptureGate)
                SessionManagementSection(model: model.sessionManagement, enabled: model.canLoadManagement, load: model.loadManagement)
                Section("Server captions · no fixtures") {
                    Button("Refresh authenticated snapshot") { model.refresh() }.frame(minHeight: 44).disabled(!model.hasSession || model.busy || model.directoryBusy || model.resourceBusy || model.loginInventory.busy || model.gateBusy)
                    Text(model.captions).textSelection(.enabled).font(.body)
                }
            }.navigationTitle("粤语字幕")
        }
        .privacySensitive()
        .onChange(of: model.origin) { _ in model.credentialsEdited() }
        .onChange(of: model.email) { _ in model.credentialsEdited() }
        .onChange(of: phase) { value in if value != .active { model.obscured() } }
        .onDisappear { model.obscured() }
    }
}
