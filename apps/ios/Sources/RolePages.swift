import Foundation

// iOS-owned immutable role-page values. Pins are consistency syntax, never authority.
enum RolePageDirection: Sendable, Equatable { case previous, next }
struct RolePageRequest: Sendable, Equatable {
    let after: String, directoryVersion: String?
    init(after: String = "0", directoryVersion: String? = nil) throws {
        _ = try RolePages.cursor(after)
        if let directoryVersion { try SessionManagementValidation.hash(directoryVersion) }
        guard after == "0" || directoryVersion != nil else { throw SessionManagementError.invalidRequest }
        self.after = after; self.directoryVersion = directoryVersion
    }
}

struct RolePages: Decodable, Sendable, Equatable {
    static let pageSize = 20
    let tenantID: String, sessionID: String, version: String, after: String
    let next: String?, previous: String?, rowCursors: [String]
    private enum CodingKeys: String, CodingKey { case kind, tenant_id, session_id, version, page_size, after, next, previous, row_cursors }
    private struct MetadataKey: CodingKey {
        let stringValue: String
        let intValue: Int? = nil
        init?(stringValue: String) { self.stringValue = stringValue }
        init?(intValue: Int) { return nil }
    }
    static func cursor(_ value: String, positive: Bool = false) throws -> Int64 {
        guard (1...16).contains(value.utf8.count), value == "0" || value.utf8.first != 48,
              value.utf8.allSatisfy({ (48...57).contains($0) }), let number = Int64(value),
              number >= (positive ? 1 : 0), number <= SessionManagementValidation.maximumInteger else { throw SessionManagementError.invalidResponse }
        return number
    }
    init(from decoder: Decoder) throws {
        let all = try decoder.container(keyedBy: MetadataKey.self)
        let required: Set<String> = ["kind", "tenant_id", "session_id", "version", "page_size", "after", "next", "previous", "row_cursors"]
        guard all.allKeys.count == 9, Set(all.allKeys.map { $0.stringValue }) == required else { throw SessionManagementError.invalidResponse }
        let c = try decoder.container(keyedBy: CodingKeys.self)
        guard try c.decode(String.self, forKey: .kind) == "roles",
              try c.decode(Int.self, forKey: .page_size) == Self.pageSize else { throw SessionManagementError.invalidResponse }
        tenantID = try c.decode(String.self, forKey: .tenant_id); try SessionManagementValidation.identifier(tenantID)
        sessionID = try c.decode(String.self, forKey: .session_id); try SessionManagementValidation.identifier(sessionID)
        version = try c.decode(String.self, forKey: .version); try SessionManagementValidation.hash(version)
        after = try c.decode(String.self, forKey: .after); let anchor = try Self.cursor(after)
        // contains + decodeNil intentionally rejects omitted edges; null is an explicit wire value.
        guard c.contains(.next), c.contains(.previous) else { throw SessionManagementError.invalidResponse }
        next = try c.decodeNil(forKey: .next) ? nil : c.decode(String.self, forKey: .next)
        previous = try c.decodeNil(forKey: .previous) ? nil : c.decode(String.self, forKey: .previous)
        rowCursors = try SessionManagementValidation.rows(c, .row_cursors, maximum: Self.pageSize)
        var last = anchor
        for cursor in rowCursors {
            let current = try Self.cursor(cursor, positive: true)
            guard current > last else { throw SessionManagementError.invalidResponse }; last = current
        }
        if anchor == 0 { guard previous == nil else { throw SessionManagementError.invalidResponse } }
        else {
            guard let previous, try Self.cursor(previous) < anchor else { throw SessionManagementError.invalidResponse }
        }
        if let next {
            _ = try Self.cursor(next, positive: true)
            guard rowCursors.count == Self.pageSize, next == rowCursors.last else { throw SessionManagementError.invalidResponse }
        }
    }
    func validate(_ request: RolePageRequest, session: String, tenant: String, rowCount: Int) throws {
        guard SessionManagementValidation.sameText(sessionID, session), SessionManagementValidation.sameText(tenantID, tenant),
              after == request.after, request.directoryVersion == nil || request.directoryVersion == version,
              rowCount <= Self.pageSize, rowCount == rowCursors.count else { throw SessionManagementError.invalidResponse }
    }
    func request(_ direction: RolePageDirection) throws -> RolePageRequest {
        let edge = direction == .next ? next : previous
        guard let edge else { throw SessionManagementError.reloadRequired }
        return try RolePageRequest(after: edge, directoryVersion: version) // Previous "0" retains its pin.
    }
    static func deadline(original: TimeInterval, contentExpiry: TimeInterval?) throws -> TimeInterval {
        let value = min(original, contentExpiry ?? original)
        guard value.isFinite, DirectoryValidation.now < value else { throw SessionManagementError.reloadRequired }
        return value // Never renew the original 300-second cap; this app has no known bearer TTL.
    }
}

// Separate strict 20-row wire path; legacy SessionRolesDocument decoding stays a 200-row helper.
struct SessionRolePageDocument: Decodable, Sendable {
    let roles: [SessionRoleRow], page: RolePages
    private enum CodingKeys: String, CodingKey { case roles, directory_page }
    private struct ListedRole: Decodable, Sendable {
        let value: SessionRoleRow
        init(from decoder: Decoder) throws { value = try SessionRoleRow(from: decoder, saved: false) }
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let rows: [ListedRole] = try SessionManagementValidation.rows(c, .roles, maximum: RolePages.pageSize)
        let publicRows = rows.map { $0.value }
        guard Set(publicRows.map { $0.id }).count == publicRows.count else { throw SessionManagementError.invalidResponse }
        let metadata = try c.decode(RolePages.self, forKey: .directory_page)
        guard publicRows.count == metadata.rowCursors.count else { throw SessionManagementError.invalidResponse }
        roles = publicRows; page = metadata // No partial row publication, raw/private fields or history cache.
    }
    func validated(_ request: RolePageRequest, session: String, tenant: String) throws -> SessionRolesDocument {
        try page.validate(request, session: session, tenant: tenant, rowCount: roles.count)
        return SessionRolesDocument(roles: roles, page: page)
    }
}
