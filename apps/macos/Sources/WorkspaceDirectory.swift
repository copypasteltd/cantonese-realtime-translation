import Foundation

// Independent directory projection: no transcript types, raw JSON, cache or I/O.
enum DirectoryValidation {
    static let safeIntegerMax = 9_007_199_254_740_991
    static let maximumRows = 200
    static func identifier(_ value: String) throws {
        guard (1...128).contains(value.utf8.count), value.unicodeScalars.allSatisfy({ scalar in
            (65...90).contains(scalar.value) || (97...122).contains(scalar.value) ||
            (48...57).contains(scalar.value) || scalar.value == 95 || scalar.value == 45
        }) else { throw NativeFailure.invalidResponse }
    }
    static func version(_ value: Int) throws {
        guard value >= 1, value <= safeIntegerMax else { throw NativeFailure.invalidResponse }
    }
    static func text(_ value: String, maximum: Int) throws {
        guard value.unicodeScalars.count <= maximum,
              !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              value.unicodeScalars.allSatisfy({ scalar in
                  ![.control, .format, .surrogate].contains(scalar.properties.generalCategory)
              }) else { throw NativeFailure.invalidResponse }
    }
    static func array<T: Decodable, K: CodingKey>(_ type: T.Type, from c: KeyedDecodingContainer<K>, key: K) throws -> [T] {
        var values = try c.nestedUnkeyedContainer(forKey: key)
        if let count = values.count, count > maximumRows { throw NativeFailure.invalidResponse }
        var rows: [T] = []
        while !values.isAtEnd {
            guard rows.count < maximumRows else { throw NativeFailure.invalidResponse }
            rows.append(try values.decode(T.self))
        }
        return rows
    }
    // Missing tenant is valid for a server-projected shared session; explicit null is not.
    static func tenant<K: CodingKey>(from c: KeyedDecodingContainer<K>, key: K) throws -> String? {
        guard c.contains(key) else { return nil }
        let value = try c.decode(String.self, forKey: key)
        try identifier(value); return value
    }
    static func scope(_ tenantID: String?, selected: String) throws {
        try identifier(selected)
        if let tenantID, tenantID != selected { throw NativeFailure.invalidResponse }
    }
    static func expiry<K: CodingKey>(from c: KeyedDecodingContainer<K>, key: K) throws -> Double? {
        // The API uses null for unlimited retention, or a finite Unix timestamp.
        guard c.contains(key), try !c.decodeNil(forKey: key) else { return nil }
        let value = try c.decode(Double.self, forKey: key)
        guard value.isFinite, value >= 0, value <= Double(safeIntegerMax) else { throw NativeFailure.invalidResponse }
        return value
    }
}

struct SessionPermissions: Decodable {
    let read: Bool
    let capture: Bool
    let control: Bool
    let owner: Bool
    let export: Bool
    let edit: Bool
    enum CodingKeys: String, CodingKey { case read, capture, control, owner, export, edit }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        read = try c.decode(Bool.self, forKey: .read)
        capture = try c.decode(Bool.self, forKey: .capture)
        control = try c.decode(Bool.self, forKey: .control)
        owner = try c.decode(Bool.self, forKey: .owner)
        export = try c.decode(Bool.self, forKey: .export)
        edit = try c.decode(Bool.self, forKey: .edit)
    }
}

struct WorkspaceRow: Decodable, Identifiable {
    let id: String
    let name: String
    let role: String
    let version: Int
    enum CodingKeys: String, CodingKey { case id, name, role, version }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id); name = try c.decode(String.self, forKey: .name)
        role = try c.decode(String.self, forKey: .role); version = try c.decode(Int.self, forKey: .version)
        try DirectoryValidation.identifier(id); try DirectoryValidation.text(name, maximum: 100)
        try DirectoryValidation.version(version)
        guard ["org_admin", "member"].contains(role) else { throw NativeFailure.invalidResponse }
    }
}

struct WorkspaceList: Decodable {
    let workspaces: [WorkspaceRow]
    let activeTenantID: String
    enum CodingKeys: String, CodingKey { case workspaces; case activeTenantID = "active_tenant_id" }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        workspaces = try DirectoryValidation.array(WorkspaceRow.self, from: c, key: .workspaces)
        activeTenantID = try c.decode(String.self, forKey: .activeTenantID)
        try DirectoryValidation.identifier(activeTenantID)
        var seen = Set<String>()
        guard workspaces.allSatisfy({ seen.insert($0.id).inserted }),
              seen.contains(activeTenantID) else { throw NativeFailure.invalidResponse }
    }
}

struct SessionSummary: Decodable, Identifiable {
    let id: String
    let title: String
    let state: String
    let completed: Bool
    let version: Int
    let permissions: SessionPermissions
    let tenantID: String?
    let capturePaused: Bool
    enum CodingKeys: String, CodingKey {
        case id, title, state, completed, version, permissions
        case tenantID = "tenant_id"
        case capturePaused = "capture_paused"
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id); title = try c.decode(String.self, forKey: .title)
        state = try c.decode(String.self, forKey: .state); completed = try c.decode(Bool.self, forKey: .completed)
        version = try c.decode(Int.self, forKey: .version); permissions = try c.decode(SessionPermissions.self, forKey: .permissions)
        tenantID = try DirectoryValidation.tenant(from: c, key: .tenantID)
        // Legacy omission is false; present null or a non-Boolean must fail decoding.
        capturePaused = try c.contains(.capturePaused) ? c.decode(Bool.self, forKey: .capturePaused) : false
        try DirectoryValidation.identifier(id); try DirectoryValidation.identifier(state)
        try DirectoryValidation.text(title, maximum: 160); try DirectoryValidation.version(version)
        guard permissions.read else { throw NativeFailure.invalidResponse }
    }
}

struct SessionSummaryList: Decodable {
    let sessions: [SessionSummary]
    let tenantID: String?
    enum CodingKeys: String, CodingKey { case sessions; case tenantID = "tenant_id" }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sessions = try DirectoryValidation.array(SessionSummary.self, from: c, key: .sessions)
        tenantID = try DirectoryValidation.tenant(from: c, key: .tenantID)
        var seen = Set<String>()
        guard sessions.allSatisfy({ seen.insert($0.id).inserted }) else { throw NativeFailure.invalidResponse }
    }
    func validateScope(selected: String) throws {
        try DirectoryValidation.scope(tenantID, selected: selected)
        for row in sessions { try DirectoryValidation.scope(row.tenantID, selected: selected) }
    }
}

// Only an explicit GET can establish Ready. Unknown scope never authorizes creation or capture.
enum WorkspaceDirectoryState {
    case uncertain
    case ready(WorkspaceList)
    var selectedID: String? { if case let .ready(value) = self { return value.activeTenantID }; return nil }
    var known: Bool { selectedID != nil }
}
