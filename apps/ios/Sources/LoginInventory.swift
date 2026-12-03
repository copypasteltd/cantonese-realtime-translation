import Foundation

// iOS-owned account credential metadata, never a physical-device identity or secret.
enum LoginInventoryError: Error {
    case invalidRequest, invalidResponse, headers, tooLarge, wrongPassword, notFound, conflict, reloadRequired, unavailable
}
enum LoginCredentialKind: String, Decodable, Sendable { case cookie, bearer }
private struct LoginInventoryKey: CodingKey {
    let stringValue: String
    let intValue: Int? = nil
    init?(stringValue: String) { self.stringValue = stringValue }
    init?(intValue: Int) { return nil }
}
enum LoginInventoryValidation {
    static let maximumBytes = 262_144
    static let maximumBodyBytes = 65_536
    static let maximumInteger: Int64 = 9_007_199_254_740_991
    static let maximumTimestamp: Double = 253_402_300_799
    static func identifier(_ value: String) throws {
        guard (1...128).contains(value.utf8.count), value.utf8.allSatisfy({
            (65...90).contains($0) || (97...122).contains($0) || (48...57).contains($0) || $0 == 95 || $0 == 45
        }) else { throw LoginInventoryError.invalidRequest }
    }
    static func password(_ value: String) throws {
        // Literal spelling: no trim, normalization, grapheme count or lossy encoding.
        guard (1...1024).contains(value.unicodeScalars.count), value.utf8.count <= 4096,
              value.unicodeScalars.contains(where: { !$0.properties.isWhitespace }),
              value.unicodeScalars.allSatisfy({ scalar in
                  switch scalar.properties.generalCategory {
                  case .control, .surrogate: return false
                  default: return true
                  }
              }) else { throw LoginInventoryError.invalidRequest }
    }
    static func exactKeys(_ decoder: Decoder, _ names: Set<String>) throws {
        let keys = try decoder.container(keyedBy: LoginInventoryKey.self)
        guard Set(keys.allKeys.map { $0.stringValue }) == names else { throw LoginInventoryError.invalidResponse }
    }
    static func body(loginID: String, currentPassword: String, confirmed: Bool) throws -> Data {
        try identifier(loginID); try password(currentPassword)
        guard confirmed else { throw LoginInventoryError.invalidRequest }
        // Transport-local only: not Encodable retry metadata, observable state, storage or errors.
        let bytes = try JSONSerialization.data(withJSONObject: ["login_id": loginID, "current_password": currentPassword, "confirmed": true], options: [.sortedKeys])
        guard bytes.count <= maximumBodyBytes else { throw LoginInventoryError.tooLarge }
        return bytes
    }
    static func validateBody(_ bytes: Data, loginID: String) throws {
        guard bytes.count <= maximumBodyBytes else { throw LoginInventoryError.tooLarge }
        do {
            try SnapshotJSON.validateUnicode(bytes)
            let payload = try JSONDecoder().decode(LoginInventoryRevokeBody.self, from: bytes)
            guard payload.loginID == loginID else { throw LoginInventoryError.invalidRequest }
            let canonical = try body(loginID: loginID, currentPassword: payload.currentPassword, confirmed: payload.confirmed)
            // Accept only our exact encoded payload: no unknown/duplicate keys, extra bytes or coerced types.
            guard bytes == canonical else { throw LoginInventoryError.invalidRequest }
        } catch { throw LoginInventoryError.invalidRequest } // Never expose a decoder's secret-bearing details.
    }
    static func headers(_ response: HTTPURLResponse) throws -> Int? {
        func single(_ name: String, maximum: Int) throws -> String? {
            let fields = response.allHeaderFields.filter { String(describing: $0.key).caseInsensitiveCompare(name) == .orderedSame }
            guard fields.count <= 1 else { throw LoginInventoryError.headers }
            guard let field = fields.first else { return nil }
            guard let value = field.value as? String, value.utf8.count <= maximum,
                  !value.contains(","), !value.contains("\r"), !value.contains("\n") else { throw LoginInventoryError.headers }
            return value
        }
        guard let mime = try single("Content-Type", maximum: 128) else { throw LoginInventoryError.headers }
        let parts = mime.lowercased().split(separator: ";", omittingEmptySubsequences: false).map { $0.trimmingCharacters(in: .whitespaces) }
        guard parts.count <= 2, parts.first == "application/json",
              parts.count == 1 || ["charset=utf-8", "charset=\"utf-8\""].contains(parts[1]) else { throw LoginInventoryError.headers }
        if let encoding = try single("Content-Encoding", maximum: 32), encoding.lowercased() != "identity" { throw LoginInventoryError.headers }
        guard response.expectedContentLength <= Int64(maximumBytes) else { throw LoginInventoryError.tooLarge }
        guard let raw = try single("Content-Length", maximum: 20) else { return nil }
        guard !raw.isEmpty, raw == "0" || raw.utf8.first != 48, raw.utf8.allSatisfy({ (48...57).contains($0) }),
              let count = Int(raw), count <= maximumBytes else { throw LoginInventoryError.headers }
        return count
    }
}

// Temporary validation-only decoding; never retained as operation/baseline/observable state.
private struct LoginInventoryRevokeBody: Decodable {
    let loginID: String
    let currentPassword: String
    let confirmed: Bool
    private enum CodingKeys: String, CodingKey { case login_id, current_password, confirmed }
    init(from decoder: Decoder) throws {
        try LoginInventoryValidation.exactKeys(decoder, ["login_id", "current_password", "confirmed"])
        let c = try decoder.container(keyedBy: CodingKeys.self)
        loginID = try c.decode(String.self, forKey: .login_id)
        currentPassword = try c.decode(String.self, forKey: .current_password)
        confirmed = try c.decode(Bool.self, forKey: .confirmed)
    }
}

struct LoginInventoryRow: Decodable, Identifiable, Sendable {
    let loginID: String
    let kind: LoginCredentialKind
    let createdAt: Double?
    let expiresAt: Double
    let isCurrent: Bool
    var id: String { loginID }
    private enum CodingKeys: String, CodingKey { case login_id, kind, created_at, expires_at, is_current }
    init(from decoder: Decoder) throws {
        try LoginInventoryValidation.exactKeys(decoder, ["login_id", "kind", "created_at", "expires_at", "is_current"])
        let c = try decoder.container(keyedBy: CodingKeys.self)
        loginID = try c.decode(String.self, forKey: .login_id); try LoginInventoryValidation.identifier(loginID)
        kind = try c.decode(LoginCredentialKind.self, forKey: .kind)
        createdAt = try c.decodeIfPresent(Double.self, forKey: .created_at)
        expiresAt = try c.decode(Double.self, forKey: .expires_at)
        isCurrent = try c.decode(Bool.self, forKey: .is_current)
        guard expiresAt.isFinite, expiresAt > 0, expiresAt <= LoginInventoryValidation.maximumTimestamp,
              createdAt == nil || (createdAt!.isFinite && createdAt! >= 0 && createdAt! <= expiresAt) else { throw LoginInventoryError.invalidResponse }
    }
}
struct LoginInventoryPage: Decodable, Sendable {
    let logins: [LoginInventoryRow]
    let nextAfter: String?
    private enum CodingKeys: String, CodingKey { case logins, limit, next_after, scope, device_identity }
    init(from decoder: Decoder) throws {
        try LoginInventoryValidation.exactKeys(decoder, ["logins", "limit", "next_after", "scope", "device_identity"])
        let c = try decoder.container(keyedBy: CodingKeys.self)
        guard try c.decode(Int.self, forKey: .limit) == 50,
              try c.decode(String.self, forKey: .scope) == "account_credentials",
              try c.decode(String.self, forKey: .device_identity) == "not_attested" else { throw LoginInventoryError.invalidResponse }
        var input = try c.nestedUnkeyedContainer(forKey: .logins)
        if let count = input.count, count > 50 { throw LoginInventoryError.invalidResponse }
        var rows: [LoginInventoryRow] = [], seen = Set<String>(), currentCount = 0
        while !input.isAtEnd {
            guard rows.count < 50 else { throw LoginInventoryError.invalidResponse }
            let row = try input.decode(LoginInventoryRow.self)
            guard seen.insert(row.loginID).inserted,
                  rows.last == nil || rows.last!.loginID < row.loginID else { throw LoginInventoryError.invalidResponse }
            if row.isCurrent { currentCount += 1 }
            guard currentCount <= 1 else { throw LoginInventoryError.invalidResponse }
            rows.append(row)
        }
        logins = rows; nextAfter = try c.decodeIfPresent(String.self, forKey: .next_after)
        if let nextAfter {
            try LoginInventoryValidation.identifier(nextAfter)
            guard rows.count == 50, rows.last?.loginID == nextAfter else { throw LoginInventoryError.invalidResponse }
        }
    }
    func validate(after: String?) throws {
        if let after {
            try LoginInventoryValidation.identifier(after)
            guard logins.allSatisfy({ $0.loginID > after }) else { throw LoginInventoryError.invalidResponse }
        }
    }
}
struct LoginInventoryRevocation: Decodable, Sendable {
    let revokedLoginID: String
    let requiresLogin: Bool
    let revokedTracks: Int64
    private enum CodingKeys: String, CodingKey { case ok, revoked_login_id, requires_login, revoked_tracks, scope }
    init(from decoder: Decoder) throws {
        try LoginInventoryValidation.exactKeys(decoder, ["ok", "revoked_login_id", "requires_login", "revoked_tracks", "scope"])
        let c = try decoder.container(keyedBy: CodingKeys.self)
        guard try c.decode(Bool.self, forKey: .ok),
              try c.decode(String.self, forKey: .scope) == "selected_credential_only" else { throw LoginInventoryError.invalidResponse }
        revokedLoginID = try c.decode(String.self, forKey: .revoked_login_id); try LoginInventoryValidation.identifier(revokedLoginID)
        requiresLogin = try c.decode(Bool.self, forKey: .requires_login)
        revokedTracks = try c.decode(Int64.self, forKey: .revoked_tracks)
        guard (0...LoginInventoryValidation.maximumInteger).contains(revokedTracks) else { throw LoginInventoryError.invalidResponse }
    }
    func validate(loadedRow: LoginInventoryRow) throws {
        guard revokedLoginID == loadedRow.loginID, requiresLogin == loadedRow.isCurrent else { throw LoginInventoryError.invalidResponse }
    }
}
struct LoginInventoryLoad: Sendable { let token: UUID; let page: LoginInventoryPage }

// Strict UTF-8/surrogates and canonical JSON integer spellings. Typed decoders reject
// coerced booleans, strings and nonfinite timestamps; no raw error body is decoded.
enum LoginInventoryJSON {
    static func validate(_ data: Data) throws {
        guard data.count <= LoginInventoryValidation.maximumBytes else { throw LoginInventoryError.tooLarge }
        try SnapshotJSON.validateUnicode(data)
        let bytes = [UInt8](data)
        let integerKeys: Set<String> = ["limit", "revoked_tracks"]
        var index = 0
        while index < bytes.count {
            guard bytes[index] == 34 else { index += 1; continue }
            let start = index; index += 1
            while index < bytes.count {
                if bytes[index] == 92 { index += 2; continue }
                if bytes[index] == 34 { break }; index += 1
            }
            guard index < bytes.count else { throw LoginInventoryError.invalidResponse }
            let end = index; index += 1
            var next = index
            while next < bytes.count, [9, 10, 13, 32].contains(bytes[next]) { next += 1 }
            guard next < bytes.count, bytes[next] == 58 else { continue }
            let key = try JSONDecoder().decode(String.self, from: Data(bytes[start...end]))
            next += 1
            while next < bytes.count, [9, 10, 13, 32].contains(bytes[next]) { next += 1 }
            guard integerKeys.contains(key), next < bytes.count else { continue }
            var finish = next
            while finish < bytes.count, ![9, 10, 13, 32, 44, 93, 125].contains(bytes[finish]) { finish += 1 }
            let raw = bytes[next..<finish]
            guard !raw.isEmpty, raw.allSatisfy({ (48...57).contains($0) }),
                  raw.count == 1 || raw.first != 48 else { throw LoginInventoryError.invalidResponse }
        }
    }
}
