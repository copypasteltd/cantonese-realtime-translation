package local.cantonese.caption

import android.app.Activity
import android.app.AlertDialog
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import java.util.concurrent.Executors

/** Plain native private text controls. No automatic history requests, persistence, markup or links. */
class TranscriptContentPanel(private val activity: Activity, private val column: LinearLayout,
    private val activityIdle: () -> Boolean, private val cancelPendingStart: () -> Unit) {
    private val ui = Handler(Looper.getMainLooper())
    private val io = Executors.newSingleThreadExecutor()
    private var identity = NativeAccount.contentView()
    private var selection: String? = null
    private var selectionFence = 0L
    private var uiNonce = 0L
    private var ticket: NativeContentTicket? = null
    private var busyOwner: NativeContentTicket? = null
    private var loaded: ContentHistory? = null
    private var page: ContentSearchPage? = null
    private var reloadRequired = false
    private var disposed = false
    private var background = false
    val pending get() = busyOwner != null
    private val controls = mutableListOf<Button>()
    private fun label(text: String): TextView = TextView(activity).apply {
        this.text = text; textSize = 16f; minHeight = 48; isSaveEnabled = false
        importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO; setPadding(0, 12, 0, 8); column.addView(this)
    }
    private fun field(text: String, multiline: Boolean = false): EditText {
        val name = label(text)
        return EditText(activity).apply {
            minHeight = 48; textSize = 16f; isSaveEnabled = false
            importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS or
                (if (multiline) InputType.TYPE_TEXT_FLAG_MULTI_LINE else 0)
            setSingleLine(!multiline); if (multiline) minLines = 3
            contentDescription = name.text; column.addView(this)
        }
    }
    private fun control(text: String, action: () -> Unit): Button = Button(activity).apply {
        this.text = text; minHeight = 48; isSaveEnabled = false; setOnClickListener { action() }; column.addView(this); controls.add(this)
    }
    private val info = label("Owner transcript content · explicit Load/Reload/Search and page commands only. History pages replace up to 20 rows each; page hints never prove totals. Latest reviewed baseline is independent of the displayed page. Legacy initial history is limited to 200 rows each.")
    private val segment = field("Safe segment ID · ASCII letters/digits/_/- · 1–128; Select does not load")
    private val selectButton = control("Select segment ID") { selectId(segment.text.toString()) }
    private val durableButton = control("Pick durable/current caption segment") { pickDurable() }
    private val loadButton = control("Load history") { load() }
    private val reloadButton = control("Reload history · discard draft") { load() }
    private val machine = label("Machine current · read-only").apply { setTextIsSelectable(true) }
    private val revisions = label("Machine revision history · read-only").apply { setTextIsSelectable(true) }
    private val humans = label("Human history · read-only").apply { setTextIsSelectable(true) }
    private val machinePrevious = control("Previous machine history page") { historyPage(true, false) }
    private val machineNext = control("Next machine history page") { historyPage(true, true) }
    private val humanPrevious = control("Previous human history page") { historyPage(false, false) }
    private val humanNext = control("Next human history page") { historyPage(false, true) }
    private val effective = label("Effective reviewed baseline · read-only").apply { setTextIsSelectable(true) }
    private val source = field("Human source override · memory only", true)
    private val translation = field("Human translation override · untouched fields follow machine", true)
    private val reason = field("Optional reason · empty omitted; whitespace-only rejected", true)
    private val saveButton = control("Save changed human text") { save() }
    private val query = field("Literal search · 1–500 Unicode codepoints · no trimming or normalization")
    private val searchButton = control("Search literal") { search(query.text.toString(), 0) }
    private val prevButton = control("Previous search page") { page?.let { search(it.query, maxOf(0, it.offset - TranscriptContent.SEARCH_LIMIT)) } }
    private val nextButton = control("Next search page") { page?.takeIf { it.canNext }?.let { search(it.query, it.nextOffset) } }
    private val matches = label("Search results · no page loaded").apply { setTextIsSelectable(true) }
    private val pickButton = control("Pick current search result · Select then explicit Load") { pickResult() }
    private val cancelButton = control("Cancel content · discard private memory") { clear("Content cancelled; private memory discarded") }
    init { render() }

    private fun idle(): Boolean = !disposed && !background && !activity.isDestroyed && activityIdle() &&
        !NativeAccount.active && !NativeState.active && NativeState.sourceIdle && identity.available
    fun render() {
        if (disposed) return
        val now = NativeAccount.contentView()
        if (!identity.sameIdentity(now) || (identity.available && !now.available)) {
            val owner = busyOwner
            if (owner != null && NativeAccount.contentFailureCurrent(owner)) {
                clear("Content authority rejected (" + owner.authorityStatus + "); private state cleared. Explicit recovery required")
            } else if (owner != null && identity.api === now.api && identity.epoch == now.epoch &&
                now.generation == (identity.generation ?: -2L) + 1 && now.sessionId == null) {
                // API already cleared a known authority response; account catch/publication is next. Wipe UI NOW,
                // but keep the exact owned selection fence so self-cancellation cannot erase its typed error.
                clearSegmentMemory(); page = null; matches.text = "Search results cleared"; segment.text.clear(); query.text.clear()
                controls.forEach { it.isEnabled = false }; source.isEnabled = false; translation.isEnabled = false; reason.isEnabled = false
                cancelButton.isEnabled = true; return
            } else clear("Identity/session/source changed; private content cleared")
        }
        identity = NativeAccount.contentView()
        val editing = loaded; val current = ticket
        if (editing != null && current != null && !pending && (!NativeAccount.contentCurrent(current) || (!NativeAccount.contentCanEdit(current, editing) && source.isEnabled))) {
            clear("Read/owner/edit access expired or changed; private content cleared")
        }
        val enabled = idle() && !pending
        controls.forEach { it.isEnabled = enabled }
        segment.isEnabled = enabled; query.isEnabled = enabled
        val history = loaded; val owner = ticket
        val canEdit = enabled && history != null && owner != null && NativeAccount.contentCanEdit(owner, history)
        source.isEnabled = canEdit; translation.isEnabled = canEdit; reason.isEnabled = canEdit
        // A conflict leaves selectable, copyable draft text but blocks saving until explicit Reload.
        source.setTextIsSelectable(true); translation.setTextIsSelectable(true); reason.setTextIsSelectable(true)
        saveButton.isEnabled = canEdit && !reloadRequired && NativeAccount.contentCanSave(requireNotNull(owner), requireNotNull(history))
        val pin = history?.historyPage
        val canPage = enabled && !reloadRequired && history != null && owner != null && NativeAccount.contentCanPage(owner, history)
        machinePrevious.isEnabled = canPage && pin?.machinePrevious != null; machineNext.isEnabled = canPage && pin?.machineNext != null
        humanPrevious.isEnabled = canPage && pin?.humanPrevious != null; humanNext.isEnabled = canPage && pin?.humanNext != null
        loadButton.isEnabled = enabled && selection != null; reloadButton.isEnabled = enabled && selection != null
        prevButton.isEnabled = enabled && (page?.offset ?: 0) > 0
        nextButton.isEnabled = enabled && page?.canNext == true
        pickButton.isEnabled = enabled && page?.rows?.isNotEmpty() == true
        // Cancel/Logout/Stop are escape hatches even while a source or request owns other controls.
        cancelButton.isEnabled = !disposed
    }
    private fun clearSegmentMemory() {
        loaded = null; reloadRequired = false; source.text.clear(); translation.text.clear(); reason.text.clear()
        machine.text = "Machine current · read-only"; revisions.text = "Machine revision history · read-only"
        humans.text = "Human history · read-only"; effective.text = "Effective reviewed baseline · read-only"
    }
    private fun cancelOwned() {
        ticket?.operation?.cancel(); NativeAccount.cancelContent(ticket); ticket = null; busyOwner = null; uiNonce += 1
    }
    fun clear(notice: String = "Private content cleared") {
        cancelOwned(); selectionFence += 1; selection = null; clearSegmentMemory(); page = null
        segment.text.clear(); query.text.clear(); matches.text = "Search results · no page loaded"; info.text = notice
        identity = NativeAccount.contentView()
    }
    fun stop() { background = true; clear("Background: private history, draft and owned request cleared") }
    fun resume() { background = false; render() } // No HTTP.
    fun close() { clear("Activity destroyed; private content cleared"); disposed = true; io.shutdownNow() }
    private fun selectId(id: String) {
        if (!idle() || pending) return
        val safe = try { TranscriptContent.id(id) } catch (_: Exception) { info.text = "Invalid safe ASCII segment ID"; return }
        cancelPendingStart(); cancelOwned(); selectionFence += 1; clearSegmentMemory()
        selection = safe; segment.setText(safe); info.text = "Segment selected. Press Load explicitly"; render()
    }
    private fun pickDurable() {
        if (!idle() || pending) return
        val view = identity; val fence = selectionFence; val ids = NativeAccount.durableContentIds()
        if (ids.isEmpty()) { info.text = "No durable current caption IDs; use a safe ID or explicit Search"; return }
        AlertDialog.Builder(activity).setTitle("Durable/current segment IDs · no partials")
            .setItems(ids.toTypedArray()) { _, index -> if (idle() && !pending && fence == selectionFence && view.sameIdentity(NativeAccount.contentView())) selectId(ids[index]) }
            .setNegativeButton("Cancel", null).show()
    }
    private fun pickResult() {
        if (!idle() || pending) return
        val selectedPage = page ?: return; val view = identity; val fence = selectionFence
        AlertDialog.Builder(activity).setTitle("Current literal search page · safe segment IDs")
            .setItems(selectedPage.rows.map { it.segmentId }.toTypedArray()) { _, index ->
                if (idle() && !pending && page === selectedPage && fence == selectionFence && view.sameIdentity(NativeAccount.contentView())) selectId(selectedPage.rows[index].segmentId)
            }.setNegativeButton("Cancel", null).show()
    }
    private fun showHistory(value: ContentHistory, preserveDraft: Boolean = false) {
        loaded = value; if (!preserveDraft) reloadRequired = false
        fun text(row: ContentMachine) = row.segmentId + " · r" + row.revision + "/source r" + row.sourceRevision +
            " · " + row.startMs + "–" + row.endMs + "ms\n" + row.sourceText + "\n" + (row.translatedText ?: "")
        machine.text = "Machine current · read-only\n" + text(value.machine)
        revisions.text = "Machine revision history · numeric database row IDs · read-only\n" + value.history.joinToString("\n\n") { "Row " + it.rowId + "\n" + text(it.machine) }
        humans.text = "Human history · read-only\n" + value.humanEdits.joinToString("\n\n") { "Row " + it.rowId + " · edit " + it.editVersion + "\n" + (it.sourceText ?: "[follows machine]") + "\n" + (it.translatedText ?: "[follows machine]") + "\n" + (it.reason ?: "") }
        effective.text = "Effective baseline · edit " + value.editVersion + " · read-only\n" + value.effectiveSource + "\n" + value.effectiveTranslation
        if (!preserveDraft) { source.setText(value.effectiveSource); translation.setText(value.effectiveTranslation); reason.text.clear() }
    }
    private fun load() {
        if (!idle() || pending) return
        val seg = selection ?: return
        cancelPendingStart(); cancelOwned(); selectionFence += 1; clearSegmentMemory()
        dispatch(ContentKind.LOAD, seg, null, { it.api.loadContent(it.operation) }) { value ->
            showHistory(value); info.text = "Validated history loaded; machine remains read-only. Save needs fresh owner/read/edit rights"
        }
    }
    private fun historyPage(machineRows: Boolean, next: Boolean) {
        if (!idle() || pending || reloadRequired) return
        val baseline = loaded ?: return; val owner = ticket ?: return; val pin = baseline.historyPage ?: return
        if (!NativeAccount.contentCanPage(owner, baseline)) return
        val cursor = (if (machineRows) { if (next) pin.machineNext else pin.machinePrevious }
            else { if (next) pin.humanNext else pin.humanPrevious }) ?: return
        val request = ContentHistoryRequest(if (machineRows) cursor else pin.machineAfter,
            if (machineRows) pin.humanAfter else cursor, pin.version)
        cancelPendingStart()
        dispatch(ContentKind.PAGE, baseline.segmentId, baseline, { it.api.pageContent(it.operation, baseline, request) }) { value ->
            showHistory(value, preserveDraft = true)
            info.text = "Validated same-pin history page replaced (up to 20 each); draft unchanged. Page hints do not prove totals"
        }
    }
    private fun search(literal: String, offset: Int) {
        if (!idle() || pending) return
        try { TranscriptContent.query(literal); TranscriptContent.offset(offset) } catch (_: Exception) { info.text = "Invalid literal query or offset"; return }
        cancelPendingStart(); cancelOwned(); selectionFence += 1; selection = null; segment.text.clear(); clearSegmentMemory()
        page = null; matches.text = "Searching explicit page · old page cleared"
        dispatch(ContentKind.SEARCH, null, null, { it.api.searchContent(it.operation, literal, offset) }) { value ->
            page = value; matches.text = "Search page · offset " + value.offset + " · " + value.rows.size + "/50\n" +
                value.rows.joinToString("\n\n") { it.segmentId + "\n" + it.sourceText + "\n" + (it.translatedText ?: "") }
            info.text = "Literal search page replaced; full page does not prove another page exists"
        }
    }
    private fun save() {
        if (!idle() || pending || reloadRequired) return
        val history = loaded ?: return; val owner = ticket ?: return
        if (!NativeAccount.contentCanSave(owner, history)) return
        val draftSource = source.text.toString(); val draftTranslation = translation.text.toString(); val draftReason = reason.text.toString()
        // Preflight is pure local validation; over 64KiB sends NO authority GET/POST. Draft is retained.
        try { TranscriptContent.encodedPatch(history, draftSource, draftTranslation, draftReason) }
        catch (_: Exception) { info.text = "Save validation failed: change meaningful text, check 20000/1000 codepoint limits and 65536 UTF-8 JSON-byte budget. Draft retained; no HTTP"; return }
        cancelPendingStart()
        dispatch(ContentKind.SAVE, history.segmentId, history, { it.api.saveContent(it.operation, history, draftSource, draftTranslation, draftReason) }) { value ->
            showHistory(value); reloadRequired = value.historyPage != null
            info.text = "201 validated human row saved at edit " + value.editVersion + "; machine original unchanged" +
                (if (reloadRequired) "; history pin invalidated. Explicit Reload before page/Save; displayed page was not appended" else "")
        }
    }
    @Suppress("UNCHECKED_CAST")
    private fun <T> dispatch(kind: ContentKind, seg: String?, baseline: ContentHistory?, work: (NativeContentTicket) -> T, publish: (T) -> Unit) {
        val capturedIdentity = NativeAccount.contentView(); val fence = selectionFence
        val operation = try { NativeAccount.beginContent(kind, seg, baseline) }
        catch (_: Exception) { info.text = "Content unavailable; explicit Load/Reload or account recovery required"; render(); return }
        ticket = operation; busyOwner = operation; val nonce = ++uiNonce
        info.text = "Content request in progress · Cancel remains available"; render()
        io.execute {
            var value: T? = null; var failed: Exception? = null
            try {
                // Ticket was captured synchronously before enqueue; stale queued tasks never begin/adopt a new nonce.
                check(NativeAccount.contentCurrent(operation)) { "Content superseded before dispatch" }
                value = work(operation)
            } catch (failure: Exception) { failed = failure; NativeAccount.contentFailure(operation, failure) }
            ui.post {
                if (disposed || background || activity.isDestroyed || fence != selectionFence) return@post
                // Known authority first: exact account/GEN/tenant/SID + selection fence, NOT our cancelled flag or ordinary nonce.
                if (failed != null && NativeAccount.contentFailureCurrent(operation)) {
                    val status = (failed as? NativeApi.HTTPRejected)?.status
                    clear("Content authority rejected (" + status + "); private state cleared. Explicit account/selection recovery required")
                    render(); return@post
                }
                if (nonce != uiNonce || ticket !== operation || !capturedIdentity.sameIdentity(NativeAccount.contentView()) || !NativeAccount.contentCurrent(operation)) return@post
                if (busyOwner === operation) busyOwner = null
                val failure = failed
                if (failure != null) {
                    if (failure is NativeApi.ContentHistoryChanged) {
                        reloadRequired = true
                        info.text = "409 history changed: current page/history/draft/baseline retained and copyable; Save and page blocked until explicit Reload"
                    } else if (kind == ContentKind.SAVE) {
                        reloadRequired = true
                        info.text = if ((failure as? NativeApi.HTTPRejected)?.status == 409)
                            "409 edit conflict: draft/baseline retained and copyable; Save blocked until explicit Reload"
                        else "Save not confirmed: draft/baseline retained and copyable; no retry. Explicit Reload required"
                    } else info.text = if (kind == ContentKind.PAGE) "Page not replaced: malformed response or network failure; current page and exact draft retained. Explicit retry only"
                        else "Content not loaded; malformed/oversized history, response, or network failure. Explicit retry only"
                } else { publish(value as T) }
                render()
            }
        }
    }
}
