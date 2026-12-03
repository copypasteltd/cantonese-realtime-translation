package local.cantonese.caption

import android.app.Activity
import android.os.Handler
import android.os.Looper
import android.view.View
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.CheckBox
import android.widget.LinearLayout
import android.widget.Spinner
import android.widget.TextView
import java.util.concurrent.Executors

// Plain native memory-only panel outside owner management. It never requests capture permissions or starts a source.
class CaptureGatePanel(private val activity: Activity, private val column: LinearLayout,
    private val activityIdle: () -> Boolean, private val beforeRequest: () -> Unit,
    private val authorityCleared: () -> Unit) {
    private val ui = Handler(Looper.getMainLooper())
    private val io = Executors.newSingleThreadExecutor()
    private var identity = NativeAccount.gateView()
    private var ticket: NativeGateTicket? = null
    private var busyOwner: NativeGateTicket? = null
    private var loaded: CaptureGateLoaded? = null
    private var action: Boolean? = null
    private var reloadRequired = false
    private var uiNonce = 0L
    private var background = false
    private var disposed = false
    private var binding = false
    val pending get() = busyOwner != null
    private fun label(text: String): TextView = TextView(activity).apply {
        this.text = text; textSize = 16f; minHeight = 48; isSaveEnabled = false
        importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO; setPadding(0, 16, 0, 8); column.addView(this)
    }
    private fun control(text: String, action: () -> Unit): Button = Button(activity).apply {
        this.text = text; minHeight = 48; isSaveEnabled = false; importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO
        setOnClickListener { action() }; column.addView(this)
    }
    private val help = label("Capture admission · read + control required, not ownership. Stop-first NEW TRACK admission only, not live pause, handoff or resuming an existing stream. Stop every track and wait for ended before Save. Resume never starts a microphone; explicitly Start a NEW track afterward.")
    private val info = label("No gate loaded. Explicit Load only; no automatic GET or model preflight.")
    private val scope = label("Gate version / paused / boundary · read-only").apply { setTextIsSelectable(true) }
    private val load = control("Load / Reload capture admission · discard confirmation") { load() }
    private val actionLabel = label("Choose action · independent of loaded policy")
    private val choices = arrayOf("Choose Pause or Resume", "Pause NEW TRACK admission", "Resume NEW TRACK admission · explicit Start still required")
    private val actionPicker = Spinner(activity).apply {
        minimumHeight = 48; isSaveEnabled = false; importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO
        contentDescription = actionLabel.text
        adapter = ArrayAdapter(activity, android.R.layout.simple_spinner_item, choices).also {
            it.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item)
        }
        column.addView(this)
    }
    private val confirmation = CheckBox(activity).apply {
        text = "I confirm the chosen stop-first NEW TRACK admission change for this loaded session/version"
        minHeight = 48; isSaveEnabled = false; importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO; column.addView(this)
    }
    private val save = control("Save capture admission · loaded independent gate version") { save() }
    private val cancel = control("Cancel capture admission · discard memory") { clear("Gate cancelled; any submitted change may have committed. Explicit Load required") }
    init {
        actionPicker.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onNothingSelected(parent: AdapterView<*>?) { if (!binding) { action = null; confirmation.isChecked = false } }
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) {
                if (binding) return
                // A popup opened before another operation cannot change a pending gate draft.
                if (!idle() || pending || reloadRequired) { restoreChoice(); return }
                val next = when (position) { 1 -> true; 2 -> false; else -> null }
                if (action != next) { action = next; confirmation.isChecked = false }
                render()
            }
        }
        confirmation.setOnClickListener { render() }
        render() // Rendering/mount never loads anything.
    }
    private fun idle() = !disposed && !background && !activity.isDestroyed && activityIdle() && identity.available &&
        !NativeAccount.active && !NativeState.active && NativeState.sourceIdle
    private fun restoreChoice() {
        val position = when (action) { true -> 1; false -> 2; null -> 0 }
        if (actionPicker.selectedItemPosition != position) { binding = true; actionPicker.setSelection(position); binding = false }
    }
    fun render() {
        if (disposed) return
        val now = NativeAccount.gateView()
        if (!identity.sameIdentity(now) || (identity.available && !now.available)) {
            // Do not erase a producer's current resource/credential failure before its authority publication arrives.
            loaded = null; action = null; confirmation.isChecked = false; reloadRequired = false; restoreChoice()
            scope.text = "No gate loaded"; identity = now
            if (busyOwner != null) { load.isEnabled = false; save.isEnabled = false; actionPicker.isEnabled = false; confirmation.isEnabled = false; return }
            clear("Identity/session/read/control/source changed; gate memory cleared")
        }
        identity = NativeAccount.gateView()
        val owner = ticket; val baseline = loaded
        if (!pending && baseline != null && owner != null && !NativeAccount.gatePrivateAllowed(owner, baseline)) {
            clear("Gate baseline expired or authority changed; explicit Load required")
        }
        val enabled = idle() && !pending
        load.isEnabled = enabled && NativeAccount.gateCanLoad()
        actionPicker.isEnabled = enabled && loaded != null && !reloadRequired
        confirmation.isEnabled = enabled && loaded != null && action != null && !reloadRequired
        val value = loaded; val selectedAction = action; val current = ticket
        save.isEnabled = enabled && !reloadRequired && value != null && current != null && selectedAction != null &&
            selectedAction != value.document.paused && confirmation.isChecked && NativeAccount.gateCanSave(current, value)
        cancel.isEnabled = !disposed // Cancel/Logout/Stop always remain escape routes.
        // No setSelection/show/document replacement during ordinary same-scope rendering or polling.
    }
    fun clear(notice: String = "Gate memory cleared; explicit Load required") {
        ticket?.operation?.cancel(); NativeAccount.cancelGate(ticket); ticket = null; busyOwner = null
        uiNonce += 1; loaded = null; action = null; reloadRequired = false; confirmation.isChecked = false; restoreChoice()
        scope.text = "No gate loaded"; info.text = notice; identity = NativeAccount.gateView()
    }
    fun stop() { background = true; clear("Background: gate memory cleared; explicit Load required") }
    fun resume() { background = false; render() } // No GET on foreground/onAppear.
    fun close() { clear(); disposed = true; io.shutdownNow() }
    private fun load() {
        if (!idle() || pending || !NativeAccount.gateCanLoad()) return
        beforeRequest(); clear(); dispatch(false, null, null)
    }
    private fun save() {
        if (!idle() || pending || reloadRequired) return
        val baseline = loaded ?: return; val owner = ticket ?: return; val paused = action ?: return
        if (!NativeAccount.gateCanSave(owner, baseline)) return
        val mutation = try { CaptureGate.mutation(baseline, paused, confirmation.isChecked) } catch (_: Exception) {
            info.text = "Invalid action/confirmation/version; no HTTP. Choose the opposite state and confirm"; return
        }
        beforeRequest(); dispatch(true, baseline, mutation)
    }
    private fun show(value: CaptureGateLoaded, saved: Boolean) {
        loaded = value; reloadRequired = saved; confirmation.isChecked = false
        if (!saved) { action = null; restoreChoice() }
        val document = value.document
        scope.text = "Workspace: " + value.tenantId + " · session: " + document.sessionId +
            "\nGate version: " + document.version + " · paused=" + document.paused + "\nBoundary: " + document.scope +
            "\nRequires explicit Start: " + document.requiresExplicitStart + " · after all tracks ended: " + document.appliesAfterAllTracksEnded
        info.text = if (saved) "Verified server receipt. Save blocked until explicit Load. Capture authority invalidated: explicit fresh server snapshot is required before Start; no source started."
            else "Validated gate loaded. Completed sessions are read-only; Save requires fresh selected-session hints, local idle and all tracks ended. Gate version is NOT session metadata version."
    }
    private fun dispatch(saving: Boolean, baseline: CaptureGateLoaded?, mutation: CaptureGateMutation?) {
        val operation = try { NativeAccount.beginGate(saving, baseline) } catch (failure: Exception) {
            info.text = CaptureGate.message((failure as? CaptureGateFailure)?.kind ?: CaptureGateError.UNAVAILABLE); render(); return
        }
        val capturedIdentity = NativeAccount.gateView(); ticket = operation; busyOwner = operation; val nonce = ++uiNonce
        if (saving) { reloadRequired = true; confirmation.isChecked = false }
        info.text = "Gate request pending; other account/source actions blocked. Cancel/Logout/Stop remain available"; render()
        io.execute {
            var value: CaptureGateLoaded? = null; var failed: Exception? = null
            try {
                check(NativeAccount.gateCurrent(operation)) { "Gate superseded before dispatch" }
                value = if (saving) operation.api.saveGate(operation.operation, requireNotNull(baseline), requireNotNull(mutation))
                    else operation.api.loadGate(operation.operation)
                if (saving) NativeAccount.gateSaved(operation)
            } catch (failure: Exception) {
                failed = failure; NativeAccount.gateFailure(operation, failure) // Authority before ordinary UI filtering.
            } finally { NativeAccount.finishGate(operation) }
            ui.post {
                // Producer current 401/resource denial survives API self-cancel and render/Cancel nonce changes.
                if (failed != null && NativeAccount.gateFailureCurrent(operation)) {
                    authorityCleared(); clear(CaptureGate.message((failed as? CaptureGateFailure)?.kind ?: CaptureGateError.UNAVAILABLE)); render(); return@post
                }
                if (disposed || background || activity.isDestroyed || nonce != uiNonce || ticket !== operation) return@post
                if (busyOwner === operation) busyOwner = null
                if (!capturedIdentity.sameIdentity(NativeAccount.gateView()) || !NativeAccount.gateCurrent(operation)) { clear("Gate scope changed; private memory cleared"); render(); return@post }
                val failure = failed
                if (failure != null) {
                    if (saving) { reloadRequired = true; confirmation.isChecked = false }
                    info.text = CaptureGate.message((failure as? CaptureGateFailure)?.kind ?: CaptureGateError.UNAVAILABLE)
                } else show(requireNotNull(value), saving)
                render()
            }
        }
    }
}
