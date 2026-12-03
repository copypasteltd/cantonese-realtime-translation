import Foundation

// Typed owner-only projections. Unknown response fields (including author credentials,
// raw bodies and timestamps) are discarded by these explicit CodingKeys.
enum TranscriptContentValidation {
    static let maximumBytes = 8 * 1024 * 1024
    static let maximumRows = 200
    static let historyPageSize = 20
    // Foundation Int decoding validates values; lexical JSON numeric spelling remains unverified here.
    static func cursor(_ value: String) throws -> Int {
        guard !value.isEmpty, value.utf8.count <= 16, value.utf8.allSatisfy({ (48...57).contains($0) }),
              value == "0" || value.utf8.first != 48, let number = Int(value), number <= maximumVersion else { throw NativeFailure.invalidResponse }
        return number
    }
    static func historyVersion(_ value: String) throws {
        guard value.utf8.count == 64, value.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }) else { throw NativeFailure.invalidResponse }
    }
    static let searchLimit = 50
    static let maximumOffset = 1_000_000
    static let maximumVersion = 9_007_199_254_740_991
    static let maximumEditVersion = 2_147_483_647
    static let maximumExpectedEditVersion = 2_147_483_646
    static let maximumTimestamp = 359_999_999

    static func identifier(_ value: String) throws {
        guard (1...128).contains(value.utf8.count), value.unicodeScalars.allSatisfy({ scalar in
            (65...90).contains(scalar.value) || (97...122).contains(scalar.value) ||
            (48...57).contains(scalar.value) || scalar.value == 95 || scalar.value == 45
        }) else { throw NativeFailure.invalidResponse }
    }
    static func integer(_ value: Int, minimum: Int = 1, maximum: Int = maximumVersion) throws {
        guard value >= minimum, value <= maximum else { throw NativeFailure.invalidResponse }
    }
    static func editVersion(_ value: Int, minimum: Int = 0) throws {
        try integer(value, minimum: minimum, maximum: maximumEditVersion)
    }
    static func text(_ value: String, maximum: Int = 20_000, nonblank: Bool = false) throws {
        // Scalar counts match the server's Unicode code-point limits. Never trim or normalize.
        guard value.unicodeScalars.count <= maximum, value.data(using: .utf8) != nil,
              value.unicodeScalars.allSatisfy({ scalar in
                  scalar.properties.generalCategory != .surrogate &&
                  (scalar.properties.generalCategory != .control || [9, 10, 13].contains(scalar.value))
              }) else { throw NativeFailure.invalidResponse }
        if nonblank {
            // Server accepts Cf mixed with visible text, but a C*/Z*-only draft is blank.
            let invisible: Set<Unicode.GeneralCategory> = [.control, .format, .surrogate, .privateUse, .unassigned, .spaceSeparator, .lineSeparator, .paragraphSeparator]
            guard value.unicodeScalars.contains(where: { !invisible.contains($0.properties.generalCategory) && !$0.properties.isWhitespace }) else { throw NativeFailure.invalidResponse }
        }
    }
    static func sameText(_ left: String, _ right: String) -> Bool { left.utf8.elementsEqual(right.utf8) }
    static func sameOptionalText(_ left: String?, _ right: String?) -> Bool {
        switch (left, right) { case (nil, nil): return true; case let (left?, right?): return sameText(left, right); default: return false }
    }
    static func query(_ value: String) throws {
        // Literal Unicode search: do not reinterpret %, _, !, markup, or URL-like text.
        guard (1...500).contains(value.unicodeScalars.count), value.data(using: .utf8) != nil,
              !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { throw NativeFailure.invalidResponse }
    }
    static func array<T: Decodable, K: CodingKey>(_ type: T.Type, from c: KeyedDecodingContainer<K>, key: K, maximum: Int = maximumRows) throws -> [T] {
        var values = try c.nestedUnkeyedContainer(forKey: key)
        if let count = values.count, count > maximum { throw NativeFailure.invalidResponse }
        var result: [T] = []
        while !values.isAtEnd {
            guard result.count < maximum else { throw NativeFailure.invalidResponse }
            result.append(try values.decode(T.self))
        }
        return result
    }
    static func nullableText<K: CodingKey>(from c: KeyedDecodingContainer<K>, key: K, maximum: Int = 20_000, nonblank: Bool = false) throws -> String? {
        // Explicit nullable server fields are required; missing and malformed are not nil.
        guard c.contains(key) else { throw NativeFailure.invalidResponse }
        if try c.decodeNil(forKey: key) { return nil }
        let value = try c.decode(String.self, forKey: key)
        try text(value, maximum: maximum, nonblank: nonblank)
        return value
    }
    static func bearerLive(until expiry: Date) -> Bool { Date() < expiry }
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
        guard !raw.isEmpty, raw.utf8.allSatisfy({ (48...57).contains($0) }), let length = Int(raw), length <= maximumBytes else { throw NativeFailure.invalidResponse }
        return length
    }
}

struct TranscriptMachine: Decodable {
    let segmentID: String
    let sessionID: String
    let trackID: String
    let sourceText: String
    let translatedText: String?
    let translationState: String
    let startMS: Int
    let endMS: Int
    let revision: Int
    let sourceRevision: Int
    let modelProfileVersion: String
    enum CodingKeys: String, CodingKey {
        case id, revision
        case segmentID = "segment_id", sessionID = "session_id", trackID = "track_id"
        case sourceText = "source_text", translatedText = "translated_text", translationState = "translation_state"
        case startMS = "start_ms", endMS = "end_ms", sourceRevision = "source_revision"
        case modelProfileVersion = "model_profile_version", isFinal = "is_final"
    }
    // History's id is a numeric DB history-row ID, NOT the current segment ID.
    init(from decoder: Decoder) throws { try self.init(from: decoder, historyRow: false) }
    init(from decoder: Decoder, historyRow: Bool) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        segmentID = try c.decode(String.self, forKey: .segmentID)
        sessionID = try c.decode(String.self, forKey: .sessionID)
        trackID = try c.decode(String.self, forKey: .trackID)
        if !historyRow, try c.decode(String.self, forKey: .id) != segmentID { throw NativeFailure.invalidResponse }
        guard try c.decode(Bool.self, forKey: .isFinal) == true else { throw NativeFailure.invalidResponse }
        sourceText = try c.decode(String.self, forKey: .sourceText)
        translatedText = try TranscriptContentValidation.nullableText(from: c, key: .translatedText)
        translationState = try c.decode(String.self, forKey: .translationState)
        startMS = try c.decode(Int.self, forKey: .startMS); endMS = try c.decode(Int.self, forKey: .endMS)
        revision = try c.decode(Int.self, forKey: .revision); sourceRevision = try c.decode(Int.self, forKey: .sourceRevision)
        modelProfileVersion = try c.decode(String.self, forKey: .modelProfileVersion)
        for value in [segmentID, sessionID, trackID, translationState, modelProfileVersion] { try TranscriptContentValidation.identifier(value) }
        try TranscriptContentValidation.text(sourceText, nonblank: true)
        try TranscriptContentValidation.integer(revision); try TranscriptContentValidation.integer(sourceRevision)
        try TranscriptContentValidation.integer(startMS, minimum: 0, maximum: TranscriptContentValidation.maximumTimestamp)
        try TranscriptContentValidation.integer(endMS, minimum: 0, maximum: TranscriptContentValidation.maximumTimestamp)
        guard endMS >= startMS, sourceRevision <= revision else { throw NativeFailure.invalidResponse }
    }
    func sameValues(as other: TranscriptMachine) -> Bool {
        segmentID == other.segmentID && sessionID == other.sessionID && trackID == other.trackID &&
        TranscriptContentValidation.sameText(sourceText, other.sourceText) && TranscriptContentValidation.sameOptionalText(translatedText, other.translatedText) &&
        translationState == other.translationState && startMS == other.startMS && endMS == other.endMS &&
        revision == other.revision && sourceRevision == other.sourceRevision && modelProfileVersion == other.modelProfileVersion
    }
    func validateScope(session: String, segment: String) throws {
        guard sessionID == session, segmentID == segment else { throw NativeFailure.invalidResponse }
    }
}

struct TranscriptHistoryRow: Decodable, Identifiable {
    let databaseID: Int
    let machine: TranscriptMachine
    let operation: String
    var id: Int { databaseID }
    enum CodingKeys: String, CodingKey { case id, operation }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        databaseID = try c.decode(Int.self, forKey: .id)
        try TranscriptContentValidation.integer(databaseID)
        operation = try c.decode(String.self, forKey: .operation)
        guard ["insert", "update", "baseline"].contains(operation) else { throw NativeFailure.invalidResponse }
        machine = try TranscriptMachine(from: decoder, historyRow: true)
    }
}

struct TranscriptHumanEdit: Decodable, Identifiable {
    let databaseID: Int
    let sessionID: String
    let segmentID: String
    let editVersion: Int
    let machineRevision: Int
    let sourceRevision: Int
    let sourceText: String?
    let translatedText: String?
    let reason: String?
    var id: Int { databaseID }
    enum CodingKeys: String, CodingKey {
        case id, reason
        case sessionID = "session_id", segmentID = "segment_id", editVersion = "edit_version"
        case machineRevision = "machine_revision", sourceRevision = "source_revision"
        case sourceText = "source_text", translatedText = "translated_text"
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        databaseID = try c.decode(Int.self, forKey: .id); try TranscriptContentValidation.integer(databaseID)
        sessionID = try c.decode(String.self, forKey: .sessionID); segmentID = try c.decode(String.self, forKey: .segmentID)
        try TranscriptContentValidation.identifier(sessionID); try TranscriptContentValidation.identifier(segmentID)
        editVersion = try c.decode(Int.self, forKey: .editVersion); try TranscriptContentValidation.editVersion(editVersion, minimum: 1)
        machineRevision = try c.decode(Int.self, forKey: .machineRevision); sourceRevision = try c.decode(Int.self, forKey: .sourceRevision)
        try TranscriptContentValidation.integer(machineRevision); try TranscriptContentValidation.integer(sourceRevision)
        guard sourceRevision <= machineRevision else { throw NativeFailure.invalidResponse }
        sourceText = try TranscriptContentValidation.nullableText(from: c, key: .sourceText, nonblank: true)
        translatedText = try TranscriptContentValidation.nullableText(from: c, key: .translatedText, nonblank: true)
        reason = try TranscriptContentValidation.nullableText(from: c, key: .reason, maximum: 1000, nonblank: true)
        guard sourceText != nil || translatedText != nil else { throw NativeFailure.invalidResponse }
    }
    func sameValues(as other: TranscriptHumanEdit?) -> Bool {
        guard let other else { return false }
        return databaseID == other.databaseID && sessionID == other.sessionID && segmentID == other.segmentID &&
            editVersion == other.editVersion && machineRevision == other.machineRevision && sourceRevision == other.sourceRevision &&
            TranscriptContentValidation.sameOptionalText(sourceText, other.sourceText) && TranscriptContentValidation.sameOptionalText(translatedText, other.translatedText) &&
            TranscriptContentValidation.sameOptionalText(reason, other.reason)
    }
    func validateScope(session: String, segment: String) throws {
        guard sessionID == session, segmentID == segment else { throw NativeFailure.invalidResponse }
    }
}

struct TranscriptHistoryPageRequest {
    let version: String?
    let machineAfter: String
    let humanAfter: String
    init(version: String? = nil, machineAfter: String = "0", humanAfter: String = "0") throws {
        _ = try TranscriptContentValidation.cursor(machineAfter); _ = try TranscriptContentValidation.cursor(humanAfter)
        if let version { try TranscriptContentValidation.historyVersion(version) }
        guard version != nil || (machineAfter == "0" && humanAfter == "0") else { throw NativeFailure.invalidResponse }
        self.version = version; self.machineAfter = machineAfter; self.humanAfter = humanAfter
    }
}

struct TranscriptHistoryPage: Decodable {
    let version: String
    let pageSize: Int
    let machineAfter: String
    let humanAfter: String
    let machineNext: String?
    let humanNext: String?
    let machinePrevious: String?
    let humanPrevious: String?
    enum CodingKeys: String, CodingKey, CaseIterable {
        case version, pageSize = "page_size", machineAfter = "machine_after", humanAfter = "human_after"
        case machineNext = "machine_next", humanNext = "human_next", machinePrevious = "machine_previous", humanPrevious = "human_previous"
    }
    private struct FieldKey: CodingKey {
        var stringValue: String
        var intValue: Int? { nil }
        init?(stringValue: String) { self.stringValue = stringValue }
        init?(intValue: Int) { return nil }
    }
    init(from decoder: Decoder) throws {
        let fields = try decoder.container(keyedBy: FieldKey.self)
        guard Set(fields.allKeys.map { $0.stringValue }) == Set(CodingKeys.allCases.map { $0.rawValue }) else { throw NativeFailure.invalidResponse }
        let c = try decoder.container(keyedBy: CodingKeys.self)
        version = try c.decode(String.self, forKey: .version); try TranscriptContentValidation.historyVersion(version)
        pageSize = try c.decode(Int.self, forKey: .pageSize)
        guard pageSize == TranscriptContentValidation.historyPageSize else { throw NativeFailure.invalidResponse }
        machineAfter = try c.decode(String.self, forKey: .machineAfter); humanAfter = try c.decode(String.self, forKey: .humanAfter)
        _ = try TranscriptContentValidation.cursor(machineAfter); _ = try TranscriptContentValidation.cursor(humanAfter)
        func nullable(_ key: CodingKeys) throws -> String? {
            guard c.contains(key) else { throw NativeFailure.invalidResponse }
            if try c.decodeNil(forKey: key) { return nil }
            let value = try c.decode(String.self, forKey: key); _ = try TranscriptContentValidation.cursor(value); return value
        }
        machineNext = try nullable(.machineNext); humanNext = try nullable(.humanNext)
        machinePrevious = try nullable(.machinePrevious); humanPrevious = try nullable(.humanPrevious)
    }
    func validateCollection(ids: [Int], after: String, next: String?, previous: String?) throws {
        let cursor = try TranscriptContentValidation.cursor(after)
        guard ids.count <= pageSize else { throw NativeFailure.invalidResponse }
        var last = cursor
        for id in ids { guard id > last else { throw NativeFailure.invalidResponse }; last = id }
        if let next {
            guard ids.count == pageSize, let final = ids.last, try TranscriptContentValidation.cursor(next) == final else { throw NativeFailure.invalidResponse }
        }
        if cursor == 0 { guard previous == nil else { throw NativeFailure.invalidResponse } }
        else { guard let previous, try TranscriptContentValidation.cursor(previous) < cursor else { throw NativeFailure.invalidResponse } }
    }
    func validateRequest(_ request: TranscriptHistoryPageRequest) throws {
        guard request.version == nil || request.version == version,
              request.machineAfter == machineAfter, request.humanAfter == humanAfter else { throw NativeFailure.invalidResponse }
    }
}

struct TranscriptHistory: Decodable {
    let sessionID: String
    let segmentID: String
    let machine: TranscriptMachine
    let history: [TranscriptHistoryRow]
    let humanEdits: [TranscriptHumanEdit]
    let editVersion: Int
    let latestHumanEdit: TranscriptHumanEdit?
    let historyPage: TranscriptHistoryPage?
    var effectiveHumanEdit: TranscriptHumanEdit? { historyPage == nil ? humanEdits.last : latestHumanEdit }
    var effectiveSource: String { effectiveHumanEdit?.sourceText ?? machine.sourceText }
    var effectiveTranslation: String? { effectiveHumanEdit?.translatedText ?? machine.translatedText }
    enum CodingKeys: String, CodingKey {
        case machine, history
        case historyPage = "history_page", latestHumanEdit = "latest_human_edit"
        case sessionID = "session_id", segmentID = "segment_id", humanEdits = "human_edits", editVersion = "edit_version"
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sessionID = try c.decode(String.self, forKey: .sessionID); segmentID = try c.decode(String.self, forKey: .segmentID)
        try TranscriptContentValidation.identifier(sessionID); try TranscriptContentValidation.identifier(segmentID)
        machine = try c.decode(TranscriptMachine.self, forKey: .machine)
        if c.contains(.historyPage) {
            historyPage = try c.decode(TranscriptHistoryPage.self, forKey: .historyPage)
            guard c.contains(.latestHumanEdit) else { throw NativeFailure.invalidResponse }
            latestHumanEdit = try c.decodeIfPresent(TranscriptHumanEdit.self, forKey: .latestHumanEdit)
        } else {
            guard !c.contains(.latestHumanEdit) else { throw NativeFailure.invalidResponse }
            historyPage = nil; latestHumanEdit = nil
        }
        let bound = historyPage == nil ? TranscriptContentValidation.maximumRows : TranscriptContentValidation.historyPageSize
        history = try TranscriptContentValidation.array(TranscriptHistoryRow.self, from: c, key: .history, maximum: bound)
        humanEdits = try TranscriptContentValidation.array(TranscriptHumanEdit.self, from: c, key: .humanEdits, maximum: bound)
        editVersion = try c.decode(Int.self, forKey: .editVersion); try TranscriptContentValidation.editVersion(editVersion)
        try machine.validateScope(session: sessionID, segment: segmentID)
        var lastID = 0
        for row in history {
            try row.machine.validateScope(session: sessionID, segment: segmentID)
            guard row.databaseID > lastID, row.machine.revision <= machine.revision else { throw NativeFailure.invalidResponse }
            lastID = row.databaseID
        }
        if let historyPage {
            try historyPage.validateCollection(ids: history.map { $0.databaseID }, after: historyPage.machineAfter, next: historyPage.machineNext, previous: historyPage.machinePrevious)
            try historyPage.validateCollection(ids: humanEdits.map { $0.databaseID }, after: historyPage.humanAfter, next: historyPage.humanNext, previous: historyPage.humanPrevious)
            if let latestHumanEdit {
                try latestHumanEdit.validateScope(session: sessionID, segment: segmentID)
                guard editVersion == latestHumanEdit.editVersion, latestHumanEdit.machineRevision <= machine.revision else { throw NativeFailure.invalidResponse }
            } else { guard editVersion == 0, humanEdits.isEmpty, historyPage.humanAfter == "0" else { throw NativeFailure.invalidResponse } }
        }
        var lastEdit = historyPage != nil && historyPage?.humanAfter != "0" ? (humanEdits.first?.editVersion ?? 1) - 1 : 0
        var lastHumanID = 0
        for row in humanEdits {
            try row.validateScope(session: sessionID, segment: segmentID)
            guard row.editVersion == lastEdit + 1, row.databaseID > lastHumanID, row.machineRevision <= machine.revision else { throw NativeFailure.invalidResponse }
            if let latestHumanEdit, historyPage != nil {
                guard row.databaseID <= latestHumanEdit.databaseID, row.editVersion <= latestHumanEdit.editVersion else { throw NativeFailure.invalidResponse }
                if row.databaseID == latestHumanEdit.databaseID { guard row.sameValues(as: latestHumanEdit) else { throw NativeFailure.invalidResponse } }
            }
            lastEdit = row.editVersion; lastHumanID = row.databaseID
        }
        if let historyPage, let latestHumanEdit {
            if historyPage.humanNext == nil {
                if let last = humanEdits.last { guard last.sameValues(as: latestHumanEdit) else { throw NativeFailure.invalidResponse } }
                else { guard try TranscriptContentValidation.cursor(historyPage.humanAfter) == latestHumanEdit.databaseID else { throw NativeFailure.invalidResponse } }
            } else { guard lastEdit < latestHumanEdit.editVersion, lastHumanID < latestHumanEdit.databaseID else { throw NativeFailure.invalidResponse } }
        } else if historyPage == nil { guard editVersion == lastEdit else { throw NativeFailure.invalidResponse } }
    }
    func validatePage(_ request: TranscriptHistoryPageRequest, baseline: TranscriptHistory? = nil) throws {
        guard let historyPage else {
            guard request.version == nil, request.machineAfter == "0", request.humanAfter == "0", baseline == nil else { throw NativeFailure.invalidResponse }
            return // Legacy complete history is allowed only for the initial request; no page controls.
        }
        try historyPage.validateRequest(request)
        if let baseline {
            guard baseline.historyPage?.version == historyPage.version, baseline.editVersion == editVersion,
                  baseline.machine.sameValues(as: machine),
                  TranscriptContentValidation.sameText(baseline.effectiveSource, effectiveSource),
                  TranscriptContentValidation.sameOptionalText(baseline.effectiveTranslation, effectiveTranslation),
                  (baseline.latestHumanEdit == nil && latestHumanEdit == nil) || baseline.latestHumanEdit?.sameValues(as: latestHumanEdit) == true else { throw NativeFailure.invalidResponse }
        }
    }
    func validateScope(session: String, segment: String) throws {
        guard sessionID == session, segmentID == segment else { throw NativeFailure.invalidResponse }
    }
    func editBody(draftSource: String, draftTranslated: String, reason: String) throws -> [String: Any] {
        try TranscriptContentValidation.editVersion(editVersion)
        guard editVersion <= TranscriptContentValidation.maximumExpectedEditVersion else { throw NativeFailure.invalidResponse }
        var body: [String: Any] = ["expected_edit_version": editVersion]
        if !TranscriptContentValidation.sameText(draftSource, effectiveSource) {
            try TranscriptContentValidation.text(draftSource, nonblank: true); body["source_text"] = draftSource
        }
        if !TranscriptContentValidation.sameText(draftTranslated, effectiveTranslation ?? "") {
            try TranscriptContentValidation.text(draftTranslated, nonblank: true); body["translated_text"] = draftTranslated
        }
        guard body.count > 1 else { throw NativeFailure.invalidResponse }
        if !reason.isEmpty {
            try TranscriptContentValidation.text(reason, maximum: 1000, nonblank: true); body["reason"] = reason
        }
        return body
    }
}

struct TranscriptSearchRow: Decodable, Identifiable {
    let machine: TranscriptMachine
    let humanEdit: TranscriptHumanEdit?
    let editVersion: Int
    let effectiveSource: String
    let effectiveTranslation: String?
    var id: String { machine.segmentID }
    enum CodingKeys: String, CodingKey {
        case humanEdit = "human_edit", editVersion = "edit_version", humanEditVersion = "human_edit_version"
        case effectiveSource = "effective_source_text", effectiveTranslation = "effective_translated_text"
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        machine = try TranscriptMachine(from: decoder)
        guard c.contains(.humanEdit) else { throw NativeFailure.invalidResponse }
        humanEdit = try c.decodeIfPresent(TranscriptHumanEdit.self, forKey: .humanEdit)
        editVersion = try c.decode(Int.self, forKey: .editVersion); try TranscriptContentValidation.editVersion(editVersion)
        guard try c.decode(Int.self, forKey: .humanEditVersion) == editVersion else { throw NativeFailure.invalidResponse }
        effectiveSource = try c.decode(String.self, forKey: .effectiveSource)
        try TranscriptContentValidation.text(effectiveSource, nonblank: true)
        effectiveTranslation = try TranscriptContentValidation.nullableText(from: c, key: .effectiveTranslation)
        if let humanEdit { try humanEdit.validateScope(session: machine.sessionID, segment: machine.segmentID) }
        guard editVersion == (humanEdit?.editVersion ?? 0), effectiveSource == (humanEdit?.sourceText ?? machine.sourceText),
              effectiveTranslation == (humanEdit?.translatedText ?? machine.translatedText) else { throw NativeFailure.invalidResponse }
    }
}

struct TranscriptSearch: Decodable {
    let sessionID: String
    let query: String
    let limit: Int
    let offset: Int
    let segments: [TranscriptSearchRow]
    enum CodingKeys: String, CodingKey { case limit, offset, segments; case sessionID = "session_id", query = "q" }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sessionID = try c.decode(String.self, forKey: .sessionID); try TranscriptContentValidation.identifier(sessionID)
        query = try c.decode(String.self, forKey: .query); try TranscriptContentValidation.query(query)
        limit = try c.decode(Int.self, forKey: .limit); offset = try c.decode(Int.self, forKey: .offset)
        guard limit == TranscriptContentValidation.searchLimit else { throw NativeFailure.invalidResponse }
        try TranscriptContentValidation.integer(offset, minimum: 0, maximum: TranscriptContentValidation.maximumOffset)
        segments = try TranscriptContentValidation.array(TranscriptSearchRow.self, from: c, key: .segments, maximum: TranscriptContentValidation.searchLimit)
        var seen = Set<String>()
        guard segments.allSatisfy({ $0.machine.sessionID == sessionID && seen.insert($0.id).inserted }) else { throw NativeFailure.invalidResponse }
    }
    func validateScope(session: String, query: String, offset: Int) throws {
        guard sessionID == session, TranscriptContentValidation.sameText(self.query, query), self.offset == offset, limit == TranscriptContentValidation.searchLimit else { throw NativeFailure.invalidResponse }
    }
}

struct TranscriptEditReply: Decodable {
    let sessionID: String
    let segmentID: String
    let editVersion: Int
    let humanEdit: TranscriptHumanEdit
    enum CodingKeys: String, CodingKey { case sessionID = "session_id", segmentID = "segment_id", editVersion = "edit_version", humanEdit = "human_edit" }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sessionID = try c.decode(String.self, forKey: .sessionID); segmentID = try c.decode(String.self, forKey: .segmentID)
        try TranscriptContentValidation.identifier(sessionID); try TranscriptContentValidation.identifier(segmentID)
        editVersion = try c.decode(Int.self, forKey: .editVersion); try TranscriptContentValidation.editVersion(editVersion, minimum: 1)
        humanEdit = try c.decode(TranscriptHumanEdit.self, forKey: .humanEdit)
        try humanEdit.validateScope(session: sessionID, segment: segmentID)
        guard humanEdit.editVersion == editVersion else { throw NativeFailure.invalidResponse }
    }
    func validateScope(session: String, segment: String, expected: Int) throws {
        guard sessionID == session, segmentID == segment, editVersion == expected + 1 else { throw NativeFailure.invalidResponse }
    }
}
