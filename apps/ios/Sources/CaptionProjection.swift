import Foundation

// Pure snapshot decoding/projection only. No event cursor, network, persistence or capture.
enum CaptionValidation {
    enum Invalid: Error { case snapshot }
    static let maxSafeInteger: Int64 = 9_007_199_254_740_991
    static func safeID(_ value: String) -> Bool {
        (1...128).contains(value.utf8.count) && value.utf8.allSatisfy {
            (65...90).contains($0) || (97...122).contains($0) || (48...57).contains($0) || $0 == 95 || $0 == 45
        }
    }
    static func text(_ value: String, limit: Int, nonblank: Bool) throws {
        // Swift String.count measures graphemes, NOT the contract's Unicode code points.
        guard value.unicodeScalars.count <= limit,
              !nonblank || !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              value.unicodeScalars.allSatisfy({ scalar in
                  switch scalar.properties.generalCategory {
                  case .control, .surrogate, .format: return false // Cc, Cs, Cf
                  default: return true
                  }
              }) else { throw Invalid.snapshot }
    }
    static func integer<K: CodingKey>(_ c: KeyedDecodingContainer<K>, _ key: K) throws -> Int64 {
        // JSONDecoder's typed Int64/Bool decodes do not coerce JSON strings or booleans.
        let value = try c.decode(Int64.self, forKey: key)
        guard (0...maxSafeInteger).contains(value) else { throw Invalid.snapshot }; return value
    }
    static func rows<T: Decodable, K: CodingKey>(_ c: KeyedDecodingContainer<K>, _ key: K, limit: Int) throws -> [T] {
        var input = try c.nestedUnkeyedContainer(forKey: key)
        if let count = input.count, count > limit { throw Invalid.snapshot }
        var result: [T] = []
        while !input.isAtEnd {
            guard result.count < limit else { throw Invalid.snapshot }
            result.append(try input.decode(T.self))
        }
        return result
    }
}

// Preflight raw bytes before JSONDecoder can normalize/replace malformed Unicode.
// This is deliberately not a second JSON parser; JSONDecoder checks the remaining JSON grammar.
enum SnapshotJSON {
    static func validateUnicode(_ data: Data) throws {
        guard String(data: data, encoding: .utf8) != nil else { throw CaptionValidation.Invalid.snapshot }
        let bytes = [UInt8](data)
        func hexWord(_ start: Int) throws -> UInt16 {
            guard start + 4 <= bytes.count else { throw CaptionValidation.Invalid.snapshot }
            var word: UInt16 = 0
            for byte in bytes[start..<(start + 4)] {
                let digit: UInt16
                switch byte {
                case 48...57: digit = UInt16(byte - 48)
                case 65...70: digit = UInt16(byte - 65 + 10)
                case 97...102: digit = UInt16(byte - 97 + 10)
                default: throw CaptionValidation.Invalid.snapshot
                }
                word = word * 16 + digit
            }
            return word
        }
        var index = 0, inString = false
        while index < bytes.count {
            let byte = bytes[index]
            if !inString { if byte == 34 { inString = true }; index += 1; continue }
            if byte == 34 { inString = false; index += 1; continue }
            if byte != 92 { index += 1; continue }
            guard index + 1 < bytes.count else { throw CaptionValidation.Invalid.snapshot }
            if bytes[index + 1] != 117 { index += 2; continue }
            let word = try hexWord(index + 2)
            if (0xD800...0xDBFF).contains(word) {
                guard index + 12 <= bytes.count, bytes[index + 6] == 92, bytes[index + 7] == 117,
                      (0xDC00...0xDFFF).contains(try hexWord(index + 8)) else { throw CaptionValidation.Invalid.snapshot }
                index += 12
            } else {
                guard !(0xDC00...0xDFFF).contains(word) else { throw CaptionValidation.Invalid.snapshot }
                index += 6
            }
        }
    }
}

struct CaptionKey: Hashable, Sendable {
    let trackID: String
    let segmentID: String
}

struct CaptionSegment: Decodable, Sendable {
    let id: String
    let session_id: String?
    let track_id: String
    let revision: Int64
    let source_revision: Int64
    let start_ms: Int64
    let end_ms: Int64
    let source_text: String?
    let translated_text: String?
    let is_final: Bool
    let type: String?
    let model_profile_version: String
    var key: CaptionKey { CaptionKey(trackID: track_id, segmentID: id) }
    private enum CodingKeys: String, CodingKey {
        case id, segment_id, session_id, track_id, revision, source_revision, start_ms, end_ms
        case source_text, translated_text, is_final, type, model_profile_version, cursor, event_id
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let final = try c.decode(Bool.self, forKey: .is_final)
        let rowID = c.contains(.id) ? try c.decode(String.self, forKey: .id) : nil
        let segmentID = c.contains(.segment_id) ? try c.decode(String.self, forKey: .segment_id) : nil
        let session = c.contains(.session_id) ? try c.decode(String.self, forKey: .session_id) : nil
        let kind = c.contains(.type) ? try c.decode(String.self, forKey: .type) : nil
        let normalizedID: String
        if final {
            guard let rowID, CaptionValidation.safeID(rowID), segmentID == nil || segmentID == rowID,
                  kind == nil || kind == "asr.final" || kind == "translation.final" else { throw CaptionValidation.Invalid.snapshot }
            normalizedID = rowID
        } else {
            guard kind == "asr.partial", let segmentID, CaptionValidation.safeID(segmentID),
                  rowID == nil || rowID == segmentID, !c.contains(.cursor), !c.contains(.event_id) else { throw CaptionValidation.Invalid.snapshot }
            if c.contains(.translated_text) {
                guard try c.decodeNil(forKey: .translated_text) else { throw CaptionValidation.Invalid.snapshot }
            }
            normalizedID = segmentID
        }
        let track = try c.decode(String.self, forKey: .track_id)
        let profile = try c.decode(String.self, forKey: .model_profile_version)
        guard CaptionValidation.safeID(track), CaptionValidation.safeID(profile),
              session == nil || CaptionValidation.safeID(session!) else { throw CaptionValidation.Invalid.snapshot }
        let revision = try CaptionValidation.integer(c, .revision)
        let sourceRevision = try CaptionValidation.integer(c, .source_revision)
        let start = try CaptionValidation.integer(c, .start_ms)
        let end = try CaptionValidation.integer(c, .end_ms)
        guard revision >= 1, sourceRevision >= 1, sourceRevision <= revision, final || sourceRevision == revision, end >= start else { throw CaptionValidation.Invalid.snapshot }
        let source = try c.decode(String.self, forKey: .source_text)
        let translated = try c.decodeIfPresent(String.self, forKey: .translated_text)
        try CaptionValidation.text(source, limit: 2000, nonblank: true)
        if let translated { try CaptionValidation.text(translated, limit: 4000, nonblank: false) }
        id = normalizedID; session_id = session; track_id = track; self.revision = revision; source_revision = sourceRevision
        start_ms = start; end_ms = end; source_text = source; translated_text = translated
        is_final = final; type = kind; model_profile_version = profile
    }
}

private struct CaptionTrack: Decodable {
    let id: String
    let state: String?
    private enum CodingKeys: String, CodingKey { case id, state }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let value = try c.decode(String.self, forKey: .id)
        guard CaptionValidation.safeID(value) else { throw CaptionValidation.Invalid.snapshot }; id = value
        state = c.contains(.state) ? try c.decode(String.self, forKey: .state) : nil
        if let state { try DirectoryValidation.identifier(state) }
    }
}

// Optional capability metadata keeps legacy caption fixtures readable, never upload-authoritative.
struct SessionCapabilities: Decodable, Sendable {
    let ready: Bool?
    let provider_ready: Bool?
    let status: String?
    let sample_rate: Int?
    let translation: Bool?
    var uploadReady: Bool { ready == true && provider_ready == true && status == "ready" && sample_rate == 16000 && translation == true }
}

struct SessionSnapshot: Decodable, Sendable {
    let id: String
    let segments: [CaptionSegment]
    let partial_segments: [CaptionSegment]
    let translation_drafts: [TranslationDraft]
    let permissions: SessionPermissions?
    let completed: Bool?
    let state: String?
    let version: Int64?
    let expires_at: Double?
    let expiryKnown: Bool
    let tenant_id: String?
    let capabilities: SessionCapabilities?
    let capturePaused: Bool
    let allTracksEnded: Bool
    private enum CodingKeys: String, CodingKey { case id, tracks, segments, partial_segments, translation_drafts, permissions, completed, state, version, expires_at, tenant_id, capabilities, capturePaused = "capture_paused" }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let sid = try c.decode(String.self, forKey: .id)
        guard CaptionValidation.safeID(sid) else { throw CaptionValidation.Invalid.snapshot }
        let tracks: [CaptionTrack] = try CaptionValidation.rows(c, .tracks, limit: 100)
        let durable: [CaptionSegment] = try CaptionValidation.rows(c, .segments, limit: 10000)
        // Missing is a legacy empty projection. Explicit null/wrong types must fail, not keep stale live text.
        let live: [CaptionSegment] = c.contains(.partial_segments) ? try CaptionValidation.rows(c, .partial_segments, limit: 64) : []
        let candidates: [TranslationDraft] = c.contains(.translation_drafts) ? try CaptionValidation.rows(c, .translation_drafts, limit: 64) : []
        let trackIDs = Set(tracks.map { $0.id })
        guard trackIDs.count == tracks.count else { throw CaptionValidation.Invalid.snapshot }
        var finalKeys = Set<CaptionKey>(), liveKeys = Set<CaptionKey>(), liveTracks = Set<String>()
        for row in durable {
            guard row.is_final, row.session_id == nil || row.session_id == sid, trackIDs.contains(row.track_id),
                  finalKeys.insert(row.key).inserted else { throw CaptionValidation.Invalid.snapshot }
        }
        for row in live {
            guard !row.is_final, row.session_id == sid, trackIDs.contains(row.track_id),
                  liveKeys.insert(row.key).inserted, liveTracks.insert(row.track_id).inserted else { throw CaptionValidation.Invalid.snapshot }
        }
        // Validate every candidate, even detached/finalized rows, BEFORE any binding filter.
        var draftTracks = Set<String>()
        for row in candidates {
            guard row.session_id.utf8.elementsEqual(sid.utf8), trackIDs.contains(row.track_id),
                  draftTracks.insert(row.track_id).inserted else { throw CaptionValidation.Invalid.snapshot }
        }
        permissions = c.contains(.permissions) ? try c.decode(SessionPermissions.self, forKey: .permissions) : nil
        completed = c.contains(.completed) ? try c.decode(Bool.self, forKey: .completed) : nil
        state = c.contains(.state) ? try c.decode(String.self, forKey: .state) : nil
        version = c.contains(.version) ? try c.decode(Int64.self, forKey: .version) : nil
        if let state { try DirectoryValidation.identifier(state) }
        if let version { try DirectoryValidation.version(version) }
        expiryKnown = c.contains(.expires_at); expires_at = try DirectoryValidation.expiry(c, .expires_at)
        tenant_id = try DirectoryValidation.tenant(c, .tenant_id)
        capabilities = c.contains(.capabilities) ? try c.decode(SessionCapabilities.self, forKey: .capabilities) : nil
        capturePaused = c.contains(.capturePaused) ? try c.decode(Bool.self, forKey: .capturePaused) : false
        // Assign only after EVERY row passes, including candidates superseded by ANY of the 10000 finals.
        let currentPartials = Dictionary(uniqueKeysWithValues: live.map { ($0.key, $0) })
        id = sid; segments = durable; partial_segments = live.filter { !finalKeys.contains($0.key) }
        translation_drafts = candidates.filter { row in
            guard !finalKeys.contains(row.key), let source = currentPartials[row.key], !source.is_final,
                  let sourceSID = source.session_id, sourceSID.utf8.elementsEqual(sid.utf8),
                  source.track_id.utf8.elementsEqual(row.track_id.utf8), source.id.utf8.elementsEqual(row.segment_id.utf8),
                  source.source_revision == row.source_revision, source.start_ms == row.start_ms, source.end_ms == row.end_ms,
                  let sourceText = source.source_text else { return false }
            // Swift String equality/prefix can use canonical equivalence; the wire contract is literal UTF-8.
            return sourceText.utf8.starts(with: row.source_text.utf8)
        }
        allTracksEnded = tracks.allSatisfy({ $0.state == "ended" })
    }
    // Legacy source constructors keep their original arguments and default to read-only authority.
    init(id: String, segments: [CaptionSegment], partial_segments: [CaptionSegment] = [],
         permissions: SessionPermissions? = nil, completed: Bool? = nil, state: String? = nil, version: Int64? = nil,
         expires_at: Double? = nil, expiryKnown: Bool = false, tenant_id: String? = nil, capabilities: SessionCapabilities? = nil,
         capturePaused: Bool = false, allTracksEnded: Bool = false, translation_drafts: [TranslationDraft] = []) {
        self.id = id; self.segments = segments; self.partial_segments = partial_segments; self.translation_drafts = translation_drafts
        self.permissions = permissions; self.completed = completed; self.state = state; self.version = version
        self.expires_at = expires_at; self.expiryKnown = expiryKnown; self.tenant_id = tenant_id; self.capabilities = capabilities
        self.capturePaused = capturePaused; self.allTracksEnded = allTracksEnded
    }
    var access: SessionAccess {
        SessionAccess(id: id, permissions: permissions, completed: completed, state: state, version: version,
                      expiryKnown: expiryKnown, expires_at: expires_at, providerReady: capabilities?.uploadReady == true, capturePaused: capturePaused, allTracksEnded: allTracksEnded)
    }
    func validateSelection(id expected: String, tenant: String) throws {
        guard id == expected, permissions?.read == true, completed != nil, state != nil, version != nil, expiryKnown else { throw DirectoryValidation.Invalid.metadata }
        try DirectoryValidation.scope(tenant_id, selected: tenant)
    }
    var captions: String { CaptionProjection(snapshot: self).captions }
}

struct CaptionProjection: Sendable {
    static let emptyCaptions = "No server captions yet · actual Cantonese quality unverified"
    private(set) var sessionID: String?
    private(set) var durable: [CaptionSegment] = []
    private(set) var live: [CaptionSegment] = []
    private(set) var drafts: [TranslationDraft] = []
    init() {}
    init(snapshot: SessionSnapshot) { replace(with: snapshot) }
    mutating func replace(with snapshot: SessionSnapshot) {
        sessionID = snapshot.id; durable = snapshot.segments; live = snapshot.partial_segments; drafts = snapshot.translation_drafts
        // Status is optional for legacy fixtures; full decoding already validated ALL raw rows.
        if snapshot.completed == true || (snapshot.state != nil && snapshot.state != "idle" && snapshot.state != "live") { drafts.removeAll() }
    }
    mutating func clearLive() { live.removeAll(); drafts.removeAll() }
    mutating func reset() { sessionID = nil; durable.removeAll(); live.removeAll(); drafts.removeAll() }
    var captions: String {
        let history = durable.suffix(200).map { row in
            [row.source_text, row.translated_text].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: "\n")
        }
        let hypotheses = live.map { "识别中 · 临时未翻译\n" + ($0.source_text ?? "") }
        let candidates = drafts.map { row in
            let basis = row.source_basis == "observed-prefix" ? "观察前缀候选" : "最大等待候选"
            return "机器快译 · 草稿 · 可修订\n" + basis + " · 启发式候选，非稳定含义或质量保证，数字与否定可能修订\n" + row.translated_text
        }
        let value = (history + hypotheses + candidates).joined(separator: "\n\n")
        return value.isEmpty ? Self.emptyCaptions : value
    }
}
