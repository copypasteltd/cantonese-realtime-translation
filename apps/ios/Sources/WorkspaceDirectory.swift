import Foundation

// Independent, bounded metadata only. No transcript projection, raw response storage or I/O.
enum DirectoryValidation {
    enum Invalid: Error { case metadata }
    static let maxSafeInteger: Int64 = 9_007_199_254_740_991
    static let maximumRows = 200
    static func identifier(_ value: String) throws {
        guard (1...128).contains(value.utf8.count), value.utf8.allSatisfy({
            (65...90).contains($0) || (97...122).contains($0) || (48...57).contains($0) || $0 == 95 || $0 == 45
        }) else { throw Invalid.metadata }
    }
    static func text(_ value: String, maximum: Int) throws {
        guard value.unicodeScalars.count <= maximum,
              !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              value.unicodeScalars.allSatisfy({ scalar in
                  switch scalar.properties.generalCategory {
                  case .control, .format, .surrogate: return false // Cc, Cf, Cs
                  default: return true
                  }
              }) else { throw Invalid.metadata }
    }
    static func version(_ value: Int64) throws {
        guard (1...maxSafeInteger).contains(value) else { throw Invalid.metadata }
    }
    static func rows<T: Decodable, K: CodingKey>(_ c: KeyedDecodingContainer<K>, _ key: K) throws -> [T] {
        var input = try c.nestedUnkeyedContainer(forKey: key)
        if let count = input.count, count > maximumRows { throw Invalid.metadata }
        var result: [T] = []
        while !input.isAtEnd {
            guard result.count < maximumRows else { throw Invalid.metadata }
            result.append(try input.decode(T.self))
        }
        return result
    }
    static func tenant<K: CodingKey>(_ c: KeyedDecodingContainer<K>, _ key: K) throws -> String? {
        guard c.contains(key) else { return nil }
        let value = try c.decode(String.self, forKey: key)
        try identifier(value); return value // Explicit null is not a missing shared-session tenant.
    }
    static func scope(_ tenant: String?, selected: String) throws {
        try identifier(selected)
        if let tenant, tenant != selected { throw Invalid.metadata }
    }
    static func expiry<K: CodingKey>(_ c: KeyedDecodingContainer<K>, _ key: K) throws -> Double? {
        guard c.contains(key), try !c.decodeNil(forKey: key) else { return nil }
        let value = try c.decode(Double.self, forKey: key)
        guard value.isFinite, value >= 0, value <= Double(maxSafeInteger) else { throw Invalid.metadata }
        return value
    }
    static var now: TimeInterval { Date.timeIntervalSinceReferenceDate + 978_307_200 }
}

struct SessionPermissions: Decodable, Sendable {
    let read: Bool
    let capture: Bool
    let control: Bool
    let owner: Bool
    let export: Bool
    let edit: Bool
    private enum CodingKeys: String, CodingKey { case read, capture, control, owner, export, edit }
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

struct WorkspaceRow: Decodable, Identifiable, Sendable {
    let id: String
    let name: String
    let role: String
    let version: Int64
    private enum CodingKeys: String, CodingKey { case id, name, role, version }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id); name = try c.decode(String.self, forKey: .name)
        role = try c.decode(String.self, forKey: .role); version = try c.decode(Int64.self, forKey: .version)
        try DirectoryValidation.identifier(id); try DirectoryValidation.text(name, maximum: 100)
        try DirectoryValidation.version(version)
        guard ["org_admin", "member"].contains(role) else { throw DirectoryValidation.Invalid.metadata }
    }
}

struct WorkspaceList: Decodable, Sendable {
    let workspaces: [WorkspaceRow]
    let active_tenant_id: String
    private enum CodingKeys: String, CodingKey { case workspaces, active_tenant_id }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        workspaces = try DirectoryValidation.rows(c, .workspaces)
        active_tenant_id = try c.decode(String.self, forKey: .active_tenant_id)
        try DirectoryValidation.identifier(active_tenant_id)
        let ids = Set(workspaces.map { $0.id })
        guard ids.count == workspaces.count, ids.contains(active_tenant_id) else { throw DirectoryValidation.Invalid.metadata }
    }
}

struct SessionSummary: Decodable, Identifiable, Sendable {
    let id: String
    let title: String
    let state: String
    let completed: Bool
    let version: Int64
    let permissions: SessionPermissions
    let tenant_id: String?
    let capturePaused: Bool
    private enum CodingKeys: String, CodingKey { case id, title, state, completed, version, permissions, tenant_id, capturePaused = "capture_paused" }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id); title = try c.decode(String.self, forKey: .title)
        state = try c.decode(String.self, forKey: .state); completed = try c.decode(Bool.self, forKey: .completed)
        version = try c.decode(Int64.self, forKey: .version); permissions = try c.decode(SessionPermissions.self, forKey: .permissions)
        tenant_id = try DirectoryValidation.tenant(c, .tenant_id)
        capturePaused = c.contains(.capturePaused) ? try c.decode(Bool.self, forKey: .capturePaused) : false
        try DirectoryValidation.identifier(id); try DirectoryValidation.identifier(state)
        try DirectoryValidation.text(title, maximum: 160); try DirectoryValidation.version(version)
        guard permissions.read else { throw DirectoryValidation.Invalid.metadata }
    }
}

struct SessionSummaryList: Decodable, Sendable {
    let sessions: [SessionSummary]
    let tenant_id: String?
    private enum CodingKeys: String, CodingKey { case sessions, tenant_id }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sessions = try DirectoryValidation.rows(c, .sessions)
        tenant_id = try DirectoryValidation.tenant(c, .tenant_id)
        guard Set(sessions.map { $0.id }).count == sessions.count else { throw DirectoryValidation.Invalid.metadata }
    }
    func validateScope(selected: String) throws {
        try DirectoryValidation.scope(tenant_id, selected: selected)
        for row in sessions { try DirectoryValidation.scope(row.tenant_id, selected: selected) }
    }
}

// Only GET /workspaces confirmation establishes READY; POST acknowledgments cannot.
enum WorkspaceDirectoryState: Sendable {
    case uncertain
    case ready(WorkspaceList)
    var selectedID: String? { if case let .ready(value) = self { return value.active_tenant_id }; return nil }
}

// Captured selection authority is metadata only; missing legacy fields never grant capture.
struct SessionAccess: Sendable {
    let id: String
    let permissions: SessionPermissions?
    let completed: Bool?
    let state: String?
    let version: Int64?
    let expiryKnown: Bool
    let expires_at: Double?
    let providerReady: Bool
    let capturePaused: Bool
    let allTracksEnded: Bool
    init(id: String, permissions: SessionPermissions?, completed: Bool?, state: String?, version: Int64?,
         expiryKnown: Bool, expires_at: Double?, providerReady: Bool, capturePaused: Bool = false, allTracksEnded: Bool = false) {
        self.id = id; self.permissions = permissions; self.completed = completed; self.state = state; self.version = version
        self.expiryKnown = expiryKnown; self.expires_at = expires_at; self.providerReady = providerReady; self.capturePaused = capturePaused; self.allTracksEnded = allTracksEnded
    }
    var captureAllowed: Bool {
        permissions?.read == true && permissions?.capture == true && !capturePaused && completed == false &&
        (state == "idle" || state == "live") && version != nil && expiryKnown &&
        (expires_at == nil || DirectoryValidation.now < expires_at!) && providerReady
    }
}
