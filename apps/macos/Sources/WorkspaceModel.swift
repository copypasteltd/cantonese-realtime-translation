import Foundation
import Combine

@MainActor final class WorkspaceModel: ObservableObject {
    let capture = NativeCapture()
    let content = TranscriptContentModel()
    let management = SessionManagementModel()
    let logins = LoginInventoryModel()
    let gate = CaptureGateModel()
    private var gateChanges: AnyCancellable?
    private var gateAccountIdentity = UUID()
    private var gateSnapshotObservedAt = Date.distantPast
    private var gateCaptureNeedsFreshSnapshot = false
    private var loginChanges: AnyCancellable?
    private var loginAccountIdentity = UUID()
    private var managementChanges: AnyCancellable?
    @Published private(set) var directoryLoading = false
    @Published var origin = "http://127.0.0.1:18930" { didSet { if !SessionManagementValidation.sameText(oldValue, origin) { managementConfigurationChanged() } } }
    @Published var email = "" { didSet { if !SessionManagementValidation.sameText(oldValue, email) { managementConfigurationChanged() } } }
    @Published var password = ""
    @Published var title = "Native caption session"
    @Published var selectMicrophone = true
    @Published var selectSystem = true
    @Published var preferSCKMicrophone = false
    @Published private(set) var signedIn = false
    @Published private(set) var apiStatus = "Not signed in · no source opened"
    @Published private(set) var snapshot: NativeSnapshot?
    @Published private(set) var workspaceRows: [WorkspaceRow] = []
    @Published private(set) var sessionRows: [SessionSummary] = []
    @Published var workspaceSelectionID = "" { didSet { if oldValue != workspaceSelectionID { clearCaptureGate(); clearLoginInventory() } } }
    @Published var sessionSelectionID = "" { didSet { if oldValue != sessionSelectionID { clearCaptureGate(); clearLoginInventory() } } }
    @Published private(set) var selectedWorkspaceID: String?
    @Published private(set) var workspaceKnown = false
    @Published private(set) var busy = false
    @Published private(set) var starting = false
    @Published private(set) var capturing = false
    @Published private(set) var draining = false
    @Published private(set) var streamStates: [NativeSource: String] = [:]
    @Published private(set) var warnings: [String] = []
    @Published var exportFormat: TranscriptExportFormat = .txt
    @Published var exportEdition: TranscriptExportEdition = .machine
    @Published private(set) var exportMetadata: TranscriptExportMetadata?
    @Published private(set) var exportStatus = "No export requested"
    @Published private(set) var exporting = false
    private var exportTask: Task<Void, Never>?
    private var exportSerial: UInt64 = 0
    private var exportBusyOwner: UUID?
    private var cancelExportPanel: (() -> Void)?
    private var api: NativeAPI?
    private var streams: [NativeSource: NativeStream] = [:]
    private var startupTask: Task<Void, Never>?
    private var stopTask: Task<Void, Never>?
    private var pollTask: Task<Void, Never>?
    private var generation = UUID() // Capture only: Start/Stop must not retag identity.
    private var identityGeneration = UUID()
    private var managementAccountIdentity = UUID()
    private var selectedSessionID: String?
    private var requestSerial: UInt64 = 0
    private var snapshotInFlight: UUID?
    private var snapshotWaiter: CheckedContinuation<Bool, Never>? // At most the explicit final-drain read waits; no timer.
    private func cancelSnapshotWaiter() { let waiter = snapshotWaiter; snapshotWaiter = nil; waiter?.resume(returning: false) }
    private func releaseSnapshotSlot(_ slot: UUID) {
        guard snapshotInFlight == slot else { return }
        snapshotInFlight = nil
        let waiter = snapshotWaiter; snapshotWaiter = nil; waiter?.resume(returning: true)
    }
    private func waitForSnapshotSlot(owner: NativeAPI, identity: UUID, sessionID: String) async -> Bool {
        guard owns(owner, identity: identity, sessionID: sessionID) else { return false }
        if snapshotInFlight == nil { return true }
        guard snapshotWaiter == nil else { return false }
        return await withCheckedContinuation { continuation in
            // MainActor registration has no await between testing the slot and taking its single waiter.
            snapshotWaiter = continuation
        }
    }
    private var changeFeed = CaptionChangeFeed()
    private var snapshotClock: TimeInterval { ProcessInfo.processInfo.systemUptime }
    private func resetChangeFeed() { changeFeed.reset(); api?.invalidateEventReads() }
    private var directorySerial: UInt64 = 0
    private var sessionListSerial: UInt64 = 0
    private var selectionSerial: UInt64 = 0
    private let clientInstance = "macos-" + UUID().uuidString
    private var closed = false
    var captionRows: [CaptionRow] { snapshot?.captionRows ?? [] }
    var captionDraftRows: [TranslationDraft] { snapshot?.translationDrafts ?? [] }
    var active: Bool { starting || capturing || draining }
    var canStart: Bool { !gateCaptureNeedsFreshSnapshot && api?.captureGateNeedsFreshSnapshot == false && signedIn && workspaceKnown && snapshot?.capturePaused == false && snapshot?.permissions?.capture == true && snapshot?.completed == false && snapshot?.expired == false && ["idle", "live"].contains(snapshot?.state ?? "") && !gate.busy && !busy && !logins.busy && !management.busy && !content.busy && !directoryLoading && !active && (selectMicrophone || selectSystem) && !capture.releasePending }
    var canCreateSession: Bool { signedIn && workspaceKnown && !gate.busy && !busy && !logins.busy && !management.busy && !content.busy && !directoryLoading && !active && (try? DirectoryValidation.text(title, maximum: 160)) != nil }
    var canExport: Bool { signedIn && workspaceKnown && selectedSessionID != nil && snapshot?.permissions?.read == true && snapshot?.permissions?.export == true && snapshot?.expired == false && !gate.busy && !busy && !logins.busy && !management.busy && !content.busy && !directoryLoading && !active && !capture.releasePending }
    var canSaveExportCopy: Bool { canExport && exportMetadata != nil }
    var canReadContent: Bool { signedIn && workspaceKnown && selectedSessionID != nil && TranscriptContentModel.readAllowed(snapshot) && !gate.busy && !busy && !logins.busy && !management.busy && !directoryLoading && !active && !capture.releasePending }
    var canEditContent: Bool { canReadContent && snapshot?.permissions?.edit == true }
    var canCompleteSession: Bool { workspaceKnown && snapshot?.permissions?.control == true && snapshot?.completed == false && snapshot?.expired == false && !gate.busy && !busy && !logins.busy && !management.busy && !content.busy && !directoryLoading && !active }

    init() {
        capture.onFailure = { [weak self] message in guard let self, self.active else { return }; self.stop(reason: message) }
        managementChanges = management.objectWillChange.sink { [weak self] _ in self?.objectWillChange.send() }
        loginChanges = logins.objectWillChange.sink { [weak self] _ in self?.objectWillChange.send() }
        gateChanges = gate.objectWillChange.sink { [weak self] _ in self?.objectWillChange.send() }
    }
    private func warn(_ message: String) {
        if warnings.last != message { warnings.append(message); if warnings.count > 20 { warnings.removeFirst(warnings.count - 20) } }
    }
    private func safeMessage(_ error: Error) -> String {
        error is NativeFailure ? error.localizedDescription : "Network/API request failed. Check the configured origin and server readiness; no synthetic captions are shown."
    }
    private func owns(_ owner: NativeAPI, identity: UUID, sessionID: String?) -> Bool {
        !closed && api === owner && identityGeneration == identity && selectedSessionID == sessionID
    }
    private func ownsDirectory(_ owner: NativeAPI, identity: UUID, tenantID: String?) -> Bool {
        !closed && api === owner && identityGeneration == identity && selectedWorkspaceID == tenantID
    }
    private func clearDirectoryUI() {
        directoryLoading = false
        directorySerial &+= 1; sessionListSerial &+= 1; selectionSerial &+= 1
        workspaceKnown = false; selectedWorkspaceID = nil
        workspaceRows = []; sessionRows = []; workspaceSelectionID = ""; sessionSelectionID = ""; title = ""
    }
    private func clearPrivateSnapshot() {
        cancelSnapshotWaiter(); resetChangeFeed() // Cursor/proposal/metadata cut-off BEFORE any asynchronous cleanup.
        clearCaptureGate(); gateSnapshotObservedAt = .distantPast; gateCaptureNeedsFreshSnapshot = true
        clearLoginInventory()
        management.clearPrivate(); api?.invalidateManagementRequests()
        content.clearPrivate(); api?.invalidateContentRequests()
        cancelExport() // Synchronous receipt release and result-ticket cut-off before any await.
        // Snapshot owns its bounded partial/render copy: one nil clears all private text synchronously.
        identityGeneration = UUID(); requestSerial &+= 1; snapshotInFlight = nil
        pollTask?.cancel(); pollTask = nil; selectedSessionID = nil; snapshot = nil
        sessionListSerial &+= 1; selectionSerial &+= 1; sessionSelectionID = ""
    }
    private func stopOwnSources() {
        cancelSnapshotWaiter(); resetChangeFeed()
        capture.stopImmediately(); generation = UUID(); capturing = false; starting = false; draining = false
        startupTask?.cancel(); startupTask = nil; stopTask?.cancel(); stopTask = nil
        streams.values.forEach { $0.abort() }; streams.removeAll(); streamStates.removeAll()
    }
    private func handleFailure(_ error: Error, owner: NativeAPI, identity: UUID, sessionID: String?) {
        guard owns(owner, identity: identity, sessionID: sessionID) else { return }
        guard !(error is CancellationError) else { return }
        if let failure = error as? NativeFailure {
            switch failure {
            case .loginRequired, .rejected(401, _):
                clearPrivateSnapshot(); stopOwnSources(); owner.clearCredentials(); api = nil; signedIn = false; busy = false
                clearDirectoryUI()
                password = ""; apiStatus = safeMessage(error); return
            case .rejected(403, _), .rejected(404, _), .rejected(410, _):
                // Session authorization loss is not a global bearer revocation.
                clearPrivateSnapshot(); stopOwnSources(); busy = false
                sessionRows = []; owner.clearSelectedSession()
                if case .rejected(403, _) = failure {
                    owner.invalidateDirectory(); clearDirectoryUI()
                    apiStatus = "Workspace scope forbidden. Refresh workspaces, then explicitly select an allowed workspace."
                } else { apiStatus = safeMessage(error) }
                return
            default: break
            }
        }
        snapshot = snapshot?.removingPartials()
        apiStatus = safeMessage(error); warn(apiStatus)
    }
    func login() {
        guard !gate.busy, !busy, !logins.busy, !management.busy, !content.busy, !directoryLoading, !capture.releasePending, !active, !closed else { return }
        loginAccountIdentity = UUID()
        managementAccountIdentity = UUID(); gateAccountIdentity = UUID()
        let previous = api, secret = password, endpoint = origin, address = email.trimmingCharacters(in: .whitespacesAndNewlines)
        clearPrivateSnapshot(); stopOwnSources(); previous?.clearCredentials(); api = nil; signedIn = false; password = ""; busy = true
        clearDirectoryUI()
        let identity = identityGeneration
        Task {
            defer { if identity == identityGeneration, !closed { busy = false } }
            do {
                let candidate = try NativeAPI(origin: endpoint)
                try await candidate.login(email: address, password: secret)
                guard identity == identityGeneration, !closed else { candidate.clearCredentials(); return }
                api = candidate; signedIn = true; apiStatus = "Signed in · refresh workspaces explicitly; no source opened"
            } catch { if identity == identityGeneration, !closed { apiStatus = safeMessage(error) } }
        }
    }
    private func publishWorkspaces(_ value: WorkspaceList, owner: NativeAPI) {
        workspaceRows = value.workspaces; selectedWorkspaceID = value.activeTenantID
        workspaceSelectionID = value.activeTenantID; workspaceKnown = owner.workspaceKnown
        // No session-list request or implicit first-session selection after a directory response.
    }
    private func directoryFailure(_ error: Error, owner: NativeAPI, identity: UUID, tenantID: String?, serial: UInt64) {
        guard ownsDirectory(owner, identity: identity, tenantID: tenantID) else { return }
        // Current API 401 authority precedes display serial/cancellation checks.
        if let failure = error as? NativeFailure {
            switch failure {
            case .loginRequired, .rejected(401, _):
                handleFailure(error, owner: owner, identity: identity, sessionID: selectedSessionID); return
            default: break
            }
        }
        guard serial == directorySerial, !(error is CancellationError), !Task.isCancelled else { return }
        handleFailure(error, owner: owner, identity: identity, sessionID: selectedSessionID)
    }
    func refreshWorkspaces() {
        guard let api, signedIn, !gate.busy, !busy, !logins.busy, !management.busy, !content.busy, !directoryLoading, !exporting, !active, !capture.releasePending, !closed else { return }
        // A workspace refresh is human initiated; scope and all text disappear before asynchronous work.
        capture.stopImmediately(); clearPrivateSnapshot(); clearDirectoryUI(); stopOwnSources(); api.invalidateDirectory(); busy = true
        let identity = identityGeneration, tenant = selectedWorkspaceID, serial = directorySerial
        Task {
            defer { if identity == identityGeneration, api === self.api, serial == directorySerial { busy = false } }
            do {
                try await capture.flushTail() // Owned streams were already aborted by stopOwnSources().
                guard ownsDirectory(api, identity: identity, tenantID: tenant), serial == directorySerial else { return }
                let value = try await api.workspaces()
                guard ownsDirectory(api, identity: identity, tenantID: tenant), serial == directorySerial, !Task.isCancelled else { return }
                publishWorkspaces(value, owner: api)
                apiStatus = "Workspace confirmed · refresh sessions or select explicitly; sources remain off"
            } catch { directoryFailure(error, owner: api, identity: identity, tenantID: tenant, serial: serial) }
        }
    }
    func selectWorkspace(id: String) {
        guard let api, signedIn, !gate.busy, !busy, !logins.busy, !management.busy, !content.busy, !directoryLoading, !exporting, !active, !capture.releasePending, !closed, workspaceRows.contains(where: { $0.id == id }) else { return }
        // Even selecting the displayed active ID must POST: it can repair a removed-workspace token scope.
        capture.stopImmediately(); clearPrivateSnapshot(); clearDirectoryUI(); stopOwnSources(); api.invalidateDirectory(); busy = true
        let identity = identityGeneration, tenant = selectedWorkspaceID, serial = directorySerial
        Task {
            defer { if identity == identityGeneration, api === self.api, serial == directorySerial { busy = false } }
            do {
                try await capture.flushTail()
                guard ownsDirectory(api, identity: identity, tenantID: tenant), serial == directorySerial else { return }
                // Uses the captured owner, never self.api borrowed after await. API reconciles GET first.
                let value = try await api.selectWorkspace(id: id)
                guard ownsDirectory(api, identity: identity, tenantID: tenant), serial == directorySerial, !Task.isCancelled else { return }
                publishWorkspaces(value, owner: api)
                apiStatus = "Server active workspace confirmed · sources off; no automatic capture"
            } catch { directoryFailure(error, owner: api, identity: identity, tenantID: tenant, serial: serial) }
        }
    }
    func refreshSessions() {
        guard let api, workspaceKnown, let tenant = selectedWorkspaceID, !gate.busy, !busy, !logins.busy, !management.busy, !content.busy, !directoryLoading, !closed else { return }
        directoryLoading = true
        let identity = identityGeneration
        sessionListSerial &+= 1; let serial = sessionListSerial
        let directoryTicket = directorySerial
        Task {
            defer { if ownsDirectory(api, identity: identity, tenantID: tenant), serial == sessionListSerial { directoryLoading = false } }
            do {
                let value = try await api.sessions()
                guard ownsDirectory(api, identity: identity, tenantID: tenant), workspaceKnown,
                      serial == sessionListSerial, directoryTicket == directorySerial, !Task.isCancelled else { return }
                try value.validateScope(selected: tenant)
                sessionRows = value.sessions // Summaries only. Never write selectedSessionID or snapshot here.
                if !sessionRows.contains(where: { $0.id == sessionSelectionID }) { sessionSelectionID = "" }
                apiStatus = "Session list refreshed · choose a session explicitly"
            } catch {
                guard ownsDirectory(api, identity: identity, tenantID: tenant) else { return }
                if let failure = error as? NativeFailure {
                    switch failure {
                    case .loginRequired, .rejected(401, _):
                        handleFailure(error, owner: api, identity: identity, sessionID: selectedSessionID); return
                    default: break
                    }
                }
                guard serial == sessionListSerial, directoryTicket == directorySerial, !Task.isCancelled else { return }
                sessionRows = []; sessionSelectionID = ""
                handleFailure(error, owner: api, identity: identity, sessionID: selectedSessionID)
            }
        }
    }
    func selectSession(id: String) {
        guard let api, workspaceKnown, let tenant = selectedWorkspaceID, !gate.busy, !busy, !logins.busy, !management.busy, !content.busy, !directoryLoading, !exporting, !active, !capture.releasePending, !closed,
              sessionRows.contains(where: { $0.id == id }) else { return }
        capture.stopImmediately(); clearPrivateSnapshot(); stopOwnSources(); api.clearSelectedSession(); busy = true
        let identity = identityGeneration, serial = selectionSerial
        Task {
            defer { if identity == identityGeneration, api === self.api, serial == selectionSerial { busy = false } }
            do {
                try await capture.flushTail()
                guard ownsDirectory(api, identity: identity, tenantID: tenant), serial == selectionSerial else { return }
                let value = try await api.selectSession(id: id)
                guard ownsDirectory(api, identity: identity, tenantID: tenant), workspaceKnown,
                      serial == selectionSerial, !Task.isCancelled else { return }
                guard value.id == id, api.sessionID == id else { throw NativeFailure.invalidResponse }
                try value.validateScope(selected: tenant)
                selectedSessionID = id; sessionSelectionID = id; snapshot = value
                try changeFeed.recordActualSnapshot(now: snapshotClock, snapshotHasVolatile: !value.partialSegments.isEmpty || !value.translationDrafts.isEmpty)
                gateSnapshotObservedAt = Date(); gateCaptureNeedsFreshSnapshot = false
                apiStatus = value.permissions?.capture == true ? "Session selected · Start is explicit" : "Read-only session selected · capture is not authorized"
                startPolling()
            } catch {
                guard ownsDirectory(api, identity: identity, tenantID: tenant) else { return }
                if let failure = error as? NativeFailure {
                    switch failure {
                    case .loginRequired, .rejected(401, _):
                        handleFailure(error, owner: api, identity: identity, sessionID: nil); return
                    default: break
                    }
                }
                guard serial == selectionSerial, !Task.isCancelled else { return }
                handleFailure(error, owner: api, identity: identity, sessionID: nil)
            }
        }
    }
    func createSession() {
        guard let api, canCreateSession, let tenant = selectedWorkspaceID, !busy, !active, !closed else { return }
        clearPrivateSnapshot(); busy = true
        let identity = identityGeneration, requestedTitle = title
        Task {
            defer { if owns(api, identity: identity, sessionID: selectedSessionID) { busy = false } }
            do {
                let value = try await api.createSession(title: requestedTitle)
                guard owns(api, identity: identity, sessionID: nil), api.sessionID == value.id else { return }
                try value.validateScope(selected: tenant)
                selectedSessionID = value.id; sessionSelectionID = value.id; snapshot = value
                gateSnapshotObservedAt = Date(); gateCaptureNeedsFreshSnapshot = false
                apiStatus = "Session created · no capture until Start"; startPolling()
            } catch { handleFailure(error, owner: api, identity: identity, sessionID: nil) }
        }
    }
    // Both callers capture API, identity and SID before Task/await; one gate prevents GET overlap.
    func refresh() {
        guard let api, let sessionID = selectedSessionID, !gate.busy, !busy, !closed else { return }
        let identity = identityGeneration
        Task { _ = await fetchSnapshot(owner: api, identity: identity, sessionID: sessionID) }
    }
    // Known API authority is handled using parent account/resource fences, never producer invalidation or render serial.
    private func parentSnapshotAuthorityFailure(_ error: Error, owner: NativeAPI, identity: UUID, sessionID: String, tenant: String, credential: UUID) -> Bool {
        guard !closed, api === owner else { return false }
        let authority: NativeFailure
        let proof: UUID
        if let denied = error as? CaptionEventReadFailure { authority = denied.authority; proof = denied.credentialIdentity }
        else if let denied = error as? NativeFailure { authority = denied; proof = credential }
        else { return false }
        guard proof == credential, owner.recognizesSnapshotCredential(proof, allowingCleared: true) else { return false }
        switch authority {
        case .loginRequired, .rejected(401, _):
            // Account API + credential epoch, BEFORE SID/Stop/cancellation/serial/canUse. Never erase a newer login.
            handleFailure(authority, owner: owner, identity: identityGeneration, sessionID: selectedSessionID); return true
        case .rejected(403, _), .rejected(404, _), .rejected(410, _):
            guard owns(owner, identity: identity, sessionID: sessionID), selectedWorkspaceID == tenant else { return false }
            handleFailure(authority, owner: owner, identity: identity, sessionID: sessionID); return true
        default: return false
        }
    }
    @discardableResult private func fetchSnapshot(owner api: NativeAPI, identity: UUID, sessionID: String, automatic: Bool = false, finalAfterDrain: Bool = false) async -> Bool {
        guard owns(api, identity: identity, sessionID: sessionID), (!draining || finalAfterDrain), !gate.busy, !busy, !logins.busy, api.sessionID == sessionID, snapshotInFlight == nil, !management.busy, !content.busy, !exporting, !directoryLoading, workspaceKnown, let tenant = selectedWorkspaceID else { return false }
        let slot = UUID(); snapshotInFlight = slot
        requestSerial &+= 1; let serial = requestSerial // Captured before the GET awaits.
        let feedGeneration = changeFeed.generation, credential = api.snapshotCredentialIdentity
        var proposal: CaptionChangeFeed.Proposal?
        defer {
            if let proposal { changeFeed.abort(proposal) }
            releaseSnapshotSlot(slot) // Identity-owned slot only: old finally cannot release a successor or its waiter.
        }
        do {
            if automatic && active {
                let page = try await api.scopedEventRead(after: changeFeed.cursor)
                guard owns(api, identity: identity, sessionID: sessionID), selectedWorkspaceID == tenant, workspaceKnown,
                      feedGeneration == changeFeed.generation, serial == requestSerial, !Task.isCancelled,
                      !gate.busy, !busy, !logins.busy, !management.busy, !content.busy, !directoryLoading, !exporting else { return false }
                let staged = try changeFeed.prepare(page, now: snapshotClock); proposal = staged
                if !staged.requiresRefresh {
                    try changeFeed.commit(staged, now: snapshotClock)
                    return true // Quiet delta: no fresh capture authority, gate release, metadata age or UI readiness.
                }
            }
            let value = try await api.snapshot() // Initial/manual/preflight/final always execute this real full GET.
            guard owns(api, identity: identity, sessionID: sessionID), serial == requestSerial, !Task.isCancelled,
                  selectedWorkspaceID == tenant, workspaceKnown, feedGeneration == changeFeed.generation,
                  !gate.busy, !busy, !logins.busy, !management.busy, !content.busy, !directoryLoading, !exporting else { return false }
            if let proposal, !changeFeed.isCurrent(proposal) { return false }
            guard value.id == sessionID else { throw NativeFailure.invalidResponse }
            try value.validateScope(selected: tenant)
            snapshot = draining ? value.removingPartials() : value // Fully decoded value, one atomic actor swap.
            let acceptedAt = snapshotClock
            let publishedHasVolatile = !(snapshot?.partialSegments.isEmpty ?? true) || !(snapshot?.translationDrafts.isEmpty ?? true)
            if let proposal { try changeFeed.commit(proposal, snapshotAccepted: true, snapshotHasVolatile: publishedHasVolatile, now: acceptedAt) }
            else { try changeFeed.recordActualSnapshot(now: acceptedAt, snapshotHasVolatile: publishedHasVolatile) }
            gateSnapshotObservedAt = Date(); gateCaptureNeedsFreshSnapshot = false
            gate.observeSnapshot(value, tenantID: tenant, sessionID: sessionID)
            management.observeSnapshot(value)
            if TranscriptContentModel.shouldClear(value, editing: content.editing) { content.clearPrivate(); api.invalidateContentRequests() }
            if active && !draining && (value.permissions?.capture != true || value.completed || value.expired || !["idle", "live"].contains(value.state)) {
                stop(reason: "Selected session no longer permits capture; sources stopped, readable snapshot retained.")
            }
            return true
        } catch {
            if parentSnapshotAuthorityFailure(error, owner: api, identity: identity, sessionID: sessionID, tenant: tenant, credential: credential) { return false }
            guard owns(api, identity: identity, sessionID: sessionID) else { return false }
            guard serial == requestSerial, feedGeneration == changeFeed.generation, !Task.isCancelled else { return false }
            handleFailure(error, owner: api, identity: identity, sessionID: sessionID); return false
        }
    }
    private func startPolling() {
        guard pollTask == nil, let api, let sessionID = selectedSessionID, !closed else { return }
        let identity = identityGeneration
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                do { try await Task.sleep(nanoseconds: 1_000_000_000) } catch { return }
                guard let self, self.owns(api, identity: identity, sessionID: sessionID) else { return }
                await self.fetchSnapshot(owner: api, identity: identity, sessionID: sessionID, automatic: true)
            }
        }
    }
    func cancelExport() {
        exportSerial &+= 1
        exportTask?.cancel(); exportTask = nil
        cancelExportPanel?(); cancelExportPanel = nil
        api?.clearExportReceipt(); exportMetadata = nil
        if exportBusyOwner != nil { busy = false; exportBusyOwner = nil }
        exporting = false; exportStatus = "Export cleared"
    }
    private func ownsExport(_ owner: NativeAPI, identity: UUID, sid: String, tenant: String, serial: UInt64, busyTicket: UUID) -> Bool {
        owns(owner, identity: identity, sessionID: sid) && selectedWorkspaceID == tenant && workspaceKnown && exportSerial == serial && exportBusyOwner == busyTicket && !Task.isCancelled && !active && !capture.releasePending
    }
    private func exportFailure(_ error: Error, owner: NativeAPI, identity: UUID, sid: String, tenant: String, serial: UInt64, busyTicket: UUID) {
        guard owns(owner, identity: identity, sessionID: sid), selectedWorkspaceID == tenant else { return }
        // API authority is evaluated before UI export serial or cancellation, for this identity only.
        if let failure = error as? NativeFailure {
            switch failure {
            case .loginRequired, .rejected(401, _): handleFailure(error, owner: owner, identity: identity, sessionID: sid); return
            default: break
            }
        }
        guard ownsExport(owner, identity: identity, sid: sid, tenant: tenant, serial: serial, busyTicket: busyTicket) else { return }
        owner.clearExportReceipt(); exportMetadata = nil
        if let failure = error as? NativeFailure {
            switch failure {
            case .rejected(403, _), .rejected(404, _), .rejected(410, _): handleFailure(error, owner: owner, identity: identity, sessionID: sid); return
            default: break
            }
        }
        exportStatus = error is CancellationError ? "Export cancelled" : "Export failed; no copy saved"
    }
    func exportTranscript() {
        guard canExport, let owner = api, let sid = selectedSessionID, let tenant = selectedWorkspaceID else { return }
        cancelExport()
        let identity = identityGeneration, serial = exportSerial, busyTicket = UUID(), format = exportFormat, edition = exportEdition
        busy = true; exporting = true; exportBusyOwner = busyTicket; exportStatus = "Export in progress"
        exportTask = Task {
            defer { if identity == identityGeneration, api === owner, exportBusyOwner == busyTicket { busy = false; exporting = false; exportBusyOwner = nil; exportTask = nil } }
            do {
                let value = try await owner.exportTranscript(format: format, edition: edition)
                guard ownsExport(owner, identity: identity, sid: sid, tenant: tenant, serial: serial, busyTicket: busyTicket) else { return }
                guard value.sessionID == sid, value.tenantID == tenant else { throw NativeFailure.rejected(422, "export_invalid_scope") }
                exportMetadata = value; exportStatus = "Export ready in memory; Save copy is explicit"
            } catch { exportFailure(error, owner: owner, identity: identity, sid: sid, tenant: tenant, serial: serial, busyTicket: busyTicket) }
        }
    }
    func saveExportCopy(choose: @escaping @MainActor (TranscriptExportMetadata) async -> URL?, cancelPanel: @escaping () -> Void) {
        guard canSaveExportCopy, let owner = api, let metadata = exportMetadata, let sid = selectedSessionID, let tenant = selectedWorkspaceID else { return }
        let identity = identityGeneration, serial = exportSerial, busyTicket = UUID()
        busy = true; exporting = true; exportBusyOwner = busyTicket; cancelExportPanel = cancelPanel
        exportTask = Task {
            defer {
                // An old completion must never clear a newer export owner's busy slot or bytes.
                if identity == identityGeneration, api === owner, exportBusyOwner == busyTicket {
                    owner.clearExportReceipt(); exportMetadata = nil; cancelExportPanel = nil
                    busy = false; exporting = false; exportBusyOwner = nil; exportTask = nil
                }
            }
            do {
                _ = try owner.validateExportReceipt(metadata.receiptID)
                guard ownsExport(owner, identity: identity, sid: sid, tenant: tenant, serial: serial, busyTicket: busyTicket) else { return }
                let destination = await choose(metadata) // Explicit AppKit panel; no automatic export/save.
                guard ownsExport(owner, identity: identity, sid: sid, tenant: tenant, serial: serial, busyTicket: busyTicket) else { return }
                guard let destination else { exportStatus = "Save cancelled; no copy saved"; return }
                let fresh = try await owner.authorizeExportCopy(metadata.receiptID)
                guard ownsExport(owner, identity: identity, sid: sid, tenant: tenant, serial: serial, busyTicket: busyTicket),
                      fresh.id == sid else { return }
                try fresh.validateScope(selected: tenant)
                // No await between current result/authorization guards and synchronous MainActor commit.
                try owner.saveExportCopy(to: destination, receiptID: metadata.receiptID, authorization: fresh)
                exportStatus = "Copy saved; in-memory export cleared"
            } catch { exportFailure(error, owner: owner, identity: identity, sid: sid, tenant: tenant, serial: serial, busyTicket: busyTicket) }
        }
    }
    // Account access deliberately does not depend on a selected workspace, SID or content permission.
    var canLoadLogins: Bool { signedIn && api != nil && !closed && !gate.busy && !busy && !active && !capture.releasePending && !content.busy && !management.busy && !directoryLoading && !exporting }
    private func loginInventoryContext() -> LoginInventoryModel.Context? {
        guard canLoadLogins, let owner = api else { return nil }
        let accountIdentity = loginAccountIdentity, credentialIdentity = owner.loginInventoryCredentialIdentity
        return LoginInventoryModel.Context(owner: owner, accountIdentity: accountIdentity, credentialIdentity: credentialIdentity,
            isCurrentAccount: { [weak self] in
                guard let self else { return false }
                return !self.closed && self.api === owner && self.loginAccountIdentity == accountIdentity
            }, canUse: { [weak self] in self?.canLoadLogins == true }, accountInvalidated: { [weak self] in
                guard let self, !self.closed, self.api === owner, self.loginAccountIdentity == accountIdentity else { return }
                // API has already cleared its same captured credential; do not gate on canUse or a SID.
                self.clearPrivateSnapshot(); self.stopOwnSources(); self.clearDirectoryUI()
                self.loginAccountIdentity = UUID(); self.managementAccountIdentity = UUID(); self.gateAccountIdentity = UUID()
                self.password = ""; self.warnings = []; self.api = nil; self.signedIn = false; self.busy = false
                self.apiStatus = "Login credential ended · account data cleared. Sign in explicitly."
                owner.clearCredentials()
                Task { try? await self.capture.flushTail() } // Own native cleanup only, after all private state is gone.
            })
    }
    func loadLogins(next: Bool = false) {
        guard !logins.busy, let context = loginInventoryContext() else { return }
        cancelExport(); logins.load(context: context, next: next)
    }
    func revokeLogin(currentPassword: String) {
        guard !logins.busy, let context = loginInventoryContext() else { return }
        logins.revoke(currentPassword: currentPassword, context: context)
    }
    func clearLoginInventory() { logins.clearPrivate(); api?.invalidateLoginInventoryRequests() }
    var canLoadManagement: Bool { signedIn && workspaceKnown && selectedSessionID != nil && !closed && !gate.busy && !busy && !logins.busy && !active && !capture.releasePending && !content.busy && !directoryLoading && snapshotInFlight == nil }
    func canManage(_ card: SessionManagementCard, saving: Bool = false) -> Bool {
        guard canLoadManagement else { return false }
        if card == .retention && !saving { return true } // Owner metadata GET is allowed without a content snapshot after expiry.
        return saving ? SessionManagementModel.mutationAllowed(snapshot, glossary: card == .glossary) : SessionManagementModel.ownerReadAllowed(snapshot)
    }
    private func managementContext(_ card: SessionManagementCard, saving: Bool) -> SessionManagementModel.Context? {
        guard canManage(card, saving: saving), let owner = api, let sid = selectedSessionID, let tenant = selectedWorkspaceID else { return nil }
        let identity = identityGeneration, accountIdentity = managementAccountIdentity
        return SessionManagementModel.Context(owner: owner, identity: identity, tenantID: tenant, sessionID: sid,
            isCurrentAccount: { [weak self] in
                guard let self else { return false }
                return !self.closed && self.api === owner && self.managementAccountIdentity == accountIdentity
            }, isCurrent: { [weak self] in
                guard let self else { return false }
                // Parent scope only. API may have just self-invalidated; operation tickets/canUse do not establish authority.
                return self.owns(owner, identity: identity, sessionID: sid) && self.selectedWorkspaceID == tenant
            }, canUse: { [weak self] card, saving in self?.canManage(card, saving: saving) == true },
            authorityFailure: { [weak self] error in
                guard let self, !self.closed, self.api === owner, self.managementAccountIdentity == accountIdentity else { return }
                if let failure = error as? NativeFailure {
                    switch failure {
                    case .loginRequired, .rejected(401, _):
                        self.handleFailure(error, owner: owner, identity: self.identityGeneration, sessionID: self.selectedSessionID); return
                    default: break
                    }
                }
                guard self.owns(owner, identity: identity, sessionID: sid), self.selectedWorkspaceID == tenant else { return }
                self.handleFailure(error, owner: owner, identity: identity, sessionID: sid)
            }, contentExpired: { [weak self] in
                guard let self, self.owns(owner, identity: identity, sessionID: sid), self.selectedWorkspaceID == tenant else { return }
                self.clearExpiredManagementContent()
            })
    }
    func loadManagement(_ card: SessionManagementCard, reload: Bool = false) {
        guard !management.busy, let context = managementContext(card, saving: false) else { return }
        cancelExport(); management.load(card, context: context, reload: reload)
    }
    func saveManagement(_ card: SessionManagementCard) {
        guard !management.busy, let context = managementContext(card, saving: true) else { return }
        cancelExport(); management.save(card, context: context)
    }
    func cancelManagement() { clearLoginInventory(); password = ""; management.clearPrivate(); api?.invalidateManagementRequests() }
    private func clearExpiredManagementContent() {
        cancelSnapshotWaiter(); resetChangeFeed()
        clearCaptureGate(); gateSnapshotObservedAt = .distantPast; gateCaptureNeedsFreshSnapshot = true
        // Retention receipt remains scoped and read-only; no content snapshot request after successful expiry.
        management.contentBecameUnavailable(); api?.expireManagementContent()
        content.clearPrivate(); api?.invalidateContentRequests(); cancelExport()
        pollTask?.cancel(); pollTask = nil; requestSerial &+= 1; snapshotInFlight = nil; snapshot = nil
        sessionRows = []; title = ""; apiStatus = "Content expired/unavailable · retention metadata remains owner-readable"
    }
    private func managementConfigurationChanged() {
        loginAccountIdentity = UUID(); clearLoginInventory()
        managementAccountIdentity = UUID(); gateAccountIdentity = UUID(); clearCaptureGate()
        guard api != nil else { return }
        clearPrivateSnapshot(); stopOwnSources(); clearDirectoryUI(); api?.clearCredentials(); api = nil; signedIn = false; busy = false
    }
    func backgrounded() { clearCaptureGate(); cancelManagement() } // Synchronous even if capture is already draining.
    private func contentContext() -> TranscriptContentModel.Context? {
        guard canReadContent, let owner = api, let sid = selectedSessionID, let tenant = selectedWorkspaceID else { return nil }
        let identity = identityGeneration
        return TranscriptContentModel.Context(owner: owner, identity: identity, tenantID: tenant, sessionID: sid,
            isCurrent: { [weak self] in
                guard let self else { return false }
                return self.owns(owner, identity: identity, sessionID: sid) && self.selectedWorkspaceID == tenant
            }, canUse: { [weak self] in self?.canReadContent == true },
            authorityFailure: { [weak self] error in
                guard let self, self.owns(owner, identity: identity, sessionID: sid), self.selectedWorkspaceID == tenant else { return }
                self.handleFailure(error, owner: owner, identity: identity, sessionID: sid)
            })
    }
    func loadContent(reload: Bool = false) {
        guard !content.busy, let context = contentContext() else { return }
        cancelExport(); content.load(context, reload: reload)
    }
    func pageContent(collection: TranscriptContentModel.HistoryCollection, direction: TranscriptContentModel.HistoryDirection) {
        guard !content.busy, content.canPageHistory, let context = contentContext() else { return }
        cancelExport(); content.pageHistory(context, collection: collection, direction: direction)
    }
    func searchContent(offset: Int = 0, pageQuery: String? = nil) {
        guard !content.busy, let context = contentContext() else { return }
        cancelExport(); content.search(context, offset: offset, pageQuery: pageQuery)
    }
    func editContent() { guard canEditContent else { return }; content.beginEdit() }
    func saveContent() {
        guard canEditContent, !content.busy, let context = contentContext() else { return }
        cancelExport(); content.save(context)
    }
    // Independent explicit admission card. Controller read+control is sufficient; no model readiness requirement.
    func canUseCaptureGate(saving: Bool = false) -> Bool {
        guard signedIn, workspaceKnown, !closed, let sid = selectedSessionID, let tenant = selectedWorkspaceID,
              !busy, !logins.busy, !management.busy, !content.busy, !directoryLoading, !exporting,
              !active, !capture.releasePending, snapshotInFlight == nil,
              Date().timeIntervalSince(gateSnapshotObservedAt) <= 15,
              CaptureGateValidation.readControl(snapshot, tenantID: tenant, sessionID: sid) else { return false }
        return !saving || CaptureGateValidation.mutationAllowed(snapshot)
    }
    private func captureGateContext(saving: Bool) -> CaptureGateModel.Context? {
        guard canUseCaptureGate(saving: saving), let owner = api, let sid = selectedSessionID, let tenant = selectedWorkspaceID else { return nil }
        let identity = identityGeneration, accountIdentity = gateAccountIdentity
        return CaptureGateModel.Context(owner: owner, identity: identity, tenantID: tenant, sessionID: sid,
            isCurrentAccount: { [weak self] in
                guard let self else { return false }
                return !self.closed && self.api === owner && self.gateAccountIdentity == accountIdentity
            }, isCurrent: { [weak self] in
                guard let self else { return false }
                // Parent API/account/tenant/SID only; producer API may already have invalidated its own scope.
                return self.gateAccountIdentity == accountIdentity && self.owns(owner, identity: identity, sessionID: sid) && self.selectedWorkspaceID == tenant
            }, canUse: { [weak self] saving in self?.canUseCaptureGate(saving: saving) == true },
            authorityFailure: { [weak self] error in
                guard let self, !self.closed, self.api === owner, self.gateAccountIdentity == accountIdentity else { return }
                if case .loginRequired = error {
                    self.handleFailure(error, owner: owner, identity: self.identityGeneration, sessionID: self.selectedSessionID); return
                }
                guard self.owns(owner, identity: identity, sessionID: sid), self.selectedWorkspaceID == tenant else { return }
                self.handleFailure(error, owner: owner, identity: identity, sessionID: sid)
            }, writeAttempt: { [weak self] in
                guard let self, self.owns(owner, identity: identity, sessionID: sid), self.selectedWorkspaceID == tenant else { return }
                self.gateCaptureNeedsFreshSnapshot = true // An uncertain commit also cuts off old capture hints.
            }, applyReceipt: { [weak self] receipt in
                guard let self, self.owns(owner, identity: identity, sessionID: sid), self.selectedWorkspaceID == tenant,
                      receipt.sessionID == sid else { return }
                self.gateCaptureNeedsFreshSnapshot = true
                self.snapshot = try? self.snapshot?.applyingCaptureGateReceipt(receipt)
            })
    }
    func loadCaptureGate() {
        guard !gate.busy, let context = captureGateContext(saving: false) else { return }
        gate.load(context: context)
    }
    func saveCaptureGate() {
        guard !gate.busy, let context = captureGateContext(saving: true) else { return }
        gate.save(context: context)
    }
    func clearCaptureGate() { resetChangeFeed(); gate.clearPrivate(); api?.invalidateCaptureGateRequests() }
    func start() {
        guard canStart, let api, let sessionID = selectedSessionID else { return }
        resetChangeFeed() // Explicit Start invalidates a prior page/proposal before preflight or any Task.
        clearCaptureGate()
        clearLoginInventory()
        management.clearPrivate(); api.invalidateManagementRequests()
        content.clearPrivate(); api.invalidateContentRequests() // Cut off old drafts/results before capture.begin-equivalent preparation.
        cancelExport() // Capture start synchronously releases a prior cached export without changing identity.
        starting = true; warnings.removeAll(); streamStates.removeAll(); generation = UUID()
        let ticket = generation, identity = identityGeneration
        let sources = Set(NativeSource.allCases.filter { $0 == .mic ? selectMicrophone : selectSystem })
        // Even native failure callbacks are scoped to this explicitly started source owner.
        capture.onFailure = { [weak self] message in
            guard let self, self.owns(api, identity: identity, sessionID: sessionID), self.generation == ticket else { return }; self.stop(reason: message)
        }
        startupTask = Task {
            defer { if owns(api, identity: identity, sessionID: sessionID), ticket == generation { starting = false; startupTask = nil } }
            do {
                // Source permissions are prepared only by this explicit Start, NOT login/session/poll.
                if snapshotInFlight != nil { throw NativeFailure.interrupted("Snapshot refresh is in progress; retry Start explicitly.") }
                guard await fetchSnapshot(owner: api, identity: identity, sessionID: sessionID),
                      ticket == generation, owns(api, identity: identity, sessionID: sessionID) else { throw CancellationError() }
                guard workspaceKnown, snapshot?.capturePaused == false, snapshot?.permissions?.capture == true, snapshot?.completed == false, snapshot?.expired == false, ["idle", "live"].contains(snapshot?.state ?? "") else { throw NativeFailure.interrupted("Selected session no longer authorizes capture.") }
                guard snapshot?.capabilities.ready == true else { throw NativeFailure.interrupted("Provider not_ready. No device was opened, no caption was fabricated.") }
                let prepared = try await capture.prepare(sources: sources, preferSCKMicrophone: preferSCKMicrophone)
                guard ticket == generation, owns(api, identity: identity, sessionID: sessionID) else { throw CancellationError() }
                for source in NativeSource.allCases where sources.contains(source) {
                    let grant = try await api.createTrack(source: source, clientInstance: clientInstance + "-" + source.rawValue)
                    guard ticket == generation, owns(api, identity: identity, sessionID: sessionID) else { throw CancellationError() }
                    let stream = NativeStream(source: source, grant: grant, api: api); streams[source] = stream
                    stream.onState = { [weak self] state in guard let self, self.owns(api, identity: identity, sessionID: sessionID), self.generation == ticket else { return }; self.streamStates[source] = state }
                    stream.onWarning = { [weak self] warning in guard let self, self.owns(api, identity: identity, sessionID: sessionID), self.generation == ticket else { return }; self.warn(source.title + ": " + warning) }
                    stream.onFailure = { [weak self] reason in guard let self, self.owns(api, identity: identity, sessionID: sessionID), self.generation == ticket else { return }; self.stop(reason: source.title + ": " + reason) }
                    stream.onRenewalFailure = stream.onFailure
                    // One 1s authenticated event-change loop; accepted captions still come from actual snapshots.
                    try await stream.connect(grant: grant)
                    guard ticket == generation, owns(api, identity: identity, sessionID: sessionID) else { throw CancellationError() }
                }
                guard snapshot?.capturePaused == false else { throw NativeFailure.interrupted("Selected session no longer authorizes new capture.") }
                try await capture.start(prepared: prepared, outputs: streams.mapValues { $0.outbox })
                guard ticket == generation, owns(api, identity: identity, sessionID: sessionID) else { throw CancellationError() }
                capturing = true; apiStatus = "Capturing selected sources · independent authenticated tracks"
            } catch {
                guard owns(api, identity: identity, sessionID: sessionID) else { return }
                if !(error is CancellationError) { handleFailure(error, owner: api, identity: identity, sessionID: sessionID) }
                if owns(api, identity: identity, sessionID: sessionID) { stop() }
            }
        }
    }
    func stop(reason: String? = nil) {
        resetChangeFeed() // Stop cuts off old event proposals before native/network awaits.
        clearCaptureGate()
        clearLoginInventory()
        management.clearPrivate(); api?.invalidateManagementRequests()
        content.clearPrivate(); api?.invalidateContentRequests()
        // Synchronous local cut-off precedes all network/continuation work.
        let wasStarting = starting
        capture.stopImmediately(); capturing = false; starting = false
        if stopTask == nil { generation = UUID() } // Repeated Stop cannot orphan the owned drain/final-read completion.
        requestSerial &+= 1; snapshot = snapshot?.removingPartials()
        let ownedPoll = pollTask; pollTask?.cancel(); pollTask = nil
        if let reason { apiStatus = reason; warn(reason) }
        guard stopTask == nil else { return }
        let startup = startupTask, ownedStreams = Array(streams.values)
        let owner = api, identity = identityGeneration, sessionID = selectedSessionID, stopGeneration = generation
        if wasStarting { ownedStreams.forEach { $0.abort() } }
        draining = true
        stopTask = Task {
            defer {
                if identity == identityGeneration, api === owner, selectedSessionID == sessionID, stopGeneration == generation, !closed {
                    draining = false; stopTask = nil; startPolling()
                }
            }
            await startup?.value
            await ownedPoll?.value // Cancel and settle the owned automatic read before the explicit final GET.
            guard !Task.isCancelled, identity == identityGeneration, api === owner, selectedSessionID == sessionID, !closed else { return }
            do { try await capture.flushTail() } catch { warn(safeMessage(error)) }
            let tasks = ownedStreams.map { stream in Task { @MainActor () -> String? in
                do { try await stream.end(); return nil } catch { return stream.source.title + ": " + self.safeMessage(error) }
            } }
            for task in tasks {
                let message = await task.value
                guard !Task.isCancelled, identity == identityGeneration, api === owner, selectedSessionID == sessionID, !closed else { return }
                if let message { warn(message) }
            }
            streams.removeAll() // Keep draining interlocks until the actual final read has settled.
            apiStatus = "Sources stopped. Only stream.ended confirms final drain; refresh snapshot for captions."
            // Use the pre-await owner, never a later identity's API/session via refresh().
            if let owner, let sessionID {
                guard await waitForSnapshotSlot(owner: owner, identity: identity, sessionID: sessionID),
                      !Task.isCancelled, identity == identityGeneration, api === owner, selectedSessionID == sessionID, stopGeneration == generation else { return }
                await fetchSnapshot(owner: owner, identity: identity, sessionID: sessionID, finalAfterDrain: true)
            }
        }
    }
    func completeSession() {
        guard let api, let sessionID = selectedSessionID, canCompleteSession, !active, !busy, !closed else { return }
        clearCaptureGate(); clearLoginInventory()
        management.clearPrivate(); api.invalidateManagementRequests()
        content.clearPrivate(); api.invalidateContentRequests(); cancelExport()
        pollTask?.cancel(); pollTask = nil; identityGeneration = UUID(); requestSerial &+= 1
        snapshot = snapshot?.removingPartials(); busy = true
        let identity = identityGeneration
        Task {
            defer { if owns(api, identity: identity, sessionID: sessionID) { busy = false; startPolling() } }
            do {
                let value = try await api.completeSession()
                guard owns(api, identity: identity, sessionID: sessionID) else { return }
                guard value.id == sessionID else { throw NativeFailure.invalidResponse }
                snapshot = value; apiStatus = "Session completed · server snapshot"
            } catch { handleFailure(error, owner: api, identity: identity, sessionID: sessionID) }
        }
    }
    func logout() {
        guard !closed else { return }
        loginAccountIdentity = UUID()
        managementAccountIdentity = UUID(); gateAccountIdentity = UUID()
        let owner = api
        clearPrivateSnapshot(); stopOwnSources(); clearDirectoryUI(); api = nil; signedIn = false; password = ""; busy = false
        apiStatus = "Signed out · in-memory credentials cleared"
        // NativeAPI.logout builds the original request then clears before its first await.
        Task { await owner?.logout() } // No post-await UI writes can erase a newer login.
    }
    func close() {
        guard !closed else { return }; closed = true
        loginAccountIdentity = UUID()
        managementAccountIdentity = UUID(); gateAccountIdentity = UUID()
        clearPrivateSnapshot(); stopOwnSources(); clearDirectoryUI(); busy = false
        api?.clearCredentials(); api = nil; signedIn = false; password = ""
        // Window/app termination cannot promise server final drain; use Stop before closing.
        Task { try? await capture.flushTail() }
    }
}
