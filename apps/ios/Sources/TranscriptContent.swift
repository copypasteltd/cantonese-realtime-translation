import Foundation

// iOS-owned, whitelisted content values. Unknown raw/token/author metadata is never retained.
enum TranscriptContentError: Error { case payload, headers, noChange, reloadRequired, historyVersionConflict }
enum TranscriptContentValidation {
    static let maximumBytes = 8 * 1024 * 1024
    static let maximumRows = 200
    static let historyPageSize = 20
    static let searchLimit = 50
    static let maximumOffset = 1_000_000
    static let maximumInteger: Int64 = 9_007_199_254_740_991
    static let maximumEditVersion: Int64 = 2_147_483_647
    static let maximumExpectedEditVersion: Int64 = 2_147_483_646
    static func identifier(_ value: String) throws { try DirectoryValidation.identifier(value) }
    static func integer(_ value: Int64, minimum: Int64 = 0, maximum: Int64 = maximumInteger) throws {
        guard (minimum...maximum).contains(value) else { throw TranscriptContentError.payload }
    }
    static func cursor(_ value: String) throws -> Int64 {
        guard !value.isEmpty, value.utf8.count <= 16, value.utf8.allSatisfy({ (48...57).contains($0) }),
              value == "0" || value.utf8.first != 48, let number = Int64(value) else { throw TranscriptContentError.payload }
        try integer(number); return number
    }
    static func historyVersion(_ value: String) throws {
        guard value.utf8.count == 64, value.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }) else { throw TranscriptContentError.payload }
    }
    static func text(_ value: String, maximum: Int = 20_000, meaningful: Bool = false) throws {
        // Scalars, not graphemes. Preserve literal whitespace, Cf mixed with visible text and NFC/NFD bytes.
        guard value.unicodeScalars.count <= maximum, value.data(using: .utf8) != nil,
              value.unicodeScalars.allSatisfy({ scalar in
                  scalar.properties.generalCategory != .surrogate &&
                  (scalar.properties.generalCategory != .control || [9, 10, 13].contains(scalar.value))
              }) else { throw TranscriptContentError.payload }
        if meaningful {
            let invisible: Set<Unicode.GeneralCategory> = [.control, .format, .surrogate, .privateUse, .unassigned, .spaceSeparator, .lineSeparator, .paragraphSeparator]
            guard value.unicodeScalars.contains(where: { !invisible.contains($0.properties.generalCategory) && !$0.properties.isWhitespace }) else { throw TranscriptContentError.payload }
        }
    }
    static func sameText(_ left: String, _ right: String) -> Bool { left.utf8.elementsEqual(right.utf8) }
    static func sameOptionalText(_ left: String?, _ right: String?) -> Bool {
        switch (left, right) { case (nil, nil): return true; case let (a?, b?): return sameText(a, b); default: return false }
    }
    static func query(_ value: String) throws {
        guard (1...500).contains(value.unicodeScalars.count), value.data(using: .utf8) != nil,
              value.unicodeScalars.contains(where: { !$0.properties.isWhitespace }) else { throw TranscriptContentError.payload }
    }
    static func rows<T: Decodable, K: CodingKey>(_ c: KeyedDecodingContainer<K>, _ key: K, maximum: Int = maximumRows) throws -> [T] {
        var input = try c.nestedUnkeyedContainer(forKey: key)
        if let count = input.count, count > maximum { throw TranscriptContentError.payload }
        var result: [T] = []
        while !input.isAtEnd {
            guard result.count < maximum else { throw TranscriptContentError.payload }
            result.append(try input.decode(T.self))
        }
        return result
    }
    static func nullableText<K: CodingKey>(_ c: KeyedDecodingContainer<K>, _ key: K, maximum: Int = 20_000, meaningful: Bool = false) throws -> String? {
        guard c.contains(key) else { throw TranscriptContentError.payload }
        if try c.decodeNil(forKey: key) { return nil }
        let value = try c.decode(String.self, forKey: key)
        try text(value, maximum: maximum, meaningful: meaningful); return value
    }
    static func headers(_ response: HTTPURLResponse) throws -> Int? {
        func single(_ name: String, maximum: Int) throws -> String? {
            let fields = response.allHeaderFields.filter { String(describing: $0.key).caseInsensitiveCompare(name) == .orderedSame }
            guard fields.count <= 1 else { throw TranscriptContentError.headers }
            guard let field = fields.first else { return nil }
            guard let value = field.value as? String, value.utf8.count <= maximum,
                  !value.contains(","), !value.contains("\r"), !value.contains("\n") else { throw TranscriptContentError.headers }
            return value
        }
        guard let mime = try single("Content-Type", maximum: 128) else { throw TranscriptContentError.headers }
        let parts = mime.lowercased().split(separator: ";", omittingEmptySubsequences: false).map { $0.trimmingCharacters(in: .whitespaces) }
        guard parts.count <= 2, parts.first == "application/json",
              parts.count == 1 || ["charset=utf-8", "charset=\"utf-8\""].contains(parts[1]) else { throw TranscriptContentError.headers }
        if let encoding = try single("Content-Encoding", maximum: 32), encoding.lowercased() != "identity" { throw TranscriptContentError.headers }
        guard response.expectedContentLength <= Int64(maximumBytes) else { throw TranscriptContentError.headers }
        guard let raw = try single("Content-Length", maximum: 20) else { return nil }
        guard !raw.isEmpty, raw.utf8.allSatisfy({ (48...57).contains($0) }), let count = Int(raw), count <= maximumBytes else { throw TranscriptContentError.headers }
        return count
    }
    static func permits(_ access: SessionAccess?, editing: Bool = false) -> Bool {
        guard let access, access.permissions?.owner == true, access.permissions?.read == true, access.expiryKnown,
              access.expires_at == nil || DirectoryValidation.now < access.expires_at! else { return false }
        return !editing || access.permissions?.edit == true
    }
}

// Fresh authorization GET decodes only actual metadata; large snapshot bodies use the same 8 MiB stream.
struct TranscriptContentAuthority: Decodable, Sendable {
    let id: String
    let permissions: SessionPermissions
    let tenantID: String?
    let expiresAt: Double?
    private enum CodingKeys: String, CodingKey { case id, permissions, version, state, completed; case tenantID = "tenant_id", expiresAt = "expires_at" }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id); try TranscriptContentValidation.identifier(id)
        permissions = try c.decode(SessionPermissions.self, forKey: .permissions)
        tenantID = try DirectoryValidation.tenant(c, .tenantID)
        guard c.contains(.expiresAt) else { throw TranscriptContentError.payload }
        expiresAt = try DirectoryValidation.expiry(c, .expiresAt)
        let version = try c.decode(Int64.self, forKey: .version); try TranscriptContentValidation.integer(version, minimum: 1)
        try TranscriptContentValidation.identifier(c.decode(String.self, forKey: .state))
        _ = try c.decode(Bool.self, forKey: .completed)
    }
    func authorize(session: String, tenant: String, editing: Bool = false) throws {
        guard id == session else { throw TranscriptContentError.payload }
        try DirectoryValidation.scope(tenantID, selected: tenant)
        guard permissions.owner, permissions.read, !editing || permissions.edit else { throw NativeAPI.APIError.rejected(403) }
        guard expiresAt == nil || DirectoryValidation.now < expiresAt! else { throw NativeAPI.APIError.rejected(410) }
        // Completed and provider-not-ready sessions can still be reviewed. No capture/control grant required.
    }
}

struct TranscriptMachine: Decodable, Sendable {
    let segmentID: String, sessionID: String, trackID: String
    let sourceText: String, translatedText: String?, translationState: String, modelProfileVersion: String
    let revision: Int64, sourceRevision: Int64, startMS: Int64, endMS: Int64
    private enum CodingKeys: String, CodingKey {
        case id, revision; case segmentID = "segment_id", sessionID = "session_id", trackID = "track_id"
        case sourceText = "source_text", translatedText = "translated_text", translationState = "translation_state"
        case modelProfileVersion = "model_profile_version", sourceRevision = "source_revision", startMS = "start_ms", endMS = "end_ms", isFinal = "is_final"
    }
    init(from decoder: Decoder) throws { try self.init(from: decoder, historyRow: false) }
    init(from decoder: Decoder, historyRow: Bool) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        segmentID = try c.decode(String.self, forKey: .segmentID); sessionID = try c.decode(String.self, forKey: .sessionID); trackID = try c.decode(String.self, forKey: .trackID)
        if !historyRow { guard try c.decode(String.self, forKey: .id) == segmentID else { throw TranscriptContentError.payload } }
        guard try c.decode(Bool.self, forKey: .isFinal) else { throw TranscriptContentError.payload }
        sourceText = try c.decode(String.self, forKey: .sourceText); try TranscriptContentValidation.text(sourceText)
        translatedText = try TranscriptContentValidation.nullableText(c, .translatedText)
        translationState = try c.decode(String.self, forKey: .translationState); modelProfileVersion = try c.decode(String.self, forKey: .modelProfileVersion)
        for value in [segmentID, sessionID, trackID, translationState, modelProfileVersion] { try TranscriptContentValidation.identifier(value) }
        revision = try c.decode(Int64.self, forKey: .revision); sourceRevision = try c.decode(Int64.self, forKey: .sourceRevision)
        startMS = try c.decode(Int64.self, forKey: .startMS); endMS = try c.decode(Int64.self, forKey: .endMS)
        for value in [revision, sourceRevision, startMS, endMS] { try TranscriptContentValidation.integer(value) }
        guard sourceRevision <= revision, startMS <= endMS else { throw TranscriptContentError.payload }
    }
    func sameSnapshot(as other: TranscriptMachine) -> Bool {
        segmentID == other.segmentID && sessionID == other.sessionID && trackID == other.trackID &&
        revision == other.revision && sourceRevision == other.sourceRevision && startMS == other.startMS && endMS == other.endMS &&
        TranscriptContentValidation.sameText(sourceText, other.sourceText) && TranscriptContentValidation.sameOptionalText(translatedText, other.translatedText) &&
        TranscriptContentValidation.sameText(translationState, other.translationState) && TranscriptContentValidation.sameText(modelProfileVersion, other.modelProfileVersion)
    }
    func validateScope(session: String, segment: String, track: String? = nil) throws {
        guard sessionID == session, segmentID == segment, track == nil || trackID == track else { throw TranscriptContentError.payload }
    }
}
struct TranscriptHistoryRow: Decodable, Identifiable, Sendable {
    let databaseID: Int64
    let machine: TranscriptMachine
    let operation: String
    var id: Int64 { databaseID }
    private enum CodingKeys: String, CodingKey { case id, operation }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        databaseID = try c.decode(Int64.self, forKey: .id); try TranscriptContentValidation.integer(databaseID, minimum: 1)
        operation = try c.decode(String.self, forKey: .operation)
        guard ["insert", "update", "baseline"].contains(operation) else { throw TranscriptContentError.payload }
        machine = try TranscriptMachine(from: decoder, historyRow: true)
    }
}
struct TranscriptHumanEdit: Decodable, Identifiable, Sendable {
    let databaseID: Int64, editVersion: Int64, machineRevision: Int64, sourceRevision: Int64
    let sessionID: String, segmentID: String
    let sourceText: String?, translatedText: String?, reason: String?
    var id: Int64 { databaseID }
    private enum CodingKeys: String, CodingKey {
        case id, reason; case sessionID = "session_id", segmentID = "segment_id", editVersion = "edit_version"
        case machineRevision = "machine_revision", sourceRevision = "source_revision", sourceText = "source_text", translatedText = "translated_text"
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        databaseID = try c.decode(Int64.self, forKey: .id); try TranscriptContentValidation.integer(databaseID, minimum: 1)
        editVersion = try c.decode(Int64.self, forKey: .editVersion); try TranscriptContentValidation.integer(editVersion, minimum: 1, maximum: TranscriptContentValidation.maximumEditVersion)
        machineRevision = try c.decode(Int64.self, forKey: .machineRevision); sourceRevision = try c.decode(Int64.self, forKey: .sourceRevision)
        try TranscriptContentValidation.integer(machineRevision); try TranscriptContentValidation.integer(sourceRevision)
        guard sourceRevision <= machineRevision else { throw TranscriptContentError.payload }
        sessionID = try c.decode(String.self, forKey: .sessionID); segmentID = try c.decode(String.self, forKey: .segmentID)
        try TranscriptContentValidation.identifier(sessionID); try TranscriptContentValidation.identifier(segmentID)
        sourceText = try TranscriptContentValidation.nullableText(c, .sourceText, meaningful: true)
        translatedText = try TranscriptContentValidation.nullableText(c, .translatedText, meaningful: true)
        reason = try TranscriptContentValidation.nullableText(c, .reason, maximum: 1000, meaningful: true)
        guard sourceText != nil || translatedText != nil else { throw TranscriptContentError.payload }
    }
    func validateScope(session: String, segment: String) throws {
        guard sessionID == session, segmentID == segment else { throw TranscriptContentError.payload }
    }
    func sameSnapshot(as other: TranscriptHumanEdit) -> Bool {
        databaseID == other.databaseID && editVersion == other.editVersion && sessionID == other.sessionID && segmentID == other.segmentID &&
        machineRevision == other.machineRevision && sourceRevision == other.sourceRevision &&
        TranscriptContentValidation.sameOptionalText(sourceText, other.sourceText) && TranscriptContentValidation.sameOptionalText(translatedText, other.translatedText) &&
        TranscriptContentValidation.sameOptionalText(reason, other.reason)
    }
}
private struct TranscriptPageKey: CodingKey {
    let stringValue: String
    let intValue: Int? = nil
    init?(stringValue: String) { self.stringValue = stringValue }
    init?(intValue: Int) { return nil }
}
struct TranscriptHistoryPageRequest: Sendable {
    let machineAfter: String, humanAfter: String, version: String?
    init(machineAfter: String = "0", humanAfter: String = "0", version: String? = nil) throws {
        let machine = try TranscriptContentValidation.cursor(machineAfter), human = try TranscriptContentValidation.cursor(humanAfter)
        if let version { try TranscriptContentValidation.historyVersion(version) }
        guard version != nil || (machine == 0 && human == 0) else { throw TranscriptContentError.payload }
        self.machineAfter = machineAfter; self.humanAfter = humanAfter; self.version = version
    }
    func isNavigation(from page: TranscriptHistoryPage) -> Bool {
        guard version == page.version else { return false }
        return (humanAfter == page.humanAfter && machineAfter != page.machineAfter && [page.machineNext, page.machinePrevious].contains(machineAfter)) ||
               (machineAfter == page.machineAfter && humanAfter != page.humanAfter && [page.humanNext, page.humanPrevious].contains(humanAfter))
    }
}
struct TranscriptHistoryPage: Decodable, Sendable {
    let version: String
    let pageSize: Int
    let machineAfter: String, humanAfter: String
    let machineNext: String?, humanNext: String?, machinePrevious: String?, humanPrevious: String?
    private enum CodingKeys: String, CodingKey {
        case version; case pageSize = "page_size", machineAfter = "machine_after", humanAfter = "human_after"
        case machineNext = "machine_next", humanNext = "human_next", machinePrevious = "machine_previous", humanPrevious = "human_previous"
    }
    init(from decoder: Decoder) throws {
        let keys = try decoder.container(keyedBy: TranscriptPageKey.self)
        guard Set(keys.allKeys.map { $0.stringValue }) == Set(["version", "page_size", "machine_after", "human_after", "machine_next", "human_next", "machine_previous", "human_previous"]) else { throw TranscriptContentError.payload }
        let c = try decoder.container(keyedBy: CodingKeys.self)
        version = try c.decode(String.self, forKey: .version); try TranscriptContentValidation.historyVersion(version)
        pageSize = try c.decode(Int.self, forKey: .pageSize)
        guard pageSize == TranscriptContentValidation.historyPageSize else { throw TranscriptContentError.payload }
        machineAfter = try c.decode(String.self, forKey: .machineAfter); humanAfter = try c.decode(String.self, forKey: .humanAfter)
        _ = try TranscriptContentValidation.cursor(machineAfter); _ = try TranscriptContentValidation.cursor(humanAfter)
        func optionalCursor(_ key: CodingKeys) throws -> String? {
            guard c.contains(key) else { throw TranscriptContentError.payload }
            if try c.decodeNil(forKey: key) { return nil }
            let value = try c.decode(String.self, forKey: key); _ = try TranscriptContentValidation.cursor(value); return value
        }
        machineNext = try optionalCursor(.machineNext); humanNext = try optionalCursor(.humanNext)
        machinePrevious = try optionalCursor(.machinePrevious); humanPrevious = try optionalCursor(.humanPrevious)
    }
    func validate(request: TranscriptHistoryPageRequest) throws {
        guard request.version == nil || request.version == version, request.machineAfter == machineAfter, request.humanAfter == humanAfter else { throw TranscriptContentError.payload }
    }
    func validateRows(_ ids: [Int64], after: String, next: String?, previous: String?) throws {
        let cursor = try TranscriptContentValidation.cursor(after)
        guard ids.count <= pageSize, ids.allSatisfy({ $0 > cursor }) else { throw TranscriptContentError.payload }
        if let next {
            guard ids.count == pageSize, let last = ids.last, try TranscriptContentValidation.cursor(next) == last else { throw TranscriptContentError.payload }
        }
        if cursor == 0 { guard previous == nil else { throw TranscriptContentError.payload } }
        else { guard let previous, try TranscriptContentValidation.cursor(previous) < cursor else { throw TranscriptContentError.payload } }
    }
}
struct TranscriptHistory: Decodable, Sendable {
    let sessionID: String, segmentID: String
    let machine: TranscriptMachine
    let history: [TranscriptHistoryRow]
    let humanEdits: [TranscriptHumanEdit]
    let editVersion: Int64
    let historyPage: TranscriptHistoryPage?
    let latestHumanEdit: TranscriptHumanEdit?
    var effectiveSource: String { latestHumanEdit?.sourceText ?? machine.sourceText }
    var effectiveTranslation: String { latestHumanEdit?.translatedText ?? machine.translatedText ?? "" }
    private enum CodingKeys: String, CodingKey {
        case machine, history; case sessionID = "session_id", segmentID = "segment_id", humanEdits = "human_edits", editVersion = "edit_version"
        case historyPage = "history_page", latestHumanEdit = "latest_human_edit"
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sessionID = try c.decode(String.self, forKey: .sessionID); segmentID = try c.decode(String.self, forKey: .segmentID)
        try TranscriptContentValidation.identifier(sessionID); try TranscriptContentValidation.identifier(segmentID)
        machine = try c.decode(TranscriptMachine.self, forKey: .machine)
        if c.contains(.historyPage) { historyPage = try c.decode(TranscriptHistoryPage.self, forKey: .historyPage) }
        else { historyPage = nil }
        let maximum = historyPage?.pageSize ?? TranscriptContentValidation.maximumRows
        history = try TranscriptContentValidation.rows(c, .history, maximum: maximum); humanEdits = try TranscriptContentValidation.rows(c, .humanEdits, maximum: maximum)
        editVersion = try c.decode(Int64.self, forKey: .editVersion); try TranscriptContentValidation.integer(editVersion, maximum: TranscriptContentValidation.maximumEditVersion)
        if historyPage != nil {
            guard c.contains(.latestHumanEdit) else { throw TranscriptContentError.payload }
            latestHumanEdit = try c.decodeIfPresent(TranscriptHumanEdit.self, forKey: .latestHumanEdit)
        } else { latestHumanEdit = humanEdits.last }
        try machine.validateScope(session: sessionID, segment: segmentID)
        if let latestHumanEdit {
            try latestHumanEdit.validateScope(session: sessionID, segment: segmentID)
            guard latestHumanEdit.machineRevision <= machine.revision, latestHumanEdit.sourceRevision <= machine.sourceRevision else { throw TranscriptContentError.payload }
        }
        guard editVersion == (latestHumanEdit?.editVersion ?? 0) else { throw TranscriptContentError.payload }
        var lastID = try TranscriptContentValidation.cursor(historyPage?.machineAfter ?? "0")
        for row in history {
            try row.machine.validateScope(session: sessionID, segment: segmentID, track: machine.trackID)
            guard row.databaseID > lastID, row.machine.revision <= machine.revision, row.machine.sourceRevision <= machine.sourceRevision else { throw TranscriptContentError.payload }
            lastID = row.databaseID
        }
        let humanAfter = try TranscriptContentValidation.cursor(historyPage?.humanAfter ?? "0")
        var lastEdit: Int64? = humanAfter == 0 ? 0 : nil, lastHumanID = humanAfter
        for row in humanEdits {
            try row.validateScope(session: sessionID, segment: segmentID)
            guard lastEdit == nil || row.editVersion == lastEdit! + 1, row.databaseID > lastHumanID, row.editVersion <= editVersion,
                  row.databaseID <= (latestHumanEdit?.databaseID ?? 0),
                  row.machineRevision <= machine.revision, row.sourceRevision <= machine.sourceRevision else { throw TranscriptContentError.payload }
            if row.databaseID == latestHumanEdit?.databaseID { guard row.sameSnapshot(as: latestHumanEdit!) else { throw TranscriptContentError.payload } }
            lastEdit = row.editVersion; lastHumanID = row.databaseID
        }
        if let page = historyPage {
            try page.validateRows(history.map { $0.databaseID }, after: page.machineAfter, next: page.machineNext, previous: page.machinePrevious)
            try page.validateRows(humanEdits.map { $0.databaseID }, after: page.humanAfter, next: page.humanNext, previous: page.humanPrevious)
            guard humanAfter <= (latestHumanEdit?.databaseID ?? 0) else { throw TranscriptContentError.payload }
            if page.humanNext == nil { guard lastHumanID == (latestHumanEdit?.databaseID ?? 0), humanEdits.isEmpty || lastEdit == editVersion else { throw TranscriptContentError.payload } }
            else { guard lastHumanID < (latestHumanEdit?.databaseID ?? 0), (lastEdit ?? 0) < editVersion else { throw TranscriptContentError.payload } }
        } else { guard editVersion == lastEdit else { throw TranscriptContentError.payload } }
    }
    func validatePage(request: TranscriptHistoryPageRequest, baseline: TranscriptHistory? = nil) throws {
        guard let page = historyPage else {
            guard request.version == nil, request.machineAfter == "0", request.humanAfter == "0", baseline == nil else { throw TranscriptContentError.payload }
            return
        }
        try page.validate(request: request)
        if let baseline {
            guard baseline.historyPage?.version == page.version, editVersion == baseline.editVersion, machine.sameSnapshot(as: baseline.machine) else { throw TranscriptContentError.payload }
            switch (latestHumanEdit, baseline.latestHumanEdit) {
            case (nil, nil): break
            case let (latest?, prior?): guard latest.sameSnapshot(as: prior) else { throw TranscriptContentError.payload }
            default: throw TranscriptContentError.payload
            }
        }
    }
    func validateScope(session: String, segment: String) throws {
        guard sessionID == session, segmentID == segment else { throw TranscriptContentError.payload }
    }
    func patch(source: String, translation: String, reason: String) throws -> TranscriptEditPatch {
        try TranscriptContentValidation.integer(editVersion, maximum: TranscriptContentValidation.maximumExpectedEditVersion)
        let changedSource = !TranscriptContentValidation.sameText(source, effectiveSource)
        let changedTranslation = !TranscriptContentValidation.sameText(translation, effectiveTranslation)
        guard changedSource || changedTranslation else { throw TranscriptContentError.noChange }
        if changedSource { try TranscriptContentValidation.text(source, meaningful: true) }
        if changedTranslation { try TranscriptContentValidation.text(translation, meaningful: true) }
        if !reason.isEmpty { try TranscriptContentValidation.text(reason, maximum: 1000, meaningful: true) }
        return TranscriptEditPatch(expectedEditVersion: editVersion, sourceText: changedSource ? source : nil,
                                   translatedText: changedTranslation ? translation : nil, reason: reason.isEmpty ? nil : reason)
    }
}
struct TranscriptEditPatch: Encodable, Sendable {
    let expectedEditVersion: Int64
    let sourceText: String?, translatedText: String?, reason: String?
    private enum CodingKeys: String, CodingKey { case expectedEditVersion = "expected_edit_version", sourceText = "source_text", translatedText = "translated_text", reason }
    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(expectedEditVersion, forKey: .expectedEditVersion)
        try c.encodeIfPresent(sourceText, forKey: .sourceText); try c.encodeIfPresent(translatedText, forKey: .translatedText); try c.encodeIfPresent(reason, forKey: .reason)
    }
}
struct TranscriptSearchRow: Decodable, Identifiable, Sendable {
    let machine: TranscriptMachine
    let humanEdit: TranscriptHumanEdit?
    let editVersion: Int64
    let effectiveSource: String, effectiveTranslation: String?
    var id: String { machine.segmentID }
    private enum CodingKeys: String, CodingKey {
        case humanEdit = "human_edit", editVersion = "edit_version", humanEditVersion = "human_edit_version"
        case effectiveSource = "effective_source_text", effectiveTranslation = "effective_translated_text"
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        machine = try TranscriptMachine(from: decoder)
        guard c.contains(.humanEdit) else { throw TranscriptContentError.payload }
        humanEdit = try c.decodeIfPresent(TranscriptHumanEdit.self, forKey: .humanEdit)
        editVersion = try c.decode(Int64.self, forKey: .editVersion); try TranscriptContentValidation.integer(editVersion, maximum: TranscriptContentValidation.maximumEditVersion)
        guard try c.decode(Int64.self, forKey: .humanEditVersion) == editVersion else { throw TranscriptContentError.payload }
        effectiveSource = try c.decode(String.self, forKey: .effectiveSource); try TranscriptContentValidation.text(effectiveSource)
        effectiveTranslation = try TranscriptContentValidation.nullableText(c, .effectiveTranslation)
        if let humanEdit {
            try humanEdit.validateScope(session: machine.sessionID, segment: machine.segmentID)
            guard humanEdit.machineRevision <= machine.revision, humanEdit.sourceRevision <= machine.sourceRevision else { throw TranscriptContentError.payload }
        }
        guard editVersion == (humanEdit?.editVersion ?? 0), TranscriptContentValidation.sameText(effectiveSource, humanEdit?.sourceText ?? machine.sourceText),
              TranscriptContentValidation.sameOptionalText(effectiveTranslation, humanEdit?.translatedText ?? machine.translatedText) else { throw TranscriptContentError.payload }
    }
}
struct TranscriptSearch: Decodable, Sendable {
    let sessionID: String, query: String
    let limit: Int, offset: Int
    let segments: [TranscriptSearchRow]
    private enum CodingKeys: String, CodingKey { case limit, offset, segments; case sessionID = "session_id", query = "q" }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sessionID = try c.decode(String.self, forKey: .sessionID); try TranscriptContentValidation.identifier(sessionID)
        query = try c.decode(String.self, forKey: .query); try TranscriptContentValidation.query(query)
        limit = try c.decode(Int.self, forKey: .limit); offset = try c.decode(Int.self, forKey: .offset)
        guard limit == TranscriptContentValidation.searchLimit, (0...TranscriptContentValidation.maximumOffset).contains(offset) else { throw TranscriptContentError.payload }
        segments = try TranscriptContentValidation.rows(c, .segments, maximum: TranscriptContentValidation.searchLimit)
        var seen = Set<String>()
        guard segments.allSatisfy({ $0.machine.sessionID == sessionID && seen.insert($0.id).inserted }) else { throw TranscriptContentError.payload }
    }
    func validateScope(session: String, query: String, offset: Int) throws {
        guard sessionID == session, TranscriptContentValidation.sameText(self.query, query), self.offset == offset else { throw TranscriptContentError.payload }
    }
}
struct TranscriptEditReply: Decodable, Sendable {
    let sessionID: String, segmentID: String
    let editVersion: Int64
    let humanEdit: TranscriptHumanEdit
    private enum CodingKeys: String, CodingKey { case sessionID = "session_id", segmentID = "segment_id", editVersion = "edit_version", humanEdit = "human_edit" }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sessionID = try c.decode(String.self, forKey: .sessionID); segmentID = try c.decode(String.self, forKey: .segmentID)
        try TranscriptContentValidation.identifier(sessionID); try TranscriptContentValidation.identifier(segmentID)
        editVersion = try c.decode(Int64.self, forKey: .editVersion); try TranscriptContentValidation.integer(editVersion, minimum: 1, maximum: TranscriptContentValidation.maximumEditVersion)
        humanEdit = try c.decode(TranscriptHumanEdit.self, forKey: .humanEdit)
        try humanEdit.validateScope(session: sessionID, segment: segmentID)
        guard humanEdit.editVersion == editVersion else { throw TranscriptContentError.payload }
    }
    func validateScope(session: String, segment: String, expected: Int64) throws {
        guard sessionID == session, segmentID == segment, editVersion == expected + 1 else { throw TranscriptContentError.payload }
    }
}
struct TranscriptContentLoad: Sendable {
    let token: UUID // Opaque actor-cache capability, never a caller-supplied baseline.
    let history: TranscriptHistory
}
