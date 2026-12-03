package local.cantonese.caption

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.pm.PackageManager
import android.os.*
import android.text.InputType
import android.text.Editable
import android.text.TextWatcher
import android.view.View
import android.view.WindowManager
import android.widget.*
import java.util.concurrent.Executors

class MainActivity : Activity() {
    private val ui = Handler(Looper.getMainLooper())
    private val network = Executors.newSingleThreadExecutor()
    private var busy = false
    private var contentPanel: TranscriptContentPanel? = null
    private var managementPanel: SessionManagementPanel? = null
    private var loginPanel: LoginInventoryPanel? = null
    private var gatePanel: CaptureGatePanel? = null
    private var logoutPending = false
    private data class PermissionTicket(val ticket: Long, val action: String, val microphone: Boolean)
    private val permissionRequests = mutableMapOf<Int, PermissionTicket>()
    private var permissionCode = 100
    private lateinit var state: TextView
    private lateinit var captions: TextView
    private lateinit var result: TextView
    private lateinit var meter: ProgressBar
    private lateinit var origin: EditText
    private lateinit var email: EditText
    private lateinit var password: EditText
    private val accountButtons = mutableListOf<Button>()
    private val sourceButtons = mutableListOf<Button>()
    private val captureButtons = mutableListOf<Button>()
    private lateinit var directory: TextView
    private var directoryEpoch = -1L
    private var pickedWorkspace: String? = null
    private var pickedSession: String? = null
    private var exportFormat: TranscriptFormat? = null
    private var exportEdition: TranscriptEdition? = null
    private var exportTicket: NativeExportTicket? = null
    private var exportBusyOwner: NativeExportTicket? = null
    private var exportUiSerial = 0L
    private val pickerRequests = mutableMapOf<Int, TranscriptPickerRequest>()
    private var documentRequestCode = 40000
    private lateinit var exportInfo: TextView
    private lateinit var exportButton: Button
    private lateinit var saveCopyButton: Button
    private lateinit var cancelExportButton: Button
    private lateinit var formatButton: Button
    private lateinit var editionButton: Button
    private val refresh = object : Runnable {
        override fun run() {
            state.text = NativeState.status + "\nActual 16k samples: " + NativeState.samples + "\n" + NativeState.ack + "\n" + NativeState.warning
            captions.text = NativeState.captions; meter.progress = (NativeState.peak * 1000).toInt()
            accountButtons.forEach { it.isEnabled = !busy && exportBusyOwner == null && contentPanel?.pending != true && managementPanel?.pending != true && loginPanel?.pending != true && gatePanel?.pending != true && !NativeAccount.gatePending() && !NativeAccount.active && !NativeState.active && NativeState.sourceIdle }
            val gateIdle = gatePanel?.pending != true && !NativeAccount.gatePending()
            listOf(origin, email, password).forEach { it.isEnabled = gateIdle && !busy && !logoutPending }
            sourceButtons.forEach { it.isEnabled = gateIdle && !busy && !logoutPending && exportBusyOwner == null && contentPanel?.pending != true && managementPanel?.pending != true && loginPanel?.pending != true && !NativeAccount.active && !NativeState.active && NativeState.sourceIdle }
            captureButtons.forEach { it.isEnabled = it.isEnabled && NativeAccount.captureReady() }
            renderDirectory(); renderExport(); contentPanel?.render(); managementPanel?.render(); loginPanel?.render(); gatePanel?.render()
            if (logoutPending && !NativeAccount.active && !NativeState.active && NativeState.sourceIdle) {
                logoutPending = false; busy = false; NativeAccount.replace(null); renderDirectory(); result.text = "Logged out"
            }
            ui.postDelayed(this, 200)
        }
    }
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        val column = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(24, 24, 24, 24) }
        fun text(label: String) { column.addView(TextView(this).apply { text = label; textSize = 16f; setPadding(0, 12, 0, 8) }) }
        fun field(label: String, type: Int): EditText { text(label); return EditText(this).apply { inputType = type; minHeight = 48; setSingleLine(true); isSaveEnabled = false; importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO; column.addView(this) } }
        fun button(label: String, account: Boolean = false, source: Boolean = false, capture: Boolean = false, action: () -> Unit) { column.addView(Button(this).apply { text = label; minHeight = 48; setOnClickListener { action() }; if (account) accountButtons.add(this); if (source) sourceButtons.add(this); if (capture) captureButtons.add(this) }) }
        text("粤语字幕 · Android native")
        text("Only this app's authorized microphone. Not telephone recording or universal cross-app capture. Server-configured ASR; streaming capability and quality are not verified. Source implemented; not compiled/device tested.")
        origin = field("HTTPS API origin · debug loopback HTTP only", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI).apply { setText("https://") }
        email = field("Account email", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS)
        password = field("Password · memory only", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD)
        listOf(origin, email).forEach { input -> input.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) { gatePanel?.clear("Account/origin input changed; gate cleared"); NativeAccount.cancelGate(); loginPanel?.clear("Account/origin input changed; login inventory cleared"); NativeAccount.cancelLogins(); password.text.clear(); managementPanel?.clear("Account/origin input changed; management memory cleared"); NativeAccount.cancelManagement() }
            override fun afterTextChanged(s: Editable?) {}
        }) }
        button("Login", true) {
            val base = origin.text.toString(); val user = email.text.toString(); val secret = password.text.toString(); password.text.clear()
            request(begin = { NativeAccount.beginLogin(NativeApi(base)) }) { scope ->
                scope.api.login(user, secret); check(NativeAccount.completeLogin(scope)) { "Request superseded" }
                "Logged in · bearer retained only in process memory"
            }
        }
        directory = TextView(this).apply { textSize = 16f }; column.addView(directory)
        text("Directory · stop microphone first. Refresh and selection are explicit; login does not load private rows.")
        button("Refresh workspaces", true) {
            directoryRequest({ NativeAccount.beginDirectory(true) }) { scope ->
                val rows = scope.api.workspaces(scope.apiGeneration)
                check(NativeAccount.publishWorkspaces(scope, rows)) { "Request superseded" }
                "Workspaces refreshed · server active workspace reconciled"
            }
        }
        button("Pick workspace", true) { pickWorkspace() }
        button("Select workspace", true) {
            val id = pickedWorkspace
            if (id == null) result.text = "Pick a workspace first" else directoryRequest({ NativeAccount.beginDirectory(true) }) { scope ->
                val rows = scope.api.selectWorkspace(id, scope.apiGeneration)
                check(NativeAccount.publishWorkspaces(scope, rows)) { "Request superseded" }
                "Workspace reconciled · refresh sessions explicitly"
            }
        }
        button("Refresh sessions", true) {
            directoryRequest({ NativeAccount.beginSessions() }) { scope ->
                val rows = scope.api.sessions(scope.apiGeneration)
                check(NativeAccount.publishSessions(scope, rows)) { "Request superseded" }
                "Session metadata refreshed · selected session unchanged"
            }
        }
        button("Pick session", true) { pickSession() }
        button("Select session", true) {
            val id = pickedSession
            if (id == null) result.text = "Pick a session first" else directoryRequest({ NativeAccount.beginDirectory(false) }) { scope ->
                val read = scope.api.selectSession(id, scope.apiGeneration)
                check(NativeAccount.publishSelected(scope, read)) { "Request superseded" }
                "Session selected from authenticated GET · read/capture/control use server permissions"
            }
        }
        button("Create session", true) {
            request(begin = { NativeAccount.beginCreate() }) { scope ->
                scope.api.createSession(); check(NativeAccount.actionCurrent(scope)) { "Request superseded" }
                check(NativeAccount.completeCreate(scope)) { "Request superseded" }
                "Session created · press Start to allocate mic track"
            }
        }
        button("Refresh server snapshot", true) {
            request(begin = { NativeAccount.snapshotScope() }) { scope ->
                val projection = CaptionProjection.parse(scope.api.snapshot(), requireNotNull(scope.sessionId))
                check(NativeAccount.applySnapshot(scope, projection)) { "Request superseded" }
                "Authenticated snapshot refreshed"
            }
        }
        button("Logout") {
            gatePanel?.clear("Logout requested; gate cleared"); NativeAccount.cancelGate()
            // Escape hatch remains enabled during content HTTP, queued work, source activity and permission prompts.
            loginPanel?.clear("Logout requested; login inventory/password cleared"); NativeAccount.cancelLogins(); password.text.clear()
            managementPanel?.clear("Logout requested; management memory discarded"); NativeAccount.cancelManagement()
            contentPanel?.clear("Logout requested; private content discarded"); cancelExport(); sendStop()
            activityRequestSerial += 1; busy = false; logoutPending = true
            if (!NativeAccount.active && !NativeState.active && NativeState.sourceIdle) {
                logoutPending = false; NativeAccount.replace(null); renderDirectory(); result.text = "Logged out"
            } else result.text = "Logout pending source release; private content cleared"
        }
        addTranscriptExport(column)
        contentPanel = TranscriptContentPanel(this, column,
            activityIdle = { !busy && !logoutPending && exportBusyOwner == null && managementPanel?.pending != true && loginPanel?.pending != true && gatePanel?.pending != true && !NativeAccount.gatePending() },
            cancelPendingStart = { NativeStartGate.cancel(); permissionRequests.clear(); loginPanel?.clear(); NativeAccount.cancelLogins() })
        managementPanel = SessionManagementPanel(this, column,
            activityIdle = { !busy && !logoutPending && exportBusyOwner == null && contentPanel?.pending != true && loginPanel?.pending != true && gatePanel?.pending != true && !NativeAccount.gatePending() },
            beforeRequest = { NativeStartGate.cancel(); permissionRequests.clear(); loginPanel?.clear(); NativeAccount.cancelLogins(); contentPanel?.clear(); NativeAccount.cancelContent(); cancelExport() },
            contentExpired = { contentPanel?.clear("Management authority/expiry: private content cleared"); cancelExport(); if (::captions.isInitialized) captions.text = NativeState.captions })
        loginPanel = LoginInventoryPanel(this, column,
            activityIdle = { !busy && !logoutPending && exportBusyOwner == null && contentPanel?.pending != true && managementPanel?.pending != true && gatePanel?.pending != true && !NativeAccount.gatePending() },
            beforeRequest = { NativeStartGate.cancel(); permissionRequests.clear(); contentPanel?.clear(); NativeAccount.cancelContent(); managementPanel?.clear(); NativeAccount.cancelManagement(); cancelExport() },
            accountCleared = {
                // Account memory is already synchronously invalidated by the producer, before this UI cleanup/own-source stop.
                activityRequestSerial += 1; busy = false; logoutPending = false
                gatePanel?.clear(); NativeAccount.cancelGate(); contentPanel?.clear(); managementPanel?.clear(); cancelExport(); password.text.clear(); email.text.clear()
                pickedWorkspace = null; pickedSession = null; renderDirectory(); sendStop()
                if (::captions.isInitialized) captions.text = NativeState.captions
            })
        gatePanel = CaptureGatePanel(this, column,
            activityIdle = { !busy && !logoutPending && exportBusyOwner == null && contentPanel?.pending != true && managementPanel?.pending != true && loginPanel?.pending != true },
            beforeRequest = { NativeStartGate.cancel(); permissionRequests.clear() },
            authorityCleared = {
                // Producer authority already cleared account/resource state; this only discards dependent private UI.
                activityRequestSerial += 1; busy = false
                contentPanel?.clear(); NativeAccount.cancelContent(); managementPanel?.clear(); NativeAccount.cancelManagement()
                loginPanel?.clear(); NativeAccount.cancelLogins(); cancelExport(); password.text.clear()
                pickedWorkspace = null; pickedSession = null; renderDirectory()
                if (::captions.isInitialized) captions.text = NativeState.captions
            })
        state = TextView(this).apply { textSize = 16f }; column.addView(state)
        meter = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply { max = 1000; contentDescription = "Actual microphone peak" }; column.addView(meter)
        text("Audio / Capture · read-only output profile")
        text(AudioOutputProfile.processingSummary)
        button("Start microphone → live captions", source = true, capture = true) { if (!busy && !NativeAccount.active && !NativeState.active) permissionThenStart("UPLOAD") }
        button("Local-only microphone diagnostic (discards PCM)", source = true) { if (!busy && !NativeAccount.active && !NativeState.active) permissionThenStart("DIAGNOSTIC") }
        // Stop stays enabled while all account actions are disabled. No wait for network to release source.
        button("Stop microphone now → flush and wait for ended") { sendStop() }
        result = TextView(this).apply { textSize = 16f }; column.addView(result)
        text("Captions · authenticated server segments only")
        captions = TextView(this).apply { textSize = 18f; setTextIsSelectable(true) }; column.addView(captions)
        setContentView(ScrollView(this).apply { addView(column) })
    }
    private fun addTranscriptExport(column: LinearLayout) {
        column.addView(TextView(this).apply {
            textSize = 16f; text = "Transcript export · explicit read + export permission. Choose format and edition, then Export (memory only) and Save copy."
            setPadding(0, 16, 0, 8)
        })
        fun exportControl(label: String, action: () -> Unit): Button = Button(this).apply {
            text = label; minHeight = 48; setOnClickListener { action() }; column.addView(this)
        }
        formatButton = exportControl("Pick format") { pickExportFormat() }
        editionButton = exportControl("Pick edition") { pickExportEdition() }
        exportButton = exportControl("Export") { exportTranscript() }
        saveCopyButton = exportControl("Save copy") { saveExportCopy() }
        cancelExportButton = exportControl("Cancel export") { cancelExport(); exportInfo.text = "Export cancelled; memory discarded. Any partial new document cleanup is best effort." }
        exportInfo = TextView(this).apply {
            textSize = 16f; isSaveEnabled = false
            text = "No export loaded. OS documents provider is user-selected and may be remote/cloud; not local-only. Exported copies are outside server TTL/deletion. Provider OS IO/atomicity and device save behavior are unconfirmed."
        }; column.addView(exportInfo)
        renderExport()
    }
    private fun renderExport() {
        if (!::exportInfo.isInitialized) return
        val idle = !busy && exportBusyOwner == null && contentPanel?.pending != true && managementPanel?.pending != true && loginPanel?.pending != true && gatePanel?.pending != true && !NativeAccount.gatePending() && !NativeAccount.active && !NativeState.active && NativeState.sourceIdle
        formatButton.text = "Pick format · " + (exportFormat?.query ?: "required")
        editionButton.text = "Pick edition · " + (exportEdition?.query ?: "required")
        formatButton.isEnabled = idle; editionButton.isEnabled = idle
        exportButton.isEnabled = idle && exportFormat != null && exportEdition != null && NativeAccount.mayExport()
        val ticket = exportTicket
        val metadata = ticket?.let { NativeAccount.exportMetadata(it) }
        saveCopyButton.isEnabled = idle && metadata != null
        cancelExportButton.isEnabled = ticket != null || exportBusyOwner != null
        if (metadata != null && exportBusyOwner == null) {
            exportInfo.text = "Memory receipt · " + metadata.format.query + " / " + metadata.edition.query + " · " + metadata.byteCount + " bytes" +
                "\nServer result version: " + metadata.resultVersion + "\nPayload SHA-256: " + metadata.payloadSha256 +
                "\nDifferent digests: server snapshot identity is not the format payload hash. No raw text preview. Save copy uses your OS documents provider (may be remote/cloud), outside server TTL."
        }
    }
    private fun pickExportFormat() {
        if (gatePanel?.pending == true || NativeAccount.gatePending() || busy || exportBusyOwner != null || NativeAccount.active || NativeState.active || !NativeState.sourceIdle) return
        val options = TranscriptFormat.values()
        AlertDialog.Builder(this).setTitle("Pick format · explicit export option").setItems(options.map { it.query }.toTypedArray()) { _, index ->
            if (!busy && exportBusyOwner == null && gatePanel?.pending != true && !NativeAccount.gatePending()) { exportFormat = options[index]; renderExport() }
        }.setNegativeButton("Cancel", null).show()
    }
    private fun pickExportEdition() {
        if (gatePanel?.pending == true || NativeAccount.gatePending() || busy || exportBusyOwner != null || NativeAccount.active || NativeState.active || !NativeState.sourceIdle) return
        val options = TranscriptEdition.values()
        AlertDialog.Builder(this).setTitle("Pick edition · machine or reviewed").setItems(options.map { it.query }.toTypedArray()) { _, index ->
            if (!busy && exportBusyOwner == null && gatePanel?.pending != true && !NativeAccount.gatePending()) { exportEdition = options[index]; renderExport() }
        }.setNegativeButton("Cancel", null).show()
    }
    private fun cancelExport() {
        val ticket = exportTicket
        // NativeAccount sets the atomic cancellation flag before acquiring its provider-write monitor.
        NativeAccount.cancelExport(ticket); exportUiSerial += 1; exportTicket = null
        if (exportBusyOwner === ticket) exportBusyOwner = null
        // Preserve pending request-code -> ORIGINAL ticket mappings: a late RESULT_OK cannot save a new receipt.
        if (::exportInfo.isInitialized) { exportInfo.text = "Export memory discarded; no automatic save. OS provider copies, if any, are outside server TTL."; renderExport() }
    }
    private fun exportTranscript() {
        if (gatePanel?.pending == true || NativeAccount.gatePending() || busy || exportBusyOwner != null || NativeAccount.active || NativeState.active || !NativeState.sourceIdle) return
        val format = exportFormat ?: return; val edition = exportEdition ?: return
        if (managementPanel?.pending == true || loginPanel?.pending == true) return
        loginPanel?.clear(); NativeAccount.cancelLogins()
        managementPanel?.clear(); NativeAccount.cancelManagement()
        NativeStartGate.cancel(); permissionRequests.clear(); cancelExport()
        val ticket = try { NativeAccount.beginExport(format, edition) } catch (_: Exception) {
            exportInfo.text = "Export unavailable; refresh a readable session with export permission"; return
        }
        exportTicket = ticket; exportBusyOwner = ticket; val serial = ++exportUiSerial
        exportInfo.text = "Exporting to bounded process memory; no file created"; renderExport()
        network.execute {
            var acceptedFailure = false
            val notice = try {
                ticket.api.exportTranscript(ticket.operation)
                check(NativeAccount.exportCurrent(ticket)) { "Export superseded" }
                "Export loaded in memory only; Save copy is a separate user action"
            } catch (failure: Exception) {
                acceptedFailure = NativeAccount.exportFailure(ticket, failure)
                "Export rejected/cancelled; no content saved. Check permissions, expiry and session scope."
            }
            ui.post {
                if (!isDestroyed && serial == exportUiSerial && exportTicket === ticket) {
                    if (exportBusyOwner === ticket) exportBusyOwner = null
                    if (NativeAccount.exportCurrent(ticket) || acceptedFailure) exportInfo.text = notice
                    renderDirectory(); renderExport()
                }
            }
        }
    }
    private fun saveExportCopy() {
        if (gatePanel?.pending == true || NativeAccount.gatePending() || busy || exportBusyOwner != null || NativeAccount.active || NativeState.active || !NativeState.sourceIdle) return
        val ticket = exportTicket ?: return
        if (managementPanel?.pending == true || loginPanel?.pending == true) return
        loginPanel?.clear(); NativeAccount.cancelLogins()
        managementPanel?.clear(); NativeAccount.cancelManagement()
        NativeStartGate.cancel(); permissionRequests.clear()
        val request = try { NativeAccount.beginExportPicker(ticket) } catch (_: Exception) { cancelExport(); exportInfo.text = "Export expired or superseded"; return }
        if (documentRequestCode >= 60000 || pickerRequests.size >= 32) { cancelExport(); exportInfo.text = "Reopen activity before another document request"; return }
        val code = documentRequestCode++; pickerRequests[code] = request; exportBusyOwner = ticket
        val intent = Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE); type = request.metadata.format.mime
            putExtra(Intent.EXTRA_TITLE, request.metadata.defaultFileName)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
        }
        // Only safe basename/MIME in the intent: no bearer, password, transcript, session object or receipt.
        try {
            startActivityForResult(intent, code)
            exportInfo.text = "Choose a NEW document in your OS documents provider (may be remote/cloud). Exported copy is outside server TTL; cancel creates no write."
        } catch (_: Exception) {
            pickerRequests.remove(code); cancelExport(); exportInfo.text = "OS documents provider unavailable; no copy written"
        }
        renderExport()
    }
    override fun onActivityResult(code: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(code, resultCode, data)
        val request = pickerRequests.remove(code) ?: return
        val ticket = request.ticket
        val document = try { TranscriptCreatedDocument.fromCreateDocument(this, request, resultCode, data) } catch (_: Exception) { null }
        if (document == null) {
            NativeAccount.cancelExport(ticket)
            if (exportTicket === ticket) { cancelExport(); exportInfo.text = "Save cancelled or provider returned an unsupported document; no copy written" }
            return
        }
        if (isDestroyed || isFinishing || exportTicket !== ticket || exportBusyOwner !== ticket || !NativeAccount.pickerCurrent(request)) {
            NativeAccount.cancelExport(ticket)
            if (exportTicket === ticket) { cancelExport(); exportInfo.text = "Save expired or superseded; no copy written. New document cleanup is best effort." }
            try { network.execute { document.discard(applicationContext) } } catch (_: Exception) { /* OS cleanup unconfirmed. */ }
            return // Late activity result never writes, even if a new identity has its own ready receipt.
        }
        val serial = ++exportUiSerial
        exportInfo.text = "Rechecking fresh read/export permission before writing the selected new document"; renderExport()
        network.execute {
            val notice = try {
                check(NativeAccount.pickerCurrent(request)) { "Save superseded" }
                ticket.api.authorizeExportCopy(request.receipt) // Fresh authenticated GET on IO, outside monitors.
                check(NativeAccount.pickerCurrent(request)) { "Save superseded" }
                NativeAccount.saveExportCopy(applicationContext, request, document)
                "Copy written to your selected OS documents provider; may be remote/cloud and outside server TTL. Provider durability/atomicity is unconfirmed."
            } catch (failure: Exception) {
                NativeAccount.exportFailure(ticket, failure) // Identity/current 401 authority before UI nonce filtering.
                "Copy not confirmed; provider IO/atomicity is unconfirmed. Cleanup of our partial new document is best effort."
            } finally {
                document.discard(applicationContext); NativeAccount.cancelExport(ticket)
            }
            ui.post {
                if (!isDestroyed && serial == exportUiSerial && exportTicket === ticket) {
                    if (exportBusyOwner === ticket) exportBusyOwner = null
                    exportTicket = null; exportInfo.text = notice; renderDirectory(); renderExport()
                }
            }
        }
    }
    private fun renderDirectory() {
        if (!::directory.isInitialized) return
        val view = NativeAccount.directoryView()
        if (view.epoch != directoryEpoch) {
            directoryEpoch = view.epoch; pickedWorkspace = null; pickedSession = null
        }
        val selected = view.selected
        directory.text = "Workspace scope: " + view.scope + " · active: " + (view.activeTenantId ?: "unknown") +
            "\nWorkspaces: " + view.workspaces.size + " · picked: " + (pickedWorkspace ?: "none") +
            "\nSessions: " + view.sessions.size + " · picked: " + (pickedSession ?: "none") +
            "\nSelected: " + (selected?.summary?.title ?: "none") +
            (selected?.let { " · read=" + it.summary.permissions.read + " capture=" + it.summary.permissions.capture + " control=" + it.summary.permissions.control + " export=" + it.summary.permissions.export } ?: "")
    }
    private fun directoryIdle(): Boolean {
        if (gatePanel?.pending == true || NativeAccount.gatePending() || contentPanel?.pending == true || managementPanel?.pending == true || exportBusyOwner != null) return false
        if (loginPanel?.pending == true) return false
        loginPanel?.clear(); NativeAccount.cancelLogins()
        managementPanel?.clear(); NativeAccount.cancelManagement()
        contentPanel?.clear(); cancelExport(); NativeStartGate.cancel(); permissionRequests.clear(); sendStop()
        if (busy || NativeAccount.active || NativeState.active || !NativeState.sourceIdle) {
            result.text = "Stop microphone first; wait for source release and stream end"; return false
        }
        return true
    }
    private fun directoryRequest(begin: () -> NativeScope, work: (NativeScope) -> String) {
        if (!directoryIdle()) return
        request(begin, work)
    }
    private fun pickWorkspace() {
        if (!directoryIdle()) return
        val view = NativeAccount.directoryView()
        if (view.workspaces.isEmpty()) { result.text = "Refresh workspaces first"; return }
        AlertDialog.Builder(this).setTitle("Pick workspace · selection requires Select")
            .setItems(view.workspaces.map { it.name + " · " + it.role }.toTypedArray()) { _, index ->
                if (!busy && gatePanel?.pending != true && !NativeAccount.gatePending() && !NativeAccount.active && !NativeState.active && NativeAccount.viewCurrent(view.epoch)) {
                    pickedWorkspace = view.workspaces[index].id; renderDirectory()
                }
            }.setNegativeButton("Cancel", null).show()
    }
    private fun pickSession() {
        if (!directoryIdle()) return
        val view = NativeAccount.directoryView()
        if (view.sessions.isEmpty()) { result.text = "Refresh sessions first"; return }
        AlertDialog.Builder(this).setTitle("Pick session · metadata only")
            .setItems(view.sessions.map { it.title + " · " + it.state }.toTypedArray()) { _, index ->
                if (!busy && gatePanel?.pending != true && !NativeAccount.gatePending() && !NativeAccount.active && !NativeState.active && NativeAccount.viewCurrent(view.epoch)) {
                    pickedSession = view.sessions[index].id; renderDirectory()
                }
            }.setNegativeButton("Cancel", null).show()
    }
    private fun permissionThenStart(action: String) {
        if (gatePanel?.pending == true || NativeAccount.gatePending() || contentPanel?.pending == true || managementPanel?.pending == true) return
        if (loginPanel?.pending == true) return
        loginPanel?.clear("Capture requested; login inventory/password cleared"); NativeAccount.cancelLogins()
        if (gatePanel?.pending == true || NativeAccount.gatePending() || busy || exportBusyOwner != null || NativeAccount.active || NativeState.active || !NativeState.sourceIdle) return
        managementPanel?.clear("Capture requested; management memory cleared"); NativeAccount.cancelManagement()
        contentPanel?.clear("Capture requested; private content cleared"); NativeAccount.cancelContent(); cancelExport()
        gatePanel?.clear("Start requested; gate cleared before permission/source dispatch"); NativeAccount.cancelGate()
        val ticket = NativeStartGate.begin()
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) requestPermission(ticket, action, true)
        else notificationThenStart(ticket, action)
    }
    private fun requestPermission(ticket: Long, action: String, microphone: Boolean) {
        if (!NativeStartGate.valid(ticket) || isFinishing || isDestroyed) return
        // Unique request code retains the ORIGINAL generation, never a newer Start's ticket.
        if (permissionCode >= 60000) { NativeStartGate.cancel(); result.text = "Reopen activity before another permission request"; return }
        val code = permissionCode++; permissionRequests[code] = PermissionTicket(ticket, action, microphone)
        requestPermissions(arrayOf(if (microphone) Manifest.permission.RECORD_AUDIO else Manifest.permission.POST_NOTIFICATIONS), code)
    }
    private fun notificationThenStart(ticket: Long, action: String) {
        if (!NativeStartGate.valid(ticket) || isFinishing || isDestroyed) return
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) requestPermission(ticket, action, false)
        else startMic(ticket, action)
    }
    private fun startMic(ticket: Long, action: String) {
        if (!NativeStartGate.valid(ticket) || isFinishing || isDestroyed || busy || gatePanel?.pending == true || NativeAccount.gatePending()) return
        try {
            if (action == "UPLOAD") NativeAccount.idleAPI()
            if (!NativeStartGate.valid(ticket)) return
            startForegroundService(Intent(this, MicrophoneService::class.java).setAction(action).putExtra("START_TICKET", ticket))
        } catch (_: Exception) { NativeStartGate.cancel(); result.text = "Login/session required or microphone service start denied" }
    }
    private fun sendStop() {
        gatePanel?.clear("Stop: gate baseline/confirmation/request cleared"); NativeAccount.cancelGate()
        loginPanel?.clear("Stop: login inventory/password and owned request cleared"); NativeAccount.cancelLogins()
        managementPanel?.clear("Stop: management memory and owned request cleared"); NativeAccount.cancelManagement()
        contentPanel?.clear("Stop: private content and owned request cleared"); NativeAccount.cancelContent()
        NativeStartGate.cancel() // unconditional: Stop while permission/service dispatch is pending is real cancellation
        permissionRequests.clear()
        if (NativeState.active) startService(Intent(this, MicrophoneService::class.java).setAction("STOP"))
    }
    override fun onRequestPermissionsResult(code: Int, permissions: Array<out String>, results: IntArray) {
        super.onRequestPermissionsResult(code, permissions, results)
        val request = permissionRequests.remove(code) ?: return
        if (!NativeStartGate.valid(request.ticket) || isFinishing || isDestroyed) return
        if (request.microphone) {
            if (results.firstOrNull() == PackageManager.PERMISSION_GRANTED) notificationThenStart(request.ticket, request.action)
            else { NativeStartGate.cancel(); result.text = "Microphone permission denied · no capture" }
        } else {
            if (results.firstOrNull() != PackageManager.PERMISSION_GRANTED) result.text = "Notification denied; active service visible in Android task manager"
            startMic(request.ticket, request.action)
        }
    }
    private var activityScope: NativeScope? = null
    private var activityRequestSerial = 0L
    private fun request(begin: () -> NativeScope, work: (NativeScope) -> String) {
        if (busy || gatePanel?.pending == true || NativeAccount.gatePending() || contentPanel?.pending == true || exportBusyOwner != null || managementPanel?.pending == true || loginPanel?.pending == true || NativeAccount.active || NativeState.active || !NativeState.sourceIdle) return
        managementPanel?.clear(); NativeAccount.cancelManagement()
        contentPanel?.clear(); cancelExport(); NativeStartGate.cancel(); permissionRequests.clear()
        loginPanel?.clear(); NativeAccount.cancelLogins()
        val scope = try { begin() } catch (_: Exception) { result.text = "Request rejected; check account/session"; return }
        // Account/login/create clears happen synchronously above, not after awaiting network work.
        activityScope = scope; val serial = ++activityRequestSerial
        renderDirectory()
        busy = true; result.text = "Request in progress"
        network.execute {
            val value = try { work(scope) } catch (failure: Exception) {
                NativeAccount.snapshotFailure(scope, failure)
                "Request rejected; check account/session/provider readiness"
            }
            ui.post { if (!isDestroyed && serial == activityRequestSerial && NativeAccount.publicationCurrent(scope)) { busy = false; renderDirectory(); result.text = value } }
        }
    }
    override fun onStart() {
        NativeAccount.resetCaptionChanges(); super.onStart(); NativeAccount.cancelGate(); gatePanel?.clear("Foreground: explicit gate Load required"); NativeAccount.cancelLogins(); loginPanel?.clear("Foreground: login inventory/password cleared; explicit Load required"); password.text.clear(); NativeAccount.cancelManagement(); managementPanel?.clear("Foreground: management memory cleared; explicit Load required")
        NativeAccount.cancelContent(); contentPanel?.clear("Foreground: page pin and private content cleared; explicit Load required")
    }
    override fun onResume() { super.onResume(); gatePanel?.resume(); NativeAccount.cancelLogins(); loginPanel?.resume(); NativeAccount.cancelManagement(); managementPanel?.resume(); contentPanel?.resume(); ui.post(refresh) }
    override fun onPause() { NativeAccount.resetCaptionChanges(); gatePanel?.stop(); NativeAccount.cancelGate(); ui.removeCallbacks(refresh); super.onPause() }
    override fun onStop() {
        gatePanel?.stop(); NativeAccount.cancelGate()
        loginPanel?.stop(); NativeAccount.cancelLogins(); password.text.clear()
        managementPanel?.stop(); NativeAccount.cancelManagement()
        contentPanel?.stop(); NativeAccount.cancelContent(); NativeStartGate.cancel(); permissionRequests.clear(); super.onStop()
    }
    override fun onDestroy() {
        gatePanel?.close(); gatePanel = null; NativeAccount.cancelGate()
        loginPanel?.close(); loginPanel = null; NativeAccount.cancelLogins()
        managementPanel?.close(); managementPanel = null; NativeAccount.cancelManagement()
        contentPanel?.close(); contentPanel = null; NativeAccount.cancelContent(); cancelExport(); sendStop(); activityRequestSerial += 1; network.shutdownNow(); password.text.clear()
        activityScope?.let { NativeAccount.logoutIfIdle(it) }; super.onDestroy()
    }
}
