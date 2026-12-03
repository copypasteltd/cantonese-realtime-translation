import Foundation

// Independent render-only full-snapshot value. Never a CaptionSegment or a durable revision.
struct TranslationDraft: Decodable, Sendable {
    let session_id: String
    let track_id: String
    let segment_id: String
    let source_revision: Int64
    let revision: Int64
    let start_ms: Int64
    let end_ms: Int64
    let source_text: String
    let translated_text: String
    let is_final: Bool
    let kind: String
    let source_basis: String
    let model_profile_version: String
    let type: String?
    var key: CaptionKey { CaptionKey(trackID: track_id, segmentID: segment_id) }

    private enum CodingKeys: String, CodingKey, CaseIterable {
        case session_id, track_id, segment_id, source_revision, revision, start_ms, end_ms
        case source_text, translated_text, is_final, kind, source_basis, model_profile_version, type
    }
    // A fixed CodingKeys enum alone would silently discard arbitrary unknown fields.
    private struct FieldKey: CodingKey {
        let stringValue: String
        let intValue: Int? = nil
        init?(stringValue: String) { self.stringValue = stringValue }
        init?(intValue: Int) { return nil }
    }
    private static func whitespace(_ scalar: Unicode.Scalar) -> Bool {
        // Unicode White_Space, not the extra U+001C...U+001F accepted by some runtimes.
        switch scalar.value {
        case 0x0009...0x000D, 0x0020, 0x0085, 0x00A0, 0x1680, 0x2000...0x200A,
             0x2028, 0x2029, 0x202F, 0x205F, 0x3000: return true
        default: return false
        }
    }
    private static func text(_ value: String) throws {
        guard (1...2000).contains(value.unicodeScalars.count),
              value.unicodeScalars.contains(where: { !whitespace($0) }),
              value.unicodeScalars.allSatisfy({ scalar in
                  switch scalar.properties.generalCategory {
                  case .surrogate, .format: return false // Cs and Cf are never draft text.
                  case .control: return whitespace(scalar) // Cc only for Unicode whitespace.
                  default: return true
                  }
              }) else { throw CaptionValidation.Invalid.snapshot }
    }
    init(from decoder: Decoder) throws {
        let fields = try decoder.container(keyedBy: FieldKey.self)
        let actual = Set(fields.allKeys.map { $0.stringValue })
        let required = Set(CodingKeys.allCases.filter { $0 != .type }.map { $0.rawValue })
        guard required.isSubset(of: actual), actual.isSubset(of: required.union(["type"])) else { throw CaptionValidation.Invalid.snapshot }
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let session = try c.decode(String.self, forKey: .session_id)
        let track = try c.decode(String.self, forKey: .track_id)
        let segment = try c.decode(String.self, forKey: .segment_id)
        let profile = try c.decode(String.self, forKey: .model_profile_version)
        guard [session, track, segment, profile].allSatisfy(CaptionValidation.safeID) else { throw CaptionValidation.Invalid.snapshot }
        let sourceRevision = try CaptionValidation.integer(c, .source_revision)
        let publicationRevision = try CaptionValidation.integer(c, .revision)
        let start = try CaptionValidation.integer(c, .start_ms)
        let end = try CaptionValidation.integer(c, .end_ms)
        // Publication and source revisions are independent counters.
        guard sourceRevision >= 1, publicationRevision >= 1, start <= 7_200_000, end <= 7_200_000, end >= start else { throw CaptionValidation.Invalid.snapshot }
        let final = try c.decode(Bool.self, forKey: .is_final)
        let kind = try c.decode(String.self, forKey: .kind)
        let basis = try c.decode(String.self, forKey: .source_basis)
        let type = c.contains(.type) ? try c.decode(String.self, forKey: .type) : nil
        guard !final, kind == "translation-draft", basis == "observed-prefix" || basis == "max-wait",
              type == nil || type == "translation.partial" else { throw CaptionValidation.Invalid.snapshot }
        let source = try c.decode(String.self, forKey: .source_text)
        let translated = try c.decode(String.self, forKey: .translated_text)
        try Self.text(source); try Self.text(translated)
        session_id = session; track_id = track; segment_id = segment; model_profile_version = profile
        source_revision = sourceRevision; revision = publicationRevision; start_ms = start; end_ms = end
        source_text = source; translated_text = translated; is_final = final; self.kind = kind; source_basis = basis; self.type = type
    }
}
