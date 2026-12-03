import Foundation

// iOS-owned stop-first NEW-track admission values. No source, transcript or credential payload.
enum CaptureGateError: Error, Sendable {
    case unavailable, busy, conflict, reloadRequired, forbidden, expired, loginRequired, invalidRequest
}
// A received resource denial remains authoritative after the API clears its own selected scope.
struct CaptureGateResourceError: Error, Sendable { let status: Int }

enum CaptureGateValidation {
    static let maximumBytes = 131_072
    static let maximumBodyBytes = 4_096
    static let maximumVersion: Int64 = 9_007_199_254_740_991
    static let maximumExpectedVersion: Int64 = 9_007_199_254_740_990
    static let baselineLifetime: TimeInterval = 300
    static let hintLifetime: TimeInterval = 15
    static func version(_ value: Int64, writing: Bool = false) throws {
        guard (0...(writing ? maximumExpectedVersion : maximumVersion)).contains(value) else { throw CaptureGateError.invalidRequest }
    }
    static func permits(_ access: SessionAccess?, writing: Bool = false) -> Bool {
        guard let access, access.permissions?.read == true, access.permissions?.control == true, access.expiryKnown,
              access.expires_at == nil || DirectoryValidation.now < access.expires_at! else { return false }
        // All-ended is derived from the actual selected snapshot, never inferred from idle.
        // The endpoint still rechecks EVERY track authoritatively inside its transaction.
        return !writing || (access.completed == false && access.state == "idle" && access.allTracksEnded)
    }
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
        guard parts.count <= 2, parts.first == "application/json",
              parts.count == 1 || ["charset=utf-8", "charset=\"utf-8\""].contains(parts[1]) else { throw CaptureGateError.unavailable }
        if let encoding = try single("Content-Encoding", maximum: 32), encoding.lowercased() != "identity" { throw CaptureGateError.unavailable }
        guard response.expectedContentLength <= Int64(maximumBytes) else { throw CaptureGateError.unavailable }
        guard let raw = try single("Content-Length", maximum: 20) else { return nil }
        guard !raw.isEmpty, raw == "0" || raw.utf8.first != 48, raw.utf8.allSatisfy({ (48...57).contains($0) }),
              let count = Int(raw), count <= maximumBytes else { throw CaptureGateError.unavailable }
        return count
    }
    static func decode(_ bytes: Data, session: String) throws -> CaptureGateDocument {
        guard bytes.count <= maximumBytes else { throw CaptureGateError.unavailable }
        do {
            // Reuse the existing Unicode + canonical integer lexical guard; no new generic parser.
            try SessionManagementJSON.validate(bytes)
            let value = try JSONDecoder().decode(CaptureGateDocument.self, from: bytes)
            guard value.sessionID == session else { throw CaptureGateError.unavailable }
            return value
        } catch { throw CaptureGateError.unavailable }
    }
    static func body(_ patch: CaptureGatePatch) throws -> Data {
        let encoder = JSONEncoder(); encoder.outputFormatting = [.sortedKeys]
        let bytes = try encoder.encode(patch)
        guard bytes.count <= maximumBodyBytes else { throw CaptureGateError.invalidRequest }
        return bytes
    }
}

private struct CaptureGateKey: CodingKey {
    let stringValue: String
    var intValue: Int? { nil }
    init?(stringValue: String) { self.stringValue = stringValue }
    init?(intValue: Int) { return nil }
}
struct CaptureGateDocument: Decodable, Sendable {
    let sessionID: String
    let paused: Bool
    let version: Int64
    let scope: String
    let requiresExplicitStart: Bool
    let appliesAfterAllTracksEnded: Bool
    private enum CodingKeys: String, CodingKey {
        case sessionID = "session_id", paused, version, scope
        case requiresExplicitStart = "requires_explicit_start", appliesAfterAllTracksEnded = "applies_after_all_tracks_ended"
    }
    init(from decoder: Decoder) throws {
        let keys = try decoder.container(keyedBy: CaptureGateKey.self)
        let names: Set<String> = ["session_id", "paused", "version", "scope", "requires_explicit_start", "applies_after_all_tracks_ended"]
        guard Set(keys.allKeys.map { $0.stringValue }) == names else { throw CaptureGateError.unavailable }
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sessionID = try c.decode(String.self, forKey: .sessionID); try DirectoryValidation.identifier(sessionID)
        paused = try c.decode(Bool.self, forKey: .paused)
        version = try c.decode(Int64.self, forKey: .version); try CaptureGateValidation.version(version)
        scope = try c.decode(String.self, forKey: .scope)
        requiresExplicitStart = try c.decode(Bool.self, forKey: .requiresExplicitStart)
        appliesAfterAllTracksEnded = try c.decode(Bool.self, forKey: .appliesAfterAllTracksEnded)
        guard scope == "new_tracks_only", requiresExplicitStart, appliesAfterAllTracksEnded else { throw CaptureGateError.unavailable }
    }
}
struct CaptureGatePatch: Encodable, Sendable {
    let expected_version: Int64
    let paused: Bool
    let confirmed: Bool
    init(loaded: CaptureGateDocument, expected: Int64, paused: Bool, confirmed: Bool) throws {
        try CaptureGateValidation.version(expected, writing: true)
        guard confirmed, expected == loaded.version, paused != loaded.paused else { throw CaptureGateError.invalidRequest }
        expected_version = expected; self.paused = paused; self.confirmed = true
    }
    func validate(_ reply: CaptureGateDocument, session: String) throws {
        guard reply.sessionID == session, reply.version == expected_version + 1, reply.paused == paused else { throw CaptureGateError.unavailable }
    }
}
// Immutable opaque loaded OBJECT, not a caller-provided version/token reconstructed from metadata.
// The actor additionally requires exact object identity and its independent captured scope/deadline.
final class CaptureGateLoad: Sendable {
    let document: CaptureGateDocument
    let session: String, tenant: String
    let expiresAt: TimeInterval
    init(document: CaptureGateDocument, session: String, tenant: String, expiresAt: TimeInterval) {
        self.document = document; self.session = session; self.tenant = tenant; self.expiresAt = expiresAt
    }
}
