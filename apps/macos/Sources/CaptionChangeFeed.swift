import Foundation
import CoreFoundation

// Read-only change detection, NOT a caption reducer. Only bounded summaries survive decoding.
struct CaptionEventCursor: Equatable, Comparable {
    let rawValue: String
    private let value: Int64
    init(_ text: String) throws {
        let digits = text.utf8
        guard !digits.isEmpty, digits.count <= 19, digits.allSatisfy({ (48...57).contains($0) }),
              text == "0" || digits.first != 48, let value = Int64(text), value >= 0 else { throw NativeFailure.invalidResponse }
        self.rawValue = text; self.value = value // Int64 rejects anything above 9223372036854775807. Never Double.
    }
    static func < (left: Self, right: Self) -> Bool { left.value < right.value }
}

enum CaptionEventPageError: Error { case knownReadDenied }

// Only the scoped API produces this after current credential/resource status fences.
struct CaptionEventReadFailure: Error {
    let authority: NativeFailure
    let credentialIdentity: UUID
}

struct CaptionEventSummary {
    let after: String
    let cursor: String
    let eventCount: Int
    let resync: Bool
    let hasSnapshot: Bool
    let hasVolatile: Bool
}

enum CaptionEventValidation {
    static let maximumBytes = 8 * 1024 * 1024
    static let maximumEvents = 100
    static let maximumPartials = 64
    static let maximumCreated: Double = 253_402_300_799
    private static let sidKey = CodingUserInfoKey(rawValue: "eventSessionID")!
    private static let tenantKey = CodingUserInfoKey(rawValue: "eventTenantID")!
    private static let afterKey = CodingUserInfoKey(rawValue: "eventAfter")!

    static func headers(_ response: HTTPURLResponse) throws -> Int? {
        // Reuse existing JSON/MIME/identity and 8MiB admission, with an additional canonical length check.
        let length = try TranscriptContentValidation.headers(response)
        if let raw = response.value(forHTTPHeaderField: "Content-Length") {
            guard try SessionManagementValidation.decimal(raw, maximum: maximumBytes) == length else { throw NativeFailure.invalidResponse }
        }
        return length
    }
    static func summary(_ data: Data, sessionID: String, tenantID: String, after: String) throws -> CaptionEventSummary {
        try DirectoryValidation.identifier(sessionID); try DirectoryValidation.identifier(tenantID)
        _ = try CaptionEventCursor(after)
        guard data.count <= maximumBytes, String(data: data, encoding: .utf8) != nil else { throw NativeFailure.invalidResponse }
        // Foundation admission is transient, never a raw event cache. This is not a new JSON tokenizer.
        // Numeric storage-kind checks are conservative; no claim of raw JSON lexical/duplicate-key parity.
        let object = try JSONSerialization.jsonObject(with: data)
        try actualTypes(object, sessionID: sessionID, tenantID: tenantID)
        let decoder = JSONDecoder()
        decoder.userInfo[sidKey] = sessionID; decoder.userInfo[tenantKey] = tenantID; decoder.userInfo[afterKey] = after
        return try decoder.decode(Page.self, from: data).summary
    }
    private static func number(_ value: Any?) throws -> NSNumber {
        guard let value = value as? NSNumber, CFGetTypeID(value) != CFBooleanGetTypeID() else { throw NativeFailure.invalidResponse }
        return value
    }
    private static func integer(_ value: Any?, minimum: Int = 0, maximum: Int = CaptionValidation.safeIntegerMax) throws {
        let value = try number(value)
        guard ["c", "s", "i", "l", "q", "C", "S", "I", "L", "Q"].contains(String(cString: value.objCType)),
              value.doubleValue >= Double(minimum), value.doubleValue <= Double(maximum),
              value.int64Value >= Int64(minimum), value.int64Value <= Int64(maximum) else { throw NativeFailure.invalidResponse }
    }
    private static func boolean(_ value: Any?) throws -> Bool {
        guard let value = value as? NSNumber, CFGetTypeID(value) == CFBooleanGetTypeID() else { throw NativeFailure.invalidResponse }
        return value.boolValue
    }
    private static func rows(_ value: Any?, maximum: Int) throws -> [[String: Any]] {
        guard let values = value as? [[String: Any]], values.count <= maximum else { throw NativeFailure.invalidResponse }
        return values
    }
    private static func segmentTypes(_ row: [String: Any], partial: Bool) throws {
        for key in ["revision", "source_revision"] { try integer(row[key], minimum: 1) }
        for key in ["start_ms", "end_ms"] { try integer(row[key]) }
        guard try boolean(row["is_final"]) == !partial else { throw NativeFailure.invalidResponse }
        if let epoch = row["epoch"], partial { try integer(epoch, maximum: Int(UInt32.max)) }
    }
    private static func actualTypes(_ object: Any, sessionID: String, tenantID: String) throws {
        guard let page = object as? [String: Any] else { throw NativeFailure.invalidResponse }
        _ = try boolean(page["resync_required"])
        for event in try rows(page["events"], maximum: CaptionEventValidation.maximumEvents) {
            let created = try number(event["created"]).doubleValue
            guard created.isFinite, created >= 0, created <= CaptionEventValidation.maximumCreated else { throw NativeFailure.invalidResponse }
            if event["type"] as? String == "session.state" {
                try integer(event["version"], minimum: 1); _ = try boolean(event["completed"])
            } else {
                try segmentTypes(event, partial: false)
                if event["type"] as? String == "warning", try boolean(event["retryable"]) != true { throw NativeFailure.invalidResponse }
            }
        }
        if let partials = page["partial_segments"] {
            for partial in try rows(partials, maximum: CaptionEventValidation.maximumPartials) { try segmentTypes(partial, partial: true) }
        }
        if let drafts = page["translation_drafts"] {
            guard let drafts = drafts as? [Any], drafts.count <= maximumPartials else { throw NativeFailure.invalidResponse }
        }
        if let raw = page["snapshot"] {
            guard let snapshot = raw as? [String: Any], snapshot["id"] as? String == sessionID else { throw NativeFailure.invalidResponse }
            if let tenant = snapshot["tenant_id"] {
                guard let tenant = tenant as? String else { throw NativeFailure.invalidResponse }
                try DirectoryValidation.scope(tenant, selected: tenantID)
            }
            if let permissions = snapshot["permissions"] as? [String: Any] {
                if try boolean(permissions["read"]) == false { throw CaptionEventPageError.knownReadDenied }
                for key in ["capture", "control", "owner", "export", "edit"] { _ = try boolean(permissions[key]) }
            }
            try integer(snapshot["version"], minimum: 1); _ = try boolean(snapshot["completed"])
            if let paused = snapshot["capture_paused"] { _ = try boolean(paused) }
            if let expiry = snapshot["expires_at"], !(expiry is NSNull) {
                let expiry = try number(expiry).doubleValue
                guard expiry.isFinite, expiry >= 0, expiry <= Double(DirectoryValidation.safeIntegerMax) else { throw NativeFailure.invalidResponse }
            }
            for segment in try rows(snapshot["segments"], maximum: CaptionProjection.maximumDurable) { try segmentTypes(segment, partial: false) }
            _ = try rows(snapshot["tracks"], maximum: 100)
            if let partials = snapshot["partial_segments"] {
                for partial in try rows(partials, maximum: CaptionEventValidation.maximumPartials) { try segmentTypes(partial, partial: true) }
            }
            // Existing NativeSnapshot + CaptionProjection validate every bounded row/text and selected scope below.
        }
    }
    private static func metadataIdentifier(_ value: String) throws {
        guard (1...128).contains(value.utf8.count), value.utf8.allSatisfy({
            (65...90).contains($0) || (97...122).contains($0) || (48...57).contains($0) || [45, 95, 46, 58].contains($0)
        }) else { throw NativeFailure.invalidResponse }
    }
    private struct Event: Decodable {
        let cursor: CaptionEventCursor
        let sessionID: String
        enum CodingKeys: String, CodingKey {
            case type, cursor, created, revision, state, version, completed, code, retryable
            case eventID = "event_id", sessionID = "session_id", trackID = "track_id", segmentID = "segment_id"
            case sourceRevision = "source_revision", startMS = "start_ms", endMS = "end_ms"
            case sourceText = "source_text", translatedText = "translated_text", isFinal = "is_final"
            case modelProfileVersion = "model_profile_version", translationState = "translation_state"
        }
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            cursor = try CaptionEventCursor(c.decode(String.self, forKey: .cursor))
            sessionID = try c.decode(String.self, forKey: .sessionID); try DirectoryValidation.identifier(sessionID)
            let eventID = try c.decode(String.self, forKey: .eventID)
            try DirectoryValidation.identifier(eventID)
            guard eventID == "evt_" + cursor.rawValue else { throw NativeFailure.invalidResponse }
            let created = try c.decode(Double.self, forKey: .created)
            guard created.isFinite, created >= 0, created <= CaptionEventValidation.maximumCreated else { throw NativeFailure.invalidResponse }
            switch try c.decode(String.self, forKey: .type) {
            case "session.state":
                guard ["idle", "live", "draining"].contains(try c.decode(String.self, forKey: .state)) else { throw NativeFailure.invalidResponse }
                try CaptionValidation.integer(c.decode(Int.self, forKey: .version), minimum: 1)
                _ = try c.decode(Bool.self, forKey: .completed)
            case "asr.final", "translation.final", "warning":
                try DirectoryValidation.identifier(c.decode(String.self, forKey: .trackID))
                try DirectoryValidation.identifier(c.decode(String.self, forKey: .segmentID))
                let revision = try c.decode(Int.self, forKey: .revision), source = try c.decode(Int.self, forKey: .sourceRevision)
                try CaptionValidation.integer(revision, minimum: 1); try CaptionValidation.integer(source, minimum: 1)
                let start = try c.decode(Int.self, forKey: .startMS), end = try c.decode(Int.self, forKey: .endMS)
                try CaptionValidation.integer(start); try CaptionValidation.integer(end)
                guard end >= start, source <= revision, try c.decode(Bool.self, forKey: .isFinal) == true else { throw NativeFailure.invalidResponse }
                try CaptionValidation.text(c.decode(String.self, forKey: .sourceText), maximum: 2000, nonblank: true)
                guard c.contains(.translatedText) else { throw NativeFailure.invalidResponse }
                if let translated = try c.decodeIfPresent(String.self, forKey: .translatedText) { try CaptionValidation.text(translated, maximum: 4000) }
                try CaptionEventValidation.metadataIdentifier(c.decode(String.self, forKey: .modelProfileVersion))
                try CaptionEventValidation.metadataIdentifier(c.decode(String.self, forKey: .translationState))
                if try c.decode(String.self, forKey: .type) == "warning" {
                    guard ["translation_failed", "translation_queue_full"].contains(try c.decode(String.self, forKey: .code)),
                          try c.decode(Bool.self, forKey: .retryable) == true else { throw NativeFailure.invalidResponse }
                }
            default: throw NativeFailure.invalidResponse
            }
        }
    }
    private struct IgnoredDraft: Decodable { init(from decoder: Decoder) throws {} } // Array bound only; no draft UI/semantic validation.
    private struct Page: Decodable {
        let summary: CaptionEventSummary
        enum CodingKeys: String, CodingKey {
            case events, cursor, snapshot
            case resync = "resync_required", partials = "partial_segments", drafts = "translation_drafts"
        }
        init(from decoder: Decoder) throws {
            guard let sid = decoder.userInfo[CaptionEventValidation.sidKey] as? String, let tenant = decoder.userInfo[CaptionEventValidation.tenantKey] as? String,
                  let after = decoder.userInfo[CaptionEventValidation.afterKey] as? String else { throw NativeFailure.invalidResponse }
            let c = try decoder.container(keyedBy: CodingKeys.self)
            let requested = try CaptionEventCursor(after), cursor = try CaptionEventCursor(c.decode(String.self, forKey: .cursor))
            let resync = try c.decode(Bool.self, forKey: .resync), hasSnapshot = c.contains(.snapshot)
            guard hasSnapshot || (!resync && after != "0") else { throw NativeFailure.invalidResponse }
            guard cursor >= requested || (resync && hasSnapshot) else { throw NativeFailure.invalidResponse }
            let events = try CaptionValidation.array(Event.self, from: c, key: .events, maximum: CaptionEventValidation.maximumEvents)
            if hasSnapshot {
                guard events.isEmpty else { throw NativeFailure.invalidResponse }
                let value = try c.decode(NativeSnapshot.self, forKey: .snapshot)
                guard value.id == sid, value.permissions?.read == true else { throw NativeFailure.invalidResponse }
                try value.validateScope(selected: tenant) // Private validation only: no remember, render or permission-age refresh.
            } else {
                var previous = requested
                for event in events {
                    guard event.sessionID == sid, event.cursor > previous, event.cursor <= cursor else { throw NativeFailure.invalidResponse }
                    previous = event.cursor
                }
                guard previous == cursor else { throw NativeFailure.invalidResponse } // Empty delta cannot jump. Gaps are legal.
            }
            let partials = try c.contains(.partials) ? CaptionValidation.array(PartialCaptionSegment.self, from: c, key: .partials, maximum: CaptionEventValidation.maximumPartials) : []
            var tracks = Set<String>()
            for partial in partials {
                guard partial.sessionID == sid, tracks.insert(partial.trackID).inserted else { throw NativeFailure.invalidResponse }
                // A newly created track need not be in any OLD cached snapshot inventory.
            }
            let drafts = try c.contains(.drafts) ? CaptionValidation.array(IgnoredDraft.self, from: c, key: .drafts, maximum: CaptionEventValidation.maximumPartials) : []
            summary = CaptionEventSummary(after: after, cursor: cursor.rawValue, eventCount: events.count, resync: resync,
                hasSnapshot: hasSnapshot, hasVolatile: !partials.isEmpty || !drafts.isEmpty)
        }
    }
}

// Pure two-phase state. Caller supplies finite, ordered monotonic time; no I/O, timer or private text.
struct CaptionChangeFeed {
    final class Proposal {
        let summary: CaptionEventSummary
        let requiresRefresh: Bool
        fileprivate let generation: UInt64
        fileprivate init(summary: CaptionEventSummary, requiresRefresh: Bool, generation: UInt64) {
            self.summary = summary; self.requiresRefresh = requiresRefresh; self.generation = generation
        }
    }
    private(set) var cursor = "0"
    private(set) var initialized = false
    private(set) var hadVolatile = false
    private(set) var metadataRefreshedAt: TimeInterval?
    private var lastClock: TimeInterval?
    private(set) var generation: UInt64 = 0
    private var pending: Proposal?
    mutating func reset() {
        generation &+= 1; cursor = "0"; initialized = false; hadVolatile = false
        pending = nil; metadataRefreshedAt = nil; lastClock = nil
    }
    private func validateClock(_ now: TimeInterval) throws {
        guard now.isFinite, now >= 0, lastClock.map({ now >= $0 }) ?? true else { throw NativeFailure.invalidResponse }
    }
    mutating func prepare(_ summary: CaptionEventSummary, now: TimeInterval) throws -> Proposal {
        try validateClock(now)
        guard summary.after == cursor, (0...CaptionEventValidation.maximumEvents).contains(summary.eventCount) else { throw NativeFailure.invalidResponse }
        let after = try CaptionEventCursor(summary.after), next = try CaptionEventCursor(summary.cursor)
        guard summary.hasSnapshot || (!summary.resync && summary.after != "0"),
              !summary.hasSnapshot || summary.eventCount == 0,
              next >= after || (summary.resync && summary.hasSnapshot),
              summary.hasSnapshot || summary.eventCount > 0 || next == after else { throw NativeFailure.invalidResponse }
        let due = metadataRefreshedAt.map { now - $0 >= 15 } ?? true
        let refresh = !initialized || summary.hasSnapshot || summary.resync || summary.eventCount > 0 || summary.hasVolatile || hadVolatile || due
        let proposal = Proposal(summary: summary, requiresRefresh: refresh, generation: generation)
        pending = proposal; lastClock = now // No cursor/metadata change while a normal snapshot GET can still fail.
        return proposal
    }
    func isCurrent(_ proposal: Proposal) -> Bool { pending === proposal && proposal.generation == generation && proposal.summary.after == cursor }
    mutating func commit(_ proposal: Proposal, snapshotAccepted: Bool = false, snapshotHasVolatile: Bool = false, now: TimeInterval) throws {
        try validateClock(now)
        guard isCurrent(proposal), !proposal.requiresRefresh || snapshotAccepted else { throw NativeFailure.invalidResponse }
        cursor = proposal.summary.cursor
        hadVolatile = proposal.summary.hasVolatile || (snapshotAccepted && snapshotHasVolatile); initialized = true
        if snapshotAccepted { metadataRefreshedAt = now } // Only actual full GET accepted + published by current parent.
        lastClock = now; pending = nil
    }
    mutating func abort(_ proposal: Proposal) { if pending === proposal { pending = nil } }
    mutating func recordActualSnapshot(now: TimeInterval, snapshotHasVolatile: Bool) throws {
        try validateClock(now); metadataRefreshedAt = now; lastClock = now; hadVolatile = snapshotHasVolatile // Manual/preflight/final actual GET; never jump cursor.
    }
}
