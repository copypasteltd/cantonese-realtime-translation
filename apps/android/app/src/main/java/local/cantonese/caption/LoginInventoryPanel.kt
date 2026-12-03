package local.cantonese.caption

import android.app.Activity
import android.app.AlertDialog
import android.os.Handler
import android.os.Looper
import android.text.Editable
import android.text.InputType
import android.text.TextWatcher
import android.view.View
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import java.util.concurrent.Executors

// Native password control: no saved state, autofill, clipboard transfer or custom persistence.
private class LoginSecureEditText(activity: Activity) : EditText(activity) {
    init {
        inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
        isSaveEnabled = false; importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO
        setSingleLine(true); contentDescription = "Current password · required to revoke only the selected login credential"
    }
}

class LoginInventoryPanel(private val activity: Activity, private val column: LinearLayout,
    private val activityIdle: () -> Boolean, private val beforeRequest: () -> Unit,
    private val accountCleared: () -> Unit) {
    private val ui = Handler(Looper.getMainLooper())
    private val io = Executors.newSingleThreadExecutor()
    private var identity = NativeAccount.inventoryView()
    private var ticket: NativeLoginTicket? = null
    private var busyOwner: NativeLoginTicket? = null
    private var loaded: LoginLoaded? = null
    private var selected: LoginRow? = null
    private var reloadRequired = false
    private var uiNonce = 0L
    private var selectionFence = 0L
    private var background = false
    private var disposed = false
    private var updating = false
    private var rowDialog: AlertDialog? = null
    val pending get() = busyOwner != null
    private val touch = (48 * activity.resources.displayMetrics.density).toInt()
    private fun label(text: String): TextView = TextView(activity).apply {
        this.text = text; textSize = 16f; isSaveEnabled = false; importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO
        setPadding(0, 16, 0, 8); column.addView(this)
    }
    private fun control(text: String, action: () -> Unit): Button = Button(activity).apply {
        this.text = text; minHeight = touch; isSaveEnabled = false; importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO
        setOnClickListener { action() }; column.addView(this)
    }
    private val heading = label("Account login credentials ≠ physical devices · device identity not attested. Cookie/bearer credentials only; no hardware, IP, location, deletion or password recovery.")
    private val info = label("Explicit Load/Refresh only. No workspace/session selection or caption permission required; stop capture first.")
    private val load = control("Load / Refresh login credentials") { loadPage() }
    private val next = control("Next page · replaces this page") { loaded?.page?.nextAfter?.let { loadPage(it) } }
    private val rows = label("No login credentials loaded")
    private val pick = control("Select one loaded login credential") { pickRow() }
    private val targetLabel = label("Selected credential: none")
    private val passwordLabel = label("Current password · verify this account, literal spelling, memory only")
    private val password = LoginSecureEditText(activity).apply { minHeight = touch; textSize = 16f; column.addView(this) }
    private val confirmation = CheckBox(activity).apply {
        text = "I confirm only this selected credential and its issued tracks will be revoked"
        minHeight = touch; isSaveEnabled = false; importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO; column.addView(this)
    }
    private val revoke = control("Revoke selected login credential") { submit() }
    private val cancel = control("Cancel login inventory · clear private memory") { clear("Cancelled; a submitted revocation may have committed. Explicit Refresh required") }
    init {
        confirmation.setOnCheckedChangeListener { _, _ -> render() }
        password.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {}
            override fun afterTextChanged(s: Editable?) { render() }
        })
        render()
    }
    private fun idle() = !disposed && !background && !activity.isDestroyed && activityIdle() &&
        !NativeAccount.active && !NativeState.active && NativeState.sourceIdle && identity.available
    fun render() {
        if (disposed || updating) return
        val now = NativeAccount.inventoryView()
        if (!identity.sameIdentity(now) || (identity.available && !now.available)) clear("Account/source changed; login inventory memory cleared")
        identity = NativeAccount.inventoryView()
        val enabled = idle() && !pending; val baseline = loaded; val owner = ticket
        val canRevoke = enabled && !reloadRequired && baseline != null && owner != null && NativeAccount.inventoryCanRevoke(owner, baseline)
        load.isEnabled = enabled
        next.isEnabled = enabled && !reloadRequired && baseline?.page?.nextAfter != null
        pick.isEnabled = canRevoke && baseline?.page?.rows?.isNotEmpty() == true
        confirmation.isEnabled = canRevoke && selected != null; password.isEnabled = canRevoke && selected != null
        revoke.isEnabled = canRevoke && selected != null && confirmation.isChecked && password.text.isNotEmpty()
        cancel.isEnabled = !disposed
    }
    private fun clearMemory() {
        updating = true
        try {
            loaded = null; selected = null; reloadRequired = false
            password.text.clear(); confirmation.isChecked = false; rowDialog?.dismiss(); rowDialog = null
            rows.text = "No login credentials loaded"; targetLabel.text = "Selected credential: none"
            confirmation.text = "I confirm only this selected credential and its issued tracks will be revoked"
        } finally { updating = false }
    }
    fun clear(notice: String = "Login inventory cleared; explicit Load required") {
        val owner = ticket; ticket = null; busyOwner = null; uiNonce += 1; selectionFence += 1
        NativeAccount.cancelLogins(owner); clearMemory(); info.text = notice; identity = NativeAccount.inventoryView()
    }
    fun stop() { background = true; clear("Background: password/list/selection cleared; explicit Load required") }
    fun resume() { clear("Foreground: password/list/selection cleared; explicit Load required"); background = false; render() }
    fun close() { stop(); disposed = true; io.shutdown() } // Queued fenced tasks still run their payload-wiping finally; no dropped secret closure.
    private fun loadPage(after: String? = null) {
        if (!idle() || pending) return
        val baseline = loaded
        beforeRequest()
        val operation = try { NativeAccount.beginLogins(after, if (after == null) null else baseline) }
        catch (_: Exception) { info.text = "Login inventory unavailable; explicit account login/Refresh required"; return }
        // API has checked the exact loaded cursor before private UI memory is replaced.
        clearMemory(); selectionFence += 1; val nonce = ++uiNonce; ticket = operation; busyOwner = operation
        info.text = "Loading credential page · Cancel/Stop/Logout remain available"; render()
        io.execute {
            var value: LoginLoaded? = null; var error: LoginError? = null
            try {
                check(NativeAccount.inventoryCurrent(operation)) { "Cancelled before dispatch" }
                value = operation.api.loadLogins(operation.operation)
            } catch (failure: Exception) {
                NativeAccount.inventoryFailure(operation, failure); error = (failure as? LoginFailure)?.kind ?: LoginError.INVALID_RESPONSE
            }
            ui.post {
                if (disposed || activity.isDestroyed) return@post // NativeAccount already consumed credential authority on IO.
                if (NativeAccount.inventoryClearCurrent(operation)) { accountCleared(); clear(LoginInventory.message(LoginError.REQUIRED)); render(); return@post }
                if (disposed || background || activity.isDestroyed || nonce != uiNonce || ticket !== operation) return@post
                if (busyOwner === operation) busyOwner = null
                if (!NativeAccount.inventoryCurrent(operation)) { clear(); render(); return@post }
                if (value != null) show(requireNotNull(value)) else info.text = LoginInventory.message(error ?: LoginError.FAILED)
                render()
            }
        }
    }
    private fun show(value: LoginLoaded) {
        loaded = value; selected = null; reloadRequired = false; confirmation.isChecked = false; password.text.clear()
        rows.text = if (value.page.rows.isEmpty()) "No credentials on this page" else value.page.rows.joinToString("\n\n") { row ->
            row.loginId + " · " + row.kind + " · current=" + row.isCurrent +
                "\nCreated (Unix seconds): " + (row.createdAt?.toString() ?: "unknown · legacy credential") +
                " · expires (Unix seconds): " + row.expiresAt
        }
        info.text = "Loaded " + value.page.rows.size + " credentials, not devices. Pages replace, not a frozen full list; changes between pages need explicit Refresh. Select one row, then confirm its exact ID."
    }
    private fun pickRow() {
        if (!idle() || pending || reloadRequired) return
        val baseline = loaded ?: return; val owner = ticket ?: return
        if (!NativeAccount.inventoryCanRevoke(owner, baseline)) return
        val fence = selectionFence; val view = identity
        rowDialog = AlertDialog.Builder(activity).setTitle("Select one loaded credential · not a physical device")
            .setItems(baseline.page.rows.map { it.loginId + " · " + it.kind + " · current=" + it.isCurrent }.toTypedArray()) { _, index ->
                if (idle() && !pending && !reloadRequired && loaded === baseline && fence == selectionFence && view.sameIdentity(NativeAccount.inventoryView())) {
                    val row = baseline.page.rows[index]; selected = row; password.text.clear(); confirmation.isChecked = false
                    targetLabel.text = "Selected ID: " + row.loginId + " · " + row.kind + " · current=" + row.isCurrent +
                        if (row.isCurrent) "\nThis revokes this login: all private account/caption memory will clear" else "\nOnly this credential and its issued tracks; this login and other collectors remain"
                    confirmation.text = "I confirm ID " + row.loginId + " · current=" + row.isCurrent + " · selected credential only"
                    render()
                }
            }.setNegativeButton("Cancel", null).show()
    }
    private fun submit() {
        // Clear secure native input immediately, even on validation/gating failure. Never retain a password in a ticket/draft/retry.
        val secret = password.text.toString(); password.text.clear()
        if (!idle() || pending || reloadRequired) return
        val baseline = loaded ?: return; val target = selected ?: return; val owner = ticket ?: return
        if (!NativeAccount.inventoryCanRevoke(owner, baseline)) return
        val confirmed = confirmation.isChecked; confirmation.isChecked = false
        val payload = try { LoginInventory.revokeBody(baseline, target, secret, confirmed) }
        catch (_: Exception) { info.text = LoginInventory.message(LoginError.INVALID_REQUEST); render(); return }
        beforeRequest()
        val operation = try { NativeAccount.beginLogins(loaded = baseline, target = target) }
        catch (_: Exception) { payload.fill(0); info.text = LoginInventory.message(LoginError.RELOAD_REQUIRED); render(); return }
        ticket = operation; busyOwner = operation; reloadRequired = true; val nonce = ++uiNonce
        info.text = "Revocation submitted once; password cleared. No retry. Cancel cannot undo a committed revocation"; render()
        // Only temporary serialized transport bytes enter this queue. Predispatch ticket fence and finally wipe apply on every outcome.
        io.execute {
            var value: LoginRevocation? = null; var error: LoginError? = null
            try {
                check(NativeAccount.inventoryCurrent(operation)) { "Cancelled before dispatch" }
                value = operation.api.revokeLogin(operation.operation, payload)
                NativeAccount.inventoryRevoked(operation, requireNotNull(value)) // Same account self authority BEFORE UI nonce/cancel/SID filters.
            } catch (failure: Exception) {
                NativeAccount.inventoryFailure(operation, failure); error = (failure as? LoginFailure)?.kind ?: LoginError.FAILED
            } finally { payload.fill(0) }
            ui.post {
                if (disposed || activity.isDestroyed) return@post // NativeAccount already consumed credential authority on IO.
                if (NativeAccount.inventoryClearCurrent(operation)) { accountCleared(); clear("Login invalidated; all private account memory cleared. Login explicitly to continue"); render(); return@post }
                if (disposed || background || activity.isDestroyed || nonce != uiNonce || ticket !== operation) return@post
                if (busyOwner === operation) busyOwner = null
                if (!NativeAccount.inventoryCurrent(operation)) { clear(); render(); return@post }
                clearMemory(); reloadRequired = true
                info.text = if (value != null) "200 verified: selected credential revoked; this login preserved. Explicit Refresh required" else LoginInventory.message(error ?: LoginError.FAILED)
                render()
            }
        }
    }
}
