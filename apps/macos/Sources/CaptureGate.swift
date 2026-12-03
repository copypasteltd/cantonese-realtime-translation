import Foundation

// App-owned memory-only policy. This does not attest that a source has stopped.
enum CaptureGateError: String, LocalizedError {
    case unavailable, busy, conflict, reloadRequired, forbidden, notFound, expired, loginRequired
    var errorDescription: String? {
        switch self {
        case .unavailable: return "Capture gate unavailable or invalid. Load explicitly."
        case .busy: return "Stop sources and finish other operations before using the capture gate."
        case .conflict: return "Capture gate conflicted. Load explicitly before another Save."
        case .reloadRequired: return "Load the capture gate explicitly before another Save."
        case .forbidden: return "Capture gate access denied. Private session data cleared."
        case .notFound: return "Selected session unavailable. Private session data cleared."
        case .expired: return "Selected session expired. Private session data cleared."
        case .loginRequired: return "Sign in again. Current credential ended."
        }
    }
    var authorityFailure: NativeFailure? {
        switch self {
        case .loginRequired: return .loginRequired
        case .forbidden: return .rejected(403, "capture_gate_forbidden")
        case .notFound: return .rejected(404, "capture_gate_not_found")
        case .expired: return .rejected(410, "capture_gate_expired")
        default: return nil
        }
    }
}

enum CaptureGateValidation {
    static let maximumBytes = 128 * 1024
    static let maximumBodyBytes = 4096
    static let maximumVersion = 9_007_199_254_740_991
    static let maximumExpectedVersion = maximumVersion - 1
    static func identifier(_ value: String) throws { try TranscriptContentValidation.identifier(value) }
    static func headers(_ response: HTTPURLResponse) throws -> Int? {
        func single(_ name: String, maximum: Int) throws -> String? {
            let fields = response.allHeaderFields.filter { String(describing: $0.key).caseInsensitiveCompare(name) == .orderedSame }
            guard fields.count <= 1 else { throw CaptureGateError.unavailable }
            guard let field = fields.first else { return nil }
            guard let value = field.value as? String, value.utf8.count <= maximum,
                  !value.contains(","), !value.contains("\r"), !value.contains("\n") else { throw CaptureGateError.unavailable }
            return value
        }
        guard let mime = try single("Content-Type", maximum: 128) else { throw CaptureGateError.unavailable }
        let parts = mime.lowercased().split(separator: ";", omittingEmptySubsequences: false).map { $0.trimmingCharacters(in: .whitespaces) }
        guard parts.first == "application/json", parts.count <= 2,
              parts.count == 1 || ["charset=utf-8", "charset=\"utf-8\""].contains(parts[1]) else { throw CaptureGateError.unavailable }
        if let encoding = try single("Content-Encoding", maximum: 32), encoding.lowercased() != "identity" { throw CaptureGateError.unavailable }
        guard response.expectedContentLength <= Int64(maximumBytes) else { throw CaptureGateError.unavailable }
        guard let raw = try single("Content-Length", maximum: 20) else { return nil }
        return try SessionManagementValidation.decimal(raw, maximum: maximumBytes)
    }
    static func document(_ data: Data, sessionID: String) throws -> CaptureGateDocument {
        guard data.count <= maximumBytes, String(data: data, encoding: .utf8) != nil else { throw CaptureGateError.unavailable }
        // Reuse the existing bounded lexical/Unicode/duplicate-key guard. No generic parser change.
        try SessionManagementValidation.validateJSON(data)
        let value = try JSONDecoder().decode(CaptureGateDocument.self, from: data)
        guard value.sessionID == sessionID else { throw CaptureGateError.unavailable }
        return value
    }
    static func body(expected: Int, paused: Bool, confirmed: Bool) throws -> Data {
        guard (0...maximumExpectedVersion).contains(expected), confirmed else { throw CaptureGateError.reloadRequired }
        let value = try JSONSerialization.data(withJSONObject: ["expected_version": expected, "paused": paused, "confirmed": true], options: [.sortedKeys])
        guard value.count <= maximumBodyBytes else { throw CaptureGateError.unavailable }
        return value // Actual UTF8 bytes bounded BEFORE any HTTP.
    }
    static func readControl(_ value: NativeSnapshot?, tenantID: String, sessionID: String) -> Bool {
        guard let value, value.id == sessionID, value.permissions?.read == true, value.permissions?.control == true,
              value.expiryKnown, !value.expired, (try? value.validateScope(selected: tenantID)) != nil else { return false }
        // Redacted nonowner tenant omission is valid; present mismatch has already failed validation.
        return true
    }
    static func mutationAllowed(_ value: NativeSnapshot?) -> Bool {
        value?.completed == false && value?.state == "idle" && value?.tracks.allSatisfy({ $0.state == "ended" }) == true
    }
}

struct CaptureGateDocument: Decodable {
    let sessionID: String
    let paused: Bool
    let version: Int
    let scope: String
    let requiresExplicitStart: Bool
    let appliesAfterAllTracksEnded: Bool
    private struct Key: CodingKey {
        let stringValue: String
        let intValue: Int? = nil
        init?(stringValue: String) { self.stringValue = stringValue }
        init?(intValue: Int) { return nil }
    }
    enum CodingKeys: String, CodingKey {
        case sessionID = "session_id", paused, version, scope
        case requiresExplicitStart = "requires_explicit_start", appliesAfterAllTracksEnded = "applies_after_all_tracks_ended"
    }
    init(from decoder: Decoder) throws {
        let all = try decoder.container(keyedBy: Key.self)
        guard Set(all.allKeys.map { $0.stringValue }) == Set(["session_id", "paused", "version", "scope", "requires_explicit_start", "applies_after_all_tracks_ended"]) else { throw CaptureGateError.unavailable }
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sessionID = try c.decode(String.self, forKey: .sessionID)
        paused = try c.decode(Bool.self, forKey: .paused)
        version = try c.decode(Int.self, forKey: .version)
        scope = try c.decode(String.self, forKey: .scope)
        requiresExplicitStart = try c.decode(Bool.self, forKey: .requiresExplicitStart)
        appliesAfterAllTracksEnded = try c.decode(Bool.self, forKey: .appliesAfterAllTracksEnded)
        try CaptureGateValidation.identifier(sessionID)
        guard (0...CaptureGateValidation.maximumVersion).contains(version), scope == "new_tracks_only",
              requiresExplicitStart == true, appliesAfterAllTracksEnded == true else { throw CaptureGateError.unavailable }
    }
    func validateReceipt(sessionID: String, paused: Bool, expected: Int) throws {
        guard expected < CaptureGateValidation.maximumVersion, self.sessionID == sessionID,
              self.paused == paused, version == expected + 1 else { throw CaptureGateError.unavailable }
    }
}

// A receipt removes capture authority, preserving read/control and known expiry.
extension SessionPermissions {
    init(withoutCapture value: SessionPermissions) {
        read = value.read; capture = false; control = value.control; owner = value.owner; export = value.export; edit = value.edit
    }
}
extension NativeSnapshot {
    func applyingCaptureGateReceipt(_ value: CaptureGateDocument) throws -> NativeSnapshot {
        guard value.sessionID == id else { throw CaptureGateError.unavailable }
        var next = try NativeSnapshot(id: id, title: title, version: version, state: state, completed: completed,
            segments: segments, tracks: tracks, capabilities: capabilities, partialSegments: partialSegments,
            tenantID: tenantID, permissions: permissions.map { SessionPermissions(withoutCapture: $0) }, expiresAt: expiresAt, capturePaused: value.paused)
        next.expiryKnown = expiryKnown
        return next // Never derives capture=true from paused=false; session version stays unchanged.
    }
}

// Opaque object identity is checked by the API, not only a copyable version/token value.
final class CaptureGateLoad {
    let sessionID: String
    let tenantID: String
    let expiresAt: Date
    let document: CaptureGateDocument
    init(sessionID: String, tenantID: String, expiresAt: Date, document: CaptureGateDocument) {
        self.sessionID = sessionID; self.tenantID = tenantID; self.expiresAt = expiresAt; self.document = document
    }
}
