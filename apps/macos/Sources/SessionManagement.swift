import Foundation

// App-owned typed, memory-only management projections. Unknown fields are discarded.
enum SessionManagementCard: String, CaseIterable, Identifiable {
    case roles, glossary, retention
    var id: String { rawValue }
}
enum SessionGrantRole: String, CaseIterable, Decodable, Identifiable {
    case viewer, collector, controller
    var id: String { rawValue }
}
enum SessionGlossaryMode: String, CaseIterable, Identifiable {
    case inherit
    case overrideTerms = "override"
    var id: String { rawValue }
}

enum SessionManagementValidation {
    static let maximumBytes = 1 * 1024 * 1024
    static let maximumBodyBytes = 65_536
    static let maximumVersion = 9_007_199_254_740_991
    static let maximumExpectedVersion = maximumVersion - 1
    static let needsContract = Set(["database_backups", "exported_files", "object_storage", "physical_sqlite_erasure"])
    static func identifier(_ value: String) throws { try TranscriptContentValidation.identifier(value) }
    static func integer(_ value: Int, minimum: Int = 0, maximum: Int = maximumVersion) throws {
        guard value >= minimum, value <= maximum else { throw NativeFailure.invalidResponse }
    }
    static func sameText(_ left: String, _ right: String) -> Bool { left.utf8.elementsEqual(right.utf8) }
    static func hash(_ value: String) throws {
        guard value.utf8.count == 64, value.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }) else { throw NativeFailure.invalidResponse }
        // Syntax only. This does not authenticate a hash or recompute a canonical digest.
    }
    static func decimal(_ value: String, maximum: Int) throws -> Int {
        guard !value.isEmpty, value.utf8.count <= 16, value.utf8.allSatisfy({ (48...57).contains($0) }),
              value == "0" || value.utf8.first != 48, let result = Int(value), result <= maximum else { throw NativeFailure.invalidResponse }
        return result
    }
    static func retentionDays(_ value: String) throws -> Int { try decimal(value, maximum: 365) }
    static func term(_ value: String) throws {
        let normalized = value.precomposedStringWithCompatibilityMapping // NFKC for validation only.
        let forbidden: Set<Unicode.GeneralCategory> = [.control, .format, .surrogate, .lineSeparator, .paragraphSeparator]
        guard (1...80).contains(value.unicodeScalars.count), (1...80).contains(normalized.unicodeScalars.count),
              value.unicodeScalars.allSatisfy({ !forbidden.contains($0.properties.generalCategory) }),
              !normalized.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { throw NativeFailure.invalidResponse }
    }
    static func entries(_ entries: [SessionGlossaryEntry]) throws {
        guard entries.count <= 50 else { throw NativeFailure.invalidResponse }
        var total = 0, asciiKeys = Set<String>()
        for entry in entries {
            try term(entry.source); try term(entry.target)
            total += entry.source.unicodeScalars.count + entry.target.unicodeScalars.count
            let normalized = entry.source.precomposedStringWithCompatibilityMapping.trimmingCharacters(in: .whitespacesAndNewlines)
            // Conservatively detect ASCII collisions only. lowercased is NOT exact Unicode casefold.
            if normalized.unicodeScalars.allSatisfy({ $0.value < 128 }) {
                guard asciiKeys.insert(normalized.lowercased()).inserted else { throw NativeFailure.invalidResponse }
            }
        }
        guard total <= 4000 else { throw NativeFailure.invalidResponse }
        // Non-ASCII collision decisions remain server authority (NFKC/strip/Python casefold).
    }
    static func sameEntries(_ left: [SessionGlossaryEntry]?, _ right: [SessionGlossaryEntry]?) -> Bool {
        switch (left, right) {
        case (nil, nil): return true
        case let (left?, right?):
            return left.count == right.count && zip(left, right).allSatisfy { sameText($0.0.source, $0.1.source) && sameText($0.0.target, $0.1.target) }
        default: return false
        }
    }
    static func parseGlossaryText(_ text: String) throws -> [SessionGlossaryEntry] {
        if text.isEmpty { return [] } // An explicit empty override, never inheritance.
        guard text.utf8.count <= maximumBodyBytes else { throw NativeFailure.invalidResponse }
        var result: [SessionGlossaryEntry] = []
        for line in text.components(separatedBy: "\n") {
            let cells = line.components(separatedBy: "\t")
            guard cells.count == 2, result.count < 50 else { throw NativeFailure.invalidResponse }
            result.append(SessionGlossaryEntry(source: cells[0], target: cells[1]))
        }
        try entries(result); return result // Original spelling/order/whitespace is preserved.
    }
    static func formatGlossaryText(_ entries: [SessionGlossaryEntry]) -> String { entries.map { $0.source + "\t" + $0.target }.joined(separator: "\n") }
    static func array<T: Decodable, K: CodingKey>(_ type: T.Type, from c: KeyedDecodingContainer<K>, key: K, maximum: Int) throws -> [T] {
        var values = try c.nestedUnkeyedContainer(forKey: key)
        if let count = values.count, count > maximum { throw NativeFailure.invalidResponse }
        var rows: [T] = []
        while !values.isAtEnd {
            guard rows.count < maximum else { throw NativeFailure.invalidResponse }
            rows.append(try values.decode(T.self))
        }
        return rows
    }
    static func headers(_ response: HTTPURLResponse) throws -> Int? {
        func single(_ name: String, maximum: Int) throws -> String? {
            let fields = response.allHeaderFields.filter { String(describing: $0.key).caseInsensitiveCompare(name) == .orderedSame }
            guard fields.count <= 1 else { throw NativeFailure.invalidResponse }
            guard let field = fields.first else { return nil }
            guard let value = field.value as? String, value.utf8.count <= maximum,
                  !value.contains(","), !value.contains("\r"), !value.contains("\n") else { throw NativeFailure.invalidResponse }
            return value
        }
        guard let mime = try single("Content-Type", maximum: 128) else { throw NativeFailure.invalidResponse }
        let parts = mime.lowercased().split(separator: ";", omittingEmptySubsequences: false).map { $0.trimmingCharacters(in: .whitespaces) }
        guard parts.first == "application/json", parts.count <= 2,
              parts.count == 1 || ["charset=utf-8", "charset=\"utf-8\""].contains(parts[1]) else { throw NativeFailure.invalidResponse }
        if let encoding = try single("Content-Encoding", maximum: 32), encoding.lowercased() != "identity" { throw NativeFailure.invalidResponse }
        guard response.expectedContentLength <= Int64(maximumBytes) else { throw NativeFailure.invalidResponse }
        guard let raw = try single("Content-Length", maximum: 20) else { return nil }
        return try decimal(raw, maximum: maximumBytes) // Canonical decimal, no leading zero/space/sign.
    }
    static func body(_ value: [String: Any]) throws -> Data {
        let data = try JSONSerialization.data(withJSONObject: value, options: [.sortedKeys])
        guard data.count <= maximumBodyBytes else { throw NativeFailure.rejected(413, "manage_too_large") }
        return data // Preflight before even the fresh authority HTTP request.
    }
    static func validateJSON(_ data: Data) throws {
        guard data.count <= maximumBytes, String(data: data, encoding: .utf8) != nil else { throw NativeFailure.invalidResponse }
        var wire = SessionManagementJSONWire(bytes: Array(data)); try wire.validate()
    }
}

// Reject decimal/exponent spelling for integer fields before JSONDecoder can coerce 1.0.
// This bounded JSON walk also rejects duplicate object keys and nesting beyond 64.
private struct SessionManagementJSONWire {
    let bytes: [UInt8]
    var offset = 0
    let integers: Set<String> = ["version", "retention_days", "revoked", "page_size", "revision", "source_revision", "start_ms", "end_ms", "epoch", "sample_rate"]
    mutating func space() { while offset < bytes.count && [9, 10, 13, 32].contains(bytes[offset]) { offset += 1 } }
    mutating func take(_ byte: UInt8) throws {
        guard offset < bytes.count, bytes[offset] == byte else { throw NativeFailure.invalidResponse }; offset += 1
    }
    mutating func string() throws -> String {
        let start = offset; try take(34)
        while offset < bytes.count {
            let byte = bytes[offset]; offset += 1
            if byte == 92 { guard offset < bytes.count else { throw NativeFailure.invalidResponse }; offset += 1 }
            else if byte == 34 { return try JSONDecoder().decode(String.self, from: Data(bytes[start..<offset])) }
        }
        throw NativeFailure.invalidResponse
    }
    mutating func value(key: String? = nil, depth: Int) throws {
        space(); guard depth <= 64, offset < bytes.count else { throw NativeFailure.invalidResponse }
        switch bytes[offset] {
        case 123:
            offset += 1; space(); var keys = Set<Data>()
            if offset < bytes.count, bytes[offset] == 125 { offset += 1; return }
            while true {
                let key = try string(); guard keys.insert(Data(key.utf8)).inserted else { throw NativeFailure.invalidResponse }
                space(); try take(58); try value(key: key, depth: depth + 1); space()
                if offset < bytes.count, bytes[offset] == 125 { offset += 1; return }
                try take(44); space()
            }
        case 91:
            offset += 1; space()
            if offset < bytes.count, bytes[offset] == 93 { offset += 1; return }
            while true {
                try value(depth: depth + 1); space()
                if offset < bytes.count, bytes[offset] == 93 { offset += 1; return }; try take(44)
            }
        case 34: _ = try string()
        case 116: for byte in "true".utf8 { try take(byte) }
        case 102: for byte in "false".utf8 { try take(byte) }
        case 110: for byte in "null".utf8 { try take(byte) }
        default:
            let start = offset
            while offset < bytes.count && ![9, 10, 13, 32, 44, 93, 125].contains(bytes[offset]) { offset += 1 }
            guard offset > start else { throw NativeFailure.invalidResponse }
            let token = String(decoding: bytes[start..<offset], as: UTF8.self)
            if let key, integers.contains(key) {
                guard token == "0" || (token.utf8.first.map { (49...57).contains($0) } == true && token.utf8.allSatisfy({ (48...57).contains($0) })) else { throw NativeFailure.invalidResponse }
            }
            _ = try JSONDecoder().decode(Double.self, from: Data(bytes[start..<offset]))
        }
    }
    mutating func validate() throws { try value(depth: 0); space(); guard offset == bytes.count else { throw NativeFailure.invalidResponse } }
}

struct SessionManagementLoad<Value> {
    let token: UUID
    let sessionID: String
    let tenantID: String
    let expiresAt: Date
    let document: Value
}

struct SessionRoleRow: Decodable, Identifiable {
    let userID: String
    let role: SessionGrantRole
    let revoked: Bool
    let version: Int
    var id: String { userID + "/" + role.rawValue }
    enum CodingKeys: String, CodingKey { case userID = "user_id", role, revoked, version }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        userID = try c.decode(String.self, forKey: .userID); role = try c.decode(SessionGrantRole.self, forKey: .role)
        let raw = try c.decode(Int.self, forKey: .revoked) // GET SQLite actual int 0/1, never Bool/string.
        guard raw == 0 || raw == 1 else { throw NativeFailure.invalidResponse }; revoked = raw == 1
        version = try c.decode(Int.self, forKey: .version)
        try SessionManagementValidation.identifier(userID); try SessionManagementValidation.integer(version, minimum: 1)
    }
    init(userID: String, role: SessionGrantRole, revoked: Bool, version: Int) { self.userID = userID; self.role = role; self.revoked = revoked; self.version = version }
}
struct SessionRoleDocument: Decodable {
    let roles: [SessionRoleRow]
    let page: RolePages?
    init(roles: [SessionRoleRow], page: RolePages? = nil) { self.roles = roles; self.page = page }
    enum CodingKeys: String, CodingKey { case roles }
    init(from decoder: Decoder) throws {
        // Legacy 200-row compatibility decoder only. Actual role-card reads require RolePages.WireDocument.
        let c = try decoder.container(keyedBy: CodingKeys.self)
        roles = try SessionManagementValidation.array(SessionRoleRow.self, from: c, key: .roles, maximum: 200)
        var seen = Set<String>()
        guard roles.allSatisfy({ seen.insert($0.id).inserted }) else { throw NativeFailure.invalidResponse }
        page = nil
    }
}
struct SessionRoleReply: Decodable {
    let role: SessionRoleRow
    enum CodingKeys: String, CodingKey { case role }
    private struct Saved: Decodable {
        let userID: String; let role: SessionGrantRole; let revoked: Bool; let version: Int
        enum CodingKeys: String, CodingKey { case userID = "user_id", role, revoked, version }
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self), saved = try c.decode(Saved.self, forKey: .role)
        try SessionManagementValidation.identifier(saved.userID); try SessionManagementValidation.integer(saved.version, minimum: 1)
        role = SessionRoleRow(userID: saved.userID, role: saved.role, revoked: saved.revoked, version: saved.version) // POST actual Bool normalized to same row.
    }
    func validate(userID: String, grant: SessionGrantRole, revoked: Bool, expected: Int) throws {
        guard role.userID == userID, role.role == grant, role.revoked == revoked, role.version == expected + 1 else { throw NativeFailure.invalidResponse }
    }
}
struct SessionGlossaryEntry: Decodable {
    let source: String
    let target: String
    enum CodingKeys: String, CodingKey { case source, target }
}
struct SessionGlossaryEffective: Decodable {
    let version: String
    let entries: [SessionGlossaryEntry]
    let contentHash: String
    enum CodingKeys: String, CodingKey { case version, entries; case contentHash = "content_hash" }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        version = try c.decode(String.self, forKey: .version); contentHash = try c.decode(String.self, forKey: .contentHash)
        entries = try SessionManagementValidation.array(SessionGlossaryEntry.self, from: c, key: .entries, maximum: 50)
        try SessionManagementValidation.entries(entries); try SessionManagementValidation.hash(contentHash)
    }
    func validate(sessionVersion: Int) throws {
        let parts = version.components(separatedBy: "/session")
        guard parts.count == 2, parts[0].hasPrefix("tenant") else { throw NativeFailure.invalidResponse }
        _ = try SessionManagementValidation.decimal(String(parts[0].dropFirst(6)), maximum: SessionManagementValidation.maximumVersion)
        guard try SessionManagementValidation.decimal(parts[1], maximum: SessionManagementValidation.maximumVersion) == sessionVersion else { throw NativeFailure.invalidResponse }
    }
}
struct SessionGlossaryDocument: Decodable {
    let version: Int
    let entries: [SessionGlossaryEntry]?
    let contentHash: String
    let isOverride: Bool
    let effective: SessionGlossaryEffective
    let appliesTo: String
    enum CodingKeys: String, CodingKey { case version, entries, effective; case isOverride = "override", contentHash = "content_hash", appliesTo = "applies_to" }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        version = try c.decode(Int.self, forKey: .version); isOverride = try c.decode(Bool.self, forKey: .isOverride)
        guard c.contains(.entries) else { throw NativeFailure.invalidResponse }
        entries = try c.decodeNil(forKey: .entries) ? nil : SessionManagementValidation.array(SessionGlossaryEntry.self, from: c, key: .entries, maximum: 50)
        if let entries { try SessionManagementValidation.entries(entries) }
        contentHash = try c.decode(String.self, forKey: .contentHash); effective = try c.decode(SessionGlossaryEffective.self, forKey: .effective)
        appliesTo = try c.decode(String.self, forKey: .appliesTo)
        try SessionManagementValidation.integer(version); try SessionManagementValidation.hash(contentHash); try effective.validate(sessionVersion: version)
        guard isOverride == (entries != nil), appliesTo == "future_segments" else { throw NativeFailure.invalidResponse }
        if isOverride {
            guard SessionManagementValidation.sameEntries(entries, effective.entries), SessionManagementValidation.sameText(contentHash, effective.contentHash) else { throw NativeFailure.invalidResponse }
        }
    }
    func validateSaved(entries requested: [SessionGlossaryEntry]?, expected: Int) throws {
        guard version == expected + 1, SessionManagementValidation.sameEntries(entries, requested), isOverride == (requested != nil) else { throw NativeFailure.invalidResponse }
    }
}
struct SessionRetentionDocument: Decodable {
    let sessionID: String
    let retentionDays: Int
    let expiresAt: Double?
    let version: Int
    let completed: Bool
    let exists: Bool
    let expired: Bool
    let blocked: Bool
    let accessible: Bool
    let originalAudioStored: Bool
    let deletionScope: String
    let needsContract: [String]
    var unavailable: Bool { expired || blocked || !accessible || (expiresAt.map { $0 <= Date().timeIntervalSince1970 } ?? false) }
    enum CodingKeys: String, CodingKey {
        case version, completed, exists, expired, blocked, accessible
        case sessionID = "session_id", retentionDays = "retention_days", expiresAt = "expires_at"
        case originalAudioStored = "original_audio_stored", deletionScope = "deletion_scope", needsContract = "needs_contract"
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sessionID = try c.decode(String.self, forKey: .sessionID); retentionDays = try c.decode(Int.self, forKey: .retentionDays); version = try c.decode(Int.self, forKey: .version)
        guard c.contains(.expiresAt) else { throw NativeFailure.invalidResponse }
        expiresAt = try c.decodeIfPresent(Double.self, forKey: .expiresAt)
        if let expiresAt, !expiresAt.isFinite { throw NativeFailure.invalidResponse }
        completed = try c.decode(Bool.self, forKey: .completed); exists = try c.decode(Bool.self, forKey: .exists)
        expired = try c.decode(Bool.self, forKey: .expired); blocked = try c.decode(Bool.self, forKey: .blocked); accessible = try c.decode(Bool.self, forKey: .accessible)
        originalAudioStored = try c.decode(Bool.self, forKey: .originalAudioStored); deletionScope = try c.decode(String.self, forKey: .deletionScope)
        needsContract = try SessionManagementValidation.array(String.self, from: c, key: .needsContract, maximum: 4)
        try SessionManagementValidation.identifier(sessionID); try SessionManagementValidation.integer(retentionDays, maximum: 365); try SessionManagementValidation.integer(version, minimum: 1)
        guard exists, !expired || expiresAt != nil, accessible == !(expired || blocked), !originalAudioStored, deletionScope == "local_sqlite_content",
              needsContract.count == 4, Set(needsContract) == SessionManagementValidation.needsContract else { throw NativeFailure.invalidResponse }
    }
    func validate(session: String) throws { guard sessionID == session else { throw NativeFailure.invalidResponse } }
    func validateSaved(session: String, days: Int, expected: Int) throws {
        try validate(session: session)
        guard retentionDays == days, version == expected + 1 else { throw NativeFailure.invalidResponse }
    }
}
