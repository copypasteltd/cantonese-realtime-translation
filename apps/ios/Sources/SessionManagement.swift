import Foundation

// iOS-owned whitelisted values; no raw response, credential or content body is retained.
enum SessionManagementError: Error { case invalidRequest, invalidResponse, headers, tooLarge, reloadRequired, busy }
enum SessionManagementCard: String, CaseIterable, Identifiable, Sendable {
    case roles, glossary, retention
    var id: String { rawValue }
}
enum SessionRole: String, Codable, CaseIterable, Identifiable, Sendable {
    case viewer, collector, controller
    var id: String { rawValue }
}
enum SessionGlossaryMode: String, CaseIterable, Identifiable, Sendable {
    case inherit, `override`
    var id: String { rawValue }
}
enum SessionManagementValidation {
    static let maximumBytes = 1_048_576
    static let maximumBodyBytes = 65_536
    static let maximumInteger: Int64 = 9_007_199_254_740_991
    static let maximumExpectedVersion: Int64 = 9_007_199_254_740_990
    static func identifier(_ value: String) throws { try DirectoryValidation.identifier(value) }
    static func version(_ value: Int64, minimum: Int64 = 0, writable: Bool = false) throws {
        guard (minimum...(writable ? maximumExpectedVersion : maximumInteger)).contains(value) else { throw SessionManagementError.invalidResponse }
    }
    static func sameText(_ a: String, _ b: String) -> Bool { a.utf8.elementsEqual(b.utf8) }
    static func hash(_ value: String) throws {
        guard value.utf8.count == 64, value.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }) else { throw SessionManagementError.invalidResponse }
        // Syntax only. No canonical digest or cryptographic authenticity verification is claimed.
    }
    static func rows<T: Decodable, K: CodingKey>(_ c: KeyedDecodingContainer<K>, _ key: K, maximum: Int) throws -> [T] {
        var input = try c.nestedUnkeyedContainer(forKey: key)
        if let count = input.count, count > maximum { throw SessionManagementError.invalidResponse }
        var result: [T] = []
        while !input.isAtEnd {
            guard result.count < maximum else { throw SessionManagementError.invalidResponse }
            result.append(try input.decode(T.self))
        }
        return result
    }
    static func headers(_ response: HTTPURLResponse) throws -> Int? {
        func single(_ name: String, maximum: Int) throws -> String? {
            let fields = response.allHeaderFields.filter { String(describing: $0.key).caseInsensitiveCompare(name) == .orderedSame }
            guard fields.count <= 1 else { throw SessionManagementError.headers }
            guard let field = fields.first else { return nil }
            guard let value = field.value as? String, value.utf8.count <= maximum,
                  !value.contains(","), !value.contains("\r"), !value.contains("\n") else { throw SessionManagementError.headers }
            return value
        }
        guard let mime = try single("Content-Type", maximum: 128) else { throw SessionManagementError.headers }
        let parts = mime.lowercased().split(separator: ";", omittingEmptySubsequences: false).map { $0.trimmingCharacters(in: .whitespaces) }
        guard parts.count <= 2, parts.first == "application/json",
              parts.count == 1 || ["charset=utf-8", "charset=\"utf-8\""].contains(parts[1]) else { throw SessionManagementError.headers }
        if let encoding = try single("Content-Encoding", maximum: 32), encoding.lowercased() != "identity" { throw SessionManagementError.headers }
        guard response.expectedContentLength <= Int64(maximumBytes) else { throw SessionManagementError.tooLarge }
        guard let raw = try single("Content-Length", maximum: 20) else { return nil }
        guard !raw.isEmpty, raw == "0" || raw.utf8.first != 48, raw.utf8.allSatisfy({ (48...57).contains($0) }),
              let count = Int(raw), count <= maximumBytes else { throw SessionManagementError.headers }
        return count
    }
    static func body<T: Encodable>(_ value: T) throws -> Data {
        let encoder = JSONEncoder(); encoder.outputFormatting = [.sortedKeys]
        let bytes = try encoder.encode(value)
        guard bytes.count <= maximumBodyBytes else { throw SessionManagementError.tooLarge }
        return bytes
    }
    static func term(_ value: String) throws {
        let normal = value.precomposedStringWithCompatibilityMapping
        guard (1...80).contains(value.unicodeScalars.count), normal.unicodeScalars.count <= 80,
              normal.unicodeScalars.contains(where: { !$0.properties.isWhitespace }),
              value.unicodeScalars.allSatisfy({ scalar in
                  switch scalar.properties.generalCategory {
                  case .control, .format, .surrogate, .lineSeparator, .paragraphSeparator: return false
                  default: return true
                  }
              }) else { throw SessionManagementError.invalidRequest }
    }
    static func terms(_ entries: [SessionGlossaryEntry]) throws {
        guard entries.count <= 50 else { throw SessionManagementError.invalidRequest }
        var asciiSources = Set<String>(), exactSources = Set<Data>(), total = 0
        for entry in entries {
            try term(entry.source); try term(entry.target)
            let normalized = entry.source.precomposedStringWithCompatibilityMapping.trimmingCharacters(in: .whitespacesAndNewlines)
            guard exactSources.insert(Data(normalized.utf8)).inserted else { throw SessionManagementError.invalidRequest }
            if normalized.utf8.allSatisfy({ $0 < 128 }) {
                guard asciiSources.insert(normalized.lowercased()).inserted else { throw SessionManagementError.invalidRequest }
            }
            // ASCII duplicate checks are conservative. Swift lowercase is NOT Python Unicode casefold.
            // Non-ASCII casefold collisions remain server-authoritative; never certify client parity.
            total += entry.source.unicodeScalars.count + entry.target.unicodeScalars.count
            guard total <= 4000 else { throw SessionManagementError.invalidRequest }
        }
    }
    static func parseGlossary(_ text: String) throws -> [SessionGlossaryEntry] {
        if text.isEmpty { return [] }
        let lines = text.split(separator: "\n", omittingEmptySubsequences: false)
        guard lines.count <= 50 else { throw SessionManagementError.invalidRequest }
        let entries = try lines.map { line -> SessionGlossaryEntry in
            let fields = line.split(separator: "\t", omittingEmptySubsequences: false)
            guard fields.count == 2 else { throw SessionManagementError.invalidRequest }
            return try SessionGlossaryEntry(source: String(fields[0]), target: String(fields[1]))
        }
        try terms(entries); return entries
    }
    static func formatGlossary(_ entries: [SessionGlossaryEntry]) -> String { entries.map { $0.source + "\t" + $0.target }.joined(separator: "\n") }
    static func sameTerms(_ a: [SessionGlossaryEntry]?, _ b: [SessionGlossaryEntry]?) -> Bool {
        switch (a, b) {
        case (nil, nil): return true
        case let (a?, b?): return a.count == b.count && zip(a, b).allSatisfy { sameText($0.0.source, $0.1.source) && sameText($0.0.target, $0.1.target) }
        default: return false
        }
    }
    static func retentionDays(_ text: String) throws -> Int {
        guard (1...3).contains(text.utf8.count), text == "0" || text.utf8.first != 48,
              text.utf8.allSatisfy({ (48...57).contains($0) }), let days = Int(text), (0...365).contains(days) else { throw SessionManagementError.invalidRequest }
        return days
    }
    static func permits(_ access: SessionAccess?) -> Bool {
        guard let access, access.permissions?.owner == true, access.permissions?.read == true, access.expiryKnown else { return false }
        return access.expires_at == nil || DirectoryValidation.now < access.expires_at!
    }
}

// Reject fractional/exponent spellings for integer fields before typed decoding. JSONDecoder
// remains responsible for JSON grammar. This bounded lexical pass also covers fresh authority.
enum SessionManagementJSON {
    static func validate(_ data: Data) throws {
        try SnapshotJSON.validateUnicode(data)
        let bytes = [UInt8](data)
        let integerKeys: Set<String> = ["version", "revoked", "retention_days", "expected_version", "page_size"]
        var index = 0
        while index < bytes.count {
            guard bytes[index] == 34 else { index += 1; continue }
            let start = index; index += 1
            while index < bytes.count {
                if bytes[index] == 92 { index += 2; continue }
                if bytes[index] == 34 { break }; index += 1
            }
            guard index < bytes.count else { throw SessionManagementError.invalidResponse }
            let end = index; index += 1
            var next = index
            while next < bytes.count, [9, 10, 13, 32].contains(bytes[next]) { next += 1 }
            guard next < bytes.count, bytes[next] == 58 else { continue }
            let key = try JSONDecoder().decode(String.self, from: Data(bytes[start...end]))
            next += 1
            while next < bytes.count, [9, 10, 13, 32].contains(bytes[next]) { next += 1 }
            guard integerKeys.contains(key), next < bytes.count, bytes[next] == 45 || (48...57).contains(bytes[next]) else { continue }
            var finish = next
            while finish < bytes.count, ![9, 10, 13, 32, 44, 93, 125].contains(bytes[finish]) { finish += 1 }
            let raw = Array(bytes[next..<finish])
            guard !raw.isEmpty, raw.allSatisfy({ (48...57).contains($0) }), raw.count == 1 || raw.first != 48 else { throw SessionManagementError.invalidResponse }
        }
    }
}

struct SessionRoleRow: Sendable, Identifiable {
    let userID: String, role: SessionRole, revoked: Bool, version: Int64
    var id: String { userID + ":" + role.rawValue }
    private enum CodingKeys: String, CodingKey { case userID = "user_id", role, revoked, version }
    init(from decoder: Decoder, saved: Bool) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        userID = try c.decode(String.self, forKey: .userID); try SessionManagementValidation.identifier(userID)
        role = try c.decode(SessionRole.self, forKey: .role)
        version = try c.decode(Int64.self, forKey: .version); try SessionManagementValidation.version(version, minimum: 1)
        if saved { revoked = try c.decode(Bool.self, forKey: .revoked) }
        else {
            let flag = try c.decode(Int.self, forKey: .revoked)
            guard flag == 0 || flag == 1 else { throw SessionManagementError.invalidResponse }; revoked = flag == 1
        }
    }
}
private struct SessionListedRole: Decodable { let value: SessionRoleRow; init(from decoder: Decoder) throws { value = try SessionRoleRow(from: decoder, saved: false) } }
struct SessionRolesDocument: Decodable, Sendable {
    let roles: [SessionRoleRow]
    let page: RolePages?
    let receiptID = UUID() // Exact immutable document identity, independent of row CAS and directory pin.
    init(roles: [SessionRoleRow], page: RolePages? = nil) { self.roles = roles; self.page = page }
    private enum CodingKeys: String, CodingKey { case roles }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let rows: [SessionListedRole] = try SessionManagementValidation.rows(c, .roles, maximum: 200)
        roles = rows.map { $0.value }; page = nil // Legacy parser only; the UI load uses SessionRolePageDocument.
        guard Set(roles.map { $0.id }).count == roles.count else { throw SessionManagementError.invalidResponse }
    }
}
struct SessionRoleReply: Decodable, Sendable {
    let role: SessionRoleRow
    private enum CodingKeys: String, CodingKey { case role }
    init(from decoder: Decoder) throws { let c = try decoder.container(keyedBy: CodingKeys.self); role = try SessionRoleRow(from: c.superDecoder(forKey: .role), saved: true) }
}
struct SessionRolePatch: Encodable, Sendable {
    let user_id: String, role: SessionRole, revoked: Bool, expected_version: Int64
    init(userID: String, role: SessionRole, revoked: Bool, expected: Int64, confirmed: Bool) throws {
        try SessionManagementValidation.identifier(userID); try SessionManagementValidation.version(expected, writable: true)
        guard confirmed else { throw SessionManagementError.invalidRequest }
        user_id = userID; self.role = role; self.revoked = revoked; expected_version = expected
    }
    func validate(_ row: SessionRoleRow) throws {
        guard SessionManagementValidation.sameText(row.userID, user_id), row.role == role, row.revoked == revoked,
              row.version == expected_version + 1 else { throw SessionManagementError.invalidResponse }
    }
}
struct SessionGlossaryEntry: Codable, Sendable {
    let source: String, target: String
    private enum CodingKeys: String, CodingKey { case source, target }
    init(source: String, target: String) throws { try SessionManagementValidation.term(source); try SessionManagementValidation.term(target); self.source = source; self.target = target }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        try self.init(source: c.decode(String.self, forKey: .source), target: c.decode(String.self, forKey: .target))
    }
}
struct SessionEffectiveGlossary: Decodable, Sendable {
    let version: String, entries: [SessionGlossaryEntry], content_hash: String
    private enum CodingKeys: String, CodingKey { case version, entries, content_hash }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        version = try c.decode(String.self, forKey: .version); content_hash = try c.decode(String.self, forKey: .content_hash)
        try SessionManagementValidation.hash(content_hash)
        entries = try SessionManagementValidation.rows(c, .entries, maximum: 50); try SessionManagementValidation.terms(entries)
    }
    func validateVersion(session: Int64) throws {
        let parts = version.split(separator: "/", omittingEmptySubsequences: false)
        guard parts.count == 2, parts[0].hasPrefix("tenant"), parts[1].hasPrefix("session") else { throw SessionManagementError.invalidResponse }
        func number(_ part: Substring, prefix: Int) throws -> Int64 {
            let digits = part.dropFirst(prefix)
            guard !digits.isEmpty, digits == "0" || digits.first != "0", digits.utf8.allSatisfy({ (48...57).contains($0) }), let value = Int64(digits) else { throw SessionManagementError.invalidResponse }
            try SessionManagementValidation.version(value); return value
        }
        _ = try number(parts[0], prefix: 6)
        guard try number(parts[1], prefix: 7) == session else { throw SessionManagementError.invalidResponse }
    }
}
struct SessionGlossaryDocument: Decodable, Sendable {
    let version: Int64, entries: [SessionGlossaryEntry]?, content_hash: String, `override`: Bool
    let effective: SessionEffectiveGlossary, applies_to: String
    private enum CodingKeys: String, CodingKey { case version, entries, content_hash, `override`, effective, applies_to }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        version = try c.decode(Int64.self, forKey: .version); try SessionManagementValidation.version(version)
        guard c.contains(.entries) else { throw SessionManagementError.invalidResponse }
        entries = try c.decodeNil(forKey: .entries) ? nil : SessionManagementValidation.rows(c, .entries, maximum: 50)
        if let entries { try SessionManagementValidation.terms(entries) }
        content_hash = try c.decode(String.self, forKey: .content_hash); try SessionManagementValidation.hash(content_hash)
        self.override = try c.decode(Bool.self, forKey: .override); effective = try c.decode(SessionEffectiveGlossary.self, forKey: .effective)
        applies_to = try c.decode(String.self, forKey: .applies_to)
        try effective.validateVersion(session: version)
        guard self.override == (entries != nil), applies_to == "future_segments",
              !self.override || (SessionManagementValidation.sameTerms(entries, effective.entries) && content_hash == effective.content_hash) else { throw SessionManagementError.invalidResponse }
    }
}
struct SessionGlossaryPatch: Encodable, Sendable {
    let expected_version: Int64, entries: [SessionGlossaryEntry]?, allow_active = false
    private enum CodingKeys: String, CodingKey { case expected_version, entries, allow_active }
    init(expected: Int64, entries: [SessionGlossaryEntry]?) throws {
        try SessionManagementValidation.version(expected, writable: true); if let entries { try SessionManagementValidation.terms(entries) }
        expected_version = expected; self.entries = entries
    }
    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(expected_version, forKey: .expected_version); try c.encode(allow_active, forKey: .allow_active)
        if let entries { try c.encode(entries, forKey: .entries) } else { try c.encodeNil(forKey: .entries) }
    }
    func validate(_ value: SessionGlossaryDocument) throws {
        guard value.version == expected_version + 1, SessionManagementValidation.sameTerms(entries, value.entries) else { throw SessionManagementError.invalidResponse }
    }
}
struct SessionRetentionDocument: Decodable, Sendable {
    static let requiredContracts: Set<String> = ["database_backups", "exported_files", "object_storage", "physical_sqlite_erasure"]
    let session_id: String, retention_days: Int, expires_at: Double?, version: Int64
    let completed: Bool, exists: Bool, expired: Bool, blocked: Bool, accessible: Bool
    let original_audio_stored: Bool, deletion_scope: String, needs_contract: [String]
    private enum CodingKeys: String, CodingKey { case session_id, retention_days, expires_at, version, completed, exists, expired, blocked, accessible, original_audio_stored, deletion_scope, needs_contract }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        session_id = try c.decode(String.self, forKey: .session_id); try SessionManagementValidation.identifier(session_id)
        retention_days = try c.decode(Int.self, forKey: .retention_days)
        guard (0...365).contains(retention_days), c.contains(.expires_at) else { throw SessionManagementError.invalidResponse }
        if try c.decodeNil(forKey: .expires_at) { expires_at = nil }
        else { let value = try c.decode(Double.self, forKey: .expires_at); guard value.isFinite else { throw SessionManagementError.invalidResponse }; expires_at = value }
        version = try c.decode(Int64.self, forKey: .version); try SessionManagementValidation.version(version, minimum: 1)
        completed = try c.decode(Bool.self, forKey: .completed); exists = try c.decode(Bool.self, forKey: .exists)
        expired = try c.decode(Bool.self, forKey: .expired); blocked = try c.decode(Bool.self, forKey: .blocked); accessible = try c.decode(Bool.self, forKey: .accessible)
        original_audio_stored = try c.decode(Bool.self, forKey: .original_audio_stored); deletion_scope = try c.decode(String.self, forKey: .deletion_scope)
        needs_contract = try SessionManagementValidation.rows(c, .needs_contract, maximum: 4)
        guard exists, !original_audio_stored, deletion_scope == "local_sqlite_content", needs_contract.count == 4,
              Set(needs_contract) == Self.requiredContracts, accessible == !(expired || blocked), !expired || expires_at != nil else { throw SessionManagementError.invalidResponse }
    }
    func validate(session: String) throws { guard SessionManagementValidation.sameText(session_id, session) else { throw SessionManagementError.invalidResponse } }
    var contentUnavailable: Bool { expired || blocked || !accessible || (expires_at.map { DirectoryValidation.now >= $0 } ?? false) }
}
struct SessionRetentionPatch: Encodable, Sendable {
    let retention_days: Int, expected_version: Int64
    init(days: Int, expected: Int64) throws {
        guard (0...365).contains(days) else { throw SessionManagementError.invalidRequest }
        try SessionManagementValidation.version(expected, minimum: 1, writable: true); retention_days = days; expected_version = expected
    }
    func validate(_ value: SessionRetentionDocument, session: String) throws {
        try value.validate(session: session)
        guard value.version == expected_version + 1, value.retention_days == retention_days else { throw SessionManagementError.invalidResponse }
    }
}

// Fresh bounded metadata projection only: no title, caption, provider or capture authority.
struct SessionManagementAuthority: Decodable, Sendable {
    private struct Track: Decodable, Sendable {
        let id: String, state: String
        private enum CodingKeys: String, CodingKey { case id, state }
        init(from decoder: Decoder) throws { let c = try decoder.container(keyedBy: CodingKeys.self); id = try c.decode(String.self, forKey: .id); state = try c.decode(String.self, forKey: .state); try SessionManagementValidation.identifier(id); try SessionManagementValidation.identifier(state) }
    }
    let id: String, tenantID: String, permissions: SessionPermissions, expiresAt: Double?, completed: Bool, state: String
    private let tracks: [Track]
    private enum CodingKeys: String, CodingKey { case id, permissions, version, completed, state, tracks; case tenantID = "tenant_id", expiresAt = "expires_at" }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id); tenantID = try c.decode(String.self, forKey: .tenantID)
        try SessionManagementValidation.identifier(id); try SessionManagementValidation.identifier(tenantID)
        permissions = try c.decode(SessionPermissions.self, forKey: .permissions)
        completed = try c.decode(Bool.self, forKey: .completed); state = try c.decode(String.self, forKey: .state); try SessionManagementValidation.identifier(state)
        try SessionManagementValidation.version(c.decode(Int64.self, forKey: .version), minimum: 1)
        guard c.contains(.expiresAt) else { throw SessionManagementError.invalidResponse }; expiresAt = try DirectoryValidation.expiry(c, .expiresAt)
        tracks = try SessionManagementValidation.rows(c, .tracks, maximum: 100)
        guard Set(tracks.map { $0.id }).count == tracks.count else { throw SessionManagementError.invalidResponse }
    }
    func authorize(session: String, tenant: String, writing: Bool, glossary: Bool) throws {
        guard SessionManagementValidation.sameText(id, session), SessionManagementValidation.sameText(tenantID, tenant) else { throw SessionManagementError.invalidResponse }
        guard permissions.owner, permissions.read else { throw NativeAPI.APIError.rejected(403) }
        guard expiresAt == nil || DirectoryValidation.now < expiresAt! else { throw NativeAPI.APIError.rejected(410) }
        if writing {
            guard state == "idle", tracks.allSatisfy({ $0.state == "ended" }), !glossary || !completed else { throw NativeAPI.APIError.rejected(409) }
        }
    }
}
enum SessionManagementDocument: Sendable {
    case roles(SessionRolesDocument), glossary(SessionGlossaryDocument), retention(SessionRetentionDocument)
    var card: SessionManagementCard { switch self { case .roles: return .roles; case .glossary: return .glossary; case .retention: return .retention } }
}
struct SessionManagementLoad: Sendable {
    let token: UUID, session: String, tenant: String, document: SessionManagementDocument
    let expiresAt: TimeInterval?
    init(token: UUID, session: String, tenant: String, document: SessionManagementDocument, expiresAt: TimeInterval? = nil) {
        self.token = token; self.session = session; self.tenant = tenant; self.document = document; self.expiresAt = expiresAt
    }
}
