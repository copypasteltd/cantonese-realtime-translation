import Foundation
import CryptoKit
import SwiftUI
import UIKit

// iOS-owned export types. No desktop/private imports or transcript body on the UI model.
enum TranscriptExportFormat: String, CaseIterable, Identifiable, Sendable {
    case txt, json, srt, vtt
    var id: String { rawValue }
    var mediaType: String {
        switch self {
        case .txt: return "text/plain"
        case .json: return "application/json"
        case .srt: return "application/x-subrip"
        case .vtt: return "text/vtt"
        }
    }
}
enum TranscriptExportEdition: String, CaseIterable, Identifiable, Sendable {
    case machine, reviewed
    var id: String { rawValue }
}
enum TranscriptExportError: Error { case authority, headers, payload, temporaryCopy }
enum TranscriptExportClock {
    static var now: TimeInterval { Date().timeIntervalSince1970 }
}

enum TranscriptExportValidation {
    static let maximumBytes = 8 * 1024 * 1024
    static func authorize(_ value: SessionSnapshot, session: String, tenant: String) throws {
        try value.validateSelection(id: session, tenant: tenant)
        guard value.permissions?.read == true, value.permissions?.export == true, value.expiryKnown,
              value.expires_at == nil || TranscriptExportClock.now < value.expires_at! else { throw TranscriptExportError.authority }
        // Completed sessions remain exportable. Capture/control/provider readiness are NOT export grants.
    }
    static func permits(_ value: SessionSnapshot, session: String, tenant: String) -> Bool {
        (try? authorize(value, session: session, tenant: tenant)) != nil
    }
    static func headers(_ response: HTTPURLResponse, format: TranscriptExportFormat) throws -> (version: String, length: Int?) {
        if let encoding = response.value(forHTTPHeaderField: "Content-Encoding") {
            guard encoding.lowercased() == "identity" else { throw TranscriptExportError.headers }
        }
        let rawType = response.value(forHTTPHeaderField: "Content-Type") ?? ""
        let parts = rawType.split(separator: ";", omittingEmptySubsequences: false).map { $0.trimmingCharacters(in: .whitespaces).lowercased() }
        guard (1...2).contains(parts.count), parts[0] == format.mediaType else { throw TranscriptExportError.headers }
        if parts.count == 2 {
            let parameter = parts[1].split(separator: "=", omittingEmptySubsequences: false).map { $0.trimmingCharacters(in: .whitespaces) }
            guard parameter.count == 2, parameter[0] == "charset", ["utf-8", "\"utf-8\""].contains(parameter[1]) else { throw TranscriptExportError.headers }
        }
        guard let version = response.value(forHTTPHeaderField: "X-Result-Version"), version.utf8.count == 64,
              version.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }) else { throw TranscriptExportError.headers }
        var length: Int?
        if let rawLength = response.value(forHTTPHeaderField: "Content-Length") {
            guard !rawLength.isEmpty, rawLength.utf8.allSatisfy({ (48...57).contains($0) }),
                  let parsed = Int(rawLength), parsed <= maximumBytes else { throw TranscriptExportError.headers }
            length = parsed
        }
        return (version, length)
    }
    static func digest(_ data: Data) -> String {
        SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }
}

// Metadata only: server result-version and downloaded-byte SHA are intentionally DIFFERENT digests.
struct TranscriptExportReview: Sendable {
    let receiptNonce: UUID
    let operationTicket: UUID
    let sessionID: String
    let tenantID: String
    let format: TranscriptExportFormat
    let edition: TranscriptExportEdition
    let resultVersion: String
    let payloadSHA256: String
    let byteCount: Int
    var basename: String { "transcript-" + sessionID + "-" + edition.rawValue + "." + format.rawValue }
}

// Fresh-GET authority transferred across the final actor/MainActor hop; still not provider revocation.
struct TranscriptHandoffAuthorization: Sendable {
    let receiptNonce: UUID
    let operationTicket: UUID
    let copyID: UUID
    let sessionID: String
    let tenantID: String
    let expiryKnown: Bool
    let expiresAt: Double?
    func matches(copy: TranscriptExportTemporaryCopy, review: TranscriptExportReview, ticket: UUID) -> Bool {
        expiryKnown && receiptNonce == review.receiptNonce && operationTicket == ticket && review.operationTicket == ticket &&
        copyID == copy.id && sessionID == review.sessionID && tenantID == review.tenantID
    }
}

struct TranscriptExportTemporaryCopy: Sendable {
    let id: UUID
    let directoryURL: URL
    let fileURL: URL
    let directoryInode: UInt64
    let device: UInt64
    let byteCount: Int
}

// Unlike desktop memory-only export, iOS's system copy picker REQUIRES an app-owned file.
// No file exists during Prepare; ONLY explicit Save + fresh authorization reaches create().
// Lazy TTL cleanup runs on later explicit Saves/lifecycle cleanup, not a fake background timer.
enum TranscriptExportTemporaryStore {
    static let ttl: TimeInterval = 15 * 60
    private static let rootName = "TranscriptExportCopies"
    private static let keys: Set<URLResourceKey> = [.isDirectoryKey, .isSymbolicLinkKey, .isRegularFileKey]
    private static func local(_ url: URL) -> Bool {
        url.isFileURL && (url.host == nil || url.host == "") && url.query == nil && url.fragment == nil && url == url.standardizedFileURL
    }
    private static func directory(_ url: URL) throws -> [FileAttributeKey: Any] {
        guard local(url) else { throw TranscriptExportError.temporaryCopy }
        let values = try url.resourceValues(forKeys: keys)
        guard values.isDirectory == true, values.isSymbolicLink == false else { throw TranscriptExportError.temporaryCopy }
        let attributes = try FileManager.default.attributesOfItem(atPath: url.path)
        guard attributes[.type] as? FileAttributeType == .typeDirectory else { throw TranscriptExportError.temporaryCopy }
        return attributes
    }
    private static func root(create: Bool) throws -> URL {
        let fm = FileManager.default
        guard let raw = fm.urls(for: .cachesDirectory, in: .userDomainMask).first else { throw TranscriptExportError.temporaryCopy }
        // Canonical system sandbox cache, never a caller/server/destination URL.
        let cache = raw.resolvingSymlinksInPath().standardizedFileURL
        _ = try directory(cache)
        let root = cache.appendingPathComponent(rootName, isDirectory: true).standardizedFileURL
        if create, !fm.fileExists(atPath: root.path) {
            try fm.createDirectory(at: root, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700, .protectionKey: FileProtectionType.complete])
        }
        _ = try directory(root)
        guard root.deletingLastPathComponent().standardizedFileURL == cache, root.resolvingSymlinksInPath().standardizedFileURL == root else { throw TranscriptExportError.temporaryCopy }
        return root
    }
    private static func owns(_ copy: TranscriptExportTemporaryCopy) -> Bool {
        guard let root = try? root(create: false), local(copy.directoryURL), local(copy.fileURL),
              copy.directoryURL.deletingLastPathComponent().standardizedFileURL == root,
              copy.directoryURL.lastPathComponent == copy.id.uuidString.lowercased(),
              copy.fileURL.deletingLastPathComponent().standardizedFileURL == copy.directoryURL,
              let attributes = try? directory(copy.directoryURL),
              (attributes[.systemFileNumber] as? NSNumber)?.uint64Value == copy.directoryInode,
              (attributes[.systemNumber] as? NSNumber)?.uint64Value == copy.device else { return false }
        return true
    }
    static func ready(_ copy: TranscriptExportTemporaryCopy) -> Bool {
        guard owns(copy), (0...TranscriptExportValidation.maximumBytes).contains(copy.byteCount),
              let values = try? copy.fileURL.resourceValues(forKeys: keys), values.isRegularFile == true, values.isSymbolicLink == false,
              let attributes = try? FileManager.default.attributesOfItem(atPath: copy.fileURL.path),
              attributes[.type] as? FileAttributeType == .typeRegular,
              (attributes[.size] as? NSNumber)?.intValue == copy.byteCount else { return false }
        return true
    }
    static func create(data: Data, review: TranscriptExportReview) throws -> TranscriptExportTemporaryCopy {
        guard data.count == review.byteCount, data.count <= TranscriptExportValidation.maximumBytes else { throw TranscriptExportError.temporaryCopy }
        try DirectoryValidation.identifier(review.sessionID)
        sweepExpired()
        let fm = FileManager.default, root = try root(create: true), id = UUID()
        let folder = root.appendingPathComponent(id.uuidString.lowercased(), isDirectory: true).standardizedFileURL
        guard !fm.fileExists(atPath: folder.path) else { throw TranscriptExportError.temporaryCopy }
        try fm.createDirectory(at: folder, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700, .protectionKey: FileProtectionType.complete])
        // Only this successfully created UUID directory can become eligible for cleanup.
        let attributes = try directory(folder)
        guard let inode = (attributes[.systemFileNumber] as? NSNumber)?.uint64Value,
              let device = (attributes[.systemNumber] as? NSNumber)?.uint64Value else { throw TranscriptExportError.temporaryCopy }
        let copy = TranscriptExportTemporaryCopy(id: id, directoryURL: folder, fileURL: folder.appendingPathComponent(review.basename).standardizedFileURL,
                                                 directoryInode: inode, device: device, byteCount: data.count)
        do {
            guard owns(copy) else { throw TranscriptExportError.temporaryCopy }
            try data.write(to: copy.fileURL, options: [.withoutOverwriting, .completeFileProtection])
            try fm.setAttributes([.posixPermissions: 0o600, .protectionKey: FileProtectionType.complete], ofItemAtPath: copy.fileURL.path)
            guard ready(copy) else { throw TranscriptExportError.temporaryCopy }
            return copy
        } catch { remove(copy); throw error }
    }
    static func remove(_ copy: TranscriptExportTemporaryCopy) {
        guard owns(copy) else { return }
        let fm = FileManager.default
        guard let children = try? fm.contentsOfDirectory(at: copy.directoryURL, includingPropertiesForKeys: Array(keys)),
              children.count <= 1, children.allSatisfy({ $0.standardizedFileURL == copy.fileURL }) else { return }
        // Never recurse into a replacement/link/unrecognized file or delete any external destination.
        if let child = children.first {
            guard let values = try? child.resourceValues(forKeys: keys), values.isSymbolicLink == false, values.isRegularFile == true else { return }
            try? fm.removeItem(at: child)
        }
        guard owns(copy), let remaining = try? fm.contentsOfDirectory(atPath: copy.directoryURL.path), remaining.isEmpty else { return }
        try? fm.removeItem(at: copy.directoryURL)
    }
    static func sweepExpired() {
        guard let root = try? root(create: false),
              let children = try? FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: Array(keys)) else { return }
        for folder in children.prefix(200) {
            guard let id = UUID(uuidString: folder.lastPathComponent), folder.lastPathComponent == id.uuidString.lowercased(),
                  let attrs = try? directory(folder), let created = attrs[.creationDate] as? Date,
                  TranscriptExportClock.now - created.timeIntervalSince1970 >= ttl,
                  let inode = (attrs[.systemFileNumber] as? NSNumber)?.uint64Value, let device = (attrs[.systemNumber] as? NSNumber)?.uint64Value,
                  let files = try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: Array(keys)), files.count <= 1 else { continue }
            // Fixed app-generated shape only; never accept a server filename or arbitrary cached path.
            if let file = files.first {
                guard file.lastPathComponent.range(of: "^transcript-[A-Za-z0-9_-]{1,128}-(machine|reviewed)\\.(txt|json|srt|vtt)$", options: .regularExpression) != nil else { continue }
            }
            let file = files.first ?? folder.appendingPathComponent("transcript-empty-machine.txt")
            remove(TranscriptExportTemporaryCopy(id: id, directoryURL: folder.standardizedFileURL, fileURL: file.standardizedFileURL, directoryInode: inode, device: device, byteCount: 0))
        }
    }
}

// MainActor owns review metadata/tickets and an owned temporary URL, never Data/String payloads.
@MainActor final class TranscriptExportModel: ObservableObject {
    @Published var format: TranscriptExportFormat = .txt
    @Published var edition: TranscriptExportEdition = .machine
    @Published private(set) var review: TranscriptExportReview?
    @Published private(set) var busy = false
    @Published private(set) var handedOff = false
    @Published private(set) var notice = "Choose format and edition, then explicitly prepare export."
    @Published private(set) var presentation: TranscriptExportPresentation?
    private var serial: UInt64 = 0
    private(set) var cancellationCounter: UInt64 = 0
    private var task: Task<Void, Never>?
    private var owner: NativeAPI?
    private var operationTicket: UUID?
    private var ownedCopy: TranscriptExportTemporaryCopy?
    private var scopeCurrent: (@MainActor () -> Bool)?
    private var scopeFailure: (@MainActor (Error) async -> Void)?
    var canCancel: Bool { !handedOff && (busy || review != nil) }
    func clear() {
        serial &+= 1; cancellationCounter &+= 1
        task?.cancel(); task = nil
        let oldAPI = owner, oldTicket = operationTicket, copy = ownedCopy
        review = nil; presentation = nil; ownedCopy = nil; owner = nil; operationTicket = nil
        scopeCurrent = nil; scopeFailure = nil; busy = false; handedOff = false
        if let copy { TranscriptExportTemporaryStore.remove(copy) }
        if let oldAPI, let oldTicket { Task { await oldAPI.cancelTranscriptExport(ticket: oldTicket) } }
        TranscriptExportTemporaryStore.sweepExpired()
    }
    func cancel() {
        guard canCancel else { return }
        clear(); notice = "Export cancelled before provider handoff; owned temporary cleanup is best-effort."
    }
    private func current(_ api: NativeAPI, ticket: UUID, attempt: UInt64, scope: @MainActor () -> Bool) -> Bool {
        owner === api && operationTicket == ticket && serial == attempt && scope() && !Task.isCancelled
    }
    func prepare(owner api: NativeAPI, session: String, tenant: String, isCurrent: @escaping @MainActor () -> Bool,
                 onFailure: @escaping @MainActor (Error) async -> Void) {
        guard !handedOff, presentation == nil else { return }
        clear()
        guard isCurrent() else { return }
        let selectedFormat = format, selectedEdition = edition, ticket = UUID(), attempt = serial
        owner = api; operationTicket = ticket; scopeCurrent = isCurrent; scopeFailure = onFailure
        busy = true; notice = "Checking current read/export authority and downloading up to 8 MiB; no temporary file yet."
        task = Task {
            defer { if serial == attempt, operationTicket == ticket, owner === api { busy = false; task = nil } }
            do {
                let value = try await api.prepareTranscriptExport(session: session, tenant: tenant, format: selectedFormat, edition: selectedEdition, ticket: ticket)
                guard current(api, ticket: ticket, attempt: attempt, scope: isCurrent) else { return }
                review = value; notice = "Prepared in actor memory only. Save copy rechecks authorization; no body preview."
            } catch { await failed(error, api: api, ticket: ticket, attempt: attempt, scope: isCurrent, onFailure: onFailure) }
        }
    }
    func saveCopy() {
        guard !busy, !handedOff, presentation == nil, let review, let api = owner, let ticket = operationTicket,
              let scope = scopeCurrent, let onFailure = scopeFailure, scope() else { return }
        serial &+= 1; let attempt = serial
        busy = true; notice = "Save copy: fresh authorization before creating a protected app-cache file."
        task = Task {
            defer { if serial == attempt, operationTicket == ticket, owner === api { busy = false; task = nil } }
            do {
                let copy = try await api.prepareTranscriptSave(review, ticket: ticket)
                guard current(api, ticket: ticket, attempt: attempt, scope: scope) else {
                    TranscriptExportTemporaryStore.remove(copy)
                    await api.finishTranscriptCopy(copy, ticket: ticket); return
                }
                ownedCopy = copy
                presentation = TranscriptExportPresentation(id: copy.id, api: api, review: review, copy: copy, ticket: ticket,
                    isCurrent: { [weak self] in self?.current(api, ticket: ticket, attempt: attempt, scope: scope) == true },
                    beginHandoff: { [weak self] in
                        guard let self, self.current(api, ticket: ticket, attempt: attempt, scope: scope) else { return false }
                        self.handedOff = true
                        self.notice = "System provider handoff: app-cache cleanup is best-effort; provider copies cannot be recalled."
                        return true
                    },
                    complete: { [weak self] success in self?.completed(api: api, ticket: ticket, attempt: attempt, success: success) },
                    fail: { [weak self] error in await self?.failed(error, api: api, ticket: ticket, attempt: attempt, scope: scope, onFailure: onFailure) })
            } catch { await failed(error, api: api, ticket: ticket, attempt: attempt, scope: scope, onFailure: onFailure) }
        }
    }
    private func failed(_ error: Error, api: NativeAPI, ticket: UUID, attempt: UInt64, scope: @MainActor () -> Bool,
                        onFailure: @MainActor (Error) async -> Void) async {
        // Replaced account/API/session/tenant FIRST. Current 401 beats cancel/new op serials.
        guard scope() else { return }
        if let failure = error as? NativeAPI.APIError {
            switch failure {
            case .loginRequired, .rejected(401): clear(); await onFailure(error); return
            default: break
            }
        }
        guard current(api, ticket: ticket, attempt: attempt, scope: scope) else { return }
        clear(); notice = "Export unavailable; no destination copy was confirmed. Explicit retry only."
        await onFailure(error)
    }
    private func completed(api: NativeAPI, ticket: UUID, attempt: UInt64, success: Bool) {
        guard owner === api, operationTicket == ticket, serial == attempt else { return }
        let wasHandedOff = handedOff
        clear()
        notice = success ? "System provider reported completion. Destination duplicate/overwrite decisions belong to its UI; copies are outside server retention."
            : (wasHandedOff ? "Provider closed without confirmed completion. Handed-off bytes cannot be recalled; app-cache cleanup is best-effort."
                            : "Save closed before handoff; app-cache cleanup is best-effort.")
    }
}

@MainActor struct TranscriptExportPresentation: Identifiable {
    let id: UUID
    let api: NativeAPI // Original actor, never a later WorkspaceModel.api.
    let review: TranscriptExportReview
    let copy: TranscriptExportTemporaryCopy
    let ticket: UUID
    let isCurrent: @MainActor () -> Bool
    let beginHandoff: @MainActor () -> Bool
    let complete: @MainActor (Bool) -> Void
    let fail: @MainActor (Error) async -> Void
}

// Host defers forExporting initialization until actor AND UI fences pass after await.
@MainActor struct TranscriptExportPicker: UIViewControllerRepresentable {
    let presentation: TranscriptExportPresentation
    final class Host: UIViewController {
        var begin: (() -> Void)?
        override func viewDidAppear(_ animated: Bool) { super.viewDidAppear(animated); begin?() }
    }
    func makeCoordinator() -> Coordinator { Coordinator(presentation) }
    func makeUIViewController(context: Context) -> Host {
        let host = Host(); host.view.backgroundColor = .systemBackground
        host.begin = { [weak coordinator = context.coordinator, weak host] in if let host { coordinator?.begin(host) } }
        return host
    }
    func updateUIViewController(_ controller: Host, context: Context) {}
    static func dismantleUIViewController(_ controller: Host, coordinator: Coordinator) {
        controller.begin = nil; coordinator.finish(false)
    }
    @MainActor final class Coordinator: NSObject, UIDocumentPickerDelegate {
        private let original: TranscriptExportPresentation
        private var started = false, finished = false
        private var pending: Task<Void, Never>?
        init(_ original: TranscriptExportPresentation) { self.original = original }
        func begin(_ host: Host) {
            guard !started, !finished else { return }; started = true
            pending = Task { [weak self, weak host] in
                guard let self, let host else { return }
                guard original.isCurrent() else { finish(false); return }
                do {
                    let authorization = try await original.api.transcriptCopyIsCurrent(original.copy, review: original.review, ticket: original.ticket)
                    guard !finished, !Task.isCancelled, original.isCurrent(),
                          authorization.matches(copy: original.copy, review: original.review, ticket: original.ticket), authorization.expiryKnown,
                          TranscriptExportTemporaryStore.ready(original.copy),
                          authorization.expiresAt == nil || TranscriptExportClock.now < authorization.expiresAt!,
                          original.beginHandoff() else { finish(false); return }
                    // Expiry is checked on MainActor AFTER the authority await; no await before picker initialization.
                    // User Save only. Provider/destination and duplicates are SYSTEM UI choices.
                    // From this boundary onward there is NO atomic revocation of a provider's copy.
                    let picker = UIDocumentPickerViewController(forExporting: [original.copy.fileURL], asCopy: true)
                    picker.delegate = self
                    host.present(picker, animated: true)
                } catch { await original.fail(error); finish(false) }
            }
        }
        func documentPicker(_ controller: UIDocumentPickerViewController, didPickDocumentsAt urls: [URL]) { finish(true) }
        func documentPickerWasCancelled(_ controller: UIDocumentPickerViewController) { finish(false) }
        func finish(_ success: Bool) {
            guard !finished else { return }; finished = true; pending?.cancel(); pending = nil
            let captured = original
            TranscriptExportTemporaryStore.remove(captured.copy)
            captured.complete(success) // Captured actor, serial AND operation ticket guarded by model.
            Task { await captured.api.finishTranscriptCopy(captured.copy, ticket: captured.ticket) }
            // Provider URLs are never read, written, deleted, or used for cleanup.
        }
    }
}

@MainActor struct TranscriptExportSection: View {
    @ObservedObject var model: TranscriptExportModel
    let enabled: Bool
    let prepare: () -> Void
    var body: some View {
        Section("Transcript export · explicit copy") {
            Picker("Export format", selection: $model.format) {
                ForEach(TranscriptExportFormat.allCases) { Text($0.rawValue.uppercased()).tag($0) }
            }.disabled(model.busy || model.review != nil)
            Picker("Export edition", selection: $model.edition) {
                ForEach(TranscriptExportEdition.allCases) { Text($0.rawValue).tag($0) }
            }.disabled(model.busy || model.review != nil)
            Button("Export · prepare") { prepare() }.frame(minHeight: 44).disabled(!enabled || model.busy || model.handedOff || model.presentation != nil)
            if let review = model.review {
                Text(review.edition.rawValue + " · " + review.format.rawValue.uppercased() + " · " + String(review.byteCount) + " bytes")
                Text("Server result version: " + review.resultVersion).font(.caption).textSelection(.enabled)
                Text("Downloaded-byte SHA-256: " + review.payloadSHA256).font(.caption).textSelection(.enabled)
                Text("These hashes describe different things, not a signature or proof of current server revision.").font(.footnote)
            }
            Button("Save copy…") { model.saveCopy() }.frame(minHeight: 44).disabled(!enabled || model.review == nil || model.busy || model.handedOff)
            if model.canCancel { Button("Cancel export", role: .cancel) { model.cancel() }.frame(minHeight: 44) }
            if model.busy { ProgressView("Export authorization / download") }
            Text(model.notice).accessibilityLabel("Export status: " + model.notice)
            Text("Prepare is memory-only. Explicit Save creates a protected ≤8 MiB temporary app-cache file for the iOS copy picker. Cleanup on cancel/completion, background or scope change and a 15-minute lazy TTL is best-effort; no background timer.").font(.footnote)
            Text("Choose a local or cloud provider yourself. This is not local-only: once handed to a provider, copies cannot be atomically revoked, recalled, or removed by logout/server retention. The system UI resolves duplicates and possible replacement; no guaranteed no-overwrite promise.").font(.footnote)
            Text("Source-only; not compiled or tested with an iOS SDK, device, document provider, or filesystem.").font(.footnote)
        }
        .sheet(item: Binding(get: { model.presentation }, set: { _ in })) { value in
            TranscriptExportPicker(presentation: value).interactiveDismissDisabled()
        }
    }
}
