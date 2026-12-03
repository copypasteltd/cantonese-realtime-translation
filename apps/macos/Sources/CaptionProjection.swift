import Foundation

// A pure, full-snapshot projection. No cursor, timer, prior-snapshot cache or I/O.
enum CaptionValidation {
    static let safeIntegerMax = 9_007_199_254_740_991
    static func identifier(_ value: String) throws {
        guard (1...128).contains(value.utf8.count), value.unicodeScalars.allSatisfy({ scalar in
            (65...90).contains(scalar.value) || (97...122).contains(scalar.value) ||
            (48...57).contains(scalar.value) || scalar.value == 95 || scalar.value == 45
        }) else { throw NativeFailure.invalidResponse }
    }
    static func integer(_ value: Int, minimum: Int = 0) throws {
        guard value >= minimum, value <= safeIntegerMax else { throw NativeFailure.invalidResponse }
    }
    static func text(_ value: String, maximum: Int, nonblank: Bool = false) throws {
        // Count Unicode code points, not UTF-16 units or grapheme clusters.
        guard value.unicodeScalars.count <= maximum,
              !nonblank || !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              value.unicodeScalars.allSatisfy({ scalar in
                  ![.control, .format, .surrogate].contains(scalar.properties.generalCategory)
              }) else { throw NativeFailure.invalidResponse }
    }
    static func array<T: Decodable, K: CodingKey>(_ type: T.Type, from container: KeyedDecodingContainer<K>, key: K, maximum: Int) throws -> [T] {
        var values = try container.nestedUnkeyedContainer(forKey: key)
        if let count = values.count, count > maximum { throw NativeFailure.invalidResponse }
        var result: [T] = []
        while !values.isAtEnd {
            guard result.count < maximum else { throw NativeFailure.invalidResponse }
            result.append(try values.decode(T.self))
        }
        return result
    }
}

struct PartialCaptionSegment: Decodable, Identifiable {
    let id: String
    let sessionID: String
    let trackID: String
    let sourceText: String
    let startMS: Int
    let endMS: Int
    let revision: Int
    let sourceRevision: Int
    let modelProfileVersion: String?
    enum CodingKeys: String, CodingKey {
        case id, revision, epoch, type, cursor
        case segmentID = "segment_id", sessionID = "session_id", trackID = "track_id"
        case sourceText = "source_text", translatedText = "translated_text", isFinal = "is_final"
        case sourceRevision = "source_revision", startMS = "start_ms", endMS = "end_ms"
        case modelProfileVersion = "model_profile_version", eventID = "event_id"
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let segmentID = try c.contains(.segmentID) ? c.decode(String.self, forKey: .segmentID) : c.decode(String.self, forKey: .id)
        if c.contains(.id), try c.decode(String.self, forKey: .id) != segmentID { throw NativeFailure.invalidResponse }
        id = segmentID; sessionID = try c.decode(String.self, forKey: .sessionID); trackID = try c.decode(String.self, forKey: .trackID)
        sourceText = try c.decode(String.self, forKey: .sourceText)
        // Int decoding rejects JSON booleans, non-integral values and numeric strings.
        revision = try c.decode(Int.self, forKey: .revision); sourceRevision = try c.decode(Int.self, forKey: .sourceRevision)
        startMS = try c.decode(Int.self, forKey: .startMS); endMS = try c.decode(Int.self, forKey: .endMS)
        guard try c.decode(Bool.self, forKey: .isFinal) == false,
              !c.contains(.cursor), !c.contains(.eventID) else { throw NativeFailure.invalidResponse }
        if c.contains(.translatedText), try !c.decodeNil(forKey: .translatedText) { throw NativeFailure.invalidResponse }
        if c.contains(.type), try c.decode(String.self, forKey: .type) != "asr.partial" { throw NativeFailure.invalidResponse }
        if c.contains(.epoch) {
            let epoch = try c.decode(Int.self, forKey: .epoch)
            guard (0...Int(UInt32.max)).contains(epoch) else { throw NativeFailure.invalidResponse }
        }
        modelProfileVersion = try c.contains(.modelProfileVersion) ? c.decode(String.self, forKey: .modelProfileVersion) : nil
        try validate()
    }
    func validate() throws {
        try CaptionValidation.identifier(id); try CaptionValidation.identifier(sessionID); try CaptionValidation.identifier(trackID)
        if let modelProfileVersion { try CaptionValidation.identifier(modelProfileVersion) }
        try CaptionValidation.integer(revision, minimum: 1); try CaptionValidation.integer(sourceRevision, minimum: 1)
        try CaptionValidation.integer(startMS); try CaptionValidation.integer(endMS)
        guard endMS >= startMS, sourceRevision == revision else { throw NativeFailure.invalidResponse }
        try CaptionValidation.text(sourceText, maximum: 2000, nonblank: true)
    }
}

struct CaptionRow: Identifiable {
    // Track + segment identity, never just a segment ID or a mutable array index.
    var id: String { trackID + ":" + segmentID }
    let segmentID: String
    let trackID: String
    let sourceType: String
    let startMS: Int
    let endMS: Int
    let revision: Int
    let sourceText: String
    let translatedText: String?
    let translationState: String?
    let temporary: Bool
}

struct CaptionProjection {
    static let maximumDurable = 10_000
    static let maximumPartials = 64
    static let maximumDrafts = 64
    static let maximumRenderedFinals = 200
    let partialSegments: [PartialCaptionSegment]
    let drafts: [TranslationDraft]
    let rows: [CaptionRow]

    private init(partialSegments: [PartialCaptionSegment], rows: [CaptionRow], drafts: [TranslationDraft] = []) {
        self.partialSegments = partialSegments; self.rows = rows; self.drafts = drafts
    }
    func removingPartials() -> CaptionProjection {
        CaptionProjection(partialSegments: [], rows: rows.filter { !$0.temporary }, drafts: [])
    }
    func removingDrafts() -> CaptionProjection {
        CaptionProjection(partialSegments: partialSegments, rows: rows, drafts: [])
    }

    init(sessionID: String, segments: [CaptionSegment], partialSegments: [PartialCaptionSegment], tracks: [SnapshotTrack], translationDrafts: [TranslationDraft] = []) throws {
        try CaptionValidation.identifier(sessionID)
        guard segments.count <= Self.maximumDurable, partialSegments.count <= Self.maximumPartials,
              translationDrafts.count <= Self.maximumDrafts, tracks.count <= 100 else { throw NativeFailure.invalidResponse }
        var known: [String: String] = [:]
        for track in tracks {
            try CaptionValidation.identifier(track.id); try CaptionValidation.identifier(track.state)
            guard ["mic", "system", "tab"].contains(track.sourceType), known.updateValue(track.sourceType, forKey: track.id) == nil else { throw NativeFailure.invalidResponse }
        }
        var finals = Set<String>()
        for segment in segments {
            try segment.validate()
            guard known[segment.trackID] != nil, segment.sessionID == nil || segment.sessionID == sessionID,
                  finals.insert(segment.trackID + ":" + segment.id).inserted else { throw NativeFailure.invalidResponse }
        }
        var seenTracks = Set<String>()
        var current: [String: PartialCaptionSegment] = [:]
        for partial in partialSegments {
            try partial.validate()
            guard partial.sessionID == sessionID, known[partial.trackID] != nil,
                  seenTracks.insert(partial.trackID).inserted else { throw NativeFailure.invalidResponse }
            current[partial.trackID + ":" + partial.id] = partial
        }
        // Validate EVERY candidate, even detached/finalized rows, before any filtering.
        var draftTracks = Set<String>()
        for draft in translationDrafts {
            try draft.validate()
            guard TranslationDraft.sameLiteral(draft.sessionID, sessionID), known[draft.trackID] != nil,
                  draftTracks.insert(draft.trackID).inserted else { throw NativeFailure.invalidResponse }
        }
        var accepted: [PartialCaptionSegment] = []
        for partial in partialSegments {
            // A durable final always wins, even over a larger partial revision.
            if !finals.contains(partial.trackID + ":" + partial.id) { accepted.append(partial) }
        }
        self.partialSegments = accepted
        drafts = translationDrafts.filter { draft in
            let key = draft.trackID + ":" + draft.segmentID
            guard !finals.contains(key), let partial = current[key] else { return false }
            return draft.matches(partial)
        }.sorted { $0.trackID < $1.trackID }
        // Keep all durable rows in snapshot.segments. Limit only the rendered copy.
        let ordered = segments.sorted {
            if $0.startMS != $1.startMS { return $0.startMS < $1.startMS }
            if $0.trackID != $1.trackID { return $0.trackID < $1.trackID }
            return $0.id < $1.id
        }
        let finalRows = ordered.suffix(Self.maximumRenderedFinals).map { segment in
            CaptionRow(segmentID: segment.id, trackID: segment.trackID, sourceType: known[segment.trackID]!, startMS: segment.startMS, endMS: segment.endMS, revision: segment.revision, sourceText: segment.sourceText ?? "", translatedText: segment.translatedText, translationState: segment.translationState, temporary: false)
        }
        let partialRows = accepted.sorted { $0.trackID < $1.trackID }.map { partial in
            CaptionRow(segmentID: partial.id, trackID: partial.trackID, sourceType: known[partial.trackID]!, startMS: partial.startMS, endMS: partial.endMS, revision: partial.revision, sourceText: partial.sourceText, translatedText: nil, translationState: nil, temporary: true)
        }
        rows = finalRows + partialRows
    }
}
