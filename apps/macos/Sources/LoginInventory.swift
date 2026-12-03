import Foundation

// This app owns its account-credential projection. A login is not an attested device.
enum LoginInventoryFailure: LocalizedError {
    case invalidRequest, invalidResponse, tooLarge, wrongPassword, notFound, conflict, reloadRequired, timeout, failed
    var errorDescription: String? {
        switch self {
        case .invalidRequest: return "Choose a loaded login, confirm its scope, and enter a valid current password."
        case .invalidResponse: return "Login response was not validated. Refresh explicitly before revoking."
        case .tooLarge: return "Login inventory exceeded its bounded size. Refresh explicitly."
        case .wrongPassword: return "Current password was not accepted. Account remains signed in; Refresh before another revoke."
        case .notFound: return "Login was not found. Account remains signed in; Refresh explicitly."
        case .conflict: return "Account security changed. Refresh explicitly before another revoke."
        case .reloadRequired: return "Refresh the login inventory explicitly before revoking."
        case .timeout: return "Login request timed out and may have committed. Refresh explicitly; do not retry the revoke."
        case .failed: return "Login request was not confirmed and may have committed. Refresh explicitly; no automatic retry."
        }
    }
}

private struct LoginInventoryKey: CodingKey {
    let stringValue: String
    let intValue: Int? = nil
    init?(stringValue: String) { self.stringValue = stringValue }
    init?(intValue: Int) { return nil }
}

enum LoginInventoryValidation {
    static let maximumBytes = 256 * 1024
    static let maximumBodyBytes = 65_536
    static let maximumSafeInteger = 9_007_199_254_740_991
    static let maximumTimestamp = 253_402_300_799.0
    static func identifier(_ value: String) throws {
        guard (1...128).contains(value.utf8.count), value.utf8.allSatisfy({
            (65...90).contains($0) || (97...122).contains($0) || (48...57).contains($0) || $0 == 95 || $0 == 45
        }) else { throw LoginInventoryFailure.invalidRequest }
    }
    static func password(_ value: String) throws {
        let forbidden: Set<Unicode.GeneralCategory> = [.control, .surrogate]
        guard (1...1024).contains(value.unicodeScalars.count), value.utf8.count <= 4096,
              value.unicodeScalars.allSatisfy({ !forbidden.contains($0.properties.generalCategory) }),
              !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { throw LoginInventoryFailure.invalidRequest }
        // Validation only: do not trim, normalize, casefold, echo or retain the literal.
    }
    static func exactKeys(_ decoder: Decoder, _ expected: Set<String>) throws {
        let keys = try decoder.container(keyedBy: LoginInventoryKey.self).allKeys.map { $0.stringValue }
        guard Set(keys) == expected else { throw LoginInventoryFailure.invalidResponse }
    }
    static func revokeBody(loginID: String, currentPassword: String, confirmed: Bool) throws -> Data {
        try identifier(loginID); try password(currentPassword)
        guard confirmed else { throw LoginInventoryFailure.invalidRequest }
        let data = try JSONSerialization.data(withJSONObject: ["login_id": loginID, "current_password": currentPassword, "confirmed": true], options: [.sortedKeys])
        guard data.count <= maximumBodyBytes else { throw LoginInventoryFailure.tooLarge }
        return data // Secret exists only in the one request's temporary transport body.
    }
    static func headers(_ response: HTTPURLResponse) throws -> Int? {
        func single(_ name: String, maximum: Int) throws -> String? {
            let fields = response.allHeaderFields.filter { String(describing: $0.key).caseInsensitiveCompare(name) == .orderedSame }
            guard fields.count <= 1 else { throw LoginInventoryFailure.invalidResponse }
            guard let field = fields.first else { return nil }
            guard let value = field.value as? String, value.utf8.count <= maximum,
                  !value.contains(","), !value.contains("\r"), !value.contains("\n") else { throw LoginInventoryFailure.invalidResponse }
            return value
        }
        guard let mime = try single("Content-Type", maximum: 128) else { throw LoginInventoryFailure.invalidResponse }
        let parts = mime.lowercased().split(separator: ";", omittingEmptySubsequences: false).map { $0.trimmingCharacters(in: .whitespaces) }
        guard parts.first == "application/json", parts.count <= 2,
              parts.count == 1 || ["charset=utf-8", "charset=\"utf-8\""].contains(parts[1]) else { throw LoginInventoryFailure.invalidResponse }
        if let encoding = try single("Content-Encoding", maximum: 32), encoding.lowercased() != "identity" { throw LoginInventoryFailure.invalidResponse }
        guard response.expectedContentLength <= Int64(maximumBytes) else { throw LoginInventoryFailure.tooLarge }
        guard let raw = try single("Content-Length", maximum: 20) else { return nil }
        guard !raw.isEmpty, raw.utf8.allSatisfy({ (48...57).contains($0) }), raw == "0" || raw.utf8.first != 48,
              let length = Int(raw), length <= maximumBytes else { throw LoginInventoryFailure.invalidResponse }
        return length
    }
    static func decode<T: Decodable>(_ type: T.Type, data: Data) throws -> T {
        do {
            guard data.count <= maximumBytes, String(data: data, encoding: .utf8) != nil else { throw LoginInventoryFailure.invalidResponse }
            var wire = LoginInventoryJSONWire(bytes: Array(data)); try wire.validate()
            return try JSONDecoder().decode(type, from: data)
        } catch { throw LoginInventoryFailure.invalidResponse } // Never include server body or input in an error.
    }
}

// Reject duplicate/escaped-duplicate keys and integer coercion before JSONDecoder.
// Every retained document also checks its exact field set and actual typed values.
private struct LoginInventoryJSONWire {
    let bytes: [UInt8]
    var offset = 0
    mutating func space() { while offset < bytes.count && [9, 10, 13, 32].contains(bytes[offset]) { offset += 1 } }
    mutating func take(_ byte: UInt8) throws {
        guard offset < bytes.count, bytes[offset] == byte else { throw LoginInventoryFailure.invalidResponse }; offset += 1
    }
    mutating func string() throws -> String {
        let start = offset; try take(34)
        while offset < bytes.count {
            let byte = bytes[offset]; offset += 1
            if byte == 92 { guard offset < bytes.count else { throw LoginInventoryFailure.invalidResponse }; offset += 1 }
            else if byte == 34 { return try JSONDecoder().decode(String.self, from: Data(bytes[start..<offset])) }
        }
        throw LoginInventoryFailure.invalidResponse
    }
    mutating func value(key: String? = nil, depth: Int = 0) throws {
        space(); guard depth <= 8, offset < bytes.count else { throw LoginInventoryFailure.invalidResponse }
        switch bytes[offset] {
        case 123:
            offset += 1; space(); var keys = Set<Data>()
            if offset < bytes.count, bytes[offset] == 125 { offset += 1; return }
            while true {
                let key = try string()
                guard keys.insert(Data(key.utf8)).inserted else { throw LoginInventoryFailure.invalidResponse }
                space(); try take(58); try value(key: key, depth: depth + 1); space()
                if offset < bytes.count, bytes[offset] == 125 { offset += 1; return }
                try take(44); space()
            }
        case 91:
            offset += 1; space()
            if offset < bytes.count, bytes[offset] == 93 { offset += 1; return }
            while true {
                try value(depth: depth + 1); space()
                if offset < bytes.count, bytes[offset] == 93 { offset += 1; return }
                try take(44)
            }
        case 34: _ = try string()
        default:
            let start = offset
            while offset < bytes.count && ![9, 10, 13, 32, 44, 93, 125].contains(bytes[offset]) { offset += 1 }
            guard offset > start else { throw LoginInventoryFailure.invalidResponse }
            if key == "limit" || key == "revoked_tracks" {
                let token = bytes[start..<offset]
                guard token.allSatisfy({ (48...57).contains($0) }), token.count == 1 || token.first != 48 else { throw LoginInventoryFailure.invalidResponse }
            }
        }
    }
    mutating func validate() throws { try value(); space(); guard offset == bytes.count else { throw LoginInventoryFailure.invalidResponse } }
}

enum LoginCredentialKind: String, Decodable { case cookie, bearer }
struct LoginCredentialRow: Decodable, Identifiable {
    let loginID: String
    let kind: LoginCredentialKind
    let createdAt: Double?
    let expiresAt: Double
    let isCurrent: Bool
    var id: String { loginID }
    enum CodingKeys: String, CodingKey {
        case loginID = "login_id", kind, createdAt = "created_at", expiresAt = "expires_at", isCurrent = "is_current"
    }
    init(from decoder: Decoder) throws {
        try LoginInventoryValidation.exactKeys(decoder, ["login_id", "kind", "created_at", "expires_at", "is_current"])
        let c = try decoder.container(keyedBy: CodingKeys.self)
        loginID = try c.decode(String.self, forKey: .loginID); try LoginInventoryValidation.identifier(loginID)
        kind = try c.decode(LoginCredentialKind.self, forKey: .kind)
        createdAt = try c.decodeIfPresent(Double.self, forKey: .createdAt)
        expiresAt = try c.decode(Double.self, forKey: .expiresAt)
        isCurrent = try c.decode(Bool.self, forKey: .isCurrent)
        guard expiresAt.isFinite, expiresAt > 0, expiresAt <= LoginInventoryValidation.maximumTimestamp,
              createdAt.map({ $0.isFinite && $0 >= 0 && $0 <= expiresAt }) ?? true else { throw LoginInventoryFailure.invalidResponse }
    }
}
struct LoginInventoryPage: Decodable {
    let logins: [LoginCredentialRow]
    let nextAfter: String?
    enum CodingKeys: String, CodingKey { case logins, limit, nextAfter = "next_after", scope, deviceIdentity = "device_identity" }
    init(from decoder: Decoder) throws {
        try LoginInventoryValidation.exactKeys(decoder, ["logins", "limit", "next_after", "scope", "device_identity"])
        let c = try decoder.container(keyedBy: CodingKeys.self)
        guard try c.decode(Int.self, forKey: .limit) == 50,
              try c.decode(String.self, forKey: .scope) == "account_credentials",
              try c.decode(String.self, forKey: .deviceIdentity) == "not_attested" else { throw LoginInventoryFailure.invalidResponse }
        var values = try c.nestedUnkeyedContainer(forKey: .logins)
        if let count = values.count, count > 50 { throw LoginInventoryFailure.invalidResponse }
        var rows: [LoginCredentialRow] = [], seen = Set<String>()
        while !values.isAtEnd {
            guard rows.count < 50 else { throw LoginInventoryFailure.invalidResponse }
            let row = try values.decode(LoginCredentialRow.self)
            guard seen.insert(row.loginID).inserted, rows.last.map({ $0.loginID < row.loginID }) ?? true else { throw LoginInventoryFailure.invalidResponse }
            rows.append(row)
        }
        guard rows.filter({ $0.isCurrent }).count <= 1 else { throw LoginInventoryFailure.invalidResponse }
        logins = rows; nextAfter = try c.decodeIfPresent(String.self, forKey: .nextAfter)
        if let nextAfter {
            try LoginInventoryValidation.identifier(nextAfter)
            guard rows.count == 50, nextAfter == rows.last?.loginID else { throw LoginInventoryFailure.invalidResponse }
        }
    }
    func validate(after: String?) throws {
        if let after {
            try LoginInventoryValidation.identifier(after)
            guard logins.allSatisfy({ $0.loginID > after }) else { throw LoginInventoryFailure.invalidResponse }
        }
    }
}
struct LoginRevocationReceipt: Decodable {
    let revokedLoginID: String
    let requiresLogin: Bool
    let revokedTracks: Int
    enum CodingKeys: String, CodingKey { case ok, revokedLoginID = "revoked_login_id", requiresLogin = "requires_login", revokedTracks = "revoked_tracks", scope }
    init(from decoder: Decoder) throws {
        try LoginInventoryValidation.exactKeys(decoder, ["ok", "revoked_login_id", "requires_login", "revoked_tracks", "scope"])
        let c = try decoder.container(keyedBy: CodingKeys.self)
        guard try c.decode(Bool.self, forKey: .ok), try c.decode(String.self, forKey: .scope) == "selected_credential_only" else { throw LoginInventoryFailure.invalidResponse }
        revokedLoginID = try c.decode(String.self, forKey: .revokedLoginID); try LoginInventoryValidation.identifier(revokedLoginID)
        requiresLogin = try c.decode(Bool.self, forKey: .requiresLogin)
        revokedTracks = try c.decode(Int.self, forKey: .revokedTracks)
        guard (0...LoginInventoryValidation.maximumSafeInteger).contains(revokedTracks) else { throw LoginInventoryFailure.invalidResponse }
    }
    func validate(loginID: String, isCurrent: Bool) throws {
        guard revokedLoginID == loginID, requiresLogin == isCurrent else { throw LoginInventoryFailure.invalidResponse }
    }
}
struct LoginInventoryLoad {
    let token: UUID
    let expiresAt: Date
    let page: LoginInventoryPage
}
// Internal-only envelope: never treat a public receipt as proof of credential identity.
struct LoginInventoryRevocationResult {
    let receipt: LoginRevocationReceipt
    let clearedCredentialGeneration: UUID?
}
