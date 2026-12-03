import Foundation
import CryptoKit

// Memory-only bytes; server result identity and local byte integrity are distinct digests.
enum TranscriptExportFormat: String, CaseIterable, Identifiable {
    case txt, json, srt, vtt
    var id: String { rawValue }
    var mimeType: String {
        switch self {
        case .txt: return "text/plain"
        case .json: return "application/json"
        case .srt: return "application/x-subrip"
        case .vtt: return "text/vtt"
        }
    }
}
enum TranscriptExportEdition: String, CaseIterable, Identifiable {
    case machine, reviewed
    var id: String { rawValue }
}
struct TranscriptExportMetadata {
    let receiptID: UUID
    let sessionID: String
    let tenantID: String
    let format: TranscriptExportFormat
    let edition: TranscriptExportEdition
    let serverVersion: String
    let localSHA256: String
    let byteCount: Int
    var safeBasename: String { "transcript-" + sessionID + "-" + edition.rawValue + "." + format.rawValue }
}
struct TranscriptExportReceipt {
    let generation: UUID
    let metadata: TranscriptExportMetadata
    let data: Data
    init(generation: UUID, sessionID: String, tenantID: String, format: TranscriptExportFormat, edition: TranscriptExportEdition, serverVersion: String, data: Data) throws {
        try DirectoryValidation.identifier(sessionID); try DirectoryValidation.identifier(tenantID)
        guard data.count <= TranscriptExportValidation.maximumBytes,
              TranscriptExportValidation.isVersion(serverVersion), String(data: data, encoding: .utf8) != nil else { throw NativeFailure.rejected(422, "export_invalid_response") }
        self.generation = generation; self.data = data
        metadata = TranscriptExportMetadata(receiptID: UUID(), sessionID: sessionID, tenantID: tenantID, format: format, edition: edition,
            serverVersion: serverVersion, localSHA256: TranscriptExportValidation.digest(data), byteCount: data.count)
    }
}
enum TranscriptExportValidation {
    static let maximumBytes = 8 * 1024 * 1024
    static func digest(_ data: Data) -> String { SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined() }
    static func isVersion(_ text: String) -> Bool {
        text.utf8.count == 64 && text.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }
    }
    // Inspect one raw field, never a normalized/trimmed token or a comma-split alternative.
    static func singleHeader(_ response: HTTPURLResponse, name: String, maximum: Int) throws -> String? {
        let fields = response.allHeaderFields.filter { String(describing: $0.key).caseInsensitiveCompare(name) == .orderedSame }
        guard fields.count <= 1 else { throw NativeFailure.rejected(422, "export_invalid_headers") }
        guard let field = fields.first else { return nil }
        guard let value = field.value as? String, value.utf8.count <= maximum,
              !value.contains(","), !value.contains("\r"), !value.contains("\n") else { throw NativeFailure.rejected(422, "export_invalid_headers") }
        return value
    }
    static func headers(_ response: HTTPURLResponse, format: TranscriptExportFormat) throws -> String {
        guard let version = try singleHeader(response, name: "X-Result-Version", maximum: 64), isVersion(version),
              let contentType = try singleHeader(response, name: "Content-Type", maximum: 128) else { throw NativeFailure.rejected(422, "export_invalid_headers") }
        let parts = contentType.split(separator: ";", omittingEmptySubsequences: false).map { $0.trimmingCharacters(in: .whitespaces).lowercased() }
        guard parts.first == format.mimeType, parts.count <= 2,
              parts.count == 1 || parts[1] == "charset=utf-8" || parts[1] == "charset=\"utf-8\"" else { throw NativeFailure.rejected(422, "export_invalid_type") }
        if let raw = try singleHeader(response, name: "Content-Length", maximum: 20) {
            guard !raw.isEmpty, raw.utf8.allSatisfy({ (48...57).contains($0) }), let count = UInt64(raw), count <= UInt64(maximumBytes) else { throw NativeFailure.rejected(413, "export_too_large") }
        }
        guard response.expectedContentLength < 0 || response.expectedContentLength <= Int64(maximumBytes) else { throw NativeFailure.rejected(413, "export_too_large") }
        return version
    }
    static func destination(_ url: URL, format: TranscriptExportFormat) throws {
        let path = url.path
        guard url.isFileURL, url.host == nil || url.host == "", url.user == nil, url.password == nil,
              url.query == nil, url.fragment == nil, path.hasPrefix("/"), !path.hasPrefix("//"),
              !path.contains("\\"), !path.contains(":"), path.utf8.count <= 4096,
              url.pathExtension == format.rawValue, path.unicodeScalars.allSatisfy({ ![.control, .format, .surrogate].contains($0.properties.generalCategory) }),
              !path.split(separator: "/", omittingEmptySubsequences: false).contains(where: { $0 == "." || $0 == ".." }) else { throw NativeFailure.rejected(422, "export_invalid_destination") }
        let names = path.split(separator: "/").map { $0.split(separator: ".", omittingEmptySubsequences: false).first?.lowercased() ?? "" }
        let devices = ["con", "prn", "aux", "nul"] + (1...9).flatMap { ["com\($0)", "lpt\($0)"] }
        guard !path.hasPrefix("/dev/"), !names.contains(where: { devices.contains($0) }), !url.lastPathComponent.hasPrefix(".") else { throw NativeFailure.rejected(422, "export_invalid_destination") }
        var parent = url.deletingLastPathComponent()
        while true {
            let values = try parent.resourceValues(forKeys: [.isSymbolicLinkKey, .isAliasFileKey, .isDirectoryKey, .volumeIsLocalKey])
            guard values.isSymbolicLink == false, values.isAliasFile != true, values.isDirectory == true, values.volumeIsLocal == true else { throw NativeFailure.rejected(422, "export_invalid_destination") }
            if parent.path == "/" { break }
            parent = parent.deletingLastPathComponent()
        }
        // Check target too: dangling links must not look like a missing file.
        if (try? url.resourceValues(forKeys: [.isSymbolicLinkKey, .isAliasFileKey])) != nil || FileManager.default.fileExists(atPath: path) {
            throw NativeFailure.rejected(409, "export_destination_exists")
        }
        // Filesystem validation is a best-effort preflight, not an immutable filesystem snapshot.
        // Ancestor replacement races remain possible; final write still refuses an existing target.
    }
}
