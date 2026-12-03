import Foundation
import Combine

// Independent in-memory content state. Polling never calls load/search/save or replaces a draft.
@MainActor final class TranscriptContentModel: ObservableObject {
    struct Context {
        let owner: NativeAPI
        let identity: UUID
        let tenantID: String
        let sessionID: String
        let isCurrent: @MainActor () -> Bool
        let canUse: @MainActor () -> Bool
        let authorityFailure: @MainActor (Error) -> Void
    }
    @Published var query = ""
    @Published private(set) var segmentSelection = ""
    @Published private(set) var history: TranscriptHistory?
    @Published private(set) var baseline: TranscriptHistory?
    @Published private(set) var searchPage: TranscriptSearch?
    @Published private(set) var savedReply: TranscriptEditReply?
    @Published var draftSource = ""
    @Published var draftTranslated = ""
    @Published var reason = ""
    @Published private(set) var editing = false
    @Published private(set) var conflict = false
    @Published private(set) var requiresReload = false
    @Published private(set) var busy = false
    @Published private(set) var status = "History, search and editing require explicit actions; nothing is fetched automatically."
    private var task: Task<Void, Never>?
    private var serial: UInt64 = 0
    private var busyOwner: UUID?
    private var context: Context?

    static func readAllowed(_ snapshot: NativeSnapshot?) -> Bool {
        snapshot?.expiryKnown == true && snapshot?.expired == false && snapshot?.permissions?.read == true && snapshot?.permissions?.owner == true
    }
    static func shouldClear(_ snapshot: NativeSnapshot, editing: Bool) -> Bool {
        !readAllowed(snapshot) || (editing && snapshot.permissions?.edit != true)
    }
    var patchValid: Bool {
        guard let baseline, editing, !conflict, !requiresReload else { return false }
        return (try? baseline.editBody(draftSource: draftSource, draftTranslated: draftTranslated, reason: reason)) != nil
    }
    var canNext: Bool { searchPage?.segments.count == 50 && (searchPage?.offset ?? 1_000_001) <= 999_950 }
    var canPrevious: Bool { (searchPage?.offset ?? 0) >= 50 }
    private func resetDetail() {
        history = nil; baseline = nil; savedReply = nil
        draftSource = ""; draftTranslated = ""; reason = ""
        editing = false; conflict = false; requiresReload = false
    }
    private func cancelRequest() {
        serial &+= 1
        task?.cancel(); task = nil
        context?.owner.invalidateContentRequests()
        busyOwner = nil; busy = false
    }
    func clearPrivate() {
        // Synchronous private-state release before identity/session/source-start awaits.
        cancelRequest(); resetDetail(); searchPage = nil; segmentSelection = ""; query = ""; context = nil
        status = "Content cleared; choose a segment or search explicitly."
    }
    func cancel() { clearPrivate() }
    func selectSegment(_ segment: String) {
        guard segment != segmentSelection else { return }
        cancelRequest(); resetDetail(); searchPage = nil; segmentSelection = segment
        status = "Selection changed; old history and drafts cleared. Load explicitly."
    }
    private func begin(_ ctx: Context, status message: String) -> (UInt64, UUID) {
        // Every explicit request cuts off previous result ownership before creating a Task.
        cancelRequest(); context = ctx
        let ticket = UUID(); busyOwner = ticket; busy = true; status = message
        return (serial, ticket)
    }
    private func ownsIdentity(_ ctx: Context) -> Bool { ctx.isCurrent() }
    private func ownsResult(_ ctx: Context, serial expected: UInt64, ticket: UUID) -> Bool {
        ownsIdentity(ctx) && context?.owner === ctx.owner && context?.identity == ctx.identity &&
        context?.tenantID == ctx.tenantID && context?.sessionID == ctx.sessionID &&
        serial == expected && busyOwner == ticket && !Task.isCancelled && ctx.canUse()
    }
    private func release(_ ctx: Context, serial expected: UInt64, ticket: UUID) {
        // An older completion must not unlock a new request or a new account's controls.
        guard ownsIdentity(ctx), serial == expected, busyOwner == ticket else { return }
        busy = false; busyOwner = nil; task = nil
    }
    private func failure(_ error: Error, ctx: Context, serial expected: UInt64, ticket: UUID, saving: Bool = false) {
        guard ownsIdentity(ctx) else { return }
        if let failure = error as? NativeFailure {
            switch failure {
            case .loginRequired, .rejected(401, _): ctx.authorityFailure(error); return
            default: break
            }
        }
        // Current 401 authority above precedes display serial, task cancellation and busy ticket.
        // Known resource denial must reach the parent even when its usability gate is already false.
        if context?.owner === ctx.owner, context?.identity == ctx.identity, context?.tenantID == ctx.tenantID,
           context?.sessionID == ctx.sessionID, serial == expected, busyOwner == ticket,
           let failure = error as? NativeFailure {
            switch failure {
            case .rejected(403, _), .rejected(404, _), .rejected(410, _): ctx.authorityFailure(error); return
            default: break
            }
        }
        guard ownsResult(ctx, serial: expected, ticket: ticket) else { return }
        if let failure = error as? NativeFailure {
            switch failure {
            case .rejected(403, _), .rejected(404, _), .rejected(410, _): ctx.authorityFailure(error); return
            case .rejected(409, let code):
                conflict = true; requiresReload = true
                status = code == "history_version_conflict" ? "History/content changed. Draft, loaded baseline and current page retained for copying. Reload explicitly before paging or Save." : "Conflict: server edit version changed. Draft and loaded baseline retained for copying. Reload explicitly before another Save."
                return
            default: break
            }
        }
        if saving {
            requiresReload = true
            status = "Save not confirmed. Draft and loaded baseline retained; copy them and Reload explicitly before another Save."
        } else { status = "Content request failed or exceeded bounded validation; no unvalidated content was published." }
    }
    func load(_ ctx: Context, reload: Bool = false) {
        guard reload || (history == nil && !requiresReload), ctx.isCurrent(), ctx.canUse(), !busy, (try? TranscriptContentValidation.identifier(segmentSelection)) != nil else { return }
        let segment = segmentSelection
        // Explicit Reload is the only operation that may replace a retained conflict baseline.
        resetDetail(); searchPage = nil
        let (requestSerial, ticket) = begin(ctx, status: reload ? "Reloading selected history; previous draft cleared explicitly." : "Loading selected history…")
        task = Task {
            defer { release(ctx, serial: requestSerial, ticket: ticket) }
            do {
                guard ownsResult(ctx, serial: requestSerial, ticket: ticket), segmentSelection == segment else { return }
                let value = try await ctx.owner.history(segment: segment)
                guard ownsResult(ctx, serial: requestSerial, ticket: ticket), segmentSelection == segment else { return }
                try value.validateScope(session: ctx.sessionID, segment: segment)
                history = value; baseline = value
                status = value.historyPage == nil ? "Legacy complete history loaded (bounded 200); paging unavailable." : "Pinned history loaded: current page of at most 20 per collection plus latest human baseline. Use page buttons explicitly."
            } catch { failure(error, ctx: ctx, serial: requestSerial, ticket: ticket) }
        }
    }
    enum HistoryCollection: Equatable { case machine, human }
    enum HistoryDirection: Equatable { case previous, next }
    var canPageHistory: Bool { history?.historyPage != nil && !busy && !requiresReload && !conflict }
    func pageHistory(_ ctx: Context, collection: HistoryCollection, direction: HistoryDirection) {
        guard ctx.isCurrent(), ctx.canUse(), canPageHistory, let loaded = history, let page = loaded.historyPage,
              loaded.segmentID == segmentSelection else { return }
        let cursor: String?
        switch (collection, direction) {
        case (.machine, .previous): cursor = page.machinePrevious
        case (.machine, .next): cursor = page.machineNext
        case (.human, .previous): cursor = page.humanPrevious
        case (.human, .next): cursor = page.humanNext
        }
        guard let cursor else { return }
        let machineAfter = collection == .machine ? cursor : page.machineAfter
        let humanAfter = collection == .human ? cursor : page.humanAfter
        guard let request = try? TranscriptHistoryPageRequest(version: page.version, machineAfter: machineAfter, humanAfter: humanAfter) else { return }
        let segment = segmentSelection
        let (requestSerial, ticket) = begin(ctx, status: "Loading one pinned history page; draft retained…")
        task = Task {
            defer { release(ctx, serial: requestSerial, ticket: ticket) }
            do {
                guard ownsResult(ctx, serial: requestSerial, ticket: ticket), segmentSelection == segment else { return }
                let value = try await ctx.owner.historyPage(segment: segment, baseline: loaded, machineAfter: machineAfter, humanAfter: humanAfter)
                guard ownsResult(ctx, serial: requestSerial, ticket: ticket), segmentSelection == segment else { return }
                try value.validateScope(session: ctx.sessionID, segment: segment)
                try value.validatePage(request, baseline: loaded)
                history = value; baseline = value // Replace both references atomically on this actor; never append or reset a draft.
                status = "Pinned page replaced (at most 20 per collection); same human baseline and draft preserved."
            } catch { failure(error, ctx: ctx, serial: requestSerial, ticket: ticket) }
        }
    }
    func search(_ ctx: Context, offset: Int = 0, pageQuery: String? = nil) {
        let requestedQuery = pageQuery ?? query
        guard ctx.isCurrent(), ctx.canUse(), !busy, (try? TranscriptContentValidation.query(requestedQuery)) != nil,
              (try? TranscriptContentValidation.integer(offset, minimum: 0, maximum: TranscriptContentValidation.maximumOffset)) != nil else { return }
        resetDetail(); searchPage = nil; segmentSelection = ""
        let (requestSerial, ticket) = begin(ctx, status: "Searching literal text…")
        task = Task {
            defer { release(ctx, serial: requestSerial, ticket: ticket) }
            do {
                guard ownsResult(ctx, serial: requestSerial, ticket: ticket) else { return }
                let value = try await ctx.owner.search(query: requestedQuery, offset: offset)
                guard ownsResult(ctx, serial: requestSerial, ticket: ticket) else { return }
                try value.validateScope(session: ctx.sessionID, query: requestedQuery, offset: offset)
                searchPage = value // Replace the page, never concatenate or claim a total result count.
                status = "Literal search page loaded; at most 50 rows. A full page may have more matches, not a proven remaining count."
            } catch { failure(error, ctx: ctx, serial: requestSerial, ticket: ticket) }
        }
    }
    func beginEdit() {
        guard !busy, !conflict, !requiresReload, let history, history.segmentID == segmentSelection else { return }
        baseline = history; draftSource = history.effectiveSource; draftTranslated = history.effectiveTranslation ?? ""; reason = ""
        editing = true; status = "Human draft only. Save sends changed fields against the loaded human edit version."
    }
    func save(_ ctx: Context) {
        guard ctx.isCurrent(), ctx.canUse(), !busy, patchValid, let baseline, baseline.segmentID == segmentSelection else { return }
        let segment = segmentSelection, source = draftSource, translated = draftTranslated, editReason = reason
        let (requestSerial, ticket) = begin(ctx, status: "Saving one compare-and-swap edit attempt…")
        task = Task {
            defer { release(ctx, serial: requestSerial, ticket: ticket) }
            do {
                guard ownsResult(ctx, serial: requestSerial, ticket: ticket), segmentSelection == segment else { return }
                let reply = try await ctx.owner.saveEdit(segment: segment, baseline: baseline, draftSource: source, draftTranslated: translated, reason: editReason)
                guard ownsResult(ctx, serial: requestSerial, ticket: ticket), segmentSelection == segment else { return }
                try reply.validateScope(session: ctx.sessionID, segment: segment, expected: baseline.editVersion)
                savedReply = reply; requiresReload = true
                status = "Server confirmed human edit version \(reply.editVersion). Loaded baseline and draft retained; Reload explicitly to load current history."
            } catch { failure(error, ctx: ctx, serial: requestSerial, ticket: ticket, saving: true) }
        }
    }
}
