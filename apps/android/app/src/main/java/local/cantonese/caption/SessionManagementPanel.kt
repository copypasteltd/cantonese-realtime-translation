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

// Plain native text. Only the explicitly chosen card is held in process memory; never saved as Activity state.
class SessionManagementPanel(private val activity: Activity, private val column: LinearLayout,
    private val activityIdle: () -> Boolean, private val beforeRequest: () -> Unit,
    private val contentExpired: () -> Unit) {
    private val ui = Handler(Looper.getMainLooper())
    private val io = Executors.newSingleThreadExecutor()
    private var identity = NativeAccount.managementView()
    private var ticket: NativeManagementTicket? = null
    private var busyOwner: NativeManagementTicket? = null
    private var loaded: ManagementLoaded? = null
    private var selection: ManagementCard? = null
    private var selectedRole: ManagementRole? = null
    private var draftRole: SessionRole? = null
    private var draftMode: GlossaryMode? = null
    private var newRole = false
    private var reloadRequired = false
    private var uiNonce = 0L
    private var selectionFence = 0L
    private var background = false
    private var disposed = false
    val pending get() = busyOwner != null
    private val controls = mutableListOf<Button>()
    private fun label(text: String): TextView = TextView(activity).apply {
        this.text = text; textSize = 16f; minHeight = 48; isSaveEnabled = false
        importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO; setPadding(0, 16, 0, 8); column.addView(this)
    }
    private fun field(text: String, multiline: Boolean = false): EditText {
        val name = label(text)
        return EditText(activity).apply {
            minHeight = 48; textSize = 16f; isSaveEnabled = false; importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS or
                (if (multiline) InputType.TYPE_TEXT_FLAG_MULTI_LINE else 0)
            setSingleLine(!multiline); if (multiline) minLines = 3
            contentDescription = name.text; column.addView(this); setTextIsSelectable(true)
        }
    }
    private fun control(text: String, action: () -> Unit): Button = Button(activity).apply {
        this.text = text; minHeight = 48; isSaveEnabled = false; importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO
        setOnClickListener { action() }; column.addView(this); controls.add(this)
    }
    private fun checkbox(text: String): CheckBox = CheckBox(activity).apply {
        this.text = text; minHeight = 48; isSaveEnabled = false; importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO; column.addView(this)
    }
    private val info = label("Session-owner management · one explicitly loaded card at a time. Roles, session glossary and retention metadata only. Workspace membership and workspace glossary editing are outside this panel.")
    private val scope = label("No card loaded").apply { setTextIsSelectable(true) }
    private val loadRoles = control("Load session roles") { load(ManagementCard.ROLES) }
    private val loadGlossary = control("Load session glossary") { load(ManagementCard.GLOSSARY) }
    private val loadRetention = control("Load retention metadata · available after content expiry") { load(ManagementCard.RETENTION) }
    private val reload = control("Reload selected card · discard draft") { selection?.let { load(it) } }
    private val document = label("Validated card · read-only").apply { setTextIsSelectable(true) }
    private val previousRoles = control("Previous roles") { page(RolePageDirection.PREVIOUS) }
    private val nextRoles = control("Next roles") { page(RolePageDirection.NEXT) }
    private val rolePageHint = label("One current role page, at most 20 rows; not a member directory. Locate the intended page before Save; an off-page tuple uses expected version 0 and may conflict.")
    private val pickRow = control("Pick loaded role row · use its version") { pickRoleRow() }
    private val newRow = control("New user + role · expected version 0") { beginNewRole() }
    private val userId = field("Role user ID · ASCII letters/digits/_/- · 1–128")
    private val userIdKeyListener = userId.keyListener
    private val pickRole = control("Pick capability: viewer / collector / controller") { pickCapability() }
    private val revoked = checkbox("Revoke selected capability (unchecked = grant)")
    private val confirmation = checkbox("I explicitly confirm this user and capability grant/revoke scope")
    private val pickMode = control("Choose glossary mode: Inherit / Override") { pickGlossaryMode() }
    private val glossary = field("Override terms · one source TAB target per line; empty Override means []", true)
    private val glossaryKeyListener = glossary.keyListener
    private val glossaryRules = label("Inherit sends null; Override with no rows sends []. Preserve spelling. Up to 50 pairs, 1–80 Unicode codepoints per term, 4000 total. NFKC is validation only. ASCII duplicates checked locally; full Unicode casefold collisions remain server authority. Hashes are syntax checked only; no authenticity claim. Applies to future_segments only; existing captions are unchanged.")
    private val days = field("Retention days · canonical decimal 0–365")
    private val retentionRules = label("0 = completion TTL + 60 seconds; data is still stored in SQLite. Other days expire from session creation and may expire immediately. Logical local_sqlite_content only; database backups, exported files, object storage and physical SQLite erasure need separate contracts. No physical/WAL erasure or exported-copy recall claim. Original audio is not stored.")
    private val save = control("Save selected card · fresh owner/read + idle + ended tracks") { save() }
    private val cancel = control("Cancel management · discard private memory") { clear("Management cancelled; private memory discarded") }
    init {
        userId.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) { confirmation.isChecked = false }
            override fun afterTextChanged(s: Editable?) {}
        })
        revoked.setOnCheckedChangeListener { _, _ -> confirmation.isChecked = false }
        confirmation.setOnClickListener { render() }
        render()
    }
    private fun idle(): Boolean = !disposed && !background && !activity.isDestroyed && activityIdle() &&
        !NativeAccount.active && !NativeState.active && NativeState.sourceIdle && identity.available
    private fun setVisible(view: View, shown: Boolean) { view.visibility = if (shown) View.VISIBLE else View.GONE }
    fun render() {
        if (disposed) return
        val now = NativeAccount.managementView()
        if (!identity.sameIdentity(now) || (identity.available && !now.available)) {
            val owner = busyOwner
            if (owner != null && NativeAccount.managementFailureCurrent(owner)) {
                contentExpired(); clear("Management authority rejected (" + owner.authorityStatus + "); private state cleared. Explicit recovery required")
                return
            }
            if (owner != null && identity.api === now.api && identity.epoch == now.epoch &&
                now.generation == (identity.generation ?: -2L) + 1 && now.sessionId == null) {
                // Clear private controls immediately without cancelling the pending generation-marked authority publication.
                clearMemory(); controls.forEach { it.isEnabled = false }; cancel.isEnabled = true; return
            }
            clear("Identity/session/source changed; management memory cleared")
        }
        identity = NativeAccount.managementView()
        val owner = ticket; val baseline = loaded
        if (baseline != null && owner != null && !NativeAccount.managementPrivateAllowed(owner, baseline)) {
            clear("Owner/read authority changed or expired; private management memory cleared")
        }
        val enabled = idle() && !pending
        controls.forEach { it.isEnabled = enabled }
        val current = loaded; val card = current?.document?.card
        val roles = card == ManagementCard.ROLES; val terms = card == ManagementCard.GLOSSARY; val policy = card == ManagementCard.RETENTION
        listOf(previousRoles, nextRoles, rolePageHint, pickRow, newRow, userId, pickRole, revoked, confirmation).forEach { setVisible(it, roles) }
        if (roles && current != null && android.os.SystemClock.elapsedRealtime() >= current.deadline) reloadRequired = true
        previousRoles.isEnabled = enabled && roles && !reloadRequired && current != null && owner != null &&
            NativeAccount.managementCanPage(owner, current, RolePageDirection.PREVIOUS)
        nextRoles.isEnabled = enabled && roles && !reloadRequired && current != null && owner != null &&
            NativeAccount.managementCanPage(owner, current, RolePageDirection.NEXT)
        listOf(pickMode, glossary, glossaryRules).forEach { setVisible(it, terms) }
        listOf(days, retentionRules).forEach { setVisible(it, policy) }
        userId.isEnabled = enabled && roles
        userId.keyListener = if (enabled && roles && newRole && !reloadRequired) userIdKeyListener else null
        pickRole.isEnabled = enabled && roles && newRole && !reloadRequired
        pickRow.isEnabled = enabled && roles && !reloadRequired; newRow.isEnabled = enabled && roles && !reloadRequired
        revoked.isEnabled = enabled && roles && (selectedRole != null || draftRole != null) && !reloadRequired
        confirmation.isEnabled = enabled && roles && (selectedRole != null || draftRole != null) && !reloadRequired
        pickMode.isEnabled = enabled && terms && !reloadRequired
        glossary.isEnabled = enabled && terms
        glossary.keyListener = if (enabled && terms && draftMode == GlossaryMode.OVERRIDE) glossaryKeyListener else null
        days.isEnabled = enabled && policy
        // Selectable native fields preserve copyable drafts on conflict/uncertainty. No programmatic transfer.
        userId.setTextIsSelectable(true); glossary.setTextIsSelectable(true); days.setTextIsSelectable(true)
        val canSave = enabled && current != null && owner != null && !reloadRequired && NativeAccount.managementCanSave(owner, current)
        save.isEnabled = canSave && (!roles || confirmation.isChecked) && (!terms || draftMode != null)
        reload.isEnabled = enabled && selection != null
        // After a consumed token the SAME card can only be reloaded via its explicit Reload action.
        loadRoles.isEnabled = enabled && !(reloadRequired && selection == ManagementCard.ROLES)
        loadGlossary.isEnabled = enabled && !(reloadRequired && selection == ManagementCard.GLOSSARY)
        loadRetention.isEnabled = enabled && !(reloadRequired && selection == ManagementCard.RETENTION)
        cancel.isEnabled = !disposed
    }
    private fun clearMemory() {
        loaded = null; selectedRole = null; draftRole = null; draftMode = null; newRole = false; reloadRequired = false
        userId.text.clear(); glossary.text.clear(); days.text.clear(); revoked.isChecked = false; confirmation.isChecked = false
        document.text = "Validated card · read-only"; scope.text = "No card loaded"
        pickMode.text = "Choose glossary mode: Inherit / Override"; pickRole.text = "Pick capability: viewer / collector / controller"
    }
    fun clear(notice: String = "Private management memory cleared") {
        ticket?.operation?.cancel(); NativeAccount.cancelManagement(ticket); ticket = null; busyOwner = null
        uiNonce += 1; selectionFence += 1; selection = null; clearMemory(); info.text = notice
        identity = NativeAccount.managementView()
    }
    fun stop() { background = true; clear("Background: management memory cleared; explicit Load required") }
    fun resume() { clear("Foreground: management memory cleared; explicit Load required"); background = false; render() }
    fun close() { clear(); disposed = true; io.shutdownNow() }
    private fun load(card: ManagementCard) {
        if (!idle() || pending) return
        beforeRequest(); clear(); selection = card; selectionFence += 1
        dispatch(card, false, null, { it.api.loadManagement(it.operation) }) { show(it, false) }
    }
    private fun page(direction: RolePageDirection) {
        if (!idle() || pending || reloadRequired || selection != ManagementCard.ROLES) return
        val baseline = loaded ?: return; val owner = ticket ?: return
        if (!NativeAccount.managementCanPage(owner, baseline, direction)) return
        beforeRequest()
        dispatch(ManagementCard.ROLES, false, baseline, { it.api.loadManagement(it.operation) }, pageDirection = direction) {
            show(it, false, preserveRoleDraft = true)
        }
    }
    private fun show(value: ManagementLoaded, saved: Boolean, preserveRoleDraft: Boolean = false) {
        loaded = value; reloadRequired = saved
        scope.text = "Workspace: " + value.tenantId + " · session: " + value.sessionId + " · card: " + value.document.card.name +
            "\nOnly session owners may manage. This client requires local idle plus fresh server idle and every known track ended before any save; stricter than server role rules."
        when (val card = value.document) {
            is ManagementRoles -> {
                document.text = (if (saved) "Confirmed saved role row · Reload before another save or page" else
                    "Loaded role page · " + card.rows.size + " / 20 rows · after=" + requireNotNull(card.page).after) + "\n" +
                    card.rows.joinToString("\n") { it.userId + " · " + it.role.wire + " · revoked=" + it.revoked + " · version=" + it.version }
                if (!saved && preserveRoleDraft) {
                    // Never retain an old row object/CAS. Preserve the literal user/role/action and all other card drafts.
                    val hadRoleDraft = newRole || selectedRole != null || draftRole != null
                    selectedRole = card.rows.find { it.userId == userId.text.toString() && it.role == draftRole }
                    if (hadRoleDraft) newRole = selectedRole == null
                    draftRole?.let { pickRole.text = (if (selectedRole != null) "Loaded capability: " else "New capability: ") + it.wire }
                    confirmation.isChecked = false // Only a successful new page resets confirmation; failure changes no fields.
                } else if (!saved) {
                    selectedRole = null; draftRole = null; newRole = false; userId.text.clear(); confirmation.isChecked = false
                }
            }
            is ManagementGlossary -> {
                document.text = "Session version: " + card.version + " · override=" + card.overrideEnabled + "\nSession hash: " + card.contentHash +
                    "\nEffective: " + card.effectiveVersion + "\nEffective hash: " + card.effectiveHash + "\nBoundary: " + card.appliesTo +
                    "\nEffective terms · read-only\n" + SessionManagement.formatGlossaryText(card.effectiveEntries)
                if (!saved) {
                    draftMode = if (card.overrideEnabled) GlossaryMode.OVERRIDE else GlossaryMode.INHERIT
                    glossary.setText(card.entries?.let { SessionManagement.formatGlossaryText(it) } ?: "")
                    pickMode.text = "Glossary mode: " + draftMode
                }
            }
            is ManagementRetention -> {
                document.text = "Policy version: " + card.version + " · days=" + card.days + "\nExpires at (Unix seconds): " + (card.expiresAt?.toString() ?: "none yet") +
                    "\nexists=" + card.exists + " · completed=" + card.completed + " · expired=" + card.expired + " · blocked=" + card.blocked + " · accessible=" + card.accessible +
                    "\nPolicy metadata remains owner-readable after content expiry; expired policy is read-only."
                if (!saved) days.setText(card.days.toString())
                val owner = ticket
                if (card.contentExpired() && owner != null) {
                    NativeAccount.managementExpiredReceipt(owner, value); contentExpired()
                    info.text = "Expired policy metadata loaded; caption/content/export memory cleared. No content read performed"
                }
            }
        }
        info.text = if (saved) "200 validated server receipt; draft retained. Explicit Reload required before another Save"
            else if (value.document is ManagementRetention && value.document.contentExpired()) "Expired metadata is read-only; private content cleared. Retention metadata GET did not read captions"
            else "Validated card loaded. Explicit scope/mode selection and fresh authorization required before Save"
    }
    private fun beginNewRole() {
        if (!idle() || pending || reloadRequired || loaded?.document !is ManagementRoles) return
        selectedRole = null; draftRole = null; newRole = true; userId.text.clear(); revoked.isChecked = false; confirmation.isChecked = false
        pickRole.text = "Pick capability: viewer / collector / controller"; info.text = "New role tuple · expected version 0; choose capability explicitly"; render()
    }
    private fun pickRoleRow() {
        if (!idle() || pending || reloadRequired) return
        val value = loaded ?: return; val rows = (value.document as? ManagementRoles)?.rows ?: return
        val view = identity; val fence = selectionFence
        AlertDialog.Builder(activity).setTitle("Pick loaded user + capability + version")
            .setItems(rows.map { it.userId + " · " + it.role.wire + " · v" + it.version }.toTypedArray()) { _, index ->
                if (idle() && !pending && !reloadRequired && loaded === value && fence == selectionFence && view.sameIdentity(NativeAccount.managementView())) {
                    val row = rows[index]; selectedRole = row; draftRole = row.role; newRole = false; userId.setText(row.userId)
                    revoked.isChecked = row.revoked; confirmation.isChecked = false; pickRole.text = "Loaded capability: " + row.role.wire
                    info.text = "Using loaded role version " + row.version + "; explicitly confirm grant/revoke scope"; render()
                }
            }.setNegativeButton("Cancel", null).show()
    }
    private fun pickCapability() {
        if (!idle() || pending || reloadRequired || !newRole) return
        val value = loaded ?: return; val fence = selectionFence; val options = SessionRole.values()
        AlertDialog.Builder(activity).setTitle("Choose this user's session capability")
            .setItems(arrayOf("viewer · read", "collector · read/capture", "controller · read/control")) { _, index ->
                if (idle() && !pending && !reloadRequired && newRole && loaded === value && fence == selectionFence) {
                    draftRole = options[index]; confirmation.isChecked = false; pickRole.text = "New capability: " + options[index].wire; render()
                }
            }.setNegativeButton("Cancel", null).show()
    }
    private fun pickGlossaryMode() {
        if (!idle() || pending || reloadRequired || loaded?.document !is ManagementGlossary) return
        val value = loaded; val fence = selectionFence
        AlertDialog.Builder(activity).setTitle("Session glossary mode")
            .setItems(arrayOf("Inherit · null · use workspace terms", "Override · [] when empty")) { _, index ->
                if (idle() && !pending && !reloadRequired && loaded === value && fence == selectionFence) {
                    draftMode = if (index == 0) GlossaryMode.INHERIT else GlossaryMode.OVERRIDE
                    pickMode.text = "Glossary mode: " + draftMode; render()
                }
            }.setNegativeButton("Cancel", null).show()
    }
    private fun save() {
        if (!idle() || pending || reloadRequired) return
        val baseline = loaded ?: return; val owner = ticket ?: return
        if (!NativeAccount.managementCanSave(owner, baseline)) return
        val mutation = try {
            when (val card = baseline.document) {
                is ManagementRoles -> {
                    val user = userId.text.toString(); val role = requireNotNull(draftRole)
                    if (newRole) require(card.rows.none { it.userId == user && it.role == role })
                    else require(selectedRole?.let { it.userId == user && it.role == role && card.rows.any { row -> row === it } } == true)
                    SessionManagement.roleMutation(card, user, role, revoked.isChecked, confirmation.isChecked)
                }
                is ManagementGlossary -> SessionManagement.glossaryMutation(card, requireNotNull(draftMode), glossary.text.toString())
                is ManagementRetention -> SessionManagement.retentionMutation(card, days.text.toString())
                else -> throw IllegalArgumentException()
            }
        } catch (_: Exception) {
            info.text = "Validation failed; no HTTP. Check role scope/confirmation, glossary 50/80/4000 limits, canonical days 0–365 and 65536 UTF-8 JSON bytes. Draft retained"; return
        }
        beforeRequest()
        dispatch(baseline.document.card, true, baseline, { it.api.saveManagement(it.operation, baseline, mutation) }) { show(it, true) }
    }
    private fun dispatch(card: ManagementCard, saving: Boolean, baseline: ManagementLoaded?,
        work: (NativeManagementTicket) -> ManagementLoaded, pageDirection: RolePageDirection? = null, publish: (ManagementLoaded) -> Unit) {
        val capturedIdentity = NativeAccount.managementView(); val fence = selectionFence
        val operation = try { NativeAccount.beginManagement(card, saving, baseline, pageDirection) }
        catch (_: Exception) { info.text = "Management unavailable; explicit Reload or account/selection recovery required"; render(); return }
        ticket = operation; busyOwner = operation; val nonce = ++uiNonce
        if (saving || pageDirection != null) reloadRequired = true
        info.text = "Management request in progress · Cancel/Logout/Stop remain available"; render()
        io.execute {
            var value: ManagementLoaded? = null; var failed: Exception? = null
            try {
                check(NativeAccount.managementCurrent(operation)) { "Management superseded before dispatch" }
                value = work(operation)
            } catch (failure: Exception) { failed = failure; NativeAccount.managementFailure(operation, failure) }
            ui.post {
                if (disposed || background || activity.isDestroyed) return@post
                // Current credential 401 can cross a session selection fence; resource failures remain scope bound.
                if (fence != selectionFence && operation.authorityStatus != 401) return@post
                // Generation-marked authority first, bypassing API's own invalidation/cancel/canSave and this operation nonce.
                if (failed != null && NativeAccount.managementFailureCurrent(operation)) {
                    contentExpired(); clear("Management authority rejected (" + operation.authorityStatus + "); private state cleared. Explicit recovery required")
                    render(); return@post
                }
                if (nonce != uiNonce || ticket !== operation || !capturedIdentity.sameIdentity(NativeAccount.managementView())) return@post
                if (busyOwner === operation) busyOwner = null
                if (!NativeAccount.managementCurrent(operation)) { clear("Management scope changed; private state cleared"); render(); return@post }
                val failure = failed
                if (failure != null) {
                    if (saving) {
                        reloadRequired = true
                        info.text = if ((failure as? NativeApi.HTTPRejected)?.status == 409)
                            "409 conflict: draft and loaded version retained and copyable; Save blocked until explicit Reload"
                        else "Save not confirmed: draft and loaded version retained and copyable. No retry or automatic GET; explicit Reload required"
                    } else if (pageDirection != null) {
                        reloadRequired = true
                        info.text = if ((failure as? NativeApi.HTTPRejected)?.status == 409)
                            "409 role directory changed: prior page and typed fields retained; Save and navigation blocked until explicit Reload"
                        else "Role page not loaded: prior page and typed fields retained; Save and navigation blocked until explicit Reload"
                    } else info.text = "Card not loaded: invalid/oversized response or request failure. Explicit Load only"
                } else publish(requireNotNull(value))
                render()
            }
        }
    }
}
