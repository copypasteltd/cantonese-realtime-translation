import Foundation

// App-local immutable, public-only role-page metadata. Pins are consistency syntax, not authority.
struct RolePages: Decodable {
    static let pageSize = 20
    enum Direction { case previous, next }
    let tenantID: String
    let sessionID: String
    let version: String
    let after: String
    let next: String?
    let previous: String?
    let rowCursors: [String]

    struct Request {
        let after: String
        let directoryVersion: String?
        fileprivate init(after: String, directoryVersion: String?) { self.after = after; self.directoryVersion = directoryVersion }
        static var initial: Request { Request(after: "0", directoryVersion: nil) }
        func queryItems() throws -> [URLQueryItem] {
            _ = try RolePages.cursor(after)
            if let directoryVersion { try SessionManagementValidation.hash(directoryVersion) }
            guard after == "0" || directoryVersion != nil else { throw NativeFailure.invalidResponse }
            var items = [URLQueryItem(name: "page_size", value: "20"), URLQueryItem(name: "after", value: after)]
            if let directoryVersion { items.append(URLQueryItem(name: "directory_version", value: directoryVersion)) }
            return items // Only these fixed role-GET fields; no general query/HTTP facility.
        }
    }
    func continuation(_ direction: Direction) throws -> Request {
        let edge: String?
        switch direction { case .previous: edge = previous; case .next: edge = next }
        guard let edge else { throw NativeFailure.rejected(409, "manage_reload_required") }
        _ = try Self.cursor(edge) // "0" is an advertised Previous, not an absent edge.
        return Request(after: edge, directoryVersion: version)
    }
    static func cursor(_ value: String) throws -> Int {
        try SessionManagementValidation.decimal(value, maximum: SessionManagementValidation.maximumVersion)
    }
    private struct DynamicKeys: CodingKey {
        let stringValue: String
        var intValue: Int? { nil }
        init?(stringValue: String) { self.stringValue = stringValue }
        init?(intValue: Int) { return nil }
    }
    private enum CodingKeys: String, CodingKey {
        case kind, version, after, next, previous
        case tenantID = "tenant_id", sessionID = "session_id", pageSize = "page_size", rowCursors = "row_cursors"
    }
    init(from decoder: Decoder) throws {
        let dynamic = try decoder.container(keyedBy: DynamicKeys.self)
        let expected: Set<String> = ["kind", "tenant_id", "session_id", "version", "page_size", "after", "next", "previous", "row_cursors"]
        guard dynamic.allKeys.count == 9, Set(dynamic.allKeys.map { $0.stringValue }) == expected else { throw NativeFailure.invalidResponse }
        let c = try decoder.container(keyedBy: CodingKeys.self)
        guard try c.decode(String.self, forKey: .kind) == "roles",
              try c.decode(Int.self, forKey: .pageSize) == Self.pageSize else { throw NativeFailure.invalidResponse }
        tenantID = try c.decode(String.self, forKey: .tenantID); sessionID = try c.decode(String.self, forKey: .sessionID)
        version = try c.decode(String.self, forKey: .version); after = try c.decode(String.self, forKey: .after)
        guard c.contains(.next), c.contains(.previous) else { throw NativeFailure.invalidResponse }
        next = try c.decodeNil(forKey: .next) ? nil : c.decode(String.self, forKey: .next)
        previous = try c.decodeNil(forKey: .previous) ? nil : c.decode(String.self, forKey: .previous)
        rowCursors = try SessionManagementValidation.array(String.self, from: c, key: .rowCursors, maximum: Self.pageSize)
        try SessionManagementValidation.identifier(tenantID); try SessionManagementValidation.identifier(sessionID)
        try SessionManagementValidation.hash(version)
        let anchor = try Self.cursor(after)
        if anchor == 0 { guard previous == nil else { throw NativeFailure.invalidResponse } }
        else { guard let previous, try Self.cursor(previous) < anchor else { throw NativeFailure.invalidResponse } }
    }
    private func validate(rows: [SessionRoleRow]) throws {
        guard rows.count <= Self.pageSize, rowCursors.count == rows.count else { throw NativeFailure.invalidResponse }
        var seen = Set<String>(), last = try Self.cursor(after)
        for (row, cursor) in zip(rows, rowCursors) {
            let number = try Self.cursor(cursor)
            guard number > last, seen.insert(row.id).inserted else { throw NativeFailure.invalidResponse }
            last = number
        }
        if let next {
            _ = try Self.cursor(next)
            guard rows.count == Self.pageSize, next == rowCursors.last else { throw NativeFailure.invalidResponse }
        }
    }
    func validate(request: Request, tenantID: String, sessionID: String) throws {
        guard self.tenantID == tenantID, self.sessionID == sessionID, after == request.after,
              request.directoryVersion == nil || request.directoryVersion == version else { throw NativeFailure.invalidResponse }
    }
    struct WireDocument: Decodable {
        let roles: [SessionRoleRow]
        let page: RolePages
        private enum CodingKeys: String, CodingKey { case roles, page = "directory_page" }
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            roles = try SessionManagementValidation.array(SessionRoleRow.self, from: c, key: .roles, maximum: RolePages.pageSize)
            page = try c.decode(RolePages.self, forKey: .page)
            try page.validate(rows: roles) // A bad final row/cursor rejects the whole response before publication.
        }
        func document(request: Request, tenantID: String, sessionID: String) throws -> SessionRoleDocument {
            try page.validate(request: request, tenantID: tenantID, sessionID: sessionID)
            return SessionRoleDocument(roles: roles, page: page)
        }
    }
}
