import Foundation
import SwiftUI
import UIKit

// Parent UI authority deliberately excludes actor API-generation, local cancellation and usable hints.
// A current resource error may itself have invalidated the actor; it must still reach parent cleanup.
@MainActor struct TranscriptContentContext {
    let owner: NativeAPI
    let accountGeneration: UInt64
    let session: String
    let tenant: String
    let identityCurrent: @MainActor () -> Bool
    let canUse: @MainActor () -> Bool
    let canEdit: @MainActor () -> Bool
    let authorityFailure: @MainActor (Error) async -> Void
}

@MainActor final class TranscriptContentModel: ObservableObject {
    @Published private(set) var segmentSelection = ""
    @Published var query = ""
    @Published private(set) var history: TranscriptHistory?
    @Published private(set) var searchPage: TranscriptSearch?
    @Published private(set) var savedReply: TranscriptEditReply?
    @Published var draftSource = "", draftTranslation = "", reason = ""
    @Published private(set) var editing = false, busy = false, conflict = false, requiresReload = false
    @Published private(set) var notice = "Owner-only history and literal search · explicit load only. Machine records are read-only."
    private var context: TranscriptContentContext?
    private var loadToken: UUID?
    private var operationSerial: UInt64 = 0
    private var selectionSerial: UInt64 = 0
    private var busyOwner: UUID?
    private var actorTicket: UUID?
    private var task: Task<Void, Never>?
    private var invalidation: Task<Void, Never>?
    var canSave: Bool { editing && !busy && !requiresReload && history != nil && loadToken != nil && context?.canEdit() == true }
    var canPrevious: Bool { searchPage.map { $0.offset >= 50 && TranscriptContentValidation.sameText($0.query, query) } == true }
    var canNext: Bool { searchPage.map { $0.segments.count == 50 && $0.offset <= TranscriptContentValidation.maximumOffset - 50 && TranscriptContentValidation.sameText($0.query, query) } == true }
    private var canPageHistory: Bool { !busy && !requiresReload && loadToken != nil && history?.historyPage != nil && context?.canUse() == true }
    var canMachinePrevious: Bool { canPageHistory && history?.historyPage?.machinePrevious != nil }
    var canMachineNext: Bool { canPageHistory && history?.historyPage?.machineNext != nil }
    var canHumanPrevious: Bool { canPageHistory && history?.historyPage?.humanPrevious != nil }
    var canHumanNext: Bool { canPageHistory && history?.historyPage?.humanNext != nil }
    private func resetDetail() {
        history = nil; loadToken = nil; savedReply = nil; draftSource = ""; draftTranslation = ""; reason = ""
        editing = false; conflict = false; requiresReload = false
    }
    private func cancelRequest(invalidate: Bool = true) {
        operationSerial &+= 1; task?.cancel(); task = nil
        let old = context, oldTicket = actorTicket
        actorTicket = nil; busyOwner = nil; busy = false // UI owner is released BEFORE actor cancellation await.
        if invalidate, let old, let oldTicket {
            let prior = invalidation
            invalidation = Task {
                if let prior { await prior.value }
                await old.owner.invalidateContent(ticket: oldTicket) // Old ticket can never erase a newer actor operation.
            }
        }
    }
    func clearPrivate() {
        selectionSerial &+= 1
        cancelRequest(); resetDetail(); searchPage = nil; query = ""; segmentSelection = ""; context = nil
    }
    func cancel() {
        // Cancellation does not change the authority selection fence. A received current 401/403 still wins.
        cancelRequest(); resetDetail(); searchPage = nil; query = ""; segmentSelection = ""
        notice = "Content cancelled · private drafts released from memory. No save retry or background reload."
    }
    func selectSegment(_ segment: String) {
        selectionSerial &+= 1; cancelRequest(); resetDetail(); segmentSelection = segment
        notice = "Segment selected · explicitly Load history. Nothing was fetched."
    }
    private func ownsIdentity(_ ctx: TranscriptContentContext) -> Bool { ctx.identityCurrent() }
    private func ownsSelection(_ ctx: TranscriptContentContext, selection: UInt64) -> Bool {
        ownsIdentity(ctx) && selectionSerial == selection
    }
    private func ownsResult(_ ctx: TranscriptContentContext, serial: UInt64, selection: UInt64, ticket: UUID) -> Bool {
        ownsSelection(ctx, selection: selection) && context?.owner === ctx.owner &&
        context?.accountGeneration == ctx.accountGeneration && context?.session == ctx.session && context?.tenant == ctx.tenant &&
        operationSerial == serial && busyOwner == ticket && !Task.isCancelled && ctx.canUse()
    }
    private func release(_ ctx: TranscriptContentContext, serial: UInt64, ticket: UUID) {
        guard ownsIdentity(ctx), context?.owner === ctx.owner, operationSerial == serial, busyOwner == ticket else { return }
        busy = false; busyOwner = nil; task = nil
    }
    private func failure(_ error: Error, ctx: TranscriptContentContext, serial: UInt64, selection: UInt64, ticket: UUID, saving: Bool, paging: Bool = false) async {
        // Old account/API/tenant/SID FIRST. Same-identity 401 is authority even for a cancelled old operation.
        guard ownsIdentity(ctx) else { return }
        if let failure = error as? NativeAPI.APIError {
            switch failure {
            case .loginRequired, .rejected(401): clearPrivate(); await ctx.authorityFailure(error); return
            default: break
            }
        }
        // No canUse(), Task cancellation, or actor-generation check: self-invalidation must not swallow denial.
        guard ownsSelection(ctx, selection: selection) else { return }
        if let failure = error as? NativeAPI.APIError {
            switch failure {
            case .rejected(403), .rejected(404), .rejected(410): clearPrivate(); await ctx.authorityFailure(error); return
            default: break
            }
        }
        guard ownsResult(ctx, serial: serial, selection: selection, ticket: ticket) else { return }
        if paging, let failure = error as? TranscriptContentError {
            switch failure {
            case .historyVersionConflict:
                requiresReload = true; conflict = true
                notice = "History changed · current pages, baseline and draft retained for copying. Explicit Reload required before Save or navigation."
                return
            case .reloadRequired:
                requiresReload = true
                notice = "History binding unavailable · draft retained. Explicit Reload required; no automatic request."
                return
            default: break
            }
        }
        if saving {
            requiresReload = true // Preserve copyable draft + loaded baseline for every uncertain save.
            if let failure = error as? NativeAPI.APIError, case .rejected(409) = failure {
                conflict = true
                notice = "Conflict · draft and loaded CAS version retained. Explicit Reload (discard draft) is required; no retry."
            } else { notice = "Save not confirmed · draft and baseline retained. Explicit Reload required before another save."
            }
        } else { notice = "Content unavailable or invalid · bounded response rejected. Explicit load/search only." }
    }
    func load(_ ctx: TranscriptContentContext) {
        guard !busy, ctx.canUse(), !segmentSelection.isEmpty else { return }
        let segment = segmentSelection
        selectionSerial &+= 1; cancelRequest(); resetDetail()
        let selection = selectionSerial, serial = operationSerial, ticket = UUID(), pending = invalidation
        context = ctx; actorTicket = ticket; busyOwner = ticket; busy = true
        notice = "Checking fresh owner/read/expiry · loading bounded machine and human history."
        task = Task {
            defer { release(ctx, serial: serial, ticket: ticket) }
            if let pending { await pending.value }
            guard ownsResult(ctx, serial: serial, selection: selection, ticket: ticket), segmentSelection == segment else { return }
            do {
                let value = try await ctx.owner.loadTranscriptHistory(session: ctx.session, tenant: ctx.tenant, segment: segment, ticket: ticket)
                guard ownsResult(ctx, serial: serial, selection: selection, ticket: ticket), segmentSelection == segment else { return }
                try value.history.validateScope(session: ctx.session, segment: segment)
                history = value.history; loadToken = value.token
                draftSource = value.history.effectiveSource; draftTranslation = value.history.effectiveTranslation
                notice = "Loaded read-only machine history and separate human history. Edit human copy uses this loaded CAS version."
            } catch { await failure(error, ctx: ctx, serial: serial, selection: selection, ticket: ticket, saving: false) }
        }
    }
    func pageHistory(_ ctx: TranscriptContentContext, machine: Bool, next: Bool) {
        guard canPageHistory, ctx.identityCurrent(), ctx.canUse(), let baseline = history, let current = baseline.historyPage, let boundToken = loadToken,
              context?.owner === ctx.owner, context?.accountGeneration == ctx.accountGeneration,
              context?.session == ctx.session, context?.tenant == ctx.tenant else { return }
        let after = machine ? (next ? current.machineNext : current.machinePrevious) : (next ? current.humanNext : current.humanPrevious)
        guard let after else { return }
        let page: TranscriptHistoryPageRequest
        do { page = try TranscriptHistoryPageRequest(machineAfter: machine ? after : current.machineAfter, humanAfter: machine ? current.humanAfter : after, version: current.version) }
        catch { notice = "Invalid history navigation · no request dispatched."; return }
        let segment = segmentSelection
        cancelRequest(invalidate: false)
        let selection = selectionSerial, serial = operationSerial, ticket = UUID(), pending = invalidation
        actorTicket = ticket; busyOwner = ticket; busy = true
        notice = "Loading one pinned history page · human draft and effective CAS baseline preserved."
        task = Task {
            defer { release(ctx, serial: serial, ticket: ticket) }
            if let pending { await pending.value }
            guard ownsResult(ctx, serial: serial, selection: selection, ticket: ticket), segmentSelection == segment, loadToken == boundToken else { return }
            do {
                let value = try await ctx.owner.loadTranscriptHistoryPage(session: ctx.session, tenant: ctx.tenant, segment: segment, loadToken: boundToken, page: page, ticket: ticket)
                guard ownsResult(ctx, serial: serial, selection: selection, ticket: ticket), segmentSelection == segment, loadToken == boundToken else { return }
                try value.history.validateScope(session: ctx.session, segment: segment)
                try value.history.validatePage(request: page, baseline: baseline)
                history = value.history; loadToken = value.token
                notice = "History page replaced · draft unchanged · Save uses the newly bound opaque baseline token."
            } catch { await failure(error, ctx: ctx, serial: serial, selection: selection, ticket: ticket, saving: false, paging: true) }
        }
    }
    func search(_ ctx: TranscriptContentContext, query requested: String, offset: Int) {
        guard !busy, ctx.canUse() else { return }
        do {
            try TranscriptContentValidation.query(requested)
            guard (0...TranscriptContentValidation.maximumOffset).contains(offset) else { throw TranscriptContentError.payload }
        } catch { notice = "Literal query requires 1–500 Unicode code points and a non-whitespace character."; return }
        selectionSerial &+= 1; cancelRequest(); resetDetail(); segmentSelection = ""; searchPage = nil
        let selection = selectionSerial, serial = operationSerial, ticket = UUID(), pending = invalidation
        context = ctx; actorTicket = ticket; busyOwner = ticket; busy = true
        notice = "Literal search · %, _, !, + and Unicode are preserved · one page of 50, not full pagination."
        task = Task {
            defer { release(ctx, serial: serial, ticket: ticket) }
            if let pending { await pending.value }
            guard ownsResult(ctx, serial: serial, selection: selection, ticket: ticket) else { return }
            do {
                let value = try await ctx.owner.searchTranscript(session: ctx.session, tenant: ctx.tenant, query: requested, offset: offset, ticket: ticket)
                guard ownsResult(ctx, serial: serial, selection: selection, ticket: ticket) else { return }
                try value.validateScope(session: ctx.session, query: requested, offset: offset)
                searchPage = value // Replace, never concatenate a prior page or overwrite a newer history selection.
                notice = "Literal page returned. Choose a result, then explicitly Load history."
            } catch { await failure(error, ctx: ctx, serial: serial, selection: selection, ticket: ticket, saving: false) }
        }
    }
    func beginEdit() {
        guard !busy, !requiresReload, history != nil, context?.canEdit() == true else { return }
        editing = true; notice = "Human copy only · unchanged fields are omitted; reason alone cannot save. Draft stays in memory."
    }
    func save() {
        guard canSave, let ctx = context, let history, let loadToken else { return }
        let source = draftSource, translation = draftTranslation, explanation = reason, segment = segmentSelection
        do {
            let patch = try history.patch(source: source, translation: translation, reason: explanation)
            let encoder = JSONEncoder(); encoder.outputFormatting = [.sortedKeys]
            guard try encoder.encode(patch).count <= 65_536 else { throw TranscriptContentError.payload }
        } catch { notice = "Invalid human edit · change text, use meaningful bounded Unicode, and keep encoded JSON within 64 KiB. Draft retained; no POST."; return }
        cancelRequest(invalidate: false) // Preserve opaque actor baseline; not a new history load.
        let selection = selectionSerial, serial = operationSerial, ticket = UUID(), pending = invalidation
        actorTicket = ticket; busyOwner = ticket; busy = true
        notice = "Fresh owner authorization, then one changed-only CAS POST · no optimistic success."
        task = Task {
            defer { release(ctx, serial: serial, ticket: ticket) }
            if let pending { await pending.value }
            guard ownsResult(ctx, serial: serial, selection: selection, ticket: ticket), ctx.canEdit() else { return }
            do {
                let reply = try await ctx.owner.saveTranscriptEdit(session: ctx.session, tenant: ctx.tenant, segment: segment, loadToken: loadToken,
                                                                  source: source, translation: translation, reason: explanation, ticket: ticket)
                guard ownsResult(ctx, serial: serial, selection: selection, ticket: ticket) else { return }
                try reply.validateScope(session: ctx.session, segment: segment, expected: history.editVersion)
                savedReply = reply; requiresReload = true
                notice = "Verified server 201 human version \(reply.editVersion). Draft and original baseline retained; explicit Reload before another save."
            } catch { await failure(error, ctx: ctx, serial: serial, selection: selection, ticket: ticket, saving: true) }
        }
    }
}

// Plain UIKit text storage only: no attributed HTML, link navigation, persistence or clipboard API.
@MainActor private struct TranscriptContentText: UIViewRepresentable {
    @Binding var text: String
    let readOnly: Bool
    func makeUIView(context: Context) -> UITextView {
        let view = UITextView(); view.delegate = context.coordinator
        view.isSelectable = true; view.allowsEditingTextAttributes = false; view.dataDetectorTypes = []
        view.autocorrectionType = .no; view.autocapitalizationType = .none
        view.smartQuotesType = .no; view.smartDashesType = .no; view.smartInsertDeleteType = .no
        view.font = .preferredFont(forTextStyle: .body); view.adjustsFontForContentSizeCategory = true
        view.backgroundColor = .secondarySystemBackground
        return view
    }
    func updateUIView(_ view: UITextView, context: Context) {
        context.coordinator.parent = self; view.isEditable = !readOnly
        if !TranscriptContentValidation.sameText(view.text ?? "", text) { view.text = text }
    }
    func makeCoordinator() -> Coordinator { Coordinator(self) }
    final class Coordinator: NSObject, UITextViewDelegate {
        var parent: TranscriptContentText
        init(_ parent: TranscriptContentText) { self.parent = parent }
        func textViewDidChange(_ textView: UITextView) { if !parent.readOnly { parent.text = textView.text ?? "" } }
    }
}

@MainActor struct TranscriptContentSection: View {
    @ObservedObject var model: TranscriptContentModel
    let enabled: Bool
    let canEdit: Bool
    let segmentIDs: [String]
    let load: () -> Void
    let pageHistory: (Bool, Bool) -> Void
    let search: (String, Int) -> Void
    private var choices: [String] {
        var seen = Set<String>(); return (segmentIDs + (model.searchPage?.segments.map { $0.id } ?? [])).filter { seen.insert($0).inserted }
    }
    var body: some View {
        Section("Owner transcript · history / human review / literal search") {
            Text("Same interface for owner history and human review. Shared viewer rights do not grant content access. Completed, unexpired owner sessions need no capture/control/provider readiness.").font(.footnote)
            Text("Literal search query").font(.caption)
            TextField("1–500 Unicode code points · literal", text: $model.query).textInputAutocapitalization(.never).autocorrectionDisabled().disabled(!enabled || model.busy)
            Button("Search literal · 50") { search(model.query, 0) }.frame(minHeight: 44).disabled(!enabled || model.busy)
            HStack {
                Button("Previous 50") { if let page = model.searchPage { search(page.query, page.offset - 50) } }.frame(minHeight: 44).disabled(!enabled || model.busy || !model.canPrevious)
                Button("Next 50") { if let page = model.searchPage { search(page.query, page.offset + 50) } }.frame(minHeight: 44).disabled(!enabled || model.busy || !model.canNext)
            }
            if let page = model.searchPage {
                Text("Literal page offset \(page.offset) · \(page.segments.count) rows · no total/full-pagination claim").font(.caption)
                ForEach(page.segments) { row in
                    VStack(alignment: .leading) {
                        Button("Select result · " + row.id) { model.selectSegment(row.id) }.frame(minHeight: 44).disabled(!enabled || model.busy)
                        Text("Machine source · read-only").font(.caption); TranscriptContentText(text: .constant(row.machine.sourceText), readOnly: true).frame(minHeight: 80)
                        Text("Effective origin · " + (row.humanEdit == nil ? "machine" : "human override") + " · human CAS version \(row.editVersion)").font(.caption)
                        TranscriptContentText(text: .constant(row.effectiveSource + "\n" + (row.effectiveTranslation ?? "")), readOnly: true).frame(minHeight: 80)
                    }
                }
            }
            Picker("Segment · durable machine finals only", selection: Binding(get: { model.segmentSelection }, set: { model.selectSegment($0) })) {
                Text("Choose segment").tag("")
                ForEach(choices, id: \.self) { Text($0).tag($0) }
            }.disabled(!enabled || model.busy)
            Button("Load history") { load() }.frame(minHeight: 44).disabled(!enabled || model.busy || model.segmentSelection.isEmpty || model.history != nil)
            Button("Reload (discard draft)") { load() }.frame(minHeight: 44).disabled(!enabled || model.busy || model.segmentSelection.isEmpty)
            if let history = model.history {
                Text("Machine source · immutable · revision \(history.machine.revision)").font(.caption)
                TranscriptContentText(text: .constant(history.machine.sourceText), readOnly: true).frame(minHeight: 120)
                Text("Machine translation · immutable").font(.caption)
                TranscriptContentText(text: .constant(history.machine.translatedText ?? ""), readOnly: true).frame(minHeight: 120)
                Text(history.historyPage == nil ? "Machine history · read-only · legacy complete response, maximum 200 rows" : "Machine history · read-only · current page, maximum 20 rows").font(.caption)
                if history.historyPage != nil {
                    HStack {
                        Button("Previous machine history") { pageHistory(true, false) }.frame(minHeight: 44).disabled(!enabled || !model.canMachinePrevious)
                        Button("Next machine history") { pageHistory(true, true) }.frame(minHeight: 44).disabled(!enabled || !model.canMachineNext)
                    }
                }
                ForEach(history.history) { row in
                    Text("Machine DB row \(row.databaseID) · \(row.operation) · revision \(row.machine.revision)").font(.caption)
                    TranscriptContentText(text: .constant(row.machine.sourceText + "\n" + (row.machine.translatedText ?? "")), readOnly: true).frame(minHeight: 90)
                }
                Text("Human origin history · loaded CAS human version \(history.editVersion)").font(.caption)
                if history.historyPage != nil {
                    Text("Current human page only · editor baseline uses the latest override, not this page's last row.").font(.caption)
                    HStack {
                        Button("Previous human history") { pageHistory(false, false) }.frame(minHeight: 44).disabled(!enabled || !model.canHumanPrevious)
                        Button("Next human history") { pageHistory(false, true) }.frame(minHeight: 44).disabled(!enabled || !model.canHumanNext)
                    }
                }
                ForEach(history.humanEdits) { row in
                    Text("Human override · CAS version \(row.editVersion) · machine revision \(row.machineRevision)").font(.caption)
                    TranscriptContentText(text: .constant((row.sourceText ?? "[machine source fallback]") + "\n" + (row.translatedText ?? "[machine translation fallback]") + "\n" + (row.reason ?? "")), readOnly: true).frame(minHeight: 90)
                }
                Button("Edit human copy") { model.beginEdit() }.frame(minHeight: 44).disabled(!enabled || !canEdit || model.busy || model.requiresReload)
                Text("Human source draft").font(.caption)
                TranscriptContentText(text: $model.draftSource, readOnly: !enabled || !canEdit || !model.editing || model.busy).frame(minHeight: 140)
                Text("Human translation draft").font(.caption)
                TranscriptContentText(text: $model.draftTranslation, readOnly: !enabled || !canEdit || !model.editing || model.busy).frame(minHeight: 140)
                Text("Human edit reason · optional, meaningful if supplied").font(.caption)
                TranscriptContentText(text: $model.reason, readOnly: !enabled || !canEdit || !model.editing || model.busy).frame(minHeight: 90)
                Button("Save human edit") { model.save() }.frame(minHeight: 44).disabled(!enabled || !canEdit || !model.canSave)
                if let reply = model.savedReply { Text("Server-confirmed human version \(reply.editVersion) · machine text unchanged").font(.caption) }
            }
            if model.busy { ProgressView("Content request in progress") }
            if model.requiresReload { Text("Save and history navigation blocked · copy your draft with text selection before explicit Reload discards it.").font(.footnote) }
            Text(model.notice).accessibilityLabel("Content status: " + model.notice)
            Button("Cancel content") { model.cancel() }.frame(minHeight: 44).disabled(!enabled && !model.busy)
        }
    }
}
