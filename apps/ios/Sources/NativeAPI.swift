import Foundation

struct TrackLease: Sendable {
    let sessionID: String
    let trackID: String
    let epoch: UInt32
    let generation: UInt64
    var token: String
    let url: URL
}
final class NoRedirect: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) { completionHandler(nil) }
}
func ephemeralTransport(delegate: URLSessionDelegate) -> URLSession {
    let c = URLSessionConfiguration.ephemeral
    c.httpShouldSetCookies = false; c.httpCookieStorage = nil; c.urlCache = nil; c.urlCredentialStorage = nil
    c.timeoutIntervalForRequest = 15; c.timeoutIntervalForResource = 30
    return URLSession(configuration: c, delegate: delegate, delegateQueue: nil)
}

// Actor owns bearer/session state; never UserDefaults, Keychain, logs, cookie jars, or URL credentials.
actor NativeAPI {
    enum APIError: Error { case invalidOrigin, invalidResponse, invalidIdempotencyKey, idempotencyResultUnavailable, loginRequired, workspaceUncertain, captureNotAllowed, rejected(Int) }
    private let origin: URL
    private let redirects = NoRedirect()
    private var transport: URLSession?
    private var bearer: String?
    // Account credential generation is independent of selected workspace/session changes.
    private var accountCredentialGeneration: UInt64 = 0
    private struct LoginAccountScope { let generation: UInt64; let token: String }
    private struct LoginBaseline {
        let token: UUID
        let scope: LoginAccountScope
        let page: LoginInventoryPage
        var requiresRefresh = false
    }
    private var loginInventoryNonce = UUID()
    private var loginInventoryOwnerTicket: UUID?
    private var loginInventoryBaseline: LoginBaseline?
    private var loginInventoryTransport: URLSession?
    private var sessionID: String?
    private var identityGeneration: UInt64 = 0
    private var directory: WorkspaceDirectoryState = .uncertain
    private var selectedAccess: SessionAccess?
    private var selectedAccessObservedAt: TimeInterval?
    private var requiresFreshCapture = true
    // Gate scope/nonce/baseline are independent from captions, sessions.version and other cards.
    private struct GateScope {
        let identity: APIIdentity
        let accountGeneration: UInt64
        let token: String
        let tenant: String, session: String
    }
    private struct GateBaseline {
        let loaded: CaptureGateLoad
        let scope: GateScope
        let deadline: ContinuousClock.Instant
        var consumed = false
    }
    private var gateRequestNonce = UUID()
    private var gateOwnerTicket: UUID?
    private var gateBaseline: GateBaseline?
    private var gateTransport: URLSession?
    private var snapshotSerial: UInt64 = 0
    private struct CaptionEventScope {
        let identity: APIIdentity
        let accountGeneration: UInt64
        let token: String
        let tenant: String, session: String
    }
    // This opaque error holds no bearer/account material; the actor retains only a one-use generation proof.
    struct CaptionEventAuthorityError: Error, Sendable {
        let status: Int
        fileprivate let proof: UUID
    }
    private struct CaptionEventClearance {
        let proof: UUID
        let status: Int
        let capturedAccount: UInt64, clearedAccount: UInt64
        let capturedIdentity: UInt64, clearedIdentity: UInt64
        let tenant: String, session: String
    }
    private var captionEventTransport: URLSession?
    private var captionEventNonce = UUID()
    private var captionEventClearance: CaptionEventClearance?
    // Independent from caption/directory/create serials: one private payload, never returned to UI.
    private var exportRequestNonce = UUID()
    private var exportWorker: Task<TranscriptExportReview, Error>?
    private var exportOwnerTicket: UUID?
    private struct ExportReceipt {
        let review: TranscriptExportReview
        let identity: APIIdentity
        let bytes: Data
    }
    private var exportReceipt: ExportReceipt?
    private var exportTemporaryCopy: TranscriptExportTemporaryCopy?
    // Content ownership is separate from caption snapshotSerial and export receipts.
    private var contentRequestNonce = UUID()
    private var contentOwnerTicket: UUID?
    private struct ContentScope {
        let identity: APIIdentity
        let tenant: String
        let session: String
    }
    private struct ContentBaseline {
        let token: UUID
        let scope: ContentScope
        let history: TranscriptHistory
        var requiresReload = false
    }
    private var contentBaseline: ContentBaseline?
    // Management has its own nonce/ticket and a private opaque baseline for each card.
    private var managementRequestNonce = UUID()
    private var managementOwnerTicket: UUID?
    private struct ManagementScope {
        let identity: APIIdentity
        let tenant: String
        let session: String
    }
    private struct ManagementBaseline {
        let token: UUID
        let scope: ManagementScope
        let document: SessionManagementDocument
        let expiresAt: TimeInterval?
        var requiresReload = false
        init(token: UUID, scope: ManagementScope, document: SessionManagementDocument, expiresAt: TimeInterval? = nil) {
            self.token = token; self.scope = scope; self.document = document; self.expiresAt = expiresAt
        }
    }
    private var managementBaselines: [SessionManagementCard: ManagementBaseline] = [:]
    private struct APIIdentity { let generation: UInt64; let token: String?; let session: String? }
    private func captureIdentity() -> APIIdentity { APIIdentity(generation: identityGeneration, token: bearer, session: sessionID) }
    private func isCurrent(_ identity: APIIdentity) -> Bool {
        identityGeneration == identity.generation && bearer == identity.token && sessionID == identity.session
    }
    private func requireCurrent(_ identity: APIIdentity) throws {
        guard isCurrent(identity), !Task.isCancelled else { throw CancellationError() }
    }
    func confirmedWorkspaceID() -> String? { directory.selectedID }
    private func requireWorkspace() throws -> String {
        guard bearer != nil else { throw APIError.loginRequired }
        guard let tenant = directory.selectedID else { throw APIError.workspaceUncertain }; return tenant
    }
    private let instance = "ios-" + UUID().uuidString
    // Two bounded in-memory slots, never logged/persisted and never retried in the background.
    private struct PendingCreate {
        let key: String
        let body: Data
        let generation: UInt64
        let token: String
        let session: String?
        let replayDeadline: ContinuousClock.Instant
    }
    private let clock = ContinuousClock()
    private var pendingSession: PendingCreate?
    private var pendingTrack: PendingCreate?
    init(origin: String) throws {
        guard let u = URL(string: origin), let c = URLComponents(url: u, resolvingAgainstBaseURL: false),
              c.host != nil, c.user == nil, c.password == nil, c.query == nil, c.fragment == nil,
              u.path.isEmpty || u.path == "/" else { throw APIError.invalidOrigin }
        var allowed = u.scheme == "https"
        #if DEBUG
        allowed = allowed || (u.scheme == "http" && ["127.0.0.1", "localhost", "::1", "[::1]"].contains(u.host ?? ""))
        #endif
        guard allowed else { throw APIError.invalidOrigin }; self.origin = u
    }
    private func encodedBody(_ body: [String: String]) throws -> Data {
        try JSONSerialization.data(withJSONObject: body, options: [.sortedKeys])
    }
    private func validIdempotencyKey(_ value: String) throws -> String {
        guard (16...128).contains(value.utf8.count), value.utf8.allSatisfy({
            (65...90).contains($0) || (97...122).contains($0) || (48...57).contains($0) || $0 == 95 || $0 == 45
        }) else { throw APIError.invalidIdempotencyKey }; return value
    }
    private func request<T: Decodable>(_ path: String, body: Data? = nil, authenticated: Bool = true, idempotencyKey: String? = nil, strictSnapshot: Bool = false) async throws -> T {
        let ticket = identityGeneration; let expectedSession = sessionID; let expectedBearer = bearer
        guard !path.contains("?"), !path.contains("#") else { throw APIError.invalidResponse }
        let target = origin.appendingPathComponent(path)
        var r = URLRequest(url: target); r.httpMethod = body == nil ? "GET" : "POST"
        r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if authenticated { guard let token = bearer else { throw APIError.loginRequired }; r.setValue("Bearer " + token, forHTTPHeaderField: "Authorization") }
        if let idempotencyKey {
            let parts = path.split(separator: "/")
            let createPath = path == "v1/sessions" || (parts.count == 4 && parts[0] == "v1" && parts[1] == "sessions" && parts[3] == "tracks" && (try? validID(String(parts[2]))) != nil)
            guard authenticated, body != nil, createPath else { throw APIError.invalidResponse }
            r.setValue(try validIdempotencyKey(idempotencyKey), forHTTPHeaderField: "Idempotency-Key")
        }
        r.httpBody = body
        if transport == nil { transport = ephemeralTransport(delegate: redirects) }
        let (data, response) = try await transport!.data(for: r)
        guard identityGeneration == ticket, sessionID == expectedSession, bearer == expectedBearer else { throw CancellationError() }
        guard let response = response as? HTTPURLResponse else { throw APIError.invalidResponse }
        if authenticated && response.statusCode == 401 && bearer == expectedBearer {
            // Actor isolation keeps the identity guard and reset atomic after the response await.
            invalidateIdentity()
            throw APIError.loginRequired
        }
        // A render-only cancellation cannot swallow current-identity revocation already received.
        guard !Task.isCancelled else { throw CancellationError() }
        guard (200...299).contains(response.statusCode) else { throw APIError.rejected(response.statusCode) }
        guard data.count <= 1_048_576 else { throw APIError.invalidResponse }
        if strictSnapshot { try SnapshotJSON.validateUnicode(data) }
        return try JSONDecoder().decode(T.self, from: data)
    }
    func login(email: String, password: String) async throws {
        invalidateIdentity(); let ticket = identityGeneration; let expectedBearer = bearer; let expectedSession = sessionID
        struct Login: Decodable { let access_token: String }
        let value: Login = try await request("v1/auth/client-login", body: encodedBody(["email": email, "password": password]), authenticated: false)
        guard identityGeneration == ticket, sessionID == expectedSession, bearer == expectedBearer, !Task.isCancelled else { throw CancellationError() }
        guard !value.access_token.isEmpty else { throw APIError.invalidResponse }; bearer = value.access_token
    }
    // Scope-only invalidation is synchronous, clears both creation keys, and keeps the bearer.
    func invalidateDirectory() {
        revokeCaptionEvents(); revokeGate(); revokeExport(); revokeContent(); revokeManagement()
        identityGeneration &+= 1; sessionID = nil; selectedAccess = nil; pendingSession = nil; pendingTrack = nil
        directory = .uncertain; transport?.invalidateAndCancel(); transport = nil
    }
    func invalidateSessionSelection() {
        revokeCaptionEvents(); revokeGate(); revokeExport(); revokeContent(); revokeManagement()
        identityGeneration &+= 1; sessionID = nil; selectedAccess = nil; pendingSession = nil; pendingTrack = nil
        transport?.invalidateAndCancel(); transport = nil
    }
    func workspaces() async throws -> WorkspaceList {
        guard bearer != nil else { throw APIError.loginRequired }
        invalidateDirectory(); let identity = captureIdentity()
        return try await confirmWorkspaces(identity)
    }
    private func confirmWorkspaces(_ identity: APIIdentity) async throws -> WorkspaceList {
        try requireCurrent(identity)
        do {
            let value: WorkspaceList = try await request("v1/workspaces", strictSnapshot: true)
            try requireCurrent(identity)
            directory = .ready(value); return value
        } catch {
            if let failure = error as? APIError, case .loginRequired = failure { throw error }
            guard isCurrent(identity) else { throw CancellationError() }
            directory = .uncertain; throw error
        }
    }
    func selectWorkspace(_ requested: String) async throws -> WorkspaceList {
        guard bearer != nil else { throw APIError.loginRequired }
        let id = try validID(requested)
        // Same-ID explicit POST is intentional: a recovery GET may only echo home, not repair token scope.
        invalidateDirectory(); let identity = captureIdentity()
        struct Acknowledgment: Decodable {}
        do {
            let _: Acknowledgment = try await request("v1/workspaces/" + id + "/select", body: Data("{}".utf8))
        } catch {
            // Current 401 is already cleared by request. An old A completion may not issue a GET with B.
            guard isCurrent(identity) else { throw error }
            if let failure = error as? APIError {
                switch failure { case .loginRequired, .rejected(401): throw error; default: break }
            }
            try requireCurrent(identity)
            // Ambiguous timeout/non-401 denial is reconciled once, never POST-retried.
        }
        try requireCurrent(identity)
        return try await confirmWorkspaces(identity)
    }
    func sessions() async throws -> SessionSummaryList {
        revokeGate(); revokeExport(); revokeContent(); revokeManagement()
        let tenant = try requireWorkspace(); let identity = captureIdentity()
        do {
            let value: SessionSummaryList = try await request("v1/sessions", strictSnapshot: true)
            try requireCurrent(identity)
            guard directory.selectedID == tenant else { throw CancellationError() }
            try value.validateScope(selected: tenant); return value // Never adopt a list's first row.
        } catch { resourceFailure(error, identity: identity); throw error }
    }
    func selectSession(_ requested: String) async throws -> SessionSnapshot {
        let tenant = try requireWorkspace(); let id = try validID(requested)
        invalidateSessionSelection(); let identity = captureIdentity()
        do {
            let value: SessionSnapshot = try await request("v1/sessions/" + id, strictSnapshot: true)
            try requireCurrent(identity)
            guard directory.selectedID == tenant else { throw CancellationError() }
            guard value.permissions?.read != false else { throw APIError.rejected(403) }
            try value.validateSelection(id: id, tenant: tenant)
            sessionID = id; selectedAccess = value.access; selectedAccessObservedAt = DirectoryValidation.now; requiresFreshCapture = false; return value
        } catch { resourceFailure(error, identity: identity); throw error }
    }
    // Generic request remains 401-only. These denials are resource-scope, not global logout.
    private func resourceFailure(_ error: Error, identity: APIIdentity) {
        guard isCurrent(identity), let failure = error as? APIError else { return }
        switch failure {
        case .rejected(403): invalidateDirectory()
        case .rejected(404), .rejected(410):
            if let id = identity.session { clearSelectedSession(ifMatching: id) }
        default: break
        }
    }
    func createSession(body: [String: String] = ["title": "iOS microphone session", "scenario": "conversation", "language_pair": "yue-zh-CN"]) async throws {
        revokeGate(); revokeExport(); revokeContent(); revokeManagement()
        _ = try requireWorkspace()
        guard let token = bearer else { throw APIError.loginRequired }
        let requestedBody = try encodedBody(body)
        let operation: PendingCreate
        if let old = pendingSession, old.body == requestedBody, old.generation == identityGeneration, old.token == token, old.session == sessionID {
            operation = old
        } else {
            // Only a new logical operation invalidates the old session, not an explicit retry.
            identityGeneration &+= 1; sessionID = nil; selectedAccess = nil; pendingTrack = nil
            transport?.invalidateAndCancel(); transport = nil
            operation = PendingCreate(key: UUID().uuidString, body: requestedBody, generation: identityGeneration, token: token, session: nil, replayDeadline: clock.now.advanced(by: .seconds(86_400)))
            pendingSession = operation
        }
        let ticket = operation.generation; let expectedBearer = operation.token; let expectedSession = operation.session
        struct Identity: Decodable { let id: String }
        struct Created: Decodable { let id: String?; let session: Identity? }
        // Network/timeout/5xx/409/expiry keep the exact wire body/key until a user changes intent.
        // No TTL-based key rotation: an uncertain 24h result must never create a silent duplicate.
        try requireReplayAvailable(operation)
        let value: Created = try await request("v1/sessions", body: operation.body, idempotencyKey: operation.key)
        guard identityGeneration == ticket, sessionID == expectedSession, bearer == expectedBearer, pendingSession?.key == operation.key, !Task.isCancelled else { throw CancellationError() }
        guard let id = value.id ?? value.session?.id else { throw APIError.invalidResponse }; sessionID = try validID(id)
        clearSessionOperation(operation.key)
    }
    private func requireReplayAvailable(_ operation: PendingCreate) throws {
        // Keep the expired key; caller must verify the prior result/change intent or log in again.
        guard clock.now < operation.replayDeadline else { throw APIError.idempotencyResultUnavailable }
    }
    private func clearSessionOperation(_ capturedKey: String) { if pendingSession?.key == capturedKey { pendingSession = nil } }
    private func clearTrackOperation(_ capturedKey: String) { if pendingTrack?.key == capturedKey { pendingTrack = nil } }
    func snapshot() async throws -> SessionSnapshot {
        let tenant = try requireWorkspace()
        guard let id = sessionID else { throw APIError.loginRequired }
        let ticket = identityGeneration; let expectedBearer = bearer; let identity = captureIdentity()
        snapshotSerial &+= 1; let serial = snapshotSerial; selectedAccess = nil
        do {
            let value: SessionSnapshot = try await request("v1/sessions/" + validID(id), strictSnapshot: true)
            guard identityGeneration == ticket, bearer == expectedBearer, sessionID == id, !Task.isCancelled else { throw CancellationError() }
            guard value.id == id else { throw APIError.invalidResponse }
            guard directory.selectedID == tenant else { throw CancellationError() }
            guard value.permissions?.read != false else { throw APIError.rejected(403) }
            try value.validateSelection(id: id, tenant: tenant)
            if snapshotSerial == serial {
                selectedAccess = value.access; selectedAccessObservedAt = DirectoryValidation.now; requiresFreshCapture = false
                if !CaptureGateValidation.permits(value.access) { revokeGate() }
                if !TranscriptContentValidation.permits(value.access) { revokeContent() }
                if value.permissions?.owner != true || value.permissions?.read != true { revokeManagement() }
                else if !SessionManagementValidation.permits(value.access) {
                    managementBaselines[.roles] = nil; managementBaselines[.glossary] = nil
                }
                if !TranscriptExportValidation.permits(value, session: id, tenant: tenant) { revokeExport() }
            }
            return value
        } catch { resourceFailure(error, identity: identity); throw error }
    }
    // Explicit Start preflight; no auto-select, timers, permission prompt or device work here.
    func freshSelectedSnapshot() async throws -> SessionSnapshot { try await snapshot() }
    func createTrack(body: [String: String]? = nil) async throws -> TrackLease {
        revokeGate(); revokeExport(); revokeContent(); revokeManagement()
        _ = try requireWorkspace()
        guard let sid = sessionID, let token = bearer else { throw APIError.loginRequired }
        guard !requiresFreshCapture else { throw APIError.captureNotAllowed }
        guard selectedAccess?.id == sid, selectedAccess?.captureAllowed == true else { throw APIError.captureNotAllowed }
        let requestedBody = try encodedBody(body ?? ["source_type": "mic", "client_instance": instance])
        let operation: PendingCreate
        if let old = pendingTrack, old.body == requestedBody, old.generation == identityGeneration, old.token == token, old.session == sid {
            operation = old
        } else {
            operation = PendingCreate(key: UUID().uuidString, body: requestedBody, generation: identityGeneration, token: token, session: sid, replayDeadline: clock.now.advanced(by: .seconds(86_400)))
            pendingTrack = operation
        }
        let ticket = operation.generation; let expectedBearer = operation.token
        struct Track: Decodable { let id: String; let epoch: UInt32; let lease_generation: UInt64; let sample_rate: Int }
        struct Created: Decodable { let track: Track; let stream_token: String; let expires_in: Int; let ws_url: String }
        // Only a created/unconnected original live lease is replayable; a 409
        // idempotency_result_unavailable stays pending, with no fresh track/key fallback.
        try requireReplayAvailable(operation)
        let value: Created = try await request("v1/sessions/" + validID(sid) + "/tracks", body: operation.body, idempotencyKey: operation.key)
        guard identityGeneration == ticket, sessionID == sid, bearer == expectedBearer, pendingTrack?.key == operation.key, !Task.isCancelled else { throw CancellationError() }
        guard value.track.sample_rate == 16000, (1...300).contains(value.expires_in) else { throw APIError.invalidResponse }
        let lease = TrackLease(sessionID: sid, trackID: try validID(value.track.id), epoch: value.track.epoch, generation: value.track.lease_generation,
                               token: try validStreamToken(value.stream_token), url: try streamURL(value.ws_url))
        clearTrackOperation(operation.key)
        return lease
    }
    func renew(_ lease: TrackLease) async throws -> String {
        guard sessionID == lease.sessionID else { throw CancellationError() }
        struct Renewed: Decodable { let track_id: String; let stream_token: String; let expires_in: Int }
        let value: Renewed = try await request("v1/sessions/" + validID(lease.sessionID) + "/tracks/" + validID(lease.trackID) + "/renew", body: encodedBody([:]))
        guard value.track_id == lease.trackID, (1...300).contains(value.expires_in) else { throw APIError.invalidResponse }; return try validStreamToken(value.stream_token)
    }
    private func validStreamToken(_ value: String) throws -> String {
        // 32-byte random/HMAC credentials are unpadded URL-safe base64.
        guard value.utf8.count == 43, value.utf8.allSatisfy({
            (65...90).contains($0) || (97...122).contains($0) || (48...57).contains($0) || $0 == 95 || $0 == 45
        }) else { throw APIError.invalidResponse }; return value
    }
    private func streamURL(_ path: String) throws -> URL {
        guard let u = URL(string: path, relativeTo: origin)?.absoluteURL, var c = URLComponents(url: u, resolvingAgainstBaseURL: false),
              u.host == origin.host, u.port == origin.port, c.user == nil, c.password == nil, c.query == nil, c.fragment == nil,
              u.path == "/v1/streams", [origin.scheme, origin.scheme == "https" ? "wss" : "ws"].contains(u.scheme) else { throw APIError.invalidOrigin }
        c.scheme = origin.scheme == "https" ? "wss" : "ws"
        guard let result = c.url else { throw APIError.invalidOrigin }; return result
    }
    private func validID(_ value: String) throws -> String {
        guard !value.isEmpty, value.count <= 128, value.unicodeScalars.allSatisfy({ CharacterSet(charactersIn: "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-").contains($0) }) else { throw APIError.invalidResponse }; return value
    }
    // Resource-scoped denial clears this selection only; it is not global bearer revocation.
    func clearSelectedSession(ifMatching id: String) {
        guard sessionID == id else { return }
        revokeCaptionEvents(); revokeGate(); revokeExport(); revokeContent(); revokeManagement()
        identityGeneration &+= 1; sessionID = nil; pendingTrack = nil; selectedAccess = nil; pendingSession = nil
        transport?.invalidateAndCancel(); transport = nil
    }
    // Retag and release before awaiting anything; stale workers/callbacks never clear a new receipt.
    private func revokeExport() {
        exportRequestNonce = UUID(); exportOwnerTicket = nil
        exportWorker?.cancel(); exportWorker = nil; exportReceipt = nil
        let owned = exportTemporaryCopy; exportTemporaryCopy = nil
        if let owned { TranscriptExportTemporaryStore.remove(owned) }
    }
    func cancelTranscriptExport(ticket: UUID) {
        guard exportOwnerTicket == ticket else { return }; revokeExport()
    }
    private func requireExport(_ identity: APIIdentity, nonce: UUID, session: String, tenant: String) throws {
        try requireCurrent(identity)
        guard exportRequestNonce == nonce, sessionID == session, directory.selectedID == tenant else { throw CancellationError() }
    }
    private func exportURL(session: String, format: TranscriptExportFormat, edition: TranscriptExportEdition) throws -> URL {
        let id = try validID(session)
        guard var components = URLComponents(url: origin, resolvingAgainstBaseURL: false),
              components.user == nil, components.password == nil, components.query == nil, components.fragment == nil else { throw APIError.invalidOrigin }
        components.path = "/v1/sessions/" + id + "/transcript/export"
        components.queryItems = [URLQueryItem(name: "format", value: format.rawValue), URLQueryItem(name: "edition", value: edition.rawValue)]
        guard let url = components.url, url.host == origin.host, url.port == origin.port, url.scheme == origin.scheme else { throw APIError.invalidOrigin }
        return url
    }
    func prepareTranscriptExport(session: String, tenant: String, format: TranscriptExportFormat, edition: TranscriptExportEdition, ticket: UUID) async throws -> TranscriptExportReview {
        try Task.checkCancellation()
        revokeExport()
        guard try requireWorkspace() == tenant, sessionID == session else { throw CancellationError() }
        let identity = captureIdentity(), nonce = exportRequestNonce
        exportOwnerTicket = ticket
        let worker = Task<TranscriptExportReview, Error>(operation: { try await self.downloadTranscriptExport(identity: identity, nonce: nonce, session: session, tenant: tenant, format: format, edition: edition, ticket: ticket) })
        exportWorker = worker
        defer { if exportRequestNonce == nonce { exportWorker = nil } }
        return try await withTaskCancellationHandler(operation: {
            let review = try await worker.value
            try requireExport(identity, nonce: nonce, session: session, tenant: tenant)
            return review
        }, onCancel: { worker.cancel() })
    }
    private func downloadTranscriptExport(identity: APIIdentity, nonce: UUID, session: String, tenant: String, format: TranscriptExportFormat, edition: TranscriptExportEdition, ticket: UUID) async throws -> TranscriptExportReview {
        do {
            try requireExport(identity, nonce: nonce, session: session, tenant: tenant)
            let before = try await snapshot() // Actual fresh authenticated GET, not list/role hints.
            try requireExport(identity, nonce: nonce, session: session, tenant: tenant)
            try TranscriptExportValidation.authorize(before, session: session, tenant: tenant)
            var request = URLRequest(url: try exportURL(session: session, format: format, edition: edition))
            request.httpMethod = "GET"; request.cachePolicy = .reloadIgnoringLocalCacheData; request.httpShouldHandleCookies = false
            guard let token = identity.token else { throw APIError.loginRequired }
            request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
            request.setValue(format.mediaType, forHTTPHeaderField: "Accept")
            request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")
            if transport == nil { transport = ephemeralTransport(delegate: redirects) }
            let (stream, response) = try await transport!.bytes(for: request)
            // Old identity FIRST. Current authenticated 401 BEFORE op nonce or Task cancellation.
            guard isCurrent(identity), sessionID == session, directory.selectedID == tenant else { throw CancellationError() }
            guard let response = response as? HTTPURLResponse else { throw APIError.invalidResponse }
            if response.statusCode == 401 { invalidateIdentity(); throw APIError.loginRequired }
            try requireExport(identity, nonce: nonce, session: session, tenant: tenant)
            guard response.statusCode == 200 else { throw APIError.rejected(response.statusCode) }
            let header = try TranscriptExportValidation.headers(response, format: format)
            var bytes = Data()
            for try await byte in stream {
                try requireExport(identity, nonce: nonce, session: session, tenant: tenant)
                guard bytes.count < TranscriptExportValidation.maximumBytes else { throw TranscriptExportError.payload }
                bytes.append(byte)
            }
            try requireExport(identity, nonce: nonce, session: session, tenant: tenant)
            guard header.length == nil || header.length == bytes.count,
                  String(data: bytes, encoding: .utf8) != nil else { throw TranscriptExportError.payload }
            let after = try await snapshot()
            try requireExport(identity, nonce: nonce, session: session, tenant: tenant)
            try TranscriptExportValidation.authorize(after, session: session, tenant: tenant)
            let review = TranscriptExportReview(receiptNonce: nonce, operationTicket: ticket, sessionID: session, tenantID: tenant,
                                                format: format, edition: edition, resultVersion: header.version,
                                                payloadSHA256: TranscriptExportValidation.digest(bytes), byteCount: bytes.count)
            exportReceipt = ExportReceipt(review: review, identity: identity, bytes: bytes)
            return review
        } catch {
            // A stale catch cannot erase another same-identity operation's receipt.
            if isCurrent(identity), exportRequestNonce == nonce {
                resourceFailure(error, identity: identity)
                if exportRequestNonce == nonce { revokeExport() }
            }
            throw error
        }
    }
    // Called ONLY by explicit Save copy. Reauthorize before any bounded app-cache write.
    func prepareTranscriptSave(_ review: TranscriptExportReview, ticket: UUID) async throws -> TranscriptExportTemporaryCopy {
        guard exportOwnerTicket == ticket, review.operationTicket == ticket,
              let existing = exportReceipt, existing.review.receiptNonce == review.receiptNonce else { throw CancellationError() }
        let identity = existing.identity, nonce = review.receiptNonce, session = review.sessionID, tenant = review.tenantID
        do {
            try requireExport(identity, nonce: nonce, session: session, tenant: tenant)
            let fresh = try await snapshot()
            try requireExport(identity, nonce: nonce, session: session, tenant: tenant)
            try TranscriptExportValidation.authorize(fresh, session: session, tenant: tenant)
            guard let receipt = exportReceipt, receipt.review.receiptNonce == nonce, exportOwnerTicket == ticket else { throw CancellationError() }
            if let old = exportTemporaryCopy { TranscriptExportTemporaryStore.remove(old); exportTemporaryCopy = nil }
            // No await between final authority and protected write; no user/server destination path is accepted.
            let copy = try TranscriptExportTemporaryStore.create(data: receipt.bytes, review: receipt.review)
            exportTemporaryCopy = copy
            return copy
        } catch {
            if isCurrent(identity), exportRequestNonce == nonce {
                resourceFailure(error, identity: identity)
                if exportRequestNonce == nonce { revokeExport() }
            }
            throw error
        }
    }
    func transcriptCopyIsCurrent(_ copy: TranscriptExportTemporaryCopy, review: TranscriptExportReview, ticket: UUID) async throws -> TranscriptHandoffAuthorization {
        guard let receipt = exportReceipt, isCurrent(receipt.identity), exportOwnerTicket == ticket,
              exportRequestNonce == review.receiptNonce, receipt.review.receiptNonce == review.receiptNonce,
              sessionID == review.sessionID, directory.selectedID == review.tenantID, exportTemporaryCopy?.id == copy.id else { throw CancellationError() }
        let identity = receipt.identity, nonce = review.receiptNonce, session = review.sessionID, tenant = review.tenantID
        do {
            try requireExport(identity, nonce: nonce, session: session, tenant: tenant)
            let fresh = try await snapshot() // Recheck again immediately before system-provider handoff.
            try requireExport(identity, nonce: nonce, session: session, tenant: tenant)
            try TranscriptExportValidation.authorize(fresh, session: session, tenant: tenant)
            guard exportOwnerTicket == ticket, exportTemporaryCopy?.id == copy.id, TranscriptExportTemporaryStore.ready(copy) else { throw CancellationError() }
            return TranscriptHandoffAuthorization(receiptNonce: nonce, operationTicket: ticket, copyID: copy.id, sessionID: session, tenantID: tenant,
                                                  expiryKnown: fresh.expiryKnown, expiresAt: fresh.expires_at)
        } catch {
            if isCurrent(identity), exportRequestNonce == nonce {
                resourceFailure(error, identity: identity)
                if exportRequestNonce == nonce { revokeExport() }
            }
            throw error
        }
    }
    func finishTranscriptCopy(_ copy: TranscriptExportTemporaryCopy, ticket: UUID) {
        TranscriptExportTemporaryStore.remove(copy) // Captured owned UUID only; never provider-selected destinations.
        guard exportOwnerTicket == ticket, exportTemporaryCopy?.id == copy.id else { return }
        revokeExport()
    }
    // Dedicated content transport: closed routes only, never generic data(for:) or caller headers/URLs.
    private enum ContentRoute {
        case authority, history(String, TranscriptHistoryPageRequest), search(String, Int), edit(String, TranscriptEditPatch)
    }
    private func revokeContent() {
        contentRequestNonce = UUID(); contentOwnerTicket = nil; contentBaseline = nil
    }
    func invalidateContent(ticket: UUID) {
        guard contentOwnerTicket == ticket else { return }; revokeContent()
    }
    private func contentIdentityCurrent(_ scope: ContentScope) -> Bool {
        isCurrent(scope.identity) && directory.selectedID == scope.tenant && sessionID == scope.session
    }
    private func requireContent(_ scope: ContentScope, nonce: UUID) throws {
        guard contentIdentityCurrent(scope), contentRequestNonce == nonce, !Task.isCancelled else { throw CancellationError() }
    }
    private func beginContent(session: String, tenant: String, ticket: UUID, replacingBaseline: Bool) throws -> ContentScope {
        // A delayed old UI Task must never allocate a nonce after its replacement starts.
        try Task.checkCancellation()
        guard try requireWorkspace() == tenant, sessionID == session else { throw CancellationError() }
        let scope = ContentScope(identity: captureIdentity(), tenant: tenant, session: session)
        contentRequestNonce = UUID(); contentOwnerTicket = ticket
        if replacingBaseline { contentBaseline = nil }
        return scope
    }
    private func contentURL(_ route: ContentRoute, session: String) throws -> URL {
        let sid = try validID(session)
        guard var c = URLComponents(url: origin, resolvingAgainstBaseURL: false), c.user == nil,
              c.password == nil, c.query == nil, c.fragment == nil else { throw APIError.invalidOrigin }
        c.path = "/v1/sessions/" + sid
        switch route {
        case .authority: break
        case let .history(segment, page):
            c.path += "/segments/" + (try validID(segment)) + "/history"
            c.queryItems = [URLQueryItem(name: "page_size", value: "20"), URLQueryItem(name: "machine_after", value: page.machineAfter), URLQueryItem(name: "human_after", value: page.humanAfter)]
            if let version = page.version { c.queryItems?.append(URLQueryItem(name: "history_version", value: version)) }
        case let .edit(segment, _): c.path += "/segments/" + (try validID(segment)) + "/edits"
        case let .search(query, offset):
            try TranscriptContentValidation.query(query)
            guard (0...TranscriptContentValidation.maximumOffset).contains(offset) else { throw TranscriptContentError.payload }
            c.path += "/search"
            c.queryItems = [URLQueryItem(name: "q", value: query), URLQueryItem(name: "limit", value: "50"), URLQueryItem(name: "offset", value: String(offset))]
            // URLComponents leaves literal '+' unescaped; server query parsing is form decoding.
            c.percentEncodedQuery = c.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B")
        }
        guard let url = c.url, url.scheme == origin.scheme, url.host == origin.host, url.port == origin.port,
              c.user == nil, c.password == nil, c.fragment == nil else { throw APIError.invalidOrigin }
        return url
    }
    private func contentResourceFailure(_ error: Error, scope: ContentScope, nonce: UUID) {
        // Ignore old selection errors, but not our own invalidation's later API-generation change.
        guard contentIdentityCurrent(scope), contentRequestNonce == nonce, let failure = error as? APIError else { return }
        switch failure {
        case .rejected(403): invalidateDirectory()
        case .rejected(404), .rejected(410): clearSelectedSession(ifMatching: scope.session)
        default: break
        }
    }
    private func contentRequest<T: Decodable & Sendable>(_ route: ContentRoute, scope: ContentScope, nonce: UUID) async throws -> T {
        try requireContent(scope, nonce: nonce)
        var request = URLRequest(url: try contentURL(route, session: scope.session))
        request.httpMethod = "GET"; request.cachePolicy = .reloadIgnoringLocalCacheData; request.httpShouldHandleCookies = false
        guard let token = scope.identity.token else { throw APIError.loginRequired }
        request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")
        let expectedStatus: Int
        if case let .edit(_, patch) = route {
            let encoder = JSONEncoder(); encoder.outputFormatting = [.sortedKeys]
            let body = try encoder.encode(patch)
            guard body.count <= 65_536 else { throw TranscriptContentError.payload }
            request.httpMethod = "POST"; request.httpBody = body
            request.setValue("application/json", forHTTPHeaderField: "Content-Type"); expectedStatus = 201
        } else { expectedStatus = 200 }
        try requireContent(scope, nonce: nonce) // Actual pre-dispatch identity/tenant/SID + content nonce.
        if transport == nil { transport = ephemeralTransport(delegate: redirects) }
        let (stream, response) = try await transport!.bytes(for: request)
        // Header-first: old identity FIRST; current 401 beats nonce/cancellation, body and decoding.
        guard contentIdentityCurrent(scope) else { throw CancellationError() }
        guard let response = response as? HTTPURLResponse else { throw APIError.invalidResponse }
        if response.statusCode == 401 { invalidateIdentity(); throw APIError.loginRequired }
        guard contentRequestNonce == nonce else { throw CancellationError() }
        if [403, 404, 410].contains(response.statusCode) {
            let failure = APIError.rejected(response.statusCode)
            contentResourceFailure(failure, scope: scope, nonce: nonce); throw failure
        }
        try requireContent(scope, nonce: nonce)
        if response.statusCode == 409, case .history = route { throw TranscriptContentError.historyVersionConflict }
        guard response.statusCode == expectedStatus else { throw APIError.rejected(response.statusCode) }
        let length = try TranscriptContentValidation.headers(response)
        var bytes = Data()
        for try await byte in stream {
            try requireContent(scope, nonce: nonce)
            guard bytes.count < TranscriptContentValidation.maximumBytes else { throw TranscriptContentError.payload }
            bytes.append(byte)
        }
        try requireContent(scope, nonce: nonce)
        guard length == nil || length == bytes.count else { throw TranscriptContentError.payload }
        try SnapshotJSON.validateUnicode(bytes) // Strict UTF-8 and escaped-surrogate preflight.
        let value = try JSONDecoder().decode(T.self, from: bytes)
        try requireContent(scope, nonce: nonce)
        return value
    }
    private func contentSnapshot(_ scope: ContentScope, nonce: UUID, editing: Bool = false) async throws {
        let value: TranscriptContentAuthority = try await contentRequest(.authority, scope: scope, nonce: nonce)
        try requireContent(scope, nonce: nonce)
        do { try value.authorize(session: scope.session, tenant: scope.tenant, editing: editing) }
        catch { contentResourceFailure(error, scope: scope, nonce: nonce); throw error }
    }
    func loadTranscriptHistory(session: String, tenant: String, segment: String, ticket: UUID) async throws -> TranscriptContentLoad {
        let scope = try beginContent(session: session, tenant: tenant, ticket: ticket, replacingBaseline: true), nonce = contentRequestNonce
        try await contentSnapshot(scope, nonce: nonce)
        let page = try TranscriptHistoryPageRequest()
        let value: TranscriptHistory = try await contentRequest(.history(segment, page), scope: scope, nonce: nonce)
        try value.validateScope(session: session, segment: segment)
        try value.validatePage(request: page)
        try await contentSnapshot(scope, nonce: nonce)
        try requireContent(scope, nonce: nonce)
        let token = UUID()
        contentBaseline = ContentBaseline(token: token, scope: scope, history: value)
        return TranscriptContentLoad(token: token, history: value)
    }
    func loadTranscriptHistoryPage(session: String, tenant: String, segment: String, loadToken: UUID,
                                   page: TranscriptHistoryPageRequest, ticket: UUID) async throws -> TranscriptContentLoad {
        try Task.checkCancellation()
        guard let baseline = contentBaseline, baseline.token == loadToken, !baseline.requiresReload,
              contentIdentityCurrent(baseline.scope), baseline.scope.session == session, baseline.scope.tenant == tenant,
              baseline.history.segmentID == segment, let currentPage = baseline.history.historyPage,
              page.isNavigation(from: currentPage) else { throw TranscriptContentError.reloadRequired }
        let scope = try beginContent(session: session, tenant: tenant, ticket: ticket, replacingBaseline: false), nonce = contentRequestNonce
        do {
            try await contentSnapshot(scope, nonce: nonce)
            try requireContent(scope, nonce: nonce)
            guard contentBaseline?.token == loadToken else { throw CancellationError() }
            let value: TranscriptHistory = try await contentRequest(.history(segment, page), scope: scope, nonce: nonce)
            try value.validateScope(session: session, segment: segment)
            try value.validatePage(request: page, baseline: baseline.history)
            try await contentSnapshot(scope, nonce: nonce)
            try requireContent(scope, nonce: nonce)
            guard contentBaseline?.token == loadToken else { throw CancellationError() }
            let token = UUID()
            contentBaseline = ContentBaseline(token: token, scope: scope, history: value)
            return TranscriptContentLoad(token: token, history: value)
        } catch {
            if contentIdentityCurrent(scope), contentRequestNonce == nonce, contentBaseline?.token == loadToken,
               let failure = error as? TranscriptContentError, case .historyVersionConflict = failure { contentBaseline?.requiresReload = true }
            contentResourceFailure(error, scope: scope, nonce: nonce); throw error
        }
    }
    func searchTranscript(session: String, tenant: String, query: String, offset: Int, ticket: UUID) async throws -> TranscriptSearch {
        try TranscriptContentValidation.query(query)
        let scope = try beginContent(session: session, tenant: tenant, ticket: ticket, replacingBaseline: true), nonce = contentRequestNonce
        try await contentSnapshot(scope, nonce: nonce)
        let value: TranscriptSearch = try await contentRequest(.search(query, offset), scope: scope, nonce: nonce)
        try value.validateScope(session: session, query: query, offset: offset)
        try await contentSnapshot(scope, nonce: nonce)
        try requireContent(scope, nonce: nonce); return value
    }
    func saveTranscriptEdit(session: String, tenant: String, segment: String, loadToken: UUID,
                            source: String, translation: String, reason: String, ticket: UUID) async throws -> TranscriptEditReply {
        try Task.checkCancellation()
        guard let baseline = contentBaseline, baseline.token == loadToken, !baseline.requiresReload,
              contentIdentityCurrent(baseline.scope), baseline.scope.session == session, baseline.scope.tenant == tenant,
              baseline.history.segmentID == segment else { throw TranscriptContentError.reloadRequired }
        let patch = try baseline.history.patch(source: source, translation: translation, reason: reason)
        let encoder = JSONEncoder(); encoder.outputFormatting = [.sortedKeys]
        guard try encoder.encode(patch).count <= 65_536 else { throw TranscriptContentError.payload }
        let scope = try beginContent(session: session, tenant: tenant, ticket: ticket, replacingBaseline: false), nonce = contentRequestNonce
        do {
            try await contentSnapshot(scope, nonce: nonce, editing: true) // Actual fresh owner/read/edit/expiry before Save.
            try requireContent(scope, nonce: nonce)
            guard contentBaseline?.token == loadToken else { throw CancellationError() }
            contentBaseline?.requiresReload = true // Once dispatched, uncertainty/409 MUST require explicit reload.
            let reply: TranscriptEditReply = try await contentRequest(.edit(segment, patch), scope: scope, nonce: nonce)
            try reply.validateScope(session: session, segment: segment, expected: baseline.history.editVersion)
            try await contentSnapshot(scope, nonce: nonce, editing: true)
            try requireContent(scope, nonce: nonce)
            return reply // Only the validated server-201 row; never fabricate from the outbound patch.
        } catch {
            if contentIdentityCurrent(scope), contentRequestNonce == nonce, contentBaseline?.token == loadToken { contentBaseline?.requiresReload = true }
            contentResourceFailure(error, scope: scope, nonce: nonce); throw error
        }
    }
    // Closed management routes; the authority GET uses this same one-MiB streaming transport.
    private enum ManagementRoute {
        case authority, roles, glossary, retention
        case rolesPage(RolePageRequest) // Fixed role GET query only, never a general URL/query input.
        var card: SessionManagementCard? {
            switch self { case .authority: return nil; case .roles, .rolesPage: return .roles; case .glossary: return .glossary; case .retention: return .retention }
        }
        var pageRequest: RolePageRequest? { if case let .rolesPage(value) = self { return value }; return nil }
        var permitsBody: Bool { switch self { case .roles, .glossary, .retention: return true; case .authority, .rolesPage: return false } }
    }
    private func revokeManagement() {
        managementRequestNonce = UUID(); managementOwnerTicket = nil; managementBaselines.removeAll()
    }
    func invalidateManagement(ticket: UUID) {
        guard managementOwnerTicket == ticket else { return }; revokeManagement()
    }
    private func managementCredentialCurrent(_ scope: ManagementScope) -> Bool {
        // Origin is immutable on this actor; keep generation/bearer protection without a resource hint.
        identityGeneration == scope.identity.generation && bearer == scope.identity.token
    }
    private func managementIdentityCurrent(_ scope: ManagementScope) -> Bool {
        isCurrent(scope.identity) && directory.selectedID == scope.tenant && sessionID == scope.session
    }
    private func requireManagement(_ scope: ManagementScope, nonce: UUID) throws {
        guard managementIdentityCurrent(scope), managementRequestNonce == nonce, !Task.isCancelled else { throw CancellationError() }
    }
    private func beginManagement(session: String, tenant: String, ticket: UUID) throws -> ManagementScope {
        try Task.checkCancellation()
        guard try requireWorkspace() == tenant, sessionID == session else { throw CancellationError() }
        let scope = ManagementScope(identity: captureIdentity(), tenant: tenant, session: session)
        managementRequestNonce = UUID(); managementOwnerTicket = ticket; return scope
    }
    private func managementURL(_ route: ManagementRoute, session: String) throws -> URL {
        let sid = try validID(session)
        guard var c = URLComponents(url: origin, resolvingAgainstBaseURL: false), c.user == nil,
              c.password == nil, c.query == nil, c.fragment == nil else { throw APIError.invalidOrigin }
        c.path = "/v1/sessions/" + sid
        switch route {
        case .authority: break
        case .roles: c.path += "/roles"
        case let .rolesPage(page):
            c.path += "/roles"
            c.percentEncodedQuery = "page_size=20&after=" + page.after
            if let pin = page.directoryVersion { c.percentEncodedQuery! += "&directory_version=" + pin }
        case .glossary: c.path += "/glossary"
        case .retention: c.path += "/retention"
        }
        guard let url = c.url, url.scheme == origin.scheme, url.host == origin.host, url.port == origin.port,
              c.user == nil, c.password == nil, (c.query == nil || route.pageRequest != nil), c.fragment == nil else { throw APIError.invalidOrigin }
        return url
    }
    private func managementResourceFailure(_ error: Error, scope: ManagementScope) {
        // Resource authority is independent of nonce, Task cancellation and self-invalidation.
        guard managementIdentityCurrent(scope), let failure = error as? APIError else { return }
        switch failure {
        case .rejected(403): invalidateDirectory()
        case .rejected(404), .rejected(410): clearSelectedSession(ifMatching: scope.session)
        default: break
        }
    }
    private func managementRequest<T: Decodable & Sendable>(_ route: ManagementRoute, scope: ManagementScope, nonce: UUID, body: Data? = nil) async throws -> T {
        if let body {
            guard route.card != nil, route.permitsBody, body.count <= SessionManagementValidation.maximumBodyBytes else { throw SessionManagementError.tooLarge }
        }
        try requireManagement(scope, nonce: nonce)
        var request = URLRequest(url: try managementURL(route, session: scope.session))
        request.httpMethod = body == nil ? "GET" : "POST"; request.httpBody = body
        request.cachePolicy = .reloadIgnoringLocalCacheData; request.httpShouldHandleCookies = false
        guard let token = scope.identity.token else { throw APIError.loginRequired }
        request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")
        if body != nil { request.setValue("application/json", forHTTPHeaderField: "Content-Type") }
        try requireManagement(scope, nonce: nonce)
        if transport == nil { transport = ephemeralTransport(delegate: redirects) }
        let (stream, response) = try await transport!.bytes(for: request)
        // Old credential generation/bearer/base first; current 401 precedes resource hints, nonce and cancel.
        guard managementCredentialCurrent(scope) else { throw CancellationError() }
        guard let response = response as? HTTPURLResponse else { throw SessionManagementError.invalidResponse }
        if response.statusCode == 401 { invalidateIdentity(); throw APIError.loginRequired }
        guard managementIdentityCurrent(scope) else { throw CancellationError() }
        if [403, 404, 410].contains(response.statusCode) {
            let failure = APIError.rejected(response.statusCode)
            managementResourceFailure(failure, scope: scope); throw failure
        }
        try requireManagement(scope, nonce: nonce)
        guard response.statusCode == 200 else { throw APIError.rejected(response.statusCode) }
        let length = try SessionManagementValidation.headers(response)
        var bytes = Data()
        for try await byte in stream {
            try requireManagement(scope, nonce: nonce)
            guard bytes.count < SessionManagementValidation.maximumBytes else { throw SessionManagementError.tooLarge }
            bytes.append(byte)
        }
        try requireManagement(scope, nonce: nonce)
        guard length == nil || length == bytes.count else { throw SessionManagementError.invalidResponse }
        try SessionManagementJSON.validate(bytes)
        let value = try JSONDecoder().decode(T.self, from: bytes)
        try requireManagement(scope, nonce: nonce); return value
    }
    private func managementSnapshot(_ scope: ManagementScope, nonce: UUID, writing: Bool, glossary: Bool = false) async throws -> SessionManagementAuthority {
        let value: SessionManagementAuthority = try await managementRequest(.authority, scope: scope, nonce: nonce)
        try requireManagement(scope, nonce: nonce)
        do { try value.authorize(session: scope.session, tenant: scope.tenant, writing: writing, glossary: glossary) }
        catch { managementResourceFailure(error, scope: scope); throw error }
        return value
    }
    func loadSessionManagement(_ card: SessionManagementCard, session: String, tenant: String, ticket: UUID) async throws -> SessionManagementLoad {
        let originalRoleDeadline = DirectoryValidation.now + 300
        let scope = try beginManagement(session: session, tenant: tenant, ticket: ticket), nonce = managementRequestNonce
        managementBaselines[card] = nil
        let document: SessionManagementDocument
        var expiresAt: TimeInterval?
        if card == .retention {
            // Metadata remains owner-readable after expiry; never fetch content for this GET.
            let policy: SessionRetentionDocument = try await managementRequest(.retention, scope: scope, nonce: nonce)
            try policy.validate(session: session); document = .retention(policy)
            if policy.contentUnavailable { managementContentExpired(scope) }
        } else {
            let before = try await managementSnapshot(scope, nonce: nonce, writing: false)
            switch card {
            case .roles:
                let request = try RolePageRequest()
                let wire: SessionRolePageDocument = try await managementRequest(.rolesPage(request), scope: scope, nonce: nonce)
                document = .roles(try wire.validated(request, session: session, tenant: tenant))
                expiresAt = try RolePages.deadline(original: originalRoleDeadline, contentExpiry: before.expiresAt)
            case .glossary: document = .glossary(try await managementRequest(.glossary, scope: scope, nonce: nonce))
            case .retention: throw SessionManagementError.invalidRequest
            }
            let after = try await managementSnapshot(scope, nonce: nonce, writing: false)
            if let deadline = expiresAt { expiresAt = try RolePages.deadline(original: deadline, contentExpiry: after.expiresAt) }
        }
        try requireManagement(scope, nonce: nonce)
        let token = UUID(); managementBaselines[card] = ManagementBaseline(token: token, scope: scope, document: document, expiresAt: expiresAt)
        return SessionManagementLoad(token: token, session: session, tenant: tenant, document: document, expiresAt: expiresAt)
    }
    func pageSessionRoles(_ direction: RolePageDirection, session: String, tenant: String, token: UUID, loaded: SessionRolesDocument, ticket: UUID) async throws -> SessionManagementLoad {
        // No new nonce, cancel, clear or HTTP until the current exact token/document/edge is accepted.
        let baseline = try loadedManagement(.roles, token: token, session: session, tenant: tenant)
        guard case let .roles(current) = baseline.document, current.receiptID == loaded.receiptID,
              let page = current.page, loaded.page == page, let original = baseline.expiresAt else { throw SessionManagementError.reloadRequired }
        let request = try page.request(direction)
        let scope = try beginManagement(session: session, tenant: tenant, ticket: ticket), nonce = managementRequestNonce
        blockManagement(.roles, token: token, scope: scope, nonce: nonce) // Consume the accepted predecessor before I/O.
        do {
            let before = try await managementSnapshot(scope, nonce: nonce, writing: false)
            let beforeDeadline = try RolePages.deadline(original: original, contentExpiry: before.expiresAt)
            let wire: SessionRolePageDocument = try await managementRequest(.rolesPage(request), scope: scope, nonce: nonce)
            let document = try wire.validated(request, session: session, tenant: tenant)
            let after = try await managementSnapshot(scope, nonce: nonce, writing: false)
            let expiresAt = try RolePages.deadline(original: beforeDeadline, contentExpiry: after.expiresAt)
            try requireManagement(scope, nonce: nonce)
            guard managementBaselines[.roles]?.token == token else { throw CancellationError() }
            let nextToken = UUID()
            managementBaselines[.roles] = ManagementBaseline(token: nextToken, scope: scope, document: .roles(document), expiresAt: expiresAt)
            return SessionManagementLoad(token: nextToken, session: session, tenant: tenant, document: .roles(document), expiresAt: expiresAt)
        } catch { blockManagement(.roles, token: token, scope: scope, nonce: nonce); throw error }
    }
    private func loadedManagement(_ card: SessionManagementCard, token: UUID, session: String, tenant: String) throws -> ManagementBaseline {
        // Validate before allocating a new nonce; wrong card/old token cannot erase a baseline.
        guard let value = managementBaselines[card], value.token == token, !value.requiresReload,
              value.document.card == card, managementIdentityCurrent(value.scope), value.scope.session == session,
              value.scope.tenant == tenant else { throw SessionManagementError.reloadRequired }
        if card == .roles {
            guard let expiresAt = value.expiresAt, DirectoryValidation.now < expiresAt,
                  case let .roles(document) = value.document, document.page != nil else { throw SessionManagementError.reloadRequired }
        }
        return value
    }
    private func blockManagement(_ card: SessionManagementCard, token: UUID, scope: ManagementScope, nonce: UUID) {
        if managementIdentityCurrent(scope), managementRequestNonce == nonce, managementBaselines[card]?.token == token { managementBaselines[card]?.requiresReload = true }
    }
    private func managementContentExpired(_ scope: ManagementScope) {
        guard managementIdentityCurrent(scope) else { return }
        revokeExport(); revokeContent(); selectedAccess = nil
        managementBaselines[.roles] = nil; managementBaselines[.glossary] = nil
        // Keep credential/tenant/SID so an owner can explicitly read retention metadata again.
    }
    func saveSessionRole(session: String, tenant: String, token: UUID, patch: SessionRolePatch, ticket: UUID) async throws -> SessionRoleReply {
        try Task.checkCancellation()
        let baseline = try loadedManagement(.roles, token: token, session: session, tenant: tenant)
        guard case let .roles(list) = baseline.document, let original = baseline.expiresAt else { throw SessionManagementError.reloadRequired }
        let expected = list.roles.first(where: { SessionManagementValidation.sameText($0.userID, patch.user_id) && $0.role == patch.role })?.version ?? 0
        guard patch.expected_version == expected else { throw SessionManagementError.reloadRequired }
        let body = try SessionManagementValidation.body(patch) // Before ANY fresh GET.
        let scope = try beginManagement(session: session, tenant: tenant, ticket: ticket), nonce = managementRequestNonce
        do {
            let before = try await managementSnapshot(scope, nonce: nonce, writing: true)
            let deadline = try RolePages.deadline(original: original, contentExpiry: before.expiresAt)
            try requireManagement(scope, nonce: nonce)
            blockManagement(.roles, token: token, scope: scope, nonce: nonce)
            let value: SessionRoleReply = try await managementRequest(.roles, scope: scope, nonce: nonce, body: body)
            try patch.validate(value.role)
            let after = try await managementSnapshot(scope, nonce: nonce, writing: true)
            _ = try RolePages.deadline(original: deadline, contentExpiry: after.expiresAt)
            try requireManagement(scope, nonce: nonce); return value
        } catch { blockManagement(.roles, token: token, scope: scope, nonce: nonce); throw error }
    }
    func saveSessionGlossary(session: String, tenant: String, token: UUID, patch: SessionGlossaryPatch, ticket: UUID) async throws -> SessionGlossaryDocument {
        try Task.checkCancellation()
        let baseline = try loadedManagement(.glossary, token: token, session: session, tenant: tenant)
        guard case let .glossary(loaded) = baseline.document, patch.expected_version == loaded.version else { throw SessionManagementError.reloadRequired }
        let body = try SessionManagementValidation.body(patch)
        let scope = try beginManagement(session: session, tenant: tenant, ticket: ticket), nonce = managementRequestNonce
        do {
            _ = try await managementSnapshot(scope, nonce: nonce, writing: true, glossary: true)
            try requireManagement(scope, nonce: nonce)
            blockManagement(.glossary, token: token, scope: scope, nonce: nonce)
            let value: SessionGlossaryDocument = try await managementRequest(.glossary, scope: scope, nonce: nonce, body: body)
            try patch.validate(value)
            _ = try await managementSnapshot(scope, nonce: nonce, writing: true, glossary: true)
            try requireManagement(scope, nonce: nonce); return value
        } catch { blockManagement(.glossary, token: token, scope: scope, nonce: nonce); throw error }
    }
    func saveSessionRetention(session: String, tenant: String, token: UUID, patch: SessionRetentionPatch, ticket: UUID) async throws -> SessionRetentionDocument {
        try Task.checkCancellation()
        let baseline = try loadedManagement(.retention, token: token, session: session, tenant: tenant)
        guard case let .retention(loaded) = baseline.document, !loaded.contentUnavailable,
              patch.expected_version == loaded.version else { throw SessionManagementError.reloadRequired }
        try loaded.validate(session: session)
        let body = try SessionManagementValidation.body(patch)
        let scope = try beginManagement(session: session, tenant: tenant, ticket: ticket), nonce = managementRequestNonce
        do {
            _ = try await managementSnapshot(scope, nonce: nonce, writing: true)
            try requireManagement(scope, nonce: nonce)
            blockManagement(.retention, token: token, scope: scope, nonce: nonce)
            let value: SessionRetentionDocument = try await managementRequest(.retention, scope: scope, nonce: nonce, body: body)
            try patch.validate(value, session: session)
            if value.contentUnavailable {
                managementContentExpired(scope) // A valid 200 can expire immediately; preserve its metadata receipt.
            } else { _ = try await managementSnapshot(scope, nonce: nonce, writing: true) }
            try requireManagement(scope, nonce: nonce); return value
        } catch { blockManagement(.retention, token: token, scope: scope, nonce: nonce); throw error }
    }
    // Dedicated fixed gate path and streaming response cap; never calls generic request/snapshot/provider.
    private func revokeGate() {
        gateRequestNonce = UUID(); gateOwnerTicket = nil; gateBaseline = nil
    }
    func invalidateCaptureGate(ticket: UUID) {
        guard gateOwnerTicket == ticket else { return }; revokeGate()
    }
    private func gateCredentialCurrent(_ scope: GateScope) -> Bool {
        // Actor origin/API instance is immutable. Account lifecycle survives selection changes.
        accountCredentialGeneration == scope.accountGeneration && bearer == scope.token
    }
    private func gateResourceCurrent(_ scope: GateScope) -> Bool {
        gateCredentialCurrent(scope) && isCurrent(scope.identity) && directory.selectedID == scope.tenant && sessionID == scope.session
    }
    private func requireGate(_ scope: GateScope, nonce: UUID) throws {
        guard gateResourceCurrent(scope), gateRequestNonce == nonce, !Task.isCancelled else { throw CancellationError() }
    }
    private func gateHints(writing: Bool) throws {
        guard CaptureGateValidation.permits(selectedAccess, writing: writing), let observed = selectedAccessObservedAt,
              DirectoryValidation.now >= observed, DirectoryValidation.now - observed <= CaptureGateValidation.hintLifetime else { throw CaptureGateError.unavailable }
    }
    private func beginGate(session: String, tenant: String, ticket: UUID, writing: Bool) throws -> GateScope {
        try Task.checkCancellation()
        try DirectoryValidation.identifier(session); try DirectoryValidation.identifier(tenant)
        guard let token = bearer else { throw CaptureGateError.loginRequired }
        guard try requireWorkspace() == tenant, sessionID == session else { throw CaptureGateError.reloadRequired }
        try gateHints(writing: writing)
        let scope = GateScope(identity: captureIdentity(), accountGeneration: accountCredentialGeneration, token: token, tenant: tenant, session: session)
        gateRequestNonce = UUID(); gateOwnerTicket = ticket; return scope
    }
    private func gateURL(session: String) throws -> URL {
        let sid = try validID(session)
        guard var c = URLComponents(url: origin, resolvingAgainstBaseURL: false), c.user == nil,
              c.password == nil, c.query == nil, c.fragment == nil else { throw CaptureGateError.unavailable }
        c.path = "/v1/sessions/" + sid + "/capture-gate"
        guard let url = c.url, url.scheme == origin.scheme, url.host == origin.host, url.port == origin.port,
              c.user == nil, c.password == nil, c.query == nil, c.fragment == nil else { throw CaptureGateError.unavailable }
        return url
    }
    private func gateRequest(_ scope: GateScope, nonce: UUID, body: Data? = nil) async throws -> CaptureGateDocument {
        if let body { guard body.count <= CaptureGateValidation.maximumBodyBytes else { throw CaptureGateError.invalidRequest } }
        try requireGate(scope, nonce: nonce)
        var request = URLRequest(url: try gateURL(session: scope.session))
        request.httpMethod = body == nil ? "GET" : "POST"; request.httpBody = body
        request.timeoutInterval = 15
        request.cachePolicy = .reloadIgnoringLocalCacheData; request.httpShouldHandleCookies = false
        request.setValue("Bearer " + scope.token, forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")
        if body != nil { request.setValue("application/json", forHTTPHeaderField: "Content-Type") }
        if gateTransport == nil { gateTransport = ephemeralTransport(delegate: redirects) }
        let (stream, response) = try await gateTransport!.bytes(for: request)
        // CURRENT credential authority first, before SID/tenant, operation cancellation, headers or body.
        guard gateCredentialCurrent(scope) else { throw CancellationError() }
        guard let response = response as? HTTPURLResponse else { throw CaptureGateError.unavailable }
        if response.statusCode == 401 { invalidateIdentity(); throw CaptureGateError.loginRequired }
        guard gateResourceCurrent(scope) else { throw CancellationError() }
        if [403, 404, 410].contains(response.statusCode) {
            // Typed denial marker survives our synchronous scope cleanup, and parent rechecks full scope.
            let failure = CaptureGateResourceError(status: response.statusCode)
            if response.statusCode == 403 { invalidateDirectory() }
            else { clearSelectedSession(ifMatching: scope.session) }
            throw failure
        }
        try requireGate(scope, nonce: nonce)
        guard response.statusCode == 200 else {
            if response.statusCode == 409 { throw CaptureGateError.conflict }
            throw CaptureGateError.unavailable
        }
        let length = try CaptureGateValidation.headers(response)
        var bytes = Data()
        for try await byte in stream {
            try requireGate(scope, nonce: nonce)
            guard bytes.count < CaptureGateValidation.maximumBytes else { throw CaptureGateError.unavailable }
            bytes.append(byte)
        }
        try requireGate(scope, nonce: nonce)
        guard length == nil || length == bytes.count else { throw CaptureGateError.unavailable }
        let value = try CaptureGateValidation.decode(bytes, session: scope.session)
        try requireGate(scope, nonce: nonce); return value
    }
    func loadCaptureGate(session: String, tenant: String, ticket: UUID) async throws -> CaptureGateLoad {
        let scope = try beginGate(session: session, tenant: tenant, ticket: ticket, writing: false), nonce = gateRequestNonce
        gateBaseline = nil
        let value = try await gateRequest(scope, nonce: nonce)
        try requireGate(scope, nonce: nonce); try gateHints(writing: false)
        let now = DirectoryValidation.now
        let lifetime = min(CaptureGateValidation.baselineLifetime, max(0, (selectedAccess?.expires_at ?? now + CaptureGateValidation.baselineLifetime) - now))
        guard lifetime > 0 else { throw CaptureGateError.expired }
        let loaded = CaptureGateLoad(document: value, session: session, tenant: tenant, expiresAt: now + lifetime)
        gateBaseline = GateBaseline(loaded: loaded, scope: scope, deadline: clock.now.advanced(by: .milliseconds(Int64(lifetime * 1000))))
        return loaded
    }
    private func loadedGate(_ loaded: CaptureGateLoad, session: String, tenant: String) throws -> GateBaseline {
        // Exact object + scope + deadline BEFORE any nonce change. Old objects cannot consume successors.
        guard let baseline = gateBaseline, baseline.loaded === loaded, !baseline.consumed,
              gateResourceCurrent(baseline.scope), baseline.scope.session == session, baseline.scope.tenant == tenant,
              loaded.session == session, loaded.tenant == tenant, clock.now < baseline.deadline,
              DirectoryValidation.now < loaded.expiresAt else { throw CaptureGateError.reloadRequired }
        return baseline
    }
    func saveCaptureGate(loaded: CaptureGateLoad, session: String, tenant: String, expectedVersion: Int64,
                         paused: Bool, confirmed: Bool, ticket: UUID) async throws -> CaptureGateDocument {
        try Task.checkCancellation()
        let baseline = try loadedGate(loaded, session: session, tenant: tenant)
        let patch = try CaptureGatePatch(loaded: baseline.loaded.document, expected: expectedVersion, paused: paused, confirmed: confirmed)
        let body = try CaptureGateValidation.body(patch) // Actual UTF8 byte bound BEFORE ANY HTTP.
        let scope = try beginGate(session: session, tenant: tenant, ticket: ticket, writing: true), nonce = gateRequestNonce
        gateBaseline?.consumed = true // One shot BEFORE POST, including conflict, cancellation and uncertainty.
        snapshotSerial &+= 1; requiresFreshCapture = true // A cancelled/ambiguous POST may still commit.
        let reply = try await gateRequest(scope, nonce: nonce, body: body)
        try patch.validate(reply, session: session)
        try requireGate(scope, nonce: nonce)
        // A valid receipt is policy, never capture permission. Fence earlier snapshots before next real GET.
        snapshotSerial &+= 1; requiresFreshCapture = true
        return reply
    }
    // Dedicated fixed event read. It never updates selectedAccess, capture freshness or any private card.
    private func revokeCaptionEvents() {
        captionEventNonce = UUID(); captionEventClearance = nil
        captionEventTransport?.invalidateAndCancel(); captionEventTransport = nil
    }
    private func captionEventCredentialCurrent(_ scope: CaptionEventScope) -> Bool {
        accountCredentialGeneration == scope.accountGeneration && bearer == scope.token
    }
    private func captionEventResourceCurrent(_ scope: CaptionEventScope) -> Bool {
        captionEventCredentialCurrent(scope) && isCurrent(scope.identity) && directory.selectedID == scope.tenant && sessionID == scope.session
    }
    private func requireCaptionEvents(_ scope: CaptionEventScope, nonce: UUID) throws {
        guard captionEventResourceCurrent(scope), captionEventNonce == nonce, !Task.isCancelled else { throw CancellationError() }
    }
    private func captionEventURL(session: String, after: String) throws -> URL {
        let sid = try validID(session); _ = try CaptionEventValidation.cursor(after)
        guard var c = URLComponents(url: origin, resolvingAgainstBaseURL: false), c.user == nil,
              c.password == nil, c.query == nil, c.fragment == nil else { throw CaptionEventError.invalidPage }
        c.path = "/v1/sessions/" + sid + "/events"
        c.queryItems = [URLQueryItem(name: "after", value: after), URLQueryItem(name: "limit", value: "100")]
        guard let url = c.url, url.scheme == origin.scheme, url.host == origin.host, url.port == origin.port,
              c.user == nil, c.password == nil, c.fragment == nil else { throw CaptionEventError.invalidPage }
        return url
    }
    private func captionEventDenied(_ status: Int, scope: CaptionEventScope) -> CaptionEventAuthorityError {
        // Invoked only AFTER the credential/resource fences, BEFORE nonce/cancellation/body checks.
        if status == 401 { invalidateIdentity() }
        else if status == 403 { invalidateDirectory() }
        else { clearSelectedSession(ifMatching: scope.session) }
        let proof = UUID()
        captionEventClearance = CaptionEventClearance(proof: proof, status: status,
            capturedAccount: scope.accountGeneration, clearedAccount: accountCredentialGeneration,
            capturedIdentity: scope.identity.generation, clearedIdentity: identityGeneration,
            tenant: scope.tenant, session: scope.session)
        return CaptionEventAuthorityError(status: status, proof: proof)
    }
    func consumeCaptionEventAuthority(_ failure: CaptionEventAuthorityError) -> Int? {
        guard let proof = captionEventClearance, proof.proof == failure.proof, proof.status == failure.status,
              proof.clearedAccount == accountCredentialGeneration, proof.clearedIdentity == identityGeneration else { return nil }
        if proof.status == 401 {
            guard bearer == nil, proof.clearedAccount == proof.capturedAccount &+ 1 else { return nil }
        } else {
            guard proof.capturedAccount == accountCredentialGeneration, sessionID == nil,
                  proof.clearedIdentity == proof.capturedIdentity &+ 1 else { return nil }
        }
        captionEventClearance = nil; return proof.status
    }
    func readCaptionEvents(after: String) async throws -> CaptionEventSummary {
        try Task.checkCancellation(); _ = try CaptionEventValidation.cursor(after)
        let tenant = try requireWorkspace()
        guard let session = sessionID, let token = bearer else { throw APIError.loginRequired }
        let scope = CaptionEventScope(identity: captureIdentity(), accountGeneration: accountCredentialGeneration,
                                      token: token, tenant: tenant, session: session)
        captionEventNonce = UUID(); let nonce = captionEventNonce
        var request = URLRequest(url: try captionEventURL(session: session, after: after))
        request.httpMethod = "GET"; request.timeoutInterval = 15
        request.cachePolicy = .reloadIgnoringLocalCacheData; request.httpShouldHandleCookies = false
        request.setValue("Bearer " + scope.token, forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")
        try requireCaptionEvents(scope, nonce: nonce)
        if captionEventTransport == nil { captionEventTransport = ephemeralTransport(delegate: redirects) }
        let (stream, response) = try await captionEventTransport!.bytes(for: request)
        // Current ACCOUNT credential FIRST: Stop/SID changes cannot suppress a known current 401.
        guard captionEventCredentialCurrent(scope) else { throw CancellationError() }
        guard let response = response as? HTTPURLResponse else { throw CaptionEventError.invalidPage }
        if response.statusCode == 401 { throw captionEventDenied(401, scope: scope) }
        guard captionEventResourceCurrent(scope) else { throw CancellationError() }
        if [403, 404, 410].contains(response.statusCode) { throw captionEventDenied(response.statusCode, scope: scope) }
        try requireCaptionEvents(scope, nonce: nonce)
        guard response.statusCode == 200 else { throw CaptionEventError.invalidPage }
        let length = try CaptionEventValidation.headers(response)
        var bytes = Data()
        for try await byte in stream {
            try requireCaptionEvents(scope, nonce: nonce)
            guard bytes.count < CaptionEventValidation.maximumBytes else { throw CaptionEventError.invalidPage }
            bytes.append(byte)
        }
        guard captionEventResourceCurrent(scope) else { throw CancellationError() }
        guard length == nil || length == bytes.count else { throw CaptionEventError.invalidPage }
        let summary: CaptionEventSummary
        do { summary = try CaptionEventValidation.decode(bytes, session: session, tenant: tenant, after: after) }
        catch CaptionEventError.forbidden {
            // A fully validated same-scope embedded snapshot can deny, but can never grant capture access.
            guard captionEventResourceCurrent(scope) else { throw CancellationError() }
            throw captionEventDenied(403, scope: scope)
        } catch { throw CaptionEventError.invalidPage }
        try requireCaptionEvents(scope, nonce: nonce); return summary
    }
    // Dedicated account paths do not consult a workspace, selected session, content or owner snapshot.
    private enum LoginInventoryRoute {
        case list(String?), revoke
        var mutation: Bool { if case .revoke = self { return true }; return false }
    }
    private enum LoginInventoryResponse: Sendable { case page(LoginInventoryPage), revoked(LoginInventoryRevocation) }
    private func revokeLoginInventory() {
        loginInventoryNonce = UUID(); loginInventoryOwnerTicket = nil; loginInventoryBaseline = nil
    }
    func invalidateLoginInventory(ticket: UUID) {
        // A late cancellation acknowledgment cannot erase a newer loaded baseline.
        guard loginInventoryOwnerTicket == ticket else { return }; revokeLoginInventory()
    }
    private func loginCredentialCurrent(_ scope: LoginAccountScope) -> Bool {
        accountCredentialGeneration == scope.generation && bearer == scope.token
    }
    private func requireLoginInventory(_ scope: LoginAccountScope, nonce: UUID) throws {
        guard loginCredentialCurrent(scope), loginInventoryNonce == nonce, !Task.isCancelled else { throw CancellationError() }
    }
    private func beginLoginInventory(ticket: UUID) throws -> LoginAccountScope {
        // A cancelled, delayed UI Task cannot allocate a nonce after its replacement.
        try Task.checkCancellation()
        guard let token = bearer else { throw APIError.loginRequired }
        let scope = LoginAccountScope(generation: accountCredentialGeneration, token: token)
        loginInventoryNonce = UUID(); loginInventoryOwnerTicket = ticket
        return scope
    }
    private func loginInventoryURL(_ route: LoginInventoryRoute) throws -> URL {
        guard var c = URLComponents(url: origin, resolvingAgainstBaseURL: false), c.user == nil,
              c.password == nil, c.query == nil, c.fragment == nil else { throw APIError.invalidOrigin }
        c.path = "/v1/auth/logins"
        switch route {
        case let .list(after):
            c.queryItems = [URLQueryItem(name: "limit", value: "50")]
            if let after { try LoginInventoryValidation.identifier(after); c.queryItems?.append(URLQueryItem(name: "after", value: after)) }
        case .revoke: c.path += "/revoke"
        }
        guard let url = c.url, url.scheme == origin.scheme, url.host == origin.host, url.port == origin.port,
              c.user == nil, c.password == nil, c.fragment == nil else { throw APIError.invalidOrigin }
        return url
    }
    private func loginInventoryRequest(_ route: LoginInventoryRoute, scope: LoginAccountScope, nonce: UUID,
                                       body: Data? = nil, loadedRow: LoginInventoryRow? = nil) async throws -> LoginInventoryResponse {
        if let body { guard route.mutation, body.count <= LoginInventoryValidation.maximumBodyBytes else { throw LoginInventoryError.tooLarge } }
        try requireLoginInventory(scope, nonce: nonce)
        var request = URLRequest(url: try loginInventoryURL(route))
        request.httpMethod = route.mutation ? "POST" : "GET"; request.httpBody = body
        request.cachePolicy = .reloadIgnoringLocalCacheData; request.httpShouldHandleCookies = false
        request.setValue("Bearer " + scope.token, forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")
        if route.mutation { request.setValue("application/json", forHTTPHeaderField: "Content-Type") }
        try requireLoginInventory(scope, nonce: nonce)
        if loginInventoryTransport == nil { loginInventoryTransport = ephemeralTransport(delegate: redirects) }
        let (stream, response) = try await loginInventoryTransport!.bytes(for: request)
        // Old account FIRST; a current 401 is authority before cancel, nonce, headers and body.
        guard loginCredentialCurrent(scope) else { throw CancellationError() }
        guard let response = response as? HTTPURLResponse else { throw LoginInventoryError.invalidResponse }
        if response.statusCode == 401 { invalidateIdentity(); throw APIError.loginRequired }
        if response.statusCode != 200 {
            try requireLoginInventory(scope, nonce: nonce)
            // Fixed status-only mapping: never parse/log an error payload or route 403 to resourceFailure.
            switch response.statusCode {
            case 403: throw LoginInventoryError.wrongPassword
            case 404: throw LoginInventoryError.notFound
            case 409: throw LoginInventoryError.conflict
            default: throw LoginInventoryError.unavailable
            }
        }
        // A POST producer deliberately finishes its bounded 200 receipt even if the UI cancels.
        if !route.mutation { try requireLoginInventory(scope, nonce: nonce) }
        let length = try LoginInventoryValidation.headers(response)
        var bytes = Data()
        for try await byte in stream {
            guard loginCredentialCurrent(scope) else { throw CancellationError() }
            if !route.mutation { try requireLoginInventory(scope, nonce: nonce) }
            guard bytes.count < LoginInventoryValidation.maximumBytes else { throw LoginInventoryError.tooLarge }
            bytes.append(byte)
        }
        guard loginCredentialCurrent(scope) else { throw CancellationError() }
        guard length == nil || length == bytes.count else { throw LoginInventoryError.invalidResponse }
        try LoginInventoryJSON.validate(bytes)
        switch route {
        case let .list(after):
            let value = try JSONDecoder().decode(LoginInventoryPage.self, from: bytes)
            try value.validate(after: after); try requireLoginInventory(scope, nonce: nonce)
            return .page(value)
        case .revoke:
            guard let loadedRow else { throw LoginInventoryError.invalidResponse }
            let value = try JSONDecoder().decode(LoginInventoryRevocation.self, from: bytes)
            try value.validate(loadedRow: loadedRow) // Actual actor-owned row; never a UI is_current hint.
            guard loginCredentialCurrent(scope) else { throw CancellationError() }
            if value.requiresLogin {
                invalidateIdentity() // BEFORE ordinary cancellation/nonce; still return the verified receipt.
                return .revoked(value)
            }
            try requireLoginInventory(scope, nonce: nonce)
            return .revoked(value)
        }
    }
    func loadLoginInventory(ticket: UUID) async throws -> LoginInventoryLoad {
        let scope = try beginLoginInventory(ticket: ticket), nonce = loginInventoryNonce
        loginInventoryBaseline = nil
        let response = try await loginInventoryRequest(.list(nil), scope: scope, nonce: nonce)
        guard case let .page(page) = response else { throw LoginInventoryError.invalidResponse }
        try requireLoginInventory(scope, nonce: nonce)
        let token = UUID(); loginInventoryBaseline = LoginBaseline(token: token, scope: scope, page: page)
        return LoginInventoryLoad(token: token, page: page)
    }
    func nextLoginInventory(loadToken: UUID, ticket: UUID) async throws -> LoginInventoryLoad {
        try Task.checkCancellation()
        guard let baseline = loginInventoryBaseline, baseline.token == loadToken, !baseline.requiresRefresh,
              loginCredentialCurrent(baseline.scope), let after = baseline.page.nextAfter else { throw LoginInventoryError.reloadRequired }
        let scope = try beginLoginInventory(ticket: ticket), nonce = loginInventoryNonce
        loginInventoryBaseline = nil
        let response = try await loginInventoryRequest(.list(after), scope: scope, nonce: nonce)
        guard case let .page(page) = response else { throw LoginInventoryError.invalidResponse }
        try requireLoginInventory(scope, nonce: nonce)
        let token = UUID(); loginInventoryBaseline = LoginBaseline(token: token, scope: scope, page: page)
        return LoginInventoryLoad(token: token, page: page) // One page replaces, never append/history.
    }
    func revokeLoadedLogin(loadToken: UUID, loginID: String, encodedBody: Data, ticket: UUID) async throws -> LoginInventoryRevocation {
        try Task.checkCancellation()
        // Wrong/old token or unloaded ID is rejected BEFORE allocating a nonce or consuming a new baseline.
        guard let baseline = loginInventoryBaseline, baseline.token == loadToken, !baseline.requiresRefresh,
              loginCredentialCurrent(baseline.scope), let loadedRow = baseline.page.logins.first(where: { $0.loginID == loginID }) else { throw LoginInventoryError.reloadRequired }
        try LoginInventoryValidation.validateBody(encodedBody, loginID: loadedRow.loginID)
        let scope = try beginLoginInventory(ticket: ticket), nonce = loginInventoryNonce
        loginInventoryBaseline?.requiresRefresh = true // Consume on dispatch, including wrong password/uncertainty.
        // Unstructured producer is not cancelled by a render-only UI Task. Body lives only for this send.
        let producer = Task<LoginInventoryResponse, Error>(operation: { try await self.loginInventoryRequest(.revoke, scope: scope, nonce: nonce, body: encodedBody, loadedRow: loadedRow) })
        let response = try await producer.value
        guard case let .revoked(value) = response else { throw LoginInventoryError.invalidResponse }
        return value // Self-success already cleared the actor and must not be masked by its changed nonce.
    }
    func currentSessionID() -> String? { sessionID }
    private func invalidateIdentity() { revokeCaptionEvents(); revokeGate(); revokeExport(); revokeContent(); revokeManagement(); revokeLoginInventory(); accountCredentialGeneration &+= 1; gateTransport?.invalidateAndCancel(); gateTransport = nil; loginInventoryTransport?.invalidateAndCancel(); loginInventoryTransport = nil; identityGeneration &+= 1; bearer = nil; sessionID = nil; selectedAccess = nil; directory = .uncertain; pendingSession = nil; pendingTrack = nil; transport?.invalidateAndCancel(); transport = nil }
    func logout() { invalidateIdentity() }
}
