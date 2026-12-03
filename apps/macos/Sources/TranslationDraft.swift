import Foundation

// Read-only, full-snapshot candidate values; never durable captions or source-partial translations.
struct TranslationDraft: Decodable, Identifiable {
    let sessionID: String
    let trackID: String
    let segmentID: String
    let sourceRevision: Int
    let revision: Int // Independent publication counter, not a durable/source version.
    let startMS: Int
    let endMS: Int
    let sourceText: String
    let translatedText: String
    let isFinal: Bool
    let kind: String
    let sourceBasis: String
    let modelProfileVersion: String
    var id: String { trackID + ":" + segmentID }

    private struct DraftCodingKey: CodingKey {
        let stringValue: String
        let intValue: Int? = nil
        init?(stringValue: String) { self.stringValue = stringValue }
        init?(intValue: Int) { return nil }
    }
    private static let requiredKeys: Set<String> = [
        "session_id", "track_id", "segment_id", "source_revision", "revision",
        "start_ms", "end_ms", "source_text", "translated_text", "is_final",
        "kind", "source_basis", "model_profile_version"
    ]
    enum CodingKeys: String, CodingKey {
        case sessionID = "session_id", trackID = "track_id", segmentID = "segment_id"
        case sourceRevision = "source_revision", revision, startMS = "start_ms", endMS = "end_ms"
        case sourceText = "source_text", translatedText = "translated_text", isFinal = "is_final"
        case kind, sourceBasis = "source_basis", modelProfileVersion = "model_profile_version", type
    }
    init(from decoder: Decoder) throws {
        // An enum-only allKeys inventory would silently discard unknown wire keys.
        let all = try decoder.container(keyedBy: DraftCodingKey.self)
        let keys = Set(all.allKeys.map { $0.stringValue })
        guard Self.requiredKeys.isSubset(of: keys), keys.isSubset(of: Self.requiredKeys.union(["type"])) else { throw NativeFailure.invalidResponse }
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sessionID = try c.decode(String.self, forKey: .sessionID)
        trackID = try c.decode(String.self, forKey: .trackID)
        segmentID = try c.decode(String.self, forKey: .segmentID)
        sourceRevision = try c.decode(Int.self, forKey: .sourceRevision)
        revision = try c.decode(Int.self, forKey: .revision)
        startMS = try c.decode(Int.self, forKey: .startMS)
        endMS = try c.decode(Int.self, forKey: .endMS)
        sourceText = try c.decode(String.self, forKey: .sourceText)
        translatedText = try c.decode(String.self, forKey: .translatedText)
        isFinal = try c.decode(Bool.self, forKey: .isFinal)
        kind = try c.decode(String.self, forKey: .kind)
        sourceBasis = try c.decode(String.self, forKey: .sourceBasis)
        modelProfileVersion = try c.decode(String.self, forKey: .modelProfileVersion)
        if c.contains(.type), try !Self.sameLiteral(c.decode(String.self, forKey: .type), "translation.partial") { throw NativeFailure.invalidResponse }
        try validate()
    }
    func validate() throws {
        try CaptionValidation.identifier(sessionID); try CaptionValidation.identifier(trackID); try CaptionValidation.identifier(segmentID)
        try CaptionValidation.identifier(modelProfileVersion)
        try CaptionValidation.integer(sourceRevision, minimum: 1); try CaptionValidation.integer(revision, minimum: 1)
        guard (0...7_200_000).contains(startMS), (0...7_200_000).contains(endMS), endMS >= startMS,
              !isFinal, Self.sameLiteral(kind, "translation-draft"),
              Self.sameLiteral(sourceBasis, "observed-prefix") || Self.sameLiteral(sourceBasis, "max-wait") else { throw NativeFailure.invalidResponse }
        try Self.text(sourceText); try Self.text(translatedText)
    }
    static func sameLiteral(_ left: String, _ right: String) -> Bool { left.utf8.elementsEqual(right.utf8) }
    func matches(_ partial: PartialCaptionSegment) -> Bool {
        Self.sameLiteral(sessionID, partial.sessionID) && Self.sameLiteral(trackID, partial.trackID) &&
            Self.sameLiteral(segmentID, partial.id) && sourceRevision == partial.sourceRevision &&
            startMS == partial.startMS && endMS == partial.endMS && partial.sourceText.utf8.starts(with: sourceText.utf8)
    }
    private static func whitespace(_ scalar: Unicode.Scalar) -> Bool {
        // Exact Unicode White_Space, not Python's extra U+001C...U+001F controls.
        switch scalar.value {
        case 0x09...0x0D, 0x20, 0x85, 0xA0, 0x1680, 0x2000...0x200A, 0x2028, 0x2029, 0x202F, 0x205F, 0x3000: return true
        default: return false
        }
    }
    private static func text(_ value: String) throws {
        guard (1...2000).contains(value.unicodeScalars.count), value.unicodeScalars.contains(where: { !whitespace($0) }),
              value.unicodeScalars.allSatisfy({ scalar in
                  let category = scalar.properties.generalCategory
                  return category != .surrogate && category != .format && (category != .control || whitespace(scalar))
              }) else { throw NativeFailure.invalidResponse }
        // Validate only: keep exact spelling, whitespace and code points for binding and plaintext rendering.
    }
}
