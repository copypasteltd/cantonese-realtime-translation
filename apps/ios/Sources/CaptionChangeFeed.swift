import Foundation
import CoreFoundation

// iOS-owned transient validation and summary only; no event rows reach the UI or survive this call.
enum CaptionEventError: Error, Sendable { case invalidPage, forbidden, staleProposal }
struct CaptionEventSummary: Sendable {
    let after: String
    let nextCursor: String
    let eventCount: Int
    let resync: Bool
    let hasSnapshot: Bool
    let volatile: Bool
    fileprivate init(after: String, nextCursor: String, eventCount: Int, resync: Bool, hasSnapshot: Bool, volatile: Bool) {
        self.after = after; self.nextCursor = nextCursor; self.eventCount = eventCount
        self.resync = resync; self.hasSnapshot = hasSnapshot; self.volatile = volatile
    }
}

enum CaptionEventValidation {
    static let maximumBytes = 8_388_608
    static let maximumEvents = 100
    static let maximumPartials = 64
    static let maximumDrafts = 64
    static let maximumTimestamp: Double = 253_402_300_799
    static func cursor(_ value: String) throws -> Int64 {
        let bytes = value.utf8
        guard (1...19).contains(bytes.count), value == "0" || bytes.first != 48,
              bytes.allSatisfy({ (48...57).contains($0) }), let number = Int64(value), number >= 0 else { throw CaptionEventError.invalidPage }
        return number
    }
    static func headers(_ response: HTTPURLResponse) throws -> Int? {
        func single(_ name: String, maximum: Int) throws -> String? {
            let fields = response.allHeaderFields.filter { String(describing: $0.key).caseInsensitiveCompare(name) == .orderedSame }
            guard fields.count <= 1 else { throw CaptionEventError.invalidPage }
            guard let field = fields.first else { return nil }
            guard let value = field.value as? String, value.utf8.count <= maximum,
                  !value.contains(","), !value.contains("\r"), !value.contains("\n") else { throw CaptionEventError.invalidPage }
            return value
        }
        guard let mime = try single("Content-Type", maximum: 128) else { throw CaptionEventError.invalidPage }
        let parts = mime.lowercased().split(separator: ";", omittingEmptySubsequences: false).map { $0.trimmingCharacters(in: .whitespaces) }
        guard parts.count <= 2, parts.first == "application/json",
              parts.count == 1 || ["charset=utf-8", "charset=\"utf-8\""].contains(parts[1]) else { throw CaptionEventError.invalidPage }
        if let encoding = try single("Content-Encoding", maximum: 32), encoding.lowercased() != "identity" { throw CaptionEventError.invalidPage }
        guard response.expectedContentLength <= Int64(maximumBytes) else { throw CaptionEventError.invalidPage }
        guard let raw = try single("Content-Length", maximum: 20) else { return nil }
        guard !raw.isEmpty, raw == "0" || raw.utf8.first != 48, raw.utf8.allSatisfy({ (48...57).contains($0) }),
              let length = Int(raw), length <= maximumBytes else { throw CaptionEventError.invalidPage }
        return length
    }
    private static func object(_ value: Any?) throws -> [String: Any] {
        guard let row = value as? [String: Any] else { throw CaptionEventError.invalidPage }; return row
    }
    private static func string(_ value: Any?) throws -> String {
        guard let value = value as? String else { throw CaptionEventError.invalidPage }; return value
    }
    private static func boolean(_ value: Any?) throws -> Bool {
        guard let number = value as? NSNumber, CFGetTypeID(number) == CFBooleanGetTypeID() else { throw CaptionEventError.invalidPage }
        return number.boolValue
    }
    private static func number(_ value: Any?) throws -> NSNumber {
        guard let number = value as? NSNumber, CFGetTypeID(number) != CFBooleanGetTypeID(), number.doubleValue.isFinite else { throw CaptionEventError.invalidPage }
        return number
    }
    private static func integer(_ value: Any?, minimum: Int64 = 0) throws -> Int64 {
        let number = try number(value), spelling = String(cString: number.objCType)
        let actual = number.int64Value
        guard spelling != "f", spelling != "d", (minimum...CaptionValidation.maxSafeInteger).contains(actual),
              number.doubleValue == Double(actual) else { throw CaptionEventError.invalidPage }
        return actual
    }
    private static func identifier(_ value: Any?) throws -> String {
        let value = try string(value)
        guard CaptionValidation.safeID(value) else { throw CaptionEventError.invalidPage }; return value
    }
    private static func profile(_ value: Any?) throws {
        let value = try string(value)
        guard (1...128).contains(value.utf8.count), value.utf8.allSatisfy({
            (65...90).contains($0) || (97...122).contains($0) || (48...57).contains($0) || [95, 45, 46, 58].contains($0)
        }) else { throw CaptionEventError.invalidPage }
    }
    private static func array(_ row: [String: Any], _ key: String, maximum: Int, optional: Bool = false) throws -> [Any] {
        if optional && !row.keys.contains(key) { return [] }
        guard let rows = row[key] as? [Any], rows.count <= maximum else { throw CaptionEventError.invalidPage }; return rows
    }
    private static func segment(_ row: [String: Any], session: String, partial: Bool) throws -> String {
        guard try identifier(row["session_id"]) == session else { throw CaptionEventError.invalidPage }
        let segment = try identifier(row["segment_id"]), track = try identifier(row["track_id"])
        if let id = row["id"] { guard try identifier(id) == segment else { throw CaptionEventError.invalidPage } }
        let revision = try integer(row["revision"], minimum: 1), source = try integer(row["source_revision"], minimum: 1)
        guard source <= revision, !partial || source == revision,
              try integer(row["end_ms"]) >= integer(row["start_ms"]), try boolean(row["is_final"]) == !partial else { throw CaptionEventError.invalidPage }
        try CaptionValidation.text(string(row["source_text"]), limit: 2000, nonblank: true)
        if partial {
            if let value = row["model_profile_version"] { try profile(value) }
            guard !row.keys.contains("cursor"), !row.keys.contains("event_id"),
                  !row.keys.contains("translated_text") || row["translated_text"] is NSNull else { throw CaptionEventError.invalidPage }
            if let kind = row["type"] { guard try string(kind) == "asr.partial" else { throw CaptionEventError.invalidPage } }
            if let epoch = row["epoch"] { guard try integer(epoch) <= Int64(UInt32.max) else { throw CaptionEventError.invalidPage } }
        } else {
            try profile(row["model_profile_version"])
            guard row.keys.contains("translated_text") else { throw CaptionEventError.invalidPage }
            if !(row["translated_text"] is NSNull) { try CaptionValidation.text(string(row["translated_text"]), limit: 4000, nonblank: false) }
            _ = try identifier(row["translation_state"])
        }
        return track
    }
    // Event-specific type checks, followed by the unchanged bounded SessionSnapshot decoder.
    // JSONSerialization may normalize numeric spelling/duplicate keys: native lexical parity is UNVERIFIED.
    // This deliberately does not call the one-MiB SessionManagementJSON or add a generic tokenizer.
    private static func snapshotTypes(_ row: [String: Any]) throws {
        for key in ["completed", "capture_paused"] where row.keys.contains(key) { _ = try boolean(row[key]) }
        if row.keys.contains("version") { _ = try integer(row["version"], minimum: 1) }
        if let expiry = row["expires_at"], !(expiry is NSNull) { _ = try number(expiry) }
        if let permissions = row["permissions"] {
            let permissions = try object(permissions)
            for key in ["read", "capture", "control", "owner", "export", "edit"] { _ = try boolean(permissions[key]) }
        }
        if let capabilities = row["capabilities"] {
            let capabilities = try object(capabilities)
            for key in ["ready", "provider_ready", "translation"] where capabilities.keys.contains(key) { _ = try boolean(capabilities[key]) }
            if capabilities.keys.contains("sample_rate") { _ = try integer(capabilities["sample_rate"]) }
        }
        _ = try array(row, "tracks", maximum: 100)
        let finals = try array(row, "segments", maximum: 10_000)
        let partials = try array(row, "partial_segments", maximum: maximumPartials, optional: true)
        for item in finals + partials {
            let item = try object(item); _ = try boolean(item["is_final"])
            for key in ["revision", "source_revision", "start_ms", "end_ms"] { _ = try integer(item[key]) }
        }
    }
    private struct EmbeddedSnapshot: Decodable { let snapshot: SessionSnapshot }
    static func decode(_ bytes: Data, session: String, tenant: String, after: String) throws -> CaptionEventSummary {
        guard bytes.count <= maximumBytes else { throw CaptionEventError.invalidPage }
        try DirectoryValidation.identifier(session); try DirectoryValidation.identifier(tenant)
        let requested = try cursor(after)
        try SnapshotJSON.validateUnicode(bytes)
        let page = try object(JSONSerialization.jsonObject(with: bytes))
        let next = try string(page["cursor"]), head = try cursor(next), resync = try boolean(page["resync_required"])
        let events = try array(page, "events", maximum: maximumEvents), hasSnapshot = page.keys.contains("snapshot")
        guard !(after == "0" || resync) || hasSnapshot, !hasSnapshot || events.isEmpty,
              head >= requested || (resync && hasSnapshot) else { throw CaptionEventError.invalidPage }
        var previous = requested
        for item in events {
            let row = try object(item), position = try string(row["cursor"]), current = try cursor(position)
            guard try identifier(row["session_id"]) == session, try string(row["event_id"]) == "evt_" + position,
                  current > previous, current <= head else { throw CaptionEventError.invalidPage }
            let created = try number(row["created"]).doubleValue
            guard (0...maximumTimestamp).contains(created) else { throw CaptionEventError.invalidPage }
            switch try string(row["type"]) {
            case "asr.final", "translation.final": _ = try segment(row, session: session, partial: false)
            case "warning":
                _ = try segment(row, session: session, partial: false)
                guard ["translation_failed", "translation_queue_full"].contains(try string(row["code"])), try boolean(row["retryable"]) else { throw CaptionEventError.invalidPage }
            case "session.state":
                guard ["idle", "live", "draining"].contains(try string(row["state"])) else { throw CaptionEventError.invalidPage }
                _ = try integer(row["version"], minimum: 1); _ = try boolean(row["completed"])
            default: throw CaptionEventError.invalidPage
            }
            previous = current
        }
        guard hasSnapshot || previous == head else { throw CaptionEventError.invalidPage }
        let partials = try array(page, "partial_segments", maximum: maximumPartials, optional: true)
        let drafts = try array(page, "translation_drafts", maximum: maximumDrafts, optional: true)
        var tracks = Set<String>()
        for item in partials {
            let track = try segment(object(item), session: session, partial: true)
            guard tracks.insert(track).inserted else { throw CaptionEventError.invalidPage }
        }
        if hasSnapshot {
            let raw = try object(page["snapshot"]); try snapshotTypes(raw)
            let snapshot = try JSONDecoder().decode(EmbeddedSnapshot.self, from: bytes).snapshot
            guard snapshot.id == session else { throw CaptionEventError.invalidPage }
            try DirectoryValidation.scope(snapshot.tenant_id, selected: tenant)
            guard snapshot.permissions?.read != false else { throw CaptionEventError.forbidden }
            try snapshot.validateSelection(id: session, tenant: tenant)
            // Private validation only: this snapshot never refreshes rendered captions or capture authority.
        }
        return CaptionEventSummary(after: after, nextCursor: next, eventCount: events.count, resync: resync,
                                   hasSnapshot: hasSnapshot, volatile: !partials.isEmpty || !drafts.isEmpty)
    }
}

final class CaptionChangeProposal: Sendable {
    fileprivate let generation: UInt64
    fileprivate let summary: CaptionEventSummary
    let needsSnapshot: Bool
    fileprivate init(generation: UInt64, summary: CaptionEventSummary, needsSnapshot: Bool) {
        self.generation = generation; self.summary = summary; self.needsSnapshot = needsSnapshot
    }
}
// Pure, owned by the caller's MainActor. No clock creation, timer, I/O, private text or raw-page cache.
struct CaptionChangeFeed {
    private(set) var cursor = "0"
    private var resetGeneration: UInt64 = 0
    private var initialized = false
    private var hadVolatile = false
    private var metadataActualGETAt: TimeInterval?
    private var lastMonotonicTime: TimeInterval?
    private var pending: CaptionChangeProposal?
    mutating func reset() {
        resetGeneration &+= 1; cursor = "0"; initialized = false; hadVolatile = false
        metadataActualGETAt = nil; lastMonotonicTime = nil; pending = nil
    }
    private func validateTime(_ now: TimeInterval) throws {
        guard now.isFinite, now >= 0, lastMonotonicTime == nil || now >= lastMonotonicTime! else { throw CaptionEventError.staleProposal }
    }
    mutating func prepare(_ summary: CaptionEventSummary, now: TimeInterval) throws -> CaptionChangeProposal {
        try validateTime(now)
        guard summary.after == cursor else { throw CaptionEventError.staleProposal }
        let due = metadataActualGETAt == nil || now - metadataActualGETAt! >= 15
        let needed = !initialized || summary.hasSnapshot || summary.resync || summary.eventCount > 0 || summary.volatile || hadVolatile || due
        let proposal = CaptionChangeProposal(generation: resetGeneration, summary: summary, needsSnapshot: needed)
        pending = proposal; lastMonotonicTime = now; return proposal
    }
    func owns(_ proposal: CaptionChangeProposal) -> Bool { pending === proposal && proposal.generation == resetGeneration }
    mutating func commit(_ proposal: CaptionChangeProposal, snapshotAccepted: Bool = false, snapshotVolatile: Bool = false, now: TimeInterval) throws {
        try validateTime(now)
        guard owns(proposal), !proposal.needsSnapshot || snapshotAccepted, !snapshotVolatile || snapshotAccepted else { throw CaptionEventError.staleProposal }
        cursor = proposal.summary.nextCursor // ORIGINAL page cursor, never a later snapshot head.
        hadVolatile = proposal.summary.volatile || (snapshotAccepted && snapshotVolatile); initialized = true
        if snapshotAccepted { metadataActualGETAt = now }
        lastMonotonicTime = now; pending = nil
    }
    mutating func rememberSnapshot(now: TimeInterval, volatile: Bool) throws {
        try validateTime(now); metadataActualGETAt = now; lastMonotonicTime = now; hadVolatile = volatile
    }
    mutating func abort(_ proposal: CaptionChangeProposal) { if owns(proposal) { pending = nil } }
}
