import SwiftUI
import AppKit

@MainActor final class CaptionAppDelegate: NSObject, NSApplicationDelegate {
    var stopSources: (() -> Void)?
    var clearManagement: (() -> Void)?
    func applicationDidResignActive(_ notification: Notification) { clearManagement?() }
    func applicationWillTerminate(_ notification: Notification) { stopSources?() }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

@main @MainActor struct CantoneseNativeApp: App {
    @NSApplicationDelegateAdaptor(CaptionAppDelegate.self) private var delegate
    @StateObject private var model = WorkspaceModel()
    var body: some Scene {
        Window("粤语字幕 · Native macOS", id: "workspace") {
            NativeWorkspace(model: model)
                .onAppear {
                    delegate.stopSources = { [weak model] in model?.close() }
                    delegate.clearManagement = { [weak model] in model?.backgrounded() }
                }
                .onDisappear { model.close() }
        }.defaultSize(width: 920, height: 840)
    }
}

@MainActor struct NativeWorkspace: View {
    @ObservedObject var model: WorkspaceModel
    @FocusState private var loginField: LoginField?
    private enum LoginField: Hashable { case origin, email, password }
    private func saveExportCopy() {
        // Constructed only on explicit Save copy click. Never opened by login, polling or export.
        let panel = NSSavePanel()
        panel.canCreateDirectories = false; panel.isExtensionHidden = false
        panel.allowsOtherFileTypes = false
        model.saveExportCopy(choose: { metadata in
            panel.nameFieldStringValue = metadata.safeBasename
            panel.allowedFileTypes = [metadata.format.rawValue]
            return await withCheckedContinuation { continuation in
                panel.begin { response in continuation.resume(returning: response == .OK ? panel.url : nil) }
            }
        }, cancelPanel: { panel.cancel(nil) })
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                Text("粤语字幕").font(.largeTitle.bold())
                Text("Native macOS · source pilot").foregroundStyle(.secondary)
                Spacer()
                Text(model.capturing ? "CAPTURING" : model.draining ? "DRAINING" : "SOURCES OFF").font(.headline)
            }
            Text("No device opens until Start. macOS13+ system audio; independent microphone track. This source has not been compiled or device-verified on this host.")
            Divider()
            Form {
                Section("1 · Sign in (memory only)") {
                    TextField("API origin", text: $model.origin).focused($loginField, equals: .origin).disabled(model.active || model.logins.busy || model.gate.busy)
                    TextField("Email", text: $model.email).focused($loginField, equals: .email).disabled(model.active || model.logins.busy || model.gate.busy)
                    SecureField("Password", text: $model.password).focused($loginField, equals: .password).disabled(model.active || model.gate.busy)
                        .onSubmit { if !model.email.isEmpty && !model.password.isEmpty { model.login() } }
                    HStack(spacing: 12) {
                        Button("Login") { loginField = nil; model.login() }.disabled(model.email.isEmpty || model.password.isEmpty || model.busy || model.logins.busy || model.gate.busy || model.active)
                        Button("Logout") { model.logout() }.disabled(!model.signedIn)
                        Text(model.signedIn ? "Signed in · bearer not persisted" : "No active bearer")
                    }
                }
                Section("2 · Workspace and sessions") {
                    Button("Refresh workspaces") { model.refreshWorkspaces() }.disabled(!model.signedIn || model.busy)
                    Picker("Workspace", selection: $model.workspaceSelectionID) {
                        Text("Choose workspace").tag("")
                        ForEach(model.workspaceRows) { row in Text("\(row.name) · \(row.role)").tag(row.id) }
                    }.disabled(model.busy)
                    Button("Select workspace") { model.selectWorkspace(id: model.workspaceSelectionID) }.disabled(!model.signedIn || model.busy || model.workspaceSelectionID.isEmpty)
                    Text(model.workspaceKnown ? "Server active workspace confirmed · sources remain off until Start" : "Workspace scope uncertain · explicitly refresh workspaces before session actions")
                    Button("Refresh sessions") { model.refreshSessions() }.disabled(!model.workspaceKnown || model.busy)
                    Picker("Session", selection: $model.sessionSelectionID) {
                        Text("Choose session").tag("")
                        ForEach(model.sessionRows) { row in Text("\(row.title) · \(row.state) · v\(row.version)").tag(row.id) }
                    }.disabled(!model.workspaceKnown || model.busy)
                    Button("Select session") { model.selectSession(id: model.sessionSelectionID) }.disabled(!model.workspaceKnown || model.busy || model.sessionSelectionID.isEmpty)
                    TextField("Session title", text: $model.title).disabled(model.active)
                    HStack(spacing: 12) {
                        Button("Create session") { model.createSession() }.disabled(!model.canCreateSession)
                        Button("Refresh snapshot") { model.refresh() }.disabled(model.snapshot == nil || model.busy)
                        Button("Complete session") { model.completeSession() }.disabled(!model.canCompleteSession)
                    }
                    if let snapshot = model.snapshot {
                        Text("\(snapshot.id) · \(snapshot.state) · version \(snapshot.version)").textSelection(.enabled)
                        Text(snapshot.capabilities.ready ? "Server reports provider ready/configured · quality and latency unverified" : "Provider not_ready · capture/upload will be rejected; no demo captions")
                    }
                }.disabled(model.logins.busy || model.gate.busy)
                Section("Transcript export · explicit only") {
                    HStack {
                        Picker("Format", selection: $model.exportFormat) {
                            ForEach(TranscriptExportFormat.allCases) { format in Text(format.rawValue.uppercased()).tag(format) }
                        }
                        Picker("Edition", selection: $model.exportEdition) {
                            ForEach(TranscriptExportEdition.allCases) { edition in Text(edition.rawValue).tag(edition) }
                        }
                    }.disabled(model.busy || model.active || model.capture.releasePending)
                    HStack {
                        Button("Export") { model.exportTranscript() }.disabled(!model.canExport)
                        Button("Save copy") { saveExportCopy() }.disabled(!model.canSaveExportCopy)
                        Button("Cancel export") { model.cancelExport() }.disabled(!model.exporting && model.exportMetadata == nil)
                    }
                    Text(model.exportStatus)
                    if let receipt = model.exportMetadata {
                        Text("Version: " + receipt.serverVersion).textSelection(.enabled)
                        Text("Size: \(receipt.byteCount) bytes · local SHA-256: " + receipt.localSHA256).textSelection(.enabled)
                    }
                    Text("8 MiB maximum · no overwrite · no body preview · save only to a new local file")
                }
                NativeCaptureGate(workspace: model, gate: model.gate)
                NativeLoginInventory(workspace: model, inventory: model.logins)
                NativeSessionManagement(workspace: model, management: model.management)
                NativeTranscriptContent(workspace: model, content: model.content, capture: model.capture)
                Section("3 · Explicit source selection") {
                    Toggle("Microphone · separate mic track", isOn: $model.selectMicrophone)
                    Toggle("System audio · separate system track (Screen Recording permission)", isOn: $model.selectSystem)
                    if #available(macOS 15.0, *) {
                        Toggle("Use SCK15 microphone output instead of independent AVAudioEngine", isOn: $model.preferSCKMicrophone).disabled(!model.selectMicrophone)
                    } else {
                        Text("macOS13/14 microphone uses independent AVAudioEngine alongside SCK system capture.")
                    }
                    Text("The default sound device and system playback are not disabled or changed. Sources are never mixed. No video frames are registered or uploaded.")
                    Text("Output format · " + AudioOutputProfile.requestedID)
                    Text(AudioOutputProfile.processingSummary)
                }.disabled(model.active || model.busy || model.logins.busy || model.gate.busy)
            }.formStyle(.grouped).frame(minHeight: 390)
            HStack(spacing: 12) {
                Button("Start selected sources") { model.start() }.buttonStyle(.borderedProminent).disabled(!model.canStart)
                Button(model.starting ? "Cancel start" : "Stop sources & drain tail") { model.stop() }.disabled((!model.active && !model.gate.busy) || model.draining).keyboardShortcut(.cancelAction)
                if model.busy || model.starting || model.draining { ProgressView().controlSize(.small) }
            }
            Text(model.apiStatus).textSelection(.enabled)
            NativeSourceStatus(capture: model.capture, streamStates: model.streamStates)
            DisclosureGroup("Warnings & delivery limits (\(model.warnings.count))") {
                VStack(alignment: .leading, spacing: 8) {
                    ForEach(Array(model.warnings.enumerated()), id: \.offset) { _, warning in Text(warning).textSelection(.enabled) }
                    Text("Per-track queue: 12s including pending + unacknowledged; audio frames: 20ms/320 samples. ACK means volatile receipt, not ASR complete. Network/credit timeout stops sources and explains possible missing audio.")
                    Text("Five-minute stream authorization: renewal is requested every 240s. Renewal failure stops sources and attempts bounded tail drain; no indefinite-session or reconnection guarantee. Use Stop before closing.")
                }.padding(.top, 8)
            }
            Divider()
            Text("Authenticated caption snapshot").font(.headline)
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 12) {
                    if model.captionRows.isEmpty { Text("No server captions yet. No placeholder or fixture text is displayed.").foregroundStyle(.secondary) }
                    ForEach(model.captionRows) { row in
                        VStack(alignment: .leading, spacing: 4) {
                            Text("\(row.sourceType) · \(row.startMS)–\(row.endMS)ms · revision \(row.revision)").font(.caption).foregroundStyle(.secondary)
                            Text(row.sourceText).font(.body)
                            if row.temporary { Text("Temporary · untranslated · may be replaced").font(.caption).foregroundStyle(.secondary) }
                            else if let translated = row.translatedText, !translated.isEmpty { Text(translated).font(.body.weight(.medium)) }
                            else { Text("Translation: \(row.translationState ?? "pending")").foregroundStyle(.secondary) }
                        }.textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
                    }
                    ForEach(model.captionDraftRows) { draft in
                        VStack(alignment: .leading, spacing: 4) {
                            Text("机器快译 · 草稿 · 可修订").font(.caption.weight(.semibold))
                            Text(draft.sourceBasis == "observed-prefix" ? "观察前缀候选" : "最大等待候选").font(.caption).foregroundStyle(.secondary)
                            Text("\(draft.trackID) · \(draft.startMS)–\(draft.endMS)ms · source revision \(draft.sourceRevision)").font(.caption).foregroundStyle(.secondary)
                            Text(draft.translatedText).font(.body)
                            Text("仅为启发式候选，非稳定含义或质量保证；数字、否定与后续定稿可能改变。").font(.caption).foregroundStyle(.secondary)
                        }.textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
                    }
                }.frame(maxWidth: .infinity, alignment: .leading)
            }.frame(minHeight: 130)
        }.padding(24).frame(minWidth: 760, minHeight: 760)
    }
}

@MainActor private struct NativeCaptureGate: View {
    @ObservedObject var workspace: WorkspaceModel
    @ObservedObject var gate: CaptureGateModel
    var body: some View {
        Section("New-track admission · Stop first") {
            Text("Read + control required, including a session controller. Stop all collectors and wait for every track to end. This is NOT live pause, handoff or resuming an old stream.")
            HStack {
                Button("Load / Reload gate") { workspace.loadCaptureGate() }.disabled(gate.busy || !workspace.canUseCaptureGate())
                Button("Cancel & clear gate") { workspace.clearCaptureGate() }
                if gate.busy { ProgressView().controlSize(.small) }
            }
            if let value = gate.effectiveDocument {
                Text("Session: " + value.sessionID + " · new_tracks_only").textSelection(.enabled)
                Text("Gate version: \(value.version) · Paused: \(value.paused ? "true" : "false")").textSelection(.enabled)
                Text("Requires explicit Start: true · Applies after all tracks ended: true").textSelection(.enabled)
                if let loaded = gate.document, gate.receipt != nil {
                    Text("Consumed loaded version: \(loaded.version) · Load required before another Save").textSelection(.enabled)
                }
            }
            Picker("Admission action", selection: $gate.targetPaused) {
                Text("Pause NEW tracks").tag(true)
                Text("Resume admission only").tag(false)
            }.disabled(gate.busy || gate.requiresReload || gate.document == nil || !workspace.canUseCaptureGate(saving: true))
            Toggle("I confirm this action after stopping all tracks; Resume does not start a source", isOn: $gate.confirmed)
                .disabled(gate.busy || gate.requiresReload || gate.document == nil || !workspace.canUseCaptureGate(saving: true))
            Button("Save gate once") { workspace.saveCaptureGate() }.disabled(!gate.canSave || !workspace.canUseCaptureGate(saving: true))
            Text(gate.status).textSelection(.enabled)
            Text("Completed policy is read-only. Conflict, uncertainty and success all require explicit Load before another Save. No automatic gate refresh or retry. Resume grants no capture permission; refresh the session, then explicitly Start a NEW track.")
        }
    }
}

@MainActor private struct NativeLoginInventory: View {
    @ObservedObject var workspace: WorkspaceModel
    @ObservedObject var inventory: LoginInventoryModel
    private var blocked: Bool { !workspace.canLoadLogins || inventory.busy }
    private func timestamp(_ value: Double) -> String { Date(timeIntervalSince1970: value).formatted(date: .abbreviated, time: .shortened) }
    var body: some View {
        Section("Account login credentials · explicit only") {
            Text("These are cookie/bearer login credentials, not attested physical devices. No hardware identity, IP or location is shown. Account access does not require a selected workspace or session.")
            HStack {
                Button("Load / Refresh logins") { workspace.loadLogins() }.disabled(blocked)
                Button("Next page") { workspace.loadLogins(next: true) }.disabled(blocked || inventory.nextAfter == nil || inventory.requiresRefresh)
                Button("Cancel & clear logins") { workspace.clearLoginInventory() }
            }
            Text(inventory.status).textSelection(.enabled)
            if inventory.busy { ProgressView().controlSize(.small) }
            Text("One page replaces the previous page (maximum 50). Page contents may change; Refresh is explicit. No automatic load or retry.")
            Picker("Loaded login credential", selection: $inventory.selectedLoginID) {
                Text("Choose a loaded login explicitly").tag("")
                ForEach(inventory.rows) { row in Text(row.loginID + " · " + row.kind.rawValue + (row.isCurrent ? " · current login" : "")).tag(row.loginID) }
            }.disabled(blocked || inventory.requiresRefresh)
            ForEach(inventory.rows) { row in
                VStack(alignment: .leading, spacing: 3) {
                    Text(row.loginID + " · " + row.kind.rawValue + (row.isCurrent ? " · CURRENT" : ""))
                    Text("Created: " + (row.createdAt.map(timestamp) ?? "unknown (legacy credential)") + " · Expires: " + timestamp(row.expiresAt))
                }.font(.caption).textSelection(.enabled)
            }
            if let row = inventory.selectedRow {
                Text("Revoke target: " + row.loginID + (row.isCurrent ? " · CURRENT login: this account will be signed out" : " · another login: this account stays signed in"))
                Toggle("I confirm this exact login ID and current-login flag", isOn: $inventory.confirmed).disabled(blocked || inventory.requiresRefresh)
            }
            Text("Current password · required to verify only this selected credential")
            LoginInventorySecureInput(inventory: inventory, enabled: !blocked && inventory.canRevoke) { literal in
                workspace.revokeLogin(currentPassword: literal)
            }.frame(height: 28)
            Button("Revoke selected login once", role: .destructive) { inventory.submitSecureInput?() }.disabled(blocked || !inventory.canRevoke)
            Text("Password is cleared on submit, selection change, Cancel, background, Start/Stop and account change. No password is retained for retry. Only the chosen credential and tracks it issued are revoked; password and other logins are unchanged.")
        }
    }
}

// AppKit secure input has no SwiftUI/model password binding and no typing autosave.
// Both Return and the explicit destructive button use the same synchronous clear-first submit.
@MainActor private struct LoginInventorySecureInput: NSViewRepresentable {
    let inventory: LoginInventoryModel
    let enabled: Bool
    let onSubmit: (String) -> Void
    func makeCoordinator() -> Coordinator { Coordinator(inventory: inventory, enabled: enabled, onSubmit: onSubmit) }
    func makeNSView(context: Context) -> NSSecureTextField {
        let field = NSSecureTextField()
        field.setAccessibilityLabel("Current password for selected login credential")
        field.placeholderString = "Current password"; field.contentType = .password; field.isEnabled = enabled
        field.target = context.coordinator; field.action = #selector(Coordinator.submit(_:))
        context.coordinator.attach(field)
        return field
    }
    func updateNSView(_ field: NSSecureTextField, context: Context) {
        field.isEnabled = enabled; context.coordinator.enabled = enabled; context.coordinator.onSubmit = onSubmit
        if !enabled { context.coordinator.clear() }
    }
    static func dismantleNSView(_ field: NSSecureTextField, coordinator: Coordinator) { coordinator.clear() }
    @MainActor final class Coordinator: NSObject {
        weak var inventory: LoginInventoryModel?
        weak var field: NSSecureTextField?
        var enabled: Bool
        var onSubmit: (String) -> Void
        init(inventory: LoginInventoryModel, enabled: Bool, onSubmit: @escaping (String) -> Void) {
            self.inventory = inventory; self.enabled = enabled; self.onSubmit = onSubmit
        }
        func attach(_ field: NSSecureTextField) {
            self.field = field
            inventory?.clearSecureInput = { [weak self] in self?.clear() }
            inventory?.submitSecureInput = { [weak self] in self?.submit(nil) }
        }
        func clear() { field?.currentEditor()?.string = ""; field?.stringValue = "" }
        @objc func submit(_ sender: Any?) {
            guard let field else { return }
            let literal = field.currentEditor()?.string ?? field.stringValue
            clear() // Clear native field/editor BEFORE invoking model/Task/await, even for invalid input.
            guard enabled else { return }
            onSubmit(literal)
        }
    }
}

@MainActor private struct NativeSessionManagement: View {
    @ObservedObject var workspace: WorkspaceModel
    @ObservedObject var management: SessionManagementModel
    private func blocked(_ card: SessionManagementCard) -> Bool { !workspace.canManage(card) || management.busy }
    private func draftLocked(_ card: SessionManagementCard) -> Bool { blocked(card) || management.requiresReload.contains(card) || !management.loaded(card) }
    private func loadButtons(_ card: SessionManagementCard, title: String) -> some View {
        HStack {
            Button("Load " + title) { workspace.loadManagement(card) }
                .disabled(blocked(card) || management.loaded(card) || management.requiresReload.contains(card))
            Button("Reload " + title + " (discard draft)") { workspace.loadManagement(card, reload: true) }.disabled(blocked(card))
        }
    }
    var body: some View {
        Section("Session owner management · explicit only") {
            Text("Owner and read permission are required; workspace member/admin status is insufficient. Saves require sources off, a fresh idle session and all known tracks ended. This client is stricter than the server’s live role rules.")
            Button("Cancel management & clear drafts") { workspace.cancelManagement() }
            Text(management.status).textSelection(.enabled)
            if management.busy { ProgressView().controlSize(.small) }
            DisclosureGroup("Session roles · viewer / collector / controller") {
                loadButtons(.roles, title: "roles")
                HStack {
                    Button("Previous roles") { management.page(.previous) }.frame(minHeight: 44)
                        .disabled(blocked(.roles) || !management.canPage(.previous))
                    Button("Next roles") { management.page(.next) }.frame(minHeight: 44)
                        .disabled(blocked(.roles) || !management.canPage(.next))
                }
                Text("One grant per user + role; one current role page of at most 20, not a member directory. Owner is implicit and cannot be edited here. Off-page user + role uses CAS version 0; locate and load the intended page before Save.")
                if let document = management.roles {
                    Text("Current role page: \(document.roles.count) / 20 rows. Navigation preserves typed fields and requires a usable current page.")
                    ForEach(document.roles) { row in
                        HStack {
                            Text("User \(row.userID) · \(row.role.rawValue) · \(row.revoked ? "revoked" : "granted") · CAS v\(row.version)").textSelection(.enabled)
                            Button("Choose grant") { management.chooseRole(row) }.disabled(draftLocked(.roles))
                        }
                    }
                    Button("New user + role · expected version 0") { management.newRole() }.disabled(draftLocked(.roles))
                    Text("User ID draft · safe ASCII 1–128 characters")
                    PlainTextEditor(text: $management.roleUserID, readOnly: draftLocked(.roles) || management.existingRole).frame(height: 45).accessibilityLabel("Copyable session role user ID draft")
                    Picker("Grant capability (explicit owner decision)", selection: $management.role) {
                        ForEach(SessionGrantRole.allCases) { role in Text(role.rawValue).tag(role) }
                    }.disabled(draftLocked(.roles) || management.existingRole)
                    Toggle("Revoke this capability (off = grant)", isOn: $management.revoked).disabled(draftLocked(.roles))
                    Toggle("I confirm this user, capability, and grant/revoke scope", isOn: $management.roleConfirmed).disabled(draftLocked(.roles))
                    Text("Loaded CAS version: " + (management.roleExpected.map { String($0) } ?? "choose an existing row or a new user + role"))
                    Button("Save role once") { workspace.saveManagement(.roles) }.disabled(!workspace.canManage(.roles, saving: true) || !management.canSaveRole)
                    if let receipt = management.roleReceipt {
                        Text("Confirmed server row: \(receipt.userID) · \(receipt.role.rawValue) · \(receipt.revoked ? "revoked" : "granted") · v\(receipt.version). Reload required before another save.").textSelection(.enabled)
                    }
                }
            }
            DisclosureGroup("Session glossary · inherit or override") {
                loadButtons(.glossary, title: "glossary")
                if let loaded = management.glossary {
                    Text("Loaded session glossary CAS version \(loaded.version)").textSelection(.enabled)
                    Picker("Session terms mode", selection: $management.glossaryMode) {
                        Text("Inherit workspace terms (null)").tag(SessionGlossaryMode.inherit)
                        Text("Override (empty editor = explicit empty [])").tag(SessionGlossaryMode.overrideTerms)
                    }.disabled(draftLocked(.glossary))
                    Text("Plain TSV: one source, TAB, target per line. At most 50 entries; each field 1–80 Unicode code points; total 4,000. Original spelling is preserved.")
                    PlainTextEditor(text: $management.glossaryText, readOnly: draftLocked(.glossary) || management.glossaryMode == .inherit).frame(height: 120).accessibilityLabel("Copyable session glossary TSV draft")
                    Text("NFKC is used only to validate. ASCII collisions are rejected locally; exact Unicode casefold collisions remain server authority and native behavior is unverified.")
                    Button("Save glossary once") { workspace.saveManagement(.glossary) }.disabled(!workspace.canManage(.glossary, saving: true) || !management.canSaveGlossary)
                    if let effective = management.effectiveGlossary {
                        Text("Effective version: " + effective.effective.version).textSelection(.enabled)
                        Text("Effective hash (syntax only, not authenticity): " + effective.effective.contentHash).textSelection(.enabled)
                        Text("Session hash (syntax only): " + effective.contentHash).textSelection(.enabled)
                        Text("Applies to: " + effective.appliesTo + " · future segments only; current captions and ASR output are not rewritten.")
                        PlainTextEditor(text: .constant(SessionManagementValidation.formatGlossaryText(effective.effective.entries)), readOnly: true).frame(height: 100).accessibilityLabel("Read-only effective glossary terms for future segments")
                    }
                }
            }
            DisclosureGroup("Retention metadata · owner-readable after content expiry") {
                loadButtons(.retention, title: "retention")
                Text("Load retention reads policy metadata only, without a content snapshot. 0 days means completion TTL + 60 seconds; it still uses SQLite. Positive days expire from session creation and a change can expire content immediately.")
                if let loaded = management.retention, let current = management.currentRetention {
                    Text("Session \(current.sessionID) · loaded policy CAS v\(loaded.version) · receipt v\(current.version)").textSelection(.enabled)
                    Text("exists: \(current.exists ? "true" : "false") · completed: \(current.completed ? "true" : "false") · expired: \(current.expired ? "true" : "false") · blocked: \(current.blocked ? "true" : "false") · accessible: \(current.accessible ? "true" : "false")")
                    Text("Expires at (Unix seconds): " + (current.expiresAt.map { String($0) } ?? "null" )).textSelection(.enabled)
                    Text("Retention days draft · canonical decimal 0–365")
                    PlainTextEditor(text: $management.daysText, readOnly: draftLocked(.retention) || current.unavailable).frame(height: 45).accessibilityLabel("Copyable retention days draft")
                    Button("Save retention once") { workspace.saveManagement(.retention) }.disabled(!workspace.canManage(.retention, saving: true) || !management.canSaveRetention || current.unavailable)
                    if current.unavailable { Text("Expired or blocked · metadata remains read-only; content and exports have been cleared.") }
                    Text("original_audio_stored: false · logical local_sqlite_content only. No physical SQLite/WAL erasure, backup erasure, object-storage erasure, or exported-file recall is promised.")
                    Text("Separate contracts required: " + current.needsContract.joined(separator: ", ")).textSelection(.enabled)
                }
            }
        }
    }
}

@MainActor private struct NativeTranscriptContent: View {
    @ObservedObject var workspace: WorkspaceModel
    @ObservedObject var content: TranscriptContentModel
    @ObservedObject var capture: NativeCapture
    private var blocked: Bool { !workspace.canReadContent || workspace.active || workspace.busy || capture.releasePending }
    var body: some View {
        Section("Transcript content · owner history and human review") {
            Text("Explicit actions only · memory only · machine content is never overwritten by a draft.")
            TextField("Literal search query (1–500 Unicode scalars)", text: $content.query).disabled(blocked || content.busy)
            HStack {
                Button("Search") { workspace.searchContent() }.disabled(blocked || content.busy || (try? TranscriptContentValidation.query(content.query)) == nil)
                Button("Previous 50") {
                    if let page = content.searchPage { workspace.searchContent(offset: page.offset - 50, pageQuery: page.query) }
                }.disabled(blocked || content.busy || !content.canPrevious)
                Button("Next 50") {
                    if let page = content.searchPage { workspace.searchContent(offset: page.offset + 50, pageQuery: page.query) }
                }.disabled(blocked || content.busy || !content.canNext)
            }
            if let page = content.searchPage {
                Text("Search offset \(page.offset) · \(page.segments.count) rows, capped at 50. No total/remaining count is known.")
                ForEach(page.segments) { row in
                    VStack(alignment: .leading) {
                        Button("Choose \(row.id) · machine v\(row.machine.revision) · human v\(row.editVersion)") { content.selectSegment(row.id) }
                            .disabled(blocked || content.busy)
                        Text("Machine origin · \(row.machine.sourceText)").textSelection(.enabled)
                        Text("Effective \(row.humanEdit == nil ? "machine" : "human/machine fallback") · \(row.effectiveSource)").textSelection(.enabled)
                        if let translated = row.effectiveTranslation { Text(translated).textSelection(.enabled) }
                    }
                }
            }
            Picker("Segment (durable machine finals only)", selection: Binding(get: { content.segmentSelection }, set: { content.selectSegment($0) })) {
                Text("Choose segment").tag("")
                if !content.segmentSelection.isEmpty, !(workspace.snapshot?.segments.contains(where: { $0.id == content.segmentSelection }) ?? false) {
                    Text(content.segmentSelection).tag(content.segmentSelection)
                }
                ForEach(workspace.snapshot?.segments ?? []) { row in Text("\(row.id) · machine v\(row.revision)").tag(row.id) }
            }.disabled(blocked || content.busy)
            HStack {
                Button("Load history") { workspace.loadContent() }.disabled(blocked || content.busy || content.segmentSelection.isEmpty || content.history != nil || content.requiresReload)
                Button("Reload (discard draft)") { workspace.loadContent(reload: true) }.disabled(blocked || content.busy || content.segmentSelection.isEmpty)
                Button("Edit human copy") { workspace.editContent() }.disabled(blocked || content.busy || !workspace.canEditContent || content.history == nil || content.editing || content.requiresReload)
                Button("Save human edit") { workspace.saveContent() }.disabled(blocked || content.busy || !workspace.canEditContent || !content.patchValid)
                Button("Cancel content") { content.cancel() }.disabled(workspace.active || capture.releasePending)
                if content.busy { ProgressView().controlSize(.small) }
            }
            Text(content.status).textSelection(.enabled)
            if let value = content.history {
                DisclosureGroup("Machine current · revision \(value.machine.revision) · source revision \(value.machine.sourceRevision) · profile \(value.machine.modelProfileVersion)") {
                    PlainTextEditor(text: .constant(value.machine.sourceText), readOnly: true).frame(height: 70).accessibilityLabel("Read-only current machine source")
                    PlainTextEditor(text: .constant(value.machine.translatedText ?? ""), readOnly: true).frame(height: 70).accessibilityLabel("Read-only current machine translation")
                }
                if let page = value.historyPage {
                    Text("Pinned history · at most 20 per current collection page. Latest human baseline is separate; no automatic fetch-all.")
                    HStack {
                        Button("Previous machine history") { workspace.pageContent(collection: .machine, direction: .previous) }
                            .disabled(blocked || !content.canPageHistory || page.machinePrevious == nil)
                        Button("Next machine history") { workspace.pageContent(collection: .machine, direction: .next) }
                            .disabled(blocked || !content.canPageHistory || page.machineNext == nil)
                        Button("Previous human history") { workspace.pageContent(collection: .human, direction: .previous) }
                            .disabled(blocked || !content.canPageHistory || page.humanPrevious == nil)
                        Button("Next human history") { workspace.pageContent(collection: .human, direction: .next) }
                            .disabled(blocked || !content.canPageHistory || page.humanNext == nil)
                    }
                } else { Text("Legacy complete history · bound 200; page navigation unavailable.") }
                DisclosureGroup("Read-only machine history (\(value.history.count) rows · \(value.historyPage == nil ? "legacy bound 200" : "current page bound 20"))") {
                    ForEach(value.history) { row in
                        Text("DB history row \(row.databaseID) · segment \(row.machine.segmentID) · \(row.operation) · machine v\(row.machine.revision)")
                        PlainTextEditor(text: .constant(row.machine.sourceText), readOnly: true).frame(height: 65).accessibilityLabel("Read-only historical machine source")
                        PlainTextEditor(text: .constant(row.machine.translatedText ?? ""), readOnly: true).frame(height: 65).accessibilityLabel("Read-only historical machine translation")
                    }
                }
                DisclosureGroup("Read-only human history (\(value.humanEdits.count) rows · \(value.historyPage == nil ? "legacy bound 200" : "current page bound 20")) · loaded human version \(value.editVersion)") {
                    ForEach(value.humanEdits) { row in
                        Text("Human origin · edit v\(row.editVersion) · machine baseline v\(row.machineRevision)")
                        Text(row.sourceText == nil ? "Source override null · follows machine" : "Source human override")
                        if let source = row.sourceText { PlainTextEditor(text: .constant(source), readOnly: true).frame(height: 65).accessibilityLabel("Read-only human source override") }
                        Text(row.translatedText == nil ? "Translation override null · follows machine" : "Translation human override")
                        if let translated = row.translatedText { PlainTextEditor(text: .constant(translated), readOnly: true).frame(height: 65).accessibilityLabel("Read-only human translation override") }
                        if let reason = row.reason { Text("Reason: " + reason).textSelection(.enabled) }
                    }
                }
            }
            if content.editing, let baseline = content.baseline {
                Text("Human draft · loaded CAS human version \(baseline.editVersion). Only changed fields are submitted.").font(.headline)
                Text("Loaded effective source baseline · \(baseline.effectiveHumanEdit?.sourceText == nil ? "machine fallback" : "human override")")
                PlainTextEditor(text: .constant(baseline.effectiveSource), readOnly: true).frame(height: 65).accessibilityLabel("Loaded effective source baseline, read only")
                Text("Loaded effective translation baseline · \(baseline.effectiveHumanEdit?.translatedText == nil ? "machine fallback" : "human override")")
                PlainTextEditor(text: .constant(baseline.effectiveTranslation ?? ""), readOnly: true).frame(height: 65).accessibilityLabel("Loaded effective translation baseline, read only")
                Text("Human source draft (1–20,000 Unicode scalars)")
                PlainTextEditor(text: $content.draftSource, readOnly: blocked || content.busy || content.requiresReload).frame(height: 90).accessibilityLabel("Human source draft, copyable after conflict")
                Text("Human translation draft (1–20,000 Unicode scalars when changed)")
                PlainTextEditor(text: $content.draftTranslated, readOnly: blocked || content.busy || content.requiresReload).frame(height: 90).accessibilityLabel("Human translation draft, copyable after conflict")
                Text("Optional reason (nonblank, at most 1,000 Unicode scalars)")
                PlainTextEditor(text: $content.reason, readOnly: blocked || content.busy || content.requiresReload).frame(height: 60).accessibilityLabel("Optional human edit reason")
            }
        }
    }
}

// NSTextView is deliberately plain text: pasted HTML, rich text, links and attachments
// are never interpreted, opened or fetched. Read-only text remains selectable/copyable.
@MainActor private struct PlainTextEditor: NSViewRepresentable {
    @Binding var text: String
    var readOnly: Bool
    func makeCoordinator() -> Coordinator { Coordinator(self) }
    func makeNSView(context: Context) -> NSScrollView {
        let scroll = NSScrollView(); scroll.hasVerticalScroller = true; scroll.borderType = .bezelBorder
        let view = NSTextView(); view.isRichText = false; view.importsGraphics = false
        view.isAutomaticLinkDetectionEnabled = false; view.isAutomaticQuoteSubstitutionEnabled = false
        view.isAutomaticDashSubstitutionEnabled = false; view.isAutomaticTextReplacementEnabled = false
        view.isAutomaticSpellingCorrectionEnabled = false; view.isContinuousSpellCheckingEnabled = false
        view.allowsUndo = false; view.isSelectable = true; view.isEditable = !readOnly
        view.font = .systemFont(ofSize: NSFont.systemFontSize); view.delegate = context.coordinator
        view.autoresizingMask = [.width]; view.isVerticallyResizable = true; view.isHorizontallyResizable = false
        view.textContainer?.widthTracksTextView = true; view.string = text; scroll.documentView = view
        return scroll
    }
    func updateNSView(_ scroll: NSScrollView, context: Context) {
        context.coordinator.parent = self
        guard let view = scroll.documentView as? NSTextView else { return }
        view.isEditable = !readOnly
        if !TranscriptContentValidation.sameText(view.string, text) { view.string = text }
    }
    final class Coordinator: NSObject, NSTextViewDelegate {
        var parent: PlainTextEditor
        init(_ parent: PlainTextEditor) { self.parent = parent }
        func textDidChange(_ notification: Notification) {
            guard !parent.readOnly, let view = notification.object as? NSTextView else { return }
            parent.text = view.string
        }
    }
}

@MainActor private struct NativeSourceStatus: View {
    @ObservedObject var capture: NativeCapture
    let streamStates: [NativeSource: String]
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Permissions — mic: \(capture.microphonePermission); screen/system: \(capture.systemPermission)")
            if capture.releasePending { Text("Native SCK stop/release pending or unconfirmed; new capture blocked. Audio gates are already sealed.") }
            ForEach(NativeSource.allCases) { source in
                HStack {
                    Text(source.title).frame(width: 100, alignment: .leading)
                    ProgressView(value: capture.peaks[source] ?? 0).frame(width: 88).accessibilityLabel(source.title + " actual converted sample peak")
                    VStack(alignment: .leading) {
                        Text(capture.sourceStates[source] ?? "stopped")
                        Text("Stream: \(streamStates[source] ?? "not connected") · 16k samples: \(capture.sampleCounts[source] ?? 0)").font(.caption)
                    }
                }
            }
        }
    }
}
