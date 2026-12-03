import Foundation

// This app owns its adapter. No credentials enter URLs, UserDefaults, files, or logs.
enum NativeSource: String, CaseIterable, Identifiable {
    case mic, system
    var id: String { rawValue }
    var title: String { self == .mic ? "Microphone" : "System audio" }
}

enum NativeFailure: LocalizedError {
    case invalidOrigin, invalidResponse, loginRequired, rejected(Int, String), protocolViolation(String), interrupted(String)
    var errorDescription: String? {
        switch self {
        case .invalidOrigin: return "Use an HTTPS origin (HTTP is allowed only on loopback), without path, credentials, query, or fragment."
        case .invalidResponse: return "The API returned an invalid response. No capture was authorized."
        case .loginRequired: return "Sign in again; the in-memory bearer is missing or expired."
        case let .rejected(status, code): return "API rejected the request (\(status), \(code))."
        case let .protocolViolation(reason): return "Audio protocol rejected: \(reason)."
        case let .interrupted(reason): return reason
        }
    }
}

final class NoRedirectDelegate: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil) // Never forward bearer or stream authentication to a redirect.
    }
}

struct NativeOrigin {
    let url: URL
    init(_ text: String) throws {
        guard let c = URLComponents(string: text), let u = c.url, let host = c.host, !host.isEmpty,
              c.user == nil, c.password == nil, c.query == nil, c.fragment == nil,
              c.path.isEmpty || c.path == "/",
              c.scheme == "https" || (c.scheme == "http" && ["127.0.0.1", "localhost", "::1", "[::1]"].contains(host)) else { throw NativeFailure.invalidOrigin }
        url = u
    }
    func streamURL(path: String) throws -> URL {
        // The API contract gives a relative path, not an arbitrary authenticated destination.
        guard path == "/v1/streams", var c = URLComponents(url: url, resolvingAgainstBaseURL: false) else { throw NativeFailure.invalidResponse }
        c.scheme = c.scheme == "https" ? "wss" : "ws"; c.path = path
        guard let result = c.url else { throw NativeFailure.invalidOrigin }; return result
    }
}

struct TrackDescriptor: Decodable {
    let id: String
    let epoch: UInt32
    let sampleRate: Int
    enum CodingKeys: String, CodingKey { case id, epoch; case sampleRate = "sample_rate" }
}
struct TrackGrant: Decodable {
    let track: TrackDescriptor
    let token: String
    let expiresIn: Int
    let wsPath: String
    enum CodingKeys: String, CodingKey { case track; case token = "stream_token"; case expiresIn = "expires_in"; case wsPath = "ws_url" }
}
struct TrackRenewal: Decodable {
    let token: String
    let expiresIn: Int
    let trackID: String
    enum CodingKeys: String, CodingKey { case token = "stream_token"; case expiresIn = "expires_in"; case trackID = "track_id" }
}
struct ProviderCapabilities: Decodable {
    let ready: Bool
    let status: String?
    enum CodingKeys: String, CodingKey { case ready = "provider_ready", status }
}
struct CaptionSegment: Decodable, Identifiable {
    let id: String
    let trackID: String
    let sourceText: String?
    let translatedText: String?
    let translationState: String?
    let startMS: Int
    let endMS: Int
    let revision: Int
    let sourceRevision: Int
    let sessionID: String?
    let modelProfileVersion: String?
    enum CodingKeys: String, CodingKey {
        case id, revision, type
        case segmentID = "segment_id", sessionID = "session_id", isFinal = "is_final", sourceRevision = "source_revision", modelProfileVersion = "model_profile_version"
        case trackID = "track_id", sourceText = "source_text", translatedText = "translated_text", translationState = "translation_state", startMS = "start_ms", endMS = "end_ms"
    }
    // Keep old source-level construction available; decoded values always take the validating path.
    init(id: String, trackID: String, sourceText: String?, translatedText: String?, translationState: String?, startMS: Int, endMS: Int, revision: Int, sourceRevision: Int? = nil, sessionID: String? = nil, modelProfileVersion: String? = nil) {
        self.id = id; self.trackID = trackID; self.sourceText = sourceText; self.translatedText = translatedText; self.translationState = translationState
        self.startMS = startMS; self.endMS = endMS; self.revision = revision; self.sourceRevision = sourceRevision ?? revision; self.sessionID = sessionID; self.modelProfileVersion = modelProfileVersion
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let segmentID = try c.contains(.segmentID) ? c.decode(String.self, forKey: .segmentID) : c.decode(String.self, forKey: .id)
        if c.contains(.id), try c.decode(String.self, forKey: .id) != segmentID { throw NativeFailure.invalidResponse }
        guard try c.decode(Bool.self, forKey: .isFinal) == true else { throw NativeFailure.invalidResponse }
        if c.contains(.type), try c.decode(String.self, forKey: .type) != "asr.final" { throw NativeFailure.invalidResponse }
        let revision = try c.decode(Int.self, forKey: .revision)
        self.init(id: segmentID, trackID: try c.decode(String.self, forKey: .trackID), sourceText: try c.decode(String.self, forKey: .sourceText), translatedText: try c.decodeIfPresent(String.self, forKey: .translatedText), translationState: try c.decodeIfPresent(String.self, forKey: .translationState), startMS: try c.decode(Int.self, forKey: .startMS), endMS: try c.decode(Int.self, forKey: .endMS), revision: revision, sourceRevision: try c.decode(Int.self, forKey: .sourceRevision), sessionID: try c.contains(.sessionID) ? c.decode(String.self, forKey: .sessionID) : nil, modelProfileVersion: try c.contains(.modelProfileVersion) ? c.decode(String.self, forKey: .modelProfileVersion) : nil)
        try validate()
    }
    func validate() throws {
        try CaptionValidation.identifier(id); try CaptionValidation.identifier(trackID)
        if let sessionID { try CaptionValidation.identifier(sessionID) }
        if let modelProfileVersion { try CaptionValidation.identifier(modelProfileVersion) }
        try CaptionValidation.integer(revision, minimum: 1); try CaptionValidation.integer(sourceRevision, minimum: 1)
        try CaptionValidation.integer(startMS); try CaptionValidation.integer(endMS)
        guard endMS >= startMS, sourceRevision <= revision, let sourceText else { throw NativeFailure.invalidResponse }
        try CaptionValidation.text(sourceText, maximum: 2000, nonblank: true)
        if let translatedText { try CaptionValidation.text(translatedText, maximum: 4000) }
        if let translationState { try CaptionValidation.identifier(translationState) }
    }
}
struct SnapshotTrack: Decodable, Identifiable {
    let id: String
    let sourceType: String
    let state: String
    enum CodingKeys: String, CodingKey { case id, state; case sourceType = "source_type" }
}
struct NativeSnapshot: Decodable {
    let id: String
    let title: String
    let version: Int
    let state: String
    let completed: Bool
    let tenantID: String?
    let permissions: SessionPermissions?
    let expiresAt: Double?
    let capturePaused: Bool
    var expiryKnown = false // Legacy snapshots remain readable; export requires an explicit server retention field.
    var expired: Bool { state == "expired" || (expiresAt.map { $0 <= Date().timeIntervalSince1970 } ?? false) }
    // Durable history only. Partial source never enters this collection.
    let segments: [CaptionSegment]
    let tracks: [SnapshotTrack]
    let capabilities: ProviderCapabilities
    private(set) var projection: CaptionProjection
    var partialSegments: [PartialCaptionSegment] { projection.partialSegments }
    var translationDrafts: [TranslationDraft] { projection.drafts }
    var captionRows: [CaptionRow] { projection.rows }
    enum CodingKeys: String, CodingKey {
        case id, title, version, state, completed, segments, tracks, capabilities, permissions
        case tenantID = "tenant_id", expiresAt = "expires_at"
        case partialSegments = "partial_segments"
        case translationDrafts = "translation_drafts"
        case capturePaused = "capture_paused"
    }
    init(id: String, title: String, version: Int, state: String, completed: Bool, segments: [CaptionSegment], tracks: [SnapshotTrack], capabilities: ProviderCapabilities, partialSegments: [PartialCaptionSegment] = [], tenantID: String? = nil, permissions: SessionPermissions? = nil, expiresAt: Double? = nil, capturePaused: Bool = false, translationDrafts: [TranslationDraft] = []) throws {
        try CaptionValidation.identifier(id); try CaptionValidation.identifier(state); try CaptionValidation.integer(version)
        try DirectoryValidation.text(title, maximum: 160); try DirectoryValidation.version(version)
        if let tenantID { try DirectoryValidation.identifier(tenantID) }
        if let permissions, !permissions.read { throw NativeFailure.invalidResponse }
        if let expiresAt, !expiresAt.isFinite || expiresAt < 0 || expiresAt > Double(DirectoryValidation.safeIntegerMax) { throw NativeFailure.invalidResponse }
        let projection = try CaptionProjection(sessionID: id, segments: segments, partialSegments: partialSegments, tracks: tracks, translationDrafts: translationDrafts)
        self.id = id; self.title = title; self.version = version; self.state = state; self.completed = completed
        self.tenantID = tenantID; self.permissions = permissions; self.expiresAt = expiresAt; self.capturePaused = capturePaused
        self.segments = segments; self.tracks = tracks; self.capabilities = capabilities; self.projection = projection
        // Validate all rows first; ended status suppresses only the independent candidate output.
        if completed || !["idle", "live"].contains(state) { self.projection = projection.removingDrafts() }
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let segments = try CaptionValidation.array(CaptionSegment.self, from: c, key: .segments, maximum: CaptionProjection.maximumDurable)
        let tracks = try CaptionValidation.array(SnapshotTrack.self, from: c, key: .tracks, maximum: 100)
        // Missing is the legacy empty projection; explicit null or non-array is malformed.
        let partials = try c.contains(.partialSegments) ? CaptionValidation.array(PartialCaptionSegment.self, from: c, key: .partialSegments, maximum: CaptionProjection.maximumPartials) : []
        let drafts = try c.contains(.translationDrafts) ? CaptionValidation.array(TranslationDraft.self, from: c, key: .translationDrafts, maximum: CaptionProjection.maximumDrafts) : []
        try self.init(id: c.decode(String.self, forKey: .id), title: c.decode(String.self, forKey: .title), version: c.decode(Int.self, forKey: .version), state: c.decode(String.self, forKey: .state), completed: c.decode(Bool.self, forKey: .completed), segments: segments, tracks: tracks, capabilities: c.decode(ProviderCapabilities.self, forKey: .capabilities), partialSegments: partials, tenantID: DirectoryValidation.tenant(from: c, key: .tenantID), permissions: c.contains(.permissions) ? c.decode(SessionPermissions.self, forKey: .permissions) : nil, expiresAt: DirectoryValidation.expiry(from: c, key: .expiresAt), capturePaused: c.contains(.capturePaused) ? c.decode(Bool.self, forKey: .capturePaused) : false, translationDrafts: drafts)
        expiryKnown = c.contains(.expiresAt)
    }
    func validateScope(selected: String) throws { try DirectoryValidation.scope(tenantID, selected: selected) }
    func removingPartials() -> NativeSnapshot {
        var copy = self
        copy.projection = projection.removingPartials()
        return copy
    }
}

@MainActor final class NativeAPI {
    let origin: NativeOrigin
    private let redirects = NoRedirectDelegate()
    private var bearer: String?
    private var bearerExpires = Date.distantPast
    private var generation = UUID()
    private var disposed = false
    private struct PendingCreation {
        let key = UUID().uuidString
        let replayDeadline = ContinuousClock().now.advanced(by: .seconds(24 * 60 * 60))
        let tag: [String]
        let body: [String: Any]
        func checkReplayWindow() throws {
            // An expired ambiguous operation must not silently create a second resource.
            guard ContinuousClock().now < replayDeadline else {
                throw NativeFailure.interrupted("Creation recovery window expired; sign in again to begin a new operation explicitly.")
            }
        }
    }
    private var pendingSession: PendingCreation?
    // NativeSource has only mic/system: at most one pending operation per source (two total).
    private var pendingTracks: [NativeSource: PendingCreation] = [:]
    private(set) var sessionID: String?
    private(set) var directory: WorkspaceDirectoryState = .uncertain
    var workspaceKnown: Bool { directory.known }
    var selectedWorkspaceID: String? { directory.selectedID }
    // Only selected-session authorization is retained; list responses never cache transcripts.
    private struct SelectedAccess {
        let permissions: SessionPermissions?
        let completed: Bool
        let expiresAt: Double?
        let state: String
        let capturePaused: Bool
        var expired: Bool { state == "expired" || (expiresAt.map { $0 <= Date().timeIntervalSince1970 } ?? false) }
    }
    private var selectedAccess: SelectedAccess?
    private var gateAccess: (readControl: Bool, mutationAllowed: Bool, expiresAt: Double?, observedAt: Date)?
    private(set) var captureGateNeedsFreshSnapshot = false
    private var exportReceipt: TranscriptExportReceipt?
    private var exportRequestSerial = UUID()
    private var exportCopyAuthorization: (receiptID: UUID, snapshotVersion: Int)?
    private struct CaptureAPIScope {
        let generation: UUID
        let bearer: String
        let sessionID: String
        let tenantID: String
    }
    private var contentRequestNonce = UUID()
    func invalidateContentRequests() { contentRequestNonce = UUID() }
    func clearExportReceipt() { exportReceipt = nil; exportCopyAuthorization = nil; exportRequestSerial = UUID() } // Best effort release; no zero-memory guarantee.
    private lazy var transport: URLSession = {
        let c = URLSessionConfiguration.ephemeral
        c.httpShouldSetCookies = false; c.httpCookieStorage = nil; c.urlCache = nil
        c.timeoutIntervalForRequest = 15; c.timeoutIntervalForResource = 20
        return URLSession(configuration: c, delegate: redirects, delegateQueue: nil)
    }()
    init(origin: String) throws { self.origin = try NativeOrigin(origin) }

    private func creationPath(_ path: String) -> Bool {
        if path == "v1/sessions" { return true }
        let parts = path.split(separator: "/", omittingEmptySubsequences: false)
        return parts.count == 4 && parts[0] == "v1" && parts[1] == "sessions" &&
            (try? identifier(String(parts[2]))) != nil && parts[3] == "tracks"
    }
    private func makeRequest(_ path: String, body: [String: Any]?, authenticated: Bool, idempotencyKey: String? = nil) throws -> URLRequest {
        guard !disposed else { throw CancellationError() }
        guard path.hasPrefix("v1/"), !path.contains("?"), !path.contains("#"), !path.contains("\\"),
              !path.split(separator: "/", omittingEmptySubsequences: false).contains(where: { $0.isEmpty || $0 == "." || $0 == ".." }) else { throw NativeFailure.invalidResponse }
        var request = URLRequest(url: origin.url.appendingPathComponent(path))
        request.httpMethod = body == nil ? "GET" : "POST"
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let idempotencyKey {
            guard request.httpMethod == "POST", authenticated, creationPath(path),
                  (16...128).contains(idempotencyKey.utf8.count), idempotencyKey.unicodeScalars.allSatisfy({ scalar in
                      (65...90).contains(scalar.value) || (97...122).contains(scalar.value) ||
                      (48...57).contains(scalar.value) || scalar.value == 95 || scalar.value == 45
                  }) else { throw NativeFailure.protocolViolation("Invalid creation idempotency header.") }
            request.setValue(idempotencyKey, forHTTPHeaderField: "Idempotency-Key")
        }
        if authenticated {
            guard let token = bearer, Date() < bearerExpires else { throw NativeFailure.loginRequired }
            request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        }
        // Sorted fields make explicit retries byte-stable as well as semantically identical.
        if let body { request.setValue("application/json", forHTTPHeaderField: "Content-Type"); request.httpBody = try JSONSerialization.data(withJSONObject: body, options: [.sortedKeys]) }
        return request
    }
    // One HTTP attempt only; failures keep creation keys except a current authenticated 401.
    private func request<T: Decodable>(_ path: String, body: [String: Any]? = nil, authenticated: Bool = true, idempotencyKey: String? = nil) async throws -> T {
        let ticket = generation; let capturedBearer = bearer
        let request = try makeRequest(path, body: body, authenticated: authenticated, idempotencyKey: idempotencyKey)
        let (data, response) = try await transport.data(for: request)
        guard ticket == generation, !disposed, capturedBearer == bearer else { throw CancellationError() }
        guard let response = response as? HTTPURLResponse else { throw NativeFailure.invalidResponse }
        if authenticated && response.statusCode == 401 && capturedBearer == bearer {
            // Reset only this identity; keep the lazy URLSession usable for an explicit later login.
            resetCredentials()
            throw NativeFailure.loginRequired
        }
        guard data.count <= 8 * 1024 * 1024 else { throw NativeFailure.invalidResponse }
        guard (200...299).contains(response.statusCode) else {
            // Show only a bounded machine code, never arbitrary server text/URLs/secrets.
            let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
            let raw = (object?["error"] as? [String: Any])?["code"] as? String ?? "request_rejected"
            let code = raw.range(of: "^[A-Za-z0-9_]{1,64}$", options: .regularExpression) != nil ? raw : "request_rejected"
            throw NativeFailure.rejected(response.statusCode, code)
        }
        do { return try JSONDecoder().decode(T.self, from: data) } catch { throw NativeFailure.invalidResponse }
    }
    private func identifier(_ id: String) throws -> String {
        guard id.range(of: "^[A-Za-z0-9_-]{1,128}$", options: .regularExpression) != nil else { throw NativeFailure.invalidResponse }; return id
    }
    // Synchronous epoch cut-off is public so UI clears scope before its first Task/await.
    func clearSelectedSession() {
        invalidateEventReads()
        invalidateCaptureGateRequests(); gateScopeGeneration = UUID(); gateAccess = nil; captureGateNeedsFreshSnapshot = true
        invalidateManagementRequests(); invalidateContentRequests(); clearExportReceipt()
        generation = UUID(); sessionID = nil; selectedAccess = nil
        pendingSession = nil; pendingTracks.removeAll()
    }
    func invalidateDirectory() {
        clearSelectedSession(); directory = .uncertain
    }
    private func requireWorkspace() throws -> String {
        guard !disposed, let selected = selectedWorkspaceID, workspaceKnown else {
            throw NativeFailure.interrupted("Workspace scope is uncertain. Refresh workspaces explicitly before listing, creating, or capturing.")
        }
        return selected
    }
    private func remember(_ value: NativeSnapshot, tenant: String) throws {
        try value.validateScope(selected: tenant)
        selectedAccess = SelectedAccess(permissions: value.permissions, completed: value.completed, expiresAt: value.expiresAt, state: value.state, capturePaused: value.capturePaused)
        gateAccess = (CaptureGateValidation.readControl(value, tenantID: tenant, sessionID: value.id), CaptureGateValidation.mutationAllowed(value), value.expiresAt, Date())
        captureGateNeedsFreshSnapshot = false // Only remember after a real authorized session GET/create receipt.
    }
    private func scopedRequest<T: Decodable>(_ path: String, body: [String: Any]? = nil, idempotencyKey: String? = nil) async throws -> T {
        let ticket = generation
        do { return try await request(path, body: body, idempotencyKey: idempotencyKey) }
        catch {
            if ticket == generation, let failure = error as? NativeFailure {
                switch failure {
                case .rejected(403, _): invalidateDirectory()
                case .rejected(404, _), .rejected(410, _): clearSelectedSession()
                default: break
                }
            }
            throw error
        }
    }
    func workspaces() async throws -> WorkspaceList {
        invalidateDirectory()
        let ticket = generation
        let value: WorkspaceList = try await request("v1/workspaces")
        guard ticket == generation, !disposed else { throw CancellationError() }
        directory = .ready(value) // Server active wins, even when a requested switch lost a race.
        return value
    }
    func selectWorkspace(id: String) async throws -> WorkspaceList {
        struct Selected: Decodable {} // Acknowledge only; never retain auth-result fields.
        let requested = try identifier(id)
        invalidateDirectory() // Drops SID, pending keys and known scope BEFORE the POST await.
        let ticket = generation
        do {
            let _: Selected = try await request("v1/workspaces/" + requested + "/select", body: [:])
        } catch {
            guard ticket == generation, !disposed else { throw error }
            // Ambiguous timeout/transport/HTTP failure is NOT a retry. GET is the only reconciliation.
        }
        guard ticket == generation, !disposed else { throw CancellationError() }
        return try await workspaces()
    }
    func sessions() async throws -> SessionSummaryList {
        let tenant = try requireWorkspace(), ticket = generation
        let value: SessionSummaryList = try await scopedRequest("v1/sessions")
        guard ticket == generation, selectedWorkspaceID == tenant, workspaceKnown else { throw CancellationError() }
        try value.validateScope(selected: tenant)
        return value // No automatic selection, snapshot fetch, or capture from list completion.
    }
    func selectSession(id: String) async throws -> NativeSnapshot {
        let requested = try identifier(id), tenant = try requireWorkspace()
        clearSelectedSession()
        let ticket = generation
        let value: NativeSnapshot = try await scopedRequest("v1/sessions/" + requested)
        guard ticket == generation, selectedWorkspaceID == tenant, workspaceKnown else { throw CancellationError() }
        guard value.id == requested else { throw NativeFailure.invalidResponse }
        try remember(value, tenant: tenant)
        sessionID = requested
        return value
    }
    func login(email: String, password: String) async throws {
        struct Login: Decodable {
            let token: String; let ttl: Int
            enum CodingKeys: String, CodingKey { case token = "access_token", ttl = "expires_in" }
        }
        guard !disposed else { throw CancellationError() }
        resetCredentials()
        let ticket = generation
        let value: Login = try await request("v1/auth/client-login", body: ["email": email, "password": password], authenticated: false)
        guard ticket == generation, !disposed else { throw CancellationError() }
        guard !value.token.isEmpty, value.token.utf8.count <= 1024, value.ttl > 0 else { throw NativeFailure.invalidResponse }
        bearer = value.token; bearerExpires = Date().addingTimeInterval(Double(value.ttl))
    }
    func createSession(title: String) async throws -> NativeSnapshot {
        struct Created: Decodable { let session: NativeSnapshot }
        guard !disposed, bearer != nil, Date() < bearerExpires else { throw NativeFailure.loginRequired }
        let tenant = try requireWorkspace()
        let effectiveTitle = String(title.prefix(160))
        try DirectoryValidation.text(title, maximum: 160)
        let tag = [effectiveTitle, "conversation", "yue-zh-CN"]
        if pendingSession?.tag != tag {
            generation = UUID(); sessionID = nil; pendingTracks.removeAll()
            selectedAccess = nil
            pendingSession = PendingCreation(tag: tag, body: ["title": effectiveTitle, "scenario": "conversation", "language_pair": "yue-zh-CN"])
        }
        guard let operation = pendingSession else { throw NativeFailure.invalidResponse }
        try operation.checkReplayWindow()
        let ticket = generation
        let value: Created = try await request("v1/sessions", body: operation.body, idempotencyKey: operation.key)
        guard ticket == generation, !disposed, pendingSession?.key == operation.key else { throw CancellationError() }
        try remember(value.session, tenant: tenant)
        sessionID = try identifier(value.session.id)
        pendingSession = nil; pendingTracks.removeAll()
        return value.session
    }
    func snapshot() async throws -> NativeSnapshot {
        guard let id = sessionID else { throw NativeFailure.loginRequired }
        let tenant = try requireWorkspace(), ticket = generation
        let value: NativeSnapshot = try await scopedRequest("v1/sessions/" + identifier(id))
        guard ticket == generation, sessionID == id, selectedWorkspaceID == tenant else { throw CancellationError() }
        guard value.id == id else { throw NativeFailure.invalidResponse }
        try remember(value, tenant: tenant); return value
    }
    // Dedicated read-only event change transport. Generic makeRequest/request remain query-free and unchanged.
    var snapshotCredentialIdentity: UUID { loginCredentialGeneration }
    private var clearedSnapshotCredentialIdentity: UUID?
    func recognizesSnapshotCredential(_ identity: UUID, allowingCleared: Bool = false) -> Bool {
        !disposed && (identity == loginCredentialGeneration || (allowingCleared && bearer == nil && identity == clearedSnapshotCredentialIdentity))
    }
    private struct EventReadScope {
        let credentialIdentity: UUID
        let generation: UUID
        let bearer: String
        let tenantID: String
        let sessionID: String
    }
    private var eventReadNonce = UUID()
    func invalidateEventReads() { eventReadNonce = UUID() }
    private func captureEventReadScope() throws -> EventReadScope {
        guard !disposed else { throw CancellationError() }
        guard let token = bearer, Date() < bearerExpires else {
            throw CaptionEventReadFailure(authority: .loginRequired, credentialIdentity: loginCredentialGeneration)
        }
        let tenant = try requireWorkspace()
        guard let sid = sessionID else { throw CancellationError() }
        try DirectoryValidation.identifier(sid); try DirectoryValidation.identifier(tenant)
        return EventReadScope(credentialIdentity: loginCredentialGeneration, generation: generation, bearer: token, tenantID: tenant, sessionID: sid)
    }
    private func checkEventCredentialIdentity(_ scope: EventReadScope) throws {
        guard !disposed, scope.credentialIdentity == loginCredentialGeneration, scope.bearer == bearer else { throw CancellationError() }
    }
    private func checkEventResourceIdentity(_ scope: EventReadScope) throws {
        try checkEventCredentialIdentity(scope)
        guard scope.generation == generation, scope.tenantID == selectedWorkspaceID, scope.sessionID == sessionID, workspaceKnown else { throw CancellationError() }
    }
    private func checkEventRead(_ scope: EventReadScope, nonce: UUID) throws {
        try checkEventResourceIdentity(scope)
        try Task.checkCancellation()
        guard nonce == eventReadNonce else { throw CancellationError() }
        guard Date() < bearerExpires else { throw CaptionEventReadFailure(authority: .loginRequired, credentialIdentity: scope.credentialIdentity) }
    }
    private func makeEventReadRequest(scope: EventReadScope, after: String) throws -> URLRequest {
        _ = try CaptionEventCursor(after)
        try checkEventResourceIdentity(scope)
        guard var components = URLComponents(url: origin.url, resolvingAgainstBaseURL: false) else { throw NativeFailure.invalidOrigin }
        components.path = "/v1/sessions/" + scope.sessionID + "/events"
        components.queryItems = [URLQueryItem(name: "after", value: after), URLQueryItem(name: "limit", value: "100")]
        components.fragment = nil
        guard let url = components.url, url.scheme == origin.url.scheme, url.host == origin.url.host, url.port == origin.url.port,
              url.user == nil, url.password == nil, url.fragment == nil, url.query == "after=" + after + "&limit=100" else { throw NativeFailure.invalidOrigin }
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15)
        request.httpMethod = "GET"
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")
        request.setValue("Bearer " + scope.bearer, forHTTPHeaderField: "Authorization")
        return request // No body, creation idempotency key, generic query switch or automatic retry.
    }
    private func eventAuthority(_ status: Int, scope: EventReadScope) -> CaptionEventReadFailure {
        switch status {
        case 403: invalidateDirectory()
        case 404, 410: clearSelectedSession()
        default: break
        }
        return CaptionEventReadFailure(authority: .rejected(status, "event_read_denied"), credentialIdentity: scope.credentialIdentity)
    }
    func scopedEventRead(after: String) async throws -> CaptionEventSummary {
        _ = try CaptionEventCursor(after)
        let scope = try captureEventReadScope()
        invalidateEventReads(); let nonce = eventReadNonce
        do {
            try checkEventRead(scope, nonce: nonce)
            let request = try makeEventReadRequest(scope: scope, after: after)
            let (bytes, rawResponse) = try await transport.bytes(for: request)
            try checkEventCredentialIdentity(scope) // Current 401 first, even after SID selection or ordinary Stop.
            guard let response = rawResponse as? HTTPURLResponse else { throw NativeFailure.invalidResponse }
            if response.statusCode == 401 {
                resetCredentials()
                throw CaptionEventReadFailure(authority: .loginRequired, credentialIdentity: scope.credentialIdentity)
            }
            try checkEventResourceIdentity(scope) // 403/404/410 full resource BEFORE cancellation/read nonce.
            if [403, 404, 410].contains(response.statusCode) { throw eventAuthority(response.statusCode, scope: scope) }
            try checkEventRead(scope, nonce: nonce)
            guard response.statusCode == 200 else { throw NativeFailure.invalidResponse } // Never decode/log error body.
            let length = try CaptionEventValidation.headers(response)
            var data = Data(); data.reserveCapacity(min(length ?? 4096, CaptionEventValidation.maximumBytes))
            for try await byte in bytes {
                try checkEventRead(scope, nonce: nonce)
                guard data.count < CaptionEventValidation.maximumBytes else { throw NativeFailure.invalidResponse }
                data.append(byte)
            }
            try checkEventRead(scope, nonce: nonce)
            guard length == nil || length == data.count else { throw NativeFailure.invalidResponse }
            let value: CaptionEventSummary
            do { value = try CaptionEventValidation.summary(data, sessionID: scope.sessionID, tenantID: scope.tenantID, after: after) }
            catch CaptionEventPageError.knownReadDenied {
                try checkEventResourceIdentity(scope)
                throw eventAuthority(403, scope: scope) // Embedded known read=false is not an ordinary malformed-page failure.
            }
            try checkEventRead(scope, nonce: nonce)
            return value // Never remember embedded snapshot or refresh selectedAccess/gateAccess from event data.
        } catch let error as CaptionEventReadFailure { throw error }
        catch is CancellationError { throw CancellationError() }
        catch { throw NativeFailure.invalidResponse }
    }

    func createTrack(source: NativeSource, clientInstance: String) async throws -> TrackGrant {
        guard !disposed, let id = sessionID, bearer != nil, Date() < bearerExpires else { throw NativeFailure.loginRequired }
        _ = try requireWorkspace()
        guard !captureGateNeedsFreshSnapshot, let access = selectedAccess, !access.capturePaused, access.permissions?.capture == true, !access.completed, !access.expired, ["idle", "live"].contains(access.state) else {
            throw NativeFailure.interrupted("This selected session does not authorize capture; refresh its permissions.")
        }
        let tag = [id, source.rawValue, clientInstance]
        if pendingTracks[source]?.tag != tag {
            pendingTracks[source] = PendingCreation(tag: tag, body: ["source_type": source.rawValue, "client_instance": clientInstance])
        }
        guard let operation = pendingTracks[source] else { throw NativeFailure.invalidResponse }
        try operation.checkReplayWindow()
        let ticket = generation
        let value: TrackGrant = try await request("v1/sessions/" + identifier(id) + "/tracks", body: operation.body, idempotencyKey: operation.key)
        guard ticket == generation, !disposed, sessionID == id, pendingTracks[source]?.key == operation.key else { throw CancellationError() }
        _ = try identifier(value.track.id); _ = try origin.streamURL(path: value.wsPath)
        guard value.track.sampleRate == 16000, !value.token.isEmpty, value.token.utf8.count <= 1024, value.expiresIn > 0, value.expiresIn <= 300 else { throw NativeFailure.invalidResponse }
        pendingTracks.removeValue(forKey: source)
        return value
    }
    // Called at 240s; a fresh token is delivered only in a WSS JSON reauthenticate control.
    func renewTrack(id: String) async throws -> TrackRenewal {
        guard let sid = sessionID else { throw NativeFailure.loginRequired }
        _ = try requireWorkspace()
        let value: TrackRenewal = try await scopedRequest("v1/sessions/" + identifier(sid) + "/tracks/" + identifier(id) + "/renew", body: [:])
        guard value.trackID == id, !value.token.isEmpty, value.token.utf8.count <= 1024, value.expiresIn > 0, value.expiresIn <= 300 else { throw NativeFailure.invalidResponse }; return value
    }
    // Dedicated gate lifecycle: ordinary snapshot/caption versions never own this baseline.
    private var gateCredentialGeneration = UUID()
    private var gateScopeGeneration = UUID()
    private struct GateScope {
        let credentialGeneration: UUID
        let scopeGeneration: UUID
        let bearer: String
        let tenantID: String
        let sessionID: String
    }
    private struct GateBaseline {
        let load: CaptureGateLoad
        let scope: GateScope
        var consumed = false
    }
    private var gateBaseline: GateBaseline?
    private var gateNonce = UUID()
    func invalidateCaptureGateRequests() { gateNonce = UUID(); gateBaseline = nil }
    private func captureGateScope() throws -> GateScope {
        guard !disposed, let token = bearer, Date() < bearerExpires else { throw CaptureGateError.loginRequired }
        guard workspaceKnown, let tenant = selectedWorkspaceID, let sid = sessionID else { throw CaptureGateError.unavailable }
        try CaptureGateValidation.identifier(tenant); try CaptureGateValidation.identifier(sid)
        return GateScope(credentialGeneration: gateCredentialGeneration, scopeGeneration: gateScopeGeneration, bearer: token, tenantID: tenant, sessionID: sid)
    }
    private func checkGateCredentialIdentity(_ scope: GateScope) throws {
        guard !disposed, scope.credentialGeneration == gateCredentialGeneration, scope.bearer == bearer else { throw CancellationError() }
    }
    private func checkGateResourceIdentity(_ scope: GateScope) throws {
        try checkGateCredentialIdentity(scope)
        guard scope.scopeGeneration == gateScopeGeneration, scope.tenantID == selectedWorkspaceID,
              scope.sessionID == sessionID, workspaceKnown else { throw CancellationError() }
    }
    private func checkGateRequest(_ scope: GateScope, nonce: UUID) throws {
        try checkGateResourceIdentity(scope)
        try Task.checkCancellation()
        guard nonce == gateNonce else { throw CancellationError() }
        guard Date() < bearerExpires else { throw CaptureGateError.loginRequired }
    }
    private func requireGateHints(mutation: Bool) throws {
        guard let access = gateAccess, access.readControl, Date().timeIntervalSince(access.observedAt) <= 15,
              access.expiresAt.map({ $0 > Date().timeIntervalSince1970 }) ?? true else { throw CaptureGateError.unavailable }
        if mutation, !access.mutationAllowed { throw CaptureGateError.busy }
    }
    private func makeCaptureGateRequest(scope: GateScope, body: Data? = nil) throws -> URLRequest {
        try checkGateResourceIdentity(scope)
        guard (body?.count ?? 0) <= CaptureGateValidation.maximumBodyBytes,
              var components = URLComponents(url: origin.url, resolvingAgainstBaseURL: false) else { throw CaptureGateError.unavailable }
        components.path = "/v1/sessions/" + scope.sessionID + "/capture-gate"
        components.queryItems = nil; components.fragment = nil
        guard let url = components.url, url.scheme == origin.url.scheme, url.host == origin.url.host, url.port == origin.url.port,
              url.user == nil, url.password == nil, url.query == nil, url.fragment == nil else { throw CaptureGateError.unavailable }
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15)
        request.httpMethod = body == nil ? "GET" : "POST"
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")
        request.setValue("Bearer " + scope.bearer, forHTTPHeaderField: "Authorization")
        if let body { request.setValue("application/json", forHTTPHeaderField: "Content-Type"); request.httpBody = body }
        return request // Fixed policy route only. No whole-caption preflight, retry or idempotency header.
    }
    private func captureGateRequest(_ request: URLRequest, scope: GateScope, nonce: UUID) async throws -> CaptureGateDocument {
        do {
            try checkGateRequest(scope, nonce: nonce)
            let (bytes, rawResponse) = try await transport.bytes(for: request)
            try checkGateCredentialIdentity(scope) // Current credential 401 BEFORE SID, cancellation, nonce or body.
            guard let response = rawResponse as? HTTPURLResponse else { throw CaptureGateError.unavailable }
            if response.statusCode == 401 { resetCredentials(); throw CaptureGateError.loginRequired }
            try checkGateResourceIdentity(scope) // Full account/API/backend/tenant/SID scope BEFORE own cancellation.
            switch response.statusCode {
            case 403: invalidateDirectory(); throw CaptureGateError.forbidden
            case 404: clearSelectedSession(); throw CaptureGateError.notFound
            case 410: clearSelectedSession(); throw CaptureGateError.expired
            default: break
            }
            try checkGateRequest(scope, nonce: nonce)
            guard response.statusCode == 200 else {
                if response.statusCode == 409 { throw CaptureGateError.conflict }
                throw CaptureGateError.unavailable
            }
            let length = try CaptureGateValidation.headers(response)
            var data = Data(); data.reserveCapacity(min(length ?? 4096, CaptureGateValidation.maximumBytes))
            for try await byte in bytes {
                try checkGateRequest(scope, nonce: nonce)
                guard data.count < CaptureGateValidation.maximumBytes else { throw CaptureGateError.unavailable }
                data.append(byte)
            }
            try checkGateRequest(scope, nonce: nonce)
            guard length == nil || length == data.count else { throw CaptureGateError.unavailable }
            return try CaptureGateValidation.document(data, sessionID: scope.sessionID)
        } catch let error as CaptureGateError { throw error }
        catch is CancellationError { throw CancellationError() }
        catch { throw CaptureGateError.unavailable } // Never render response bodies/transport strings.
    }
    private func requireGateBaseline(_ load: CaptureGateLoad, scope: GateScope, expected: Int, paused: Bool) throws -> GateBaseline {
        try checkGateResourceIdentity(scope)
        guard let baseline = gateBaseline, baseline.load === load, !baseline.consumed,
              baseline.scope.credentialGeneration == scope.credentialGeneration, baseline.scope.scopeGeneration == scope.scopeGeneration,
              baseline.scope.bearer == scope.bearer, baseline.scope.tenantID == scope.tenantID, baseline.scope.sessionID == scope.sessionID,
              load.sessionID == scope.sessionID, load.tenantID == scope.tenantID, Date() < load.expiresAt,
              load.document.version == expected, load.document.paused != paused else { throw CaptureGateError.reloadRequired }
        return baseline // A wrong/old object/version rejects BEFORE altering nonce or a successor baseline.
    }
    func loadCaptureGate() async throws -> CaptureGateLoad {
        let scope = try captureGateScope(); try requireGateHints(mutation: false)
        gateNonce = UUID(); let nonce = gateNonce; gateBaseline = nil
        let value = try await captureGateRequest(makeCaptureGateRequest(scope: scope), scope: scope, nonce: nonce)
        try checkGateRequest(scope, nonce: nonce)
        var expiry = min(bearerExpires, Date().addingTimeInterval(300))
        if let knownExpiry = gateAccess?.expiresAt { expiry = min(expiry, Date(timeIntervalSince1970: knownExpiry)) }
        guard Date() < expiry else { throw CaptureGateError.expired }
        let load = CaptureGateLoad(sessionID: scope.sessionID, tenantID: scope.tenantID, expiresAt: expiry, document: value)
        gateBaseline = GateBaseline(load: load, scope: scope)
        return load
    }
    func saveCaptureGate(load: CaptureGateLoad, expected: Int, paused: Bool, confirmed: Bool) async throws -> CaptureGateDocument {
        let body = try CaptureGateValidation.body(expected: expected, paused: paused, confirmed: confirmed)
        let scope = try captureGateScope()
        var baseline = try requireGateBaseline(load, scope: scope, expected: expected, paused: paused)
        try requireGateHints(mutation: true)
        baseline.consumed = true; gateBaseline = baseline // One-shot consumed BEFORE POST, including conflict/uncertainty/success.
        gateNonce = UUID(); let nonce = gateNonce
        let request = try makeCaptureGateRequest(scope: scope, body: body)
        selectedAccess = nil; captureGateNeedsFreshSnapshot = true // Unknown commit cannot authorize capture from an old cache.
        let receipt = try await captureGateRequest(request, scope: scope, nonce: nonce)
        try receipt.validateReceipt(sessionID: scope.sessionID, paused: paused, expected: expected)
        try checkGateRequest(scope, nonce: nonce)
        return receipt // Resume is admission only: no capture grant, source start, permissions or follow-up GET.
    }
    // Dedicated management ownership is independent of caption/content/export serials.
    private var managementCredentialGeneration = UUID()
    private struct ManagementScope {
        let credentialGeneration: UUID
        let generation: UUID
        let bearer: String
        let sessionID: String
        let tenantID: String
    }
    private struct ManagementBaseline {
        let token: UUID
        let scope: ManagementScope
        let expiresAt: Date
        let roles: SessionRoleDocument?
        let glossary: SessionGlossaryDocument?
        let retention: SessionRetentionDocument?
        var consumed = false
    }
    private var managementNonce = UUID()
    private var managementBaselines: [SessionManagementCard: ManagementBaseline] = [:]
    func invalidateManagementRequests() { managementNonce = UUID(); managementBaselines.removeAll() }
    func expireManagementContent() { managementBaselines.removeValue(forKey: .roles); managementBaselines.removeValue(forKey: .glossary) }
    private func captureManagementScope() throws -> ManagementScope {
        let tenant = try requireWorkspace()
        guard !disposed, let sid = sessionID else { throw NativeFailure.rejected(404, "manage_selection_required") }
        guard let token = bearer, Date() < bearerExpires else { throw NativeFailure.loginRequired }
        try SessionManagementValidation.identifier(sid); try SessionManagementValidation.identifier(tenant)
        return ManagementScope(credentialGeneration: managementCredentialGeneration, generation: generation, bearer: token, sessionID: sid, tenantID: tenant)
    }
    private func checkManagementCredentialIdentity(_ scope: ManagementScope) throws {
        guard !disposed, scope.credentialGeneration == managementCredentialGeneration, scope.bearer == bearer else { throw CancellationError() }
    }
    private func checkManagementIdentity(_ scope: ManagementScope) throws {
        try checkManagementCredentialIdentity(scope)
        guard scope.generation == generation,
              scope.sessionID == sessionID, scope.tenantID == selectedWorkspaceID, workspaceKnown else { throw CancellationError() }
    }
    private func checkManagementRequest(_ scope: ManagementScope, nonce: UUID) throws {
        try checkManagementIdentity(scope)
        try Task.checkCancellation()
        guard nonce == managementNonce else { throw CancellationError() }
        guard Date() < bearerExpires else { throw NativeFailure.loginRequired }
    }
    private func makeManagementRequest(_ card: SessionManagementCard?, scope: ManagementScope, body: Data? = nil) throws -> URLRequest {
        try checkManagementIdentity(scope)
        // nil is ONLY the fresh authorization snapshot; all other paths are a closed enum.
        guard card != nil || body == nil, (body?.count ?? 0) <= SessionManagementValidation.maximumBodyBytes,
              var components = URLComponents(url: origin.url, resolvingAgainstBaseURL: false) else { throw NativeFailure.invalidResponse }
        components.path = "/v1/sessions/" + scope.sessionID + (card.map { "/" + $0.rawValue } ?? "")
        components.queryItems = nil; components.fragment = nil
        guard let url = components.url, url.scheme == origin.url.scheme, url.host == origin.url.host, url.port == origin.url.port,
              url.user == nil, url.password == nil, url.query == nil, url.fragment == nil else { throw NativeFailure.invalidOrigin }
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15)
        request.httpMethod = body == nil ? "GET" : "POST"
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")
        request.setValue("Bearer " + scope.bearer, forHTTPHeaderField: "Authorization")
        if let body { request.setValue("application/json", forHTTPHeaderField: "Content-Type"); request.httpBody = body }
        return request // No arbitrary headers, retry, or Idempotency-Key.
    }
    private func makeManagementRolePageRequest(_ page: RolePages.Request, scope: ManagementScope) throws -> URLRequest {
        var request = try makeManagementRequest(.roles, scope: scope)
        let path = "/v1/sessions/" + scope.sessionID + "/roles"
        guard request.httpMethod == "GET", request.httpBody == nil, let base = request.url,
              var components = URLComponents(url: base, resolvingAgainstBaseURL: false),
              components.path == path, components.query == nil else { throw NativeFailure.invalidResponse }
        components.queryItems = try page.queryItems()
        guard let url = components.url, url.scheme == origin.url.scheme, url.host == origin.url.host, url.port == origin.url.port,
              url.user == nil, url.password == nil, url.fragment == nil, url.path == path else { throw NativeFailure.invalidOrigin }
        request.url = url
        return request // Fixed roles GET only. Generic makeManagementRequest remains query-free, including POST.
    }
    private func managementRequest<T: Decodable>(_ request: URLRequest, scope: ManagementScope, nonce: UUID, roleMutationDeadline: Date? = nil) async throws -> T {
        try checkManagementRequest(scope, nonce: nonce)
        if let roleMutationDeadline {
            // Dispatch-only local role cap, never a generic request deadline or a late receipt rule.
            guard request.httpMethod == "POST", let body = request.httpBody else { throw NativeFailure.invalidResponse }
            let fixed = try makeManagementRequest(.roles, scope: scope, body: body)
            guard request.url == fixed.url else { throw NativeFailure.invalidResponse }
            guard Date() < roleMutationDeadline else { throw NativeFailure.rejected(409, "manage_reload_required") }
        }
        let (bytes, rawResponse) = try await transport.bytes(for: request)
        // Old credential identity first; same-credential 401 survives a tenant/SID switch.
        try checkManagementCredentialIdentity(scope)
        guard let response = rawResponse as? HTTPURLResponse else { throw NativeFailure.invalidResponse }
        if response.statusCode == 401 { resetCredentials(); throw NativeFailure.loginRequired }
        try checkManagementIdentity(scope) // Resource authority needs the complete current tenant/SID fence.
        switch response.statusCode {
        case 403: invalidateDirectory(); throw NativeFailure.rejected(403, "manage_forbidden")
        case 404: clearSelectedSession(); throw NativeFailure.rejected(404, "manage_not_found")
        case 410: clearSelectedSession(); throw NativeFailure.rejected(410, "manage_expired")
        default: break
        }
        try checkManagementRequest(scope, nonce: nonce)
        guard response.statusCode == 200 else {
            if response.statusCode == 409 { throw NativeFailure.rejected(409, "manage_conflict") }
            throw NativeFailure.rejected(response.statusCode, "manage_failed")
        }
        let length = try SessionManagementValidation.headers(response)
        var data = Data(); data.reserveCapacity(min(length ?? 65_536, SessionManagementValidation.maximumBytes))
        for try await byte in bytes {
            try checkManagementRequest(scope, nonce: nonce)
            guard data.count < SessionManagementValidation.maximumBytes else { throw NativeFailure.rejected(413, "manage_too_large") }
            data.append(byte)
        }
        try checkManagementRequest(scope, nonce: nonce)
        guard length == nil || length == data.count else { throw NativeFailure.invalidResponse }
        do { try SessionManagementValidation.validateJSON(data); return try JSONDecoder().decode(T.self, from: data) }
        catch { throw NativeFailure.invalidResponse }
    }
    private func managementSnapshot(_ scope: ManagementScope, nonce: UUID, mutation: Bool, glossary: Bool = false) async throws -> NativeSnapshot {
        let request = try makeManagementRequest(nil, scope: scope)
        let value: NativeSnapshot = try await managementRequest(request, scope: scope, nonce: nonce)
        try checkManagementRequest(scope, nonce: nonce)
        guard value.id == scope.sessionID else { throw NativeFailure.invalidResponse }
        try value.validateScope(selected: scope.tenantID)
        guard SessionManagementModel.ownerReadAllowed(value) else {
            invalidateDirectory(); throw NativeFailure.rejected(403, "manage_permission_required")
        }
        if mutation, !SessionManagementModel.mutationAllowed(value, glossary: glossary) { throw NativeFailure.rejected(409, "manage_session_not_idle") }
        try remember(value, tenant: scope.tenantID)
        return value
    }
    private func managementDeadline(_ snapshot: NativeSnapshot? = nil) -> Date {
        let limit = min(bearerExpires, Date().addingTimeInterval(300))
        if let expiry = snapshot?.expiresAt { return min(limit, Date(timeIntervalSince1970: expiry)) }
        return limit
    }
    private func captureRoleManagementDeadline(_ loaded: ManagementBaseline? = nil) -> Date {
        // Capture known caps BEFORE fresh authority can replace selectedAccess with a later expiry.
        var deadline = min(loaded?.expiresAt ?? managementDeadline(), bearerExpires)
        if let expiry = selectedAccess?.expiresAt { deadline = min(deadline, Date(timeIntervalSince1970: expiry)) }
        return deadline
    }
    private func requireManagementBaseline(_ card: SessionManagementCard, token: UUID, scope: ManagementScope) throws -> ManagementBaseline {
        try checkManagementIdentity(scope)
        guard let loaded = managementBaselines[card], loaded.token == token, !loaded.consumed,
              loaded.scope.credentialGeneration == scope.credentialGeneration, loaded.scope.generation == scope.generation, loaded.scope.bearer == scope.bearer,
              loaded.scope.tenantID == scope.tenantID, loaded.scope.sessionID == scope.sessionID,
              Date() < loaded.expiresAt else { throw NativeFailure.rejected(409, "manage_reload_required") }
        return loaded
    }
    private func consumeManagement(_ card: SessionManagementCard, baseline: ManagementBaseline) -> UUID {
        var consumed = baseline; consumed.consumed = true; managementBaselines[card] = consumed
        managementNonce = UUID(); return managementNonce
    }
    private func checkRolePageTransition(_ loaded: ManagementBaseline, scope: ManagementScope, nonce: UUID) throws {
        try checkManagementRequest(scope, nonce: nonce)
        guard let current = managementBaselines[.roles], current.token == loaded.token, current.consumed,
              Date() < loaded.expiresAt, selectedAccess?.expired != true else { throw NativeFailure.rejected(409, "manage_reload_required") }
    }
    func pageSessionRoles(token: UUID, direction: RolePages.Direction) async throws -> SessionManagementLoad<SessionRoleDocument> {
        let scope = try captureManagementScope(), loaded = try requireManagementBaseline(.roles, token: token, scope: scope)
        guard let page = loaded.roles?.page, page.tenantID == scope.tenantID, page.sessionID == scope.sessionID,
              selectedAccess?.expired != true else { throw NativeFailure.rejected(409, "manage_reload_required") }
        let request = try page.continuation(direction)
        try Task.checkCancellation() // Precheck old token/scope/expiry/advertised edge BEFORE nonce, cancellation or I/O.
        let capturedDeadline = captureRoleManagementDeadline(loaded)
        let nonce = consumeManagement(.roles, baseline: loaded)
        do {
            try checkRolePageTransition(loaded, scope: scope, nonce: nonce)
            let before = try await managementSnapshot(scope, nonce: nonce, mutation: false)
            let deadline = min(capturedDeadline, managementDeadline(before))
            try checkRolePageTransition(loaded, scope: scope, nonce: nonce)
            guard Date() < deadline else { throw NativeFailure.rejected(409, "manage_reload_required") }
            let wire: RolePages.WireDocument = try await managementRequest(makeManagementRolePageRequest(request, scope: scope), scope: scope, nonce: nonce)
            let value = try wire.document(request: request, tenantID: scope.tenantID, sessionID: scope.sessionID)
            try checkRolePageTransition(loaded, scope: scope, nonce: nonce)
            let after = try await managementSnapshot(scope, nonce: nonce, mutation: false)
            try checkRolePageTransition(loaded, scope: scope, nonce: nonce)
            let expiry = min(deadline, managementDeadline(after)), nextToken = UUID()
            guard Date() < expiry else { throw NativeFailure.rejected(409, "manage_reload_required") }
            managementBaselines[.roles] = ManagementBaseline(token: nextToken, scope: scope, expiresAt: expiry, roles: value, glossary: nil, retention: nil)
            return SessionManagementLoad(token: nextToken, sessionID: scope.sessionID, tenantID: scope.tenantID, expiresAt: expiry, document: value)
        } catch {
            // Consumed old baseline stays blocked. An old failure never removes/replaces a successor or another card.
            throw error
        }
    }
    func loadSessionRoles() async throws -> SessionManagementLoad<SessionRoleDocument> {
        let scope = try captureManagementScope(); managementNonce = UUID(); let nonce = managementNonce
        managementBaselines.removeValue(forKey: .roles)
        let initialDeadline = captureRoleManagementDeadline(), request = RolePages.Request.initial
        let before = try await managementSnapshot(scope, nonce: nonce, mutation: false)
        let deadline = min(initialDeadline, managementDeadline(before))
        let wire: RolePages.WireDocument = try await managementRequest(makeManagementRolePageRequest(request, scope: scope), scope: scope, nonce: nonce)
        let value = try wire.document(request: request, tenantID: scope.tenantID, sessionID: scope.sessionID)
        let after = try await managementSnapshot(scope, nonce: nonce, mutation: false)
        try checkManagementRequest(scope, nonce: nonce)
        let token = UUID(), expiry = min(deadline, managementDeadline(after))
        guard Date() < expiry else { throw NativeFailure.rejected(409, "manage_reload_required") }
        managementBaselines[.roles] = ManagementBaseline(token: token, scope: scope, expiresAt: expiry, roles: value, glossary: nil, retention: nil)
        return SessionManagementLoad(token: token, sessionID: scope.sessionID, tenantID: scope.tenantID, expiresAt: expiry, document: value)
    }
    func saveSessionRole(token: UUID, userID: String, role: SessionGrantRole, revoked: Bool, expected: Int, confirmed: Bool) async throws -> SessionRoleReply {
        try SessionManagementValidation.identifier(userID); try SessionManagementValidation.integer(expected, maximum: SessionManagementValidation.maximumExpectedVersion)
        guard confirmed else { throw NativeFailure.invalidResponse }
        let body = try SessionManagementValidation.body(["user_id": userID, "role": role.rawValue, "revoked": revoked, "expected_version": expected])
        let scope = try captureManagementScope(), loaded = try requireManagementBaseline(.roles, token: token, scope: scope)
        guard let rows = loaded.roles?.roles, (rows.first { $0.userID == userID && $0.role == role }?.version ?? 0) == expected else { throw NativeFailure.rejected(409, "manage_reload_required") }
        let capturedDeadline = captureRoleManagementDeadline(loaded)
        let nonce = consumeManagement(.roles, baseline: loaded)
        let before = try await managementSnapshot(scope, nonce: nonce, mutation: true)
        let deadline = min(capturedDeadline, managementDeadline(before))
        let reply: SessionRoleReply = try await managementRequest(makeManagementRequest(.roles, scope: scope, body: body), scope: scope, nonce: nonce, roleMutationDeadline: deadline)
        try reply.validate(userID: userID, grant: role, revoked: revoked, expected: expected)
        _ = try await managementSnapshot(scope, nonce: nonce, mutation: true)
        return reply // Confirmed row only; no automatic role-list GET or permission invention.
    }
    func loadSessionGlossary() async throws -> SessionManagementLoad<SessionGlossaryDocument> {
        let scope = try captureManagementScope(); managementNonce = UUID(); let nonce = managementNonce
        managementBaselines.removeValue(forKey: .glossary)
        _ = try await managementSnapshot(scope, nonce: nonce, mutation: false)
        let value: SessionGlossaryDocument = try await managementRequest(makeManagementRequest(.glossary, scope: scope), scope: scope, nonce: nonce)
        let after = try await managementSnapshot(scope, nonce: nonce, mutation: false)
        let token = UUID(), expiry = managementDeadline(after)
        managementBaselines[.glossary] = ManagementBaseline(token: token, scope: scope, expiresAt: expiry, roles: nil, glossary: value, retention: nil)
        return SessionManagementLoad(token: token, sessionID: scope.sessionID, tenantID: scope.tenantID, expiresAt: expiry, document: value)
    }
    func saveSessionGlossary(token: UUID, entries: [SessionGlossaryEntry]?, expected: Int) async throws -> SessionGlossaryDocument {
        try SessionManagementValidation.integer(expected, maximum: SessionManagementValidation.maximumExpectedVersion)
        if let entries { try SessionManagementValidation.entries(entries) }
        let wireEntries: Any
        if let entries { wireEntries = entries.map { ["source": $0.source, "target": $0.target] } }
        else { wireEntries = NSNull() }
        let body = try SessionManagementValidation.body(["expected_version": expected, "entries": wireEntries, "allow_active": false])
        let scope = try captureManagementScope(), loaded = try requireManagementBaseline(.glossary, token: token, scope: scope)
        guard loaded.glossary?.version == expected else { throw NativeFailure.rejected(409, "manage_reload_required") }
        let nonce = consumeManagement(.glossary, baseline: loaded)
        _ = try await managementSnapshot(scope, nonce: nonce, mutation: true, glossary: true)
        let reply: SessionGlossaryDocument = try await managementRequest(makeManagementRequest(.glossary, scope: scope, body: body), scope: scope, nonce: nonce)
        try reply.validateSaved(entries: entries, expected: expected)
        _ = try await managementSnapshot(scope, nonce: nonce, mutation: true, glossary: true)
        return reply
    }
    func loadSessionRetention() async throws -> SessionManagementLoad<SessionRetentionDocument> {
        // Metadata owner authorization is server-side: intentionally NO content snapshot here.
        let scope = try captureManagementScope(); managementNonce = UUID(); let nonce = managementNonce
        managementBaselines.removeValue(forKey: .retention)
        let value: SessionRetentionDocument = try await managementRequest(makeManagementRequest(.retention, scope: scope), scope: scope, nonce: nonce)
        try value.validate(session: scope.sessionID)
        let token = UUID(), expiry = managementDeadline()
        managementBaselines[.retention] = ManagementBaseline(token: token, scope: scope, expiresAt: expiry, roles: nil, glossary: nil, retention: value)
        return SessionManagementLoad(token: token, sessionID: scope.sessionID, tenantID: scope.tenantID, expiresAt: expiry, document: value)
    }
    func saveSessionRetention(token: UUID, days: Int, expected: Int) async throws -> SessionRetentionDocument {
        try SessionManagementValidation.integer(days, maximum: 365); try SessionManagementValidation.integer(expected, minimum: 1, maximum: SessionManagementValidation.maximumExpectedVersion)
        let body = try SessionManagementValidation.body(["retention_days": days, "expected_version": expected])
        let scope = try captureManagementScope(), loaded = try requireManagementBaseline(.retention, token: token, scope: scope)
        guard loaded.retention?.sessionID == scope.sessionID, loaded.retention?.version == expected, loaded.retention?.unavailable == false else { throw NativeFailure.rejected(409, "manage_reload_required") }
        let nonce = consumeManagement(.retention, baseline: loaded)
        _ = try await managementSnapshot(scope, nonce: nonce, mutation: true)
        let reply: SessionRetentionDocument = try await managementRequest(makeManagementRequest(.retention, scope: scope, body: body), scope: scope, nonce: nonce)
        try reply.validateSaved(session: scope.sessionID, days: days, expected: expected)
        try checkManagementRequest(scope, nonce: nonce)
        if !reply.unavailable { _ = try await managementSnapshot(scope, nonce: nonce, mutation: true) }
        // The successful mutation may expire content immediately. Its validated metadata
        // is the authority receipt; a follow-up content GET would falsely report failure.
        return reply
    }
    private func captureContentScope() throws -> CaptureAPIScope {
        let tenant = try requireWorkspace()
        guard !disposed, let sid = sessionID else { throw NativeFailure.rejected(404, "content_session_missing") }
        guard let token = bearer, TranscriptContentValidation.bearerLive(until: bearerExpires) else { throw NativeFailure.loginRequired }
        try TranscriptContentValidation.identifier(sid); try TranscriptContentValidation.identifier(tenant)
        return CaptureAPIScope(generation: generation, bearer: token, sessionID: sid, tenantID: tenant)
    }
    private func checkContentIdentity(_ scope: CaptureAPIScope) throws {
        guard !disposed, scope.generation == generation, scope.bearer == bearer,
              scope.sessionID == sessionID, scope.tenantID == selectedWorkspaceID, workspaceKnown else { throw CancellationError() }
    }
    private func checkContentRequest(_ scope: CaptureAPIScope, nonce: UUID) throws {
        try checkContentIdentity(scope)
        try Task.checkCancellation()
        guard nonce == contentRequestNonce else { throw CancellationError() }
        guard TranscriptContentValidation.bearerLive(until: bearerExpires) else { throw NativeFailure.loginRequired }
    }
    private func requireContent(_ value: NativeSnapshot, scope: CaptureAPIScope, editing: Bool) throws {
        guard value.id == scope.sessionID else { throw NativeFailure.invalidResponse }
        try value.validateScope(selected: scope.tenantID)
        guard value.expiryKnown, !value.expired, value.permissions?.read == true, value.permissions?.owner == true,
              !editing || value.permissions?.edit == true else { invalidateDirectory(); throw NativeFailure.rejected(403, "content_forbidden") }
        // Read/edit do not require Capture, Control, provider readiness or an incomplete session.
    }
    private func makeContentRequest(scope: CaptureAPIScope, segment: String?, query: String?, offset: Int = 0, body: [String: Any]? = nil, page: TranscriptHistoryPageRequest? = nil) throws -> URLRequest {
        try checkContentIdentity(scope)
        guard var components = URLComponents(url: origin.url, resolvingAgainstBaseURL: false) else { throw NativeFailure.invalidOrigin }
        if let query {
            guard segment == nil, body == nil, page == nil else { throw NativeFailure.invalidResponse }
            try TranscriptContentValidation.query(query)
            try TranscriptContentValidation.integer(offset, minimum: 0, maximum: TranscriptContentValidation.maximumOffset)
            components.path = "/v1/sessions/" + scope.sessionID + "/search"
            components.queryItems = [URLQueryItem(name: "q", value: query), URLQueryItem(name: "limit", value: "50"), URLQueryItem(name: "offset", value: String(offset))]
            // Form-style server query parsing must not turn a literal plus into a space.
            components.percentEncodedQuery = components.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B")
        } else if let segment {
            try TranscriptContentValidation.identifier(segment)
            components.path = "/v1/sessions/" + scope.sessionID + "/segments/" + segment + (body == nil ? "/history" : "/edits")
            if let page {
                guard body == nil else { throw NativeFailure.invalidResponse }
                components.queryItems = [URLQueryItem(name: "page_size", value: "20"), URLQueryItem(name: "machine_after", value: page.machineAfter), URLQueryItem(name: "human_after", value: page.humanAfter)]
                if let version = page.version { components.queryItems?.append(URLQueryItem(name: "history_version", value: version)) }
            } else { components.queryItems = nil }
        } else {
            guard body == nil, page == nil else { throw NativeFailure.invalidResponse }
            components.path = "/v1/sessions/" + scope.sessionID // Fresh bounded authorization snapshot, no query.
            components.queryItems = nil
        }
        guard let url = components.url, url.scheme == origin.url.scheme, url.host == origin.url.host, url.port == origin.url.port,
              url.user == nil, url.password == nil, url.fragment == nil else { throw NativeFailure.invalidOrigin }
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15)
        request.httpMethod = body == nil ? "GET" : "POST"
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")
        request.setValue("Bearer " + scope.bearer, forHTTPHeaderField: "Authorization")
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: body, options: [.sortedKeys])
        }
        return request // No idempotency header and no retry for human CAS edits.
    }
    private func contentRequest<T: Decodable>(_ request: URLRequest, scope: CaptureAPIScope, nonce: UUID) async throws -> T {
        try checkContentRequest(scope, nonce: nonce) // Do not dispatch a cancelled/stale task.
        let (contentBytes, contentResponse) = try await transport.bytes(for: request)
        // Old API/account identity rejects first. Same-identity 401 is authoritative even
        // after Cancel or a newer display nonce; do not let cancellation hide revocation.
        try checkContentIdentity(scope)
        guard let response = contentResponse as? HTTPURLResponse else { throw NativeFailure.invalidResponse }
        if response.statusCode == 401 { resetCredentials(); throw NativeFailure.loginRequired }
        try checkContentRequest(scope, nonce: nonce)
        let successStatus = request.httpMethod == "POST" ? 201 : 200
        switch response.statusCode {
        case successStatus: break
        case 403: invalidateDirectory(); throw NativeFailure.rejected(403, "content_forbidden")
        case 404: clearSelectedSession(); throw NativeFailure.rejected(404, "content_not_found")
        case 410: clearSelectedSession(); throw NativeFailure.rejected(410, "content_gone")
        case 409:
            // Route-specific finite mapping; never read an untrusted remote error body or retry.
            if request.httpMethod == "GET", request.url?.lastPathComponent == "history" { throw NativeFailure.rejected(409, "history_version_conflict") }
            throw NativeFailure.rejected(409, "edit_version_conflict")
        default: throw NativeFailure.rejected(response.statusCode, "content_rejected")
        }
        let length = try TranscriptContentValidation.headers(response)
        var data = Data(); data.reserveCapacity(min(length ?? 65_536, TranscriptContentValidation.maximumBytes))
        for try await byte in contentBytes {
            try checkContentRequest(scope, nonce: nonce)
            guard data.count < TranscriptContentValidation.maximumBytes else { throw NativeFailure.rejected(413, "content_too_large") }
            data.append(byte)
        }
        try checkContentRequest(scope, nonce: nonce)
        guard length == nil || length == data.count, String(data: data, encoding: .utf8) != nil else { throw NativeFailure.invalidResponse }
        do { return try JSONDecoder().decode(T.self, from: data) }
        catch { throw NativeFailure.invalidResponse }
    }
    private func contentSnapshot(scope: CaptureAPIScope, nonce: UUID) async throws -> NativeSnapshot {
        let request = try makeContentRequest(scope: scope, segment: nil, query: nil)
        let value: NativeSnapshot = try await contentRequest(request, scope: scope, nonce: nonce)
        try checkContentRequest(scope, nonce: nonce)
        guard value.id == scope.sessionID else { throw NativeFailure.invalidResponse }
        try remember(value, tenant: scope.tenantID)
        return value
    }
    func history(segment: String) async throws -> TranscriptHistory {
        try TranscriptContentValidation.identifier(segment)
        invalidateContentRequests()
        let scope = try captureContentScope(), nonce = contentRequestNonce
        let fresh = try await contentSnapshot(scope: scope, nonce: nonce)
        try checkContentRequest(scope, nonce: nonce); try requireContent(fresh, scope: scope, editing: false)
        let page = try TranscriptHistoryPageRequest()
        let request = try makeContentRequest(scope: scope, segment: segment, query: nil, page: page)
        let value: TranscriptHistory = try await contentRequest(request, scope: scope, nonce: nonce)
        try checkContentRequest(scope, nonce: nonce)
        try value.validateScope(session: scope.sessionID, segment: segment)
        try value.validatePage(page)
        return value
    }
    func historyPage(segment: String, baseline: TranscriptHistory, machineAfter: String, humanAfter: String) async throws -> TranscriptHistory {
        try TranscriptContentValidation.identifier(segment)
        guard let pin = baseline.historyPage?.version else { throw NativeFailure.invalidResponse }
        let page = try TranscriptHistoryPageRequest(version: pin, machineAfter: machineAfter, humanAfter: humanAfter)
        invalidateContentRequests()
        let scope = try captureContentScope(), nonce = contentRequestNonce
        try baseline.validateScope(session: scope.sessionID, segment: segment)
        let fresh = try await contentSnapshot(scope: scope, nonce: nonce)
        try checkContentRequest(scope, nonce: nonce); try requireContent(fresh, scope: scope, editing: false)
        let request = try makeContentRequest(scope: scope, segment: segment, query: nil, page: page)
        let value: TranscriptHistory = try await contentRequest(request, scope: scope, nonce: nonce)
        try checkContentRequest(scope, nonce: nonce)
        try value.validateScope(session: scope.sessionID, segment: segment)
        try value.validatePage(page, baseline: baseline)
        return value
    }
    func search(query: String, offset: Int = 0) async throws -> TranscriptSearch {
        try TranscriptContentValidation.query(query)
        try TranscriptContentValidation.integer(offset, minimum: 0, maximum: TranscriptContentValidation.maximumOffset)
        invalidateContentRequests()
        let scope = try captureContentScope(), nonce = contentRequestNonce
        let fresh = try await contentSnapshot(scope: scope, nonce: nonce)
        try checkContentRequest(scope, nonce: nonce); try requireContent(fresh, scope: scope, editing: false)
        let request = try makeContentRequest(scope: scope, segment: nil, query: query, offset: offset)
        let value: TranscriptSearch = try await contentRequest(request, scope: scope, nonce: nonce)
        try checkContentRequest(scope, nonce: nonce)
        try value.validateScope(session: scope.sessionID, query: query, offset: offset)
        return value
    }
    func saveEdit(segment: String, baseline: TranscriptHistory, draftSource: String, draftTranslated: String, reason: String) async throws -> TranscriptEditReply {
        try TranscriptContentValidation.identifier(segment)
        let body = try baseline.editBody(draftSource: draftSource, draftTranslated: draftTranslated, reason: reason)
        invalidateContentRequests()
        let scope = try captureContentScope(), nonce = contentRequestNonce
        try baseline.validateScope(session: scope.sessionID, segment: segment)
        let fresh = try await contentSnapshot(scope: scope, nonce: nonce)
        try checkContentRequest(scope, nonce: nonce); try requireContent(fresh, scope: scope, editing: true)
        let request = try makeContentRequest(scope: scope, segment: segment, query: nil, body: body)
        let value: TranscriptEditReply = try await contentRequest(request, scope: scope, nonce: nonce)
        try checkContentRequest(scope, nonce: nonce)
        try value.validateScope(session: scope.sessionID, segment: segment, expected: baseline.editVersion)
        return value // No optimistic snapshot mutation, post-save GET, resubmit or conflict recovery loop.
    }
    // Account login inventory: no selected workspace, session, content snapshot or provider needed.
    private var loginCredentialGeneration = UUID()
    private var loginInventoryNonce = UUID()
    private var clearedLoginCredentialGeneration: UUID?
    var loginInventoryCredentialIdentity: UUID { loginCredentialGeneration }
    private struct LoginCredentialScope {
        let credentialGeneration: UUID
        let bearer: String
    }
    private struct LoginInventoryBaseline {
        let token: UUID
        let credentialGeneration: UUID
        let expiresAt: Date
        let rows: [String: Bool]
    }
    private var loginInventoryBaseline: LoginInventoryBaseline?
    func invalidateLoginInventoryRequests() { loginInventoryNonce = UUID(); loginInventoryBaseline = nil }
    func acceptsClearedLoginInventoryGeneration(_ value: UUID) -> Bool {
        !disposed && bearer == nil && clearedLoginCredentialGeneration == value
    }
    private func captureLoginCredentialScope() throws -> LoginCredentialScope {
        guard !disposed, let token = bearer, Date() < bearerExpires else { throw NativeFailure.loginRequired }
        return LoginCredentialScope(credentialGeneration: loginCredentialGeneration, bearer: token)
    }
    private func checkLoginCredentialIdentity(_ scope: LoginCredentialScope) throws {
        guard !disposed, scope.credentialGeneration == loginCredentialGeneration, scope.bearer == bearer else { throw CancellationError() }
    }
    private func checkLoginInventoryRequest(_ scope: LoginCredentialScope, nonce: UUID) throws {
        try checkLoginCredentialIdentity(scope)
        try Task.checkCancellation()
        guard nonce == loginInventoryNonce else { throw CancellationError() }
        guard Date() < bearerExpires else { throw NativeFailure.loginRequired }
    }
    private func makeLoginInventoryRequest(scope: LoginCredentialScope, after: String? = nil, body: Data? = nil) throws -> URLRequest {
        try checkLoginCredentialIdentity(scope)
        guard body == nil || after == nil, (body?.count ?? 0) <= LoginInventoryValidation.maximumBodyBytes,
              var components = URLComponents(url: origin.url, resolvingAgainstBaseURL: false) else { throw LoginInventoryFailure.invalidRequest }
        components.path = body == nil ? "/v1/auth/logins" : "/v1/auth/logins/revoke"
        components.queryItems = body == nil ? [URLQueryItem(name: "limit", value: "50")] : nil
        if let after { try LoginInventoryValidation.identifier(after); components.queryItems?.append(URLQueryItem(name: "after", value: after)) }
        components.fragment = nil
        guard let url = components.url, url.scheme == origin.url.scheme, url.host == origin.url.host, url.port == origin.url.port,
              url.user == nil, url.password == nil, url.fragment == nil else { throw NativeFailure.invalidOrigin }
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15)
        request.httpMethod = body == nil ? "GET" : "POST"
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")
        request.setValue("Bearer " + scope.bearer, forHTTPHeaderField: "Authorization")
        if let body { request.setValue("application/json", forHTTPHeaderField: "Content-Type"); request.httpBody = body }
        return request // One attempt. No creation key or retained retry body.
    }
    private func loginInventoryBytes(_ request: URLRequest, scope: LoginCredentialScope, nonce: UUID, revoking: Bool) async throws -> Data {
        try checkLoginInventoryRequest(scope, nonce: nonce)
        let bytes: URLSession.AsyncBytes
        let rawResponse: URLResponse
        do { (bytes, rawResponse) = try await transport.bytes(for: request) }
        catch let error as URLError {
            if error.code == .timedOut { throw LoginInventoryFailure.timeout }
            if error.code == .cancelled { throw CancellationError() }
            throw LoginInventoryFailure.failed
        }
        // The old-account fence always wins. A current 401 is authoritative before body/nonce/cancel.
        try checkLoginCredentialIdentity(scope)
        guard let response = rawResponse as? HTTPURLResponse else { throw LoginInventoryFailure.invalidResponse }
        if response.statusCode == 401 { resetCredentials(); throw NativeFailure.loginRequired }
        if !revoking { try checkLoginInventoryRequest(scope, nonce: nonce) }
        switch response.statusCode {
        case 200: break
        case 403: throw LoginInventoryFailure.wrongPassword // Fixed path-specific message; never generic content cleanup.
        case 404: throw LoginInventoryFailure.notFound
        case 409: throw LoginInventoryFailure.conflict
        case 413: throw LoginInventoryFailure.tooLarge
        default: throw LoginInventoryFailure.failed // Never read/log an HTTP error body.
        }
        let length = try LoginInventoryValidation.headers(response)
        var data = Data(); data.reserveCapacity(min(length ?? 16_384, LoginInventoryValidation.maximumBytes))
        for try await byte in bytes {
            try checkLoginCredentialIdentity(scope)
            if !revoking { try checkLoginInventoryRequest(scope, nonce: nonce) }
            guard data.count < LoginInventoryValidation.maximumBytes else { throw LoginInventoryFailure.tooLarge }
            data.append(byte)
        }
        try checkLoginCredentialIdentity(scope)
        guard length == nil || length == data.count else { throw LoginInventoryFailure.invalidResponse }
        return data // A received revocation receipt is validated before ordinary local cancellation.
    }
    func loadLoginInventory(after: String? = nil) async throws -> LoginInventoryLoad {
        if let after { try LoginInventoryValidation.identifier(after) }
        let scope = try captureLoginCredentialScope()
        invalidateLoginInventoryRequests(); let nonce = loginInventoryNonce
        let data = try await loginInventoryBytes(makeLoginInventoryRequest(scope: scope, after: after), scope: scope, nonce: nonce, revoking: false)
        let page = try LoginInventoryValidation.decode(LoginInventoryPage.self, data: data); try page.validate(after: after)
        try checkLoginInventoryRequest(scope, nonce: nonce)
        let token = UUID(), expiresAt = min(bearerExpires, Date().addingTimeInterval(300))
        loginInventoryBaseline = LoginInventoryBaseline(token: token, credentialGeneration: scope.credentialGeneration, expiresAt: expiresAt,
            rows: Dictionary(uniqueKeysWithValues: page.logins.map { ($0.loginID, $0.isCurrent) }))
        return LoginInventoryLoad(token: token, expiresAt: expiresAt, page: page)
    }
    func revokeLoginInventory(token: UUID, loginID: String, isCurrent: Bool, currentPassword: String, confirmed: Bool) throws -> Task<LoginInventoryRevocationResult, Error> {
        // Encode synchronously: the UI/model response observer never captures the literal password.
        let body = try LoginInventoryValidation.revokeBody(loginID: loginID, currentPassword: currentPassword, confirmed: confirmed)
        let scope = try captureLoginCredentialScope()
        guard let loaded = loginInventoryBaseline, loaded.token == token, loaded.credentialGeneration == scope.credentialGeneration,
              Date() < loaded.expiresAt, loaded.rows[loginID] == isCurrent else { throw LoginInventoryFailure.reloadRequired }
        // Consume the loaded authorization before POST, including wrong-password/timeout/conflict outcomes.
        invalidateLoginInventoryRequests(); let nonce = loginInventoryNonce
        let request = try makeLoginInventoryRequest(scope: scope, body: body)
        return Task { // Only the dedicated transport owns its one temporary request body.
            let data = try await loginInventoryBytes(request, scope: scope, nonce: nonce, revoking: true)
            let receipt = try LoginInventoryValidation.decode(LoginRevocationReceipt.self, data: data)
            try receipt.validate(loginID: loginID, isCurrent: isCurrent)
            try checkLoginCredentialIdentity(scope)
            if receipt.requiresLogin {
                // Confirmed same-credential self-revoke survives Cancel/new display requests, not a new account.
                resetCredentials()
                clearedLoginCredentialGeneration = scope.credentialGeneration
                return LoginInventoryRevocationResult(receipt: receipt, clearedCredentialGeneration: scope.credentialGeneration)
            }
            try checkLoginInventoryRequest(scope, nonce: nonce)
            return LoginInventoryRevocationResult(receipt: receipt, clearedCredentialGeneration: nil)
        }
    }
    func completeSession() async throws -> NativeSnapshot {
        struct Completed: Decodable { let session: NativeSnapshot }
        let current = try await snapshot()
        guard current.permissions?.control == true, !current.completed, !current.expired else {
            throw NativeFailure.interrupted("This selected session does not authorize completion.")
        }
        let value: Completed = try await scopedRequest("v1/sessions/" + identifier(current.id) + "/complete", body: ["expected_version": current.version])
        try remember(value.session, tenant: requireWorkspace())
        return value.session
    }
    private func checkExportIdentity(_ ticket: UUID, sid: String, tenant: String, token: String?, cancellation: Bool = true) throws {
        guard ticket == generation, !disposed, bearer == token, sessionID == sid,
              workspaceKnown, selectedWorkspaceID == tenant else { throw CancellationError() }
        if cancellation { try Task.checkCancellation() }
        guard bearer != nil, Date() < bearerExpires else { throw NativeFailure.loginRequired }
    }
    private func requireExport(_ snapshot: NativeSnapshot, sid: String, tenant: String) throws {
        guard snapshot.id == sid else { throw NativeFailure.rejected(422, "export_invalid_scope") }
        try snapshot.validateScope(selected: tenant)
        guard snapshot.expiryKnown, snapshot.permissions?.read == true, snapshot.permissions?.export == true, !snapshot.expired else { throw NativeFailure.rejected(403, "export_forbidden") }
    }
    private func makeExportRequest(sid: String, format: TranscriptExportFormat, edition: TranscriptExportEdition) throws -> URLRequest {
        let sid = try identifier(sid)
        guard !disposed, let token = bearer, Date() < bearerExpires,
              var components = URLComponents(url: origin.url, resolvingAgainstBaseURL: false) else { throw NativeFailure.loginRequired }
        components.path = "/v1/sessions/" + sid + "/transcript/export"
        components.queryItems = [URLQueryItem(name: "format", value: format.rawValue), URLQueryItem(name: "edition", value: edition.rawValue)]
        guard let url = components.url, url.scheme == origin.url.scheme, url.host == origin.url.host,
              url.port == origin.url.port, url.user == nil, url.password == nil, url.fragment == nil else { throw NativeFailure.invalidOrigin }
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData)
        request.httpMethod = "GET"
        request.setValue(format.mimeType, forHTTPHeaderField: "Accept")
        request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        return request // Deliberately no creation idempotency key; generic makeRequest remains query-free.
    }
    @available(macOS 12.0, *)
    func exportTranscript(format: TranscriptExportFormat, edition: TranscriptExportEdition) async throws -> TranscriptExportMetadata {
        clearExportReceipt()
        guard let sid = sessionID else { throw NativeFailure.rejected(404, "export_session_missing") }
        let tenant = try requireWorkspace(), ticket = generation, token = bearer, serial = exportRequestSerial
        do {
            let before = try await snapshot()
            try checkExportIdentity(ticket, sid: sid, tenant: tenant, token: token)
            guard serial == exportRequestSerial else { throw CancellationError() }
            try requireExport(before, sid: sid, tenant: tenant)
            let request = try makeExportRequest(sid: sid, format: format, edition: edition)
            let (bytes, response) = try await transport.bytes(for: request)
            // New identity rejects first; current authenticated 401 wins over task cancellation.
            guard ticket == generation, !disposed, bearer == token, sessionID == sid,
                  workspaceKnown, selectedWorkspaceID == tenant else { throw CancellationError() }
            guard let response = response as? HTTPURLResponse else { throw NativeFailure.rejected(422, "export_invalid_response") }
            if response.statusCode == 401 { resetCredentials(); throw NativeFailure.loginRequired }
            try Task.checkCancellation()
            guard serial == exportRequestSerial else { throw CancellationError() }
            switch response.statusCode {
            case 200: break
            case 403: throw NativeFailure.rejected(403, "export_forbidden")
            case 404: throw NativeFailure.rejected(404, "export_not_found")
            case 410: throw NativeFailure.rejected(410, "export_gone")
            default: throw NativeFailure.rejected(response.statusCode, "export_rejected")
            }
            let version = try TranscriptExportValidation.headers(response, format: format)
            let declaredLength = try TranscriptExportValidation.singleHeader(response, name: "Content-Length", maximum: 20).flatMap(Int.init)
            var data = Data(); data.reserveCapacity(TranscriptExportValidation.maximumBytes)
            // AsyncBytes never first materializes an unbounded response. Limit before each append.
            for try await byte in bytes {
                try checkExportIdentity(ticket, sid: sid, tenant: tenant, token: token)
                guard serial == exportRequestSerial else { throw CancellationError() }
                guard data.count < TranscriptExportValidation.maximumBytes else { throw NativeFailure.rejected(413, "export_too_large") }
                data.append(byte)
            }
            try checkExportIdentity(ticket, sid: sid, tenant: tenant, token: token)
            guard serial == exportRequestSerial else { throw CancellationError() }
            guard declaredLength == nil || declaredLength == data.count else { throw NativeFailure.rejected(422, "export_invalid_length") }
            guard String(data: data, encoding: .utf8) != nil else { throw NativeFailure.rejected(422, "export_invalid_utf8") }
            let after = try await snapshot()
            try checkExportIdentity(ticket, sid: sid, tenant: tenant, token: token)
            guard serial == exportRequestSerial else { throw CancellationError() }
            try requireExport(after, sid: sid, tenant: tenant)
            let receipt = try TranscriptExportReceipt(generation: ticket, sessionID: sid, tenantID: tenant, format: format, edition: edition, serverVersion: version, data: data)
            exportReceipt = receipt; return receipt.metadata
        } catch {
            if ticket == generation, serial == exportRequestSerial {
                clearExportReceipt()
                if let failure = error as? NativeFailure {
                    switch failure {
                    case .rejected(403, _): invalidateDirectory()
                    case .rejected(404, _), .rejected(410, _): clearSelectedSession()
                    default: break
                    }
                }
            }
            if error is CancellationError { throw CancellationError() }
            if let failure = error as? NativeFailure { throw failure }
            throw NativeFailure.rejected(0, "export_transport_failed")
        }
    }
    func validateExportReceipt(_ receiptID: UUID) throws -> TranscriptExportMetadata {
        guard let receipt = exportReceipt, receipt.metadata.receiptID == receiptID,
              receipt.generation == generation, receipt.metadata.sessionID == sessionID,
              receipt.metadata.tenantID == selectedWorkspaceID, workspaceKnown, !disposed else { throw NativeFailure.rejected(422, "export_receipt_stale") }
        guard bearer != nil, Date() < bearerExpires else { throw NativeFailure.loginRequired }
        guard selectedAccess?.permissions?.read == true, selectedAccess?.permissions?.export == true, selectedAccess?.expired == false,
              receipt.data.count == receipt.metadata.byteCount, receipt.data.count <= TranscriptExportValidation.maximumBytes,
              TranscriptExportValidation.isVersion(receipt.metadata.serverVersion),
              TranscriptExportValidation.digest(receipt.data) == receipt.metadata.localSHA256 else { throw NativeFailure.rejected(403, "export_forbidden") }
        return receipt.metadata
    }
    func authorizeExportCopy(_ receiptID: UUID) async throws -> NativeSnapshot {
        let metadata = try validateExportReceipt(receiptID), ticket = generation, token = bearer
        let fresh = try await snapshot()
        try checkExportIdentity(ticket, sid: metadata.sessionID, tenant: metadata.tenantID, token: token)
        _ = try validateExportReceipt(receiptID)
        try requireExport(fresh, sid: metadata.sessionID, tenant: metadata.tenantID)
        exportCopyAuthorization = (receiptID, fresh.version)
        return fresh
    }
    // MainActor synchronous final commit: authorization -> no await -> withoutOverwriting.
    func saveExportCopy(to destination: URL, receiptID: UUID, authorization: NativeSnapshot) throws {
        defer { clearExportReceipt() }
        let metadata = try validateExportReceipt(receiptID)
        guard exportCopyAuthorization?.receiptID == receiptID, exportCopyAuthorization?.snapshotVersion == authorization.version else { throw NativeFailure.rejected(403, "export_authorization_stale") }
        try requireExport(authorization, sid: metadata.sessionID, tenant: metadata.tenantID)
        try TranscriptExportValidation.destination(destination, format: metadata.format)
        try Task.checkCancellation()
        guard let receipt = exportReceipt else { throw NativeFailure.rejected(422, "export_receipt_stale") }
        do { try receipt.data.write(to: destination, options: [.withoutOverwriting]) }
        catch { throw NativeFailure.rejected(0, "export_save_failed") }
    }
    func logout() async {
        // Build with the original bearer, then clear immediately. No defer may clear a new login.
        let logoutRequest = try? makeRequest("v1/auth/logout", body: [:], authenticated: true)
        resetCredentials()
        if let logoutRequest { _ = try? await transport.data(for: logoutRequest) }
    }
    private func resetCredentials() {
        clearedSnapshotCredentialIdentity = loginCredentialGeneration
        invalidateEventReads()
        loginCredentialGeneration = UUID(); clearedLoginCredentialGeneration = nil; invalidateLoginInventoryRequests()
        managementCredentialGeneration = UUID()
        gateCredentialGeneration = UUID(); gateScopeGeneration = UUID(); invalidateCaptureGateRequests()
        gateAccess = nil; captureGateNeedsFreshSnapshot = true
        invalidateManagementRequests(); invalidateContentRequests(); clearExportReceipt()
        generation = UUID(); bearer = nil; bearerExpires = .distantPast; sessionID = nil
        pendingSession = nil; pendingTracks.removeAll(); selectedAccess = nil; directory = .uncertain
    }
    func clearCredentials() {
        resetCredentials()
        transport.invalidateAndCancel()
    }
    func dispose() {
        disposed = true
        clearCredentials()
    }
}
