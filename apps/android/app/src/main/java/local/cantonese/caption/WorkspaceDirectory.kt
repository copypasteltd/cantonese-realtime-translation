package local.cantonese.caption

import org.json.JSONArray
import org.json.JSONObject

/** Detached metadata only. A directory never retains a response object or transcript. */
data class WorkspaceRow(val id: String, val name: String, val role: String, val version: Long)
data class SessionPermissions(val read: Boolean, val capture: Boolean, val control: Boolean,
    val owner: Boolean, val export: Boolean, val edit: Boolean)
data class SessionSummary(val id: String, val title: String, val state: String, val completed: Boolean,
    val version: Long, val permissions: SessionPermissions, val capturePaused: Boolean = false)
data class WorkspaceDirectory(val workspaces: List<WorkspaceRow>, val activeTenantId: String)
data class SelectedSessionAccess(val summary: SessionSummary, val tenantId: String, val expiresAt: Double?) {
    val id get() = summary.id
    fun mayCapture(now: Double = System.currentTimeMillis() / 1000.0): Boolean =
        summary.permissions.read && summary.permissions.capture && !summary.capturePaused && !summary.completed &&
        summary.state in setOf("idle", "live") && (expiresAt == null || now < expiresAt)
}

/** Strict org.json inspection, independent of the caption projection validator. */
object DirectoryMetadata {
    private const val MAX_SAFE_INTEGER = 9007199254740991L
    private val SAFE_ID = Regex("[A-Za-z0-9_-]{1,128}")
    fun id(value: Any?): String {
        require(value is String && SAFE_ID.matches(value)) { "Invalid directory metadata" }; return value
    }
    private fun integer(value: Any?): Long {
        require(value is Number && (value is Byte || value is Short || value is Int || value is Long)) { "Invalid directory metadata" }
        val number = value.toLong()
        require(number in 1..MAX_SAFE_INTEGER) { "Invalid directory metadata" }; return number
    }
    private fun text(value: Any?, maximum: Int): String {
        require(value is String && value.codePointCount(0, value.length) <= maximum && value.isNotBlank()) { "Invalid directory metadata" }
        var offset = 0
        while (offset < value.length) {
            val point = value.codePointAt(offset); val kind = Character.getType(point)
            require(kind != Character.CONTROL.toInt() && kind != Character.FORMAT.toInt() && kind != Character.SURROGATE.toInt()) { "Invalid directory metadata" }
            offset += Character.charCount(point)
        }
        return value
    }
    private fun flag(value: Any?): Boolean {
        require(value is Boolean) { "Invalid directory metadata" }; return value
    }
    private fun row(value: Any?): JSONObject {
        require(value is JSONObject) { "Invalid directory metadata" }; return value
    }
    private fun array(value: Any?): JSONArray {
        require(value is JSONArray && value.length() <= 200) { "Invalid directory metadata" }; return value
    }
    private fun tenant(value: JSONObject, currentTenant: String) {
        id(currentTenant)
        // A shared-session projection can omit tenant_id; present null is not omission.
        if (value.has("tenant_id")) require(id(value.opt("tenant_id")) == currentTenant) { "Invalid directory metadata" }
    }
    private fun permissions(value: Any?): SessionPermissions {
        val objectValue = row(value)
        return SessionPermissions(flag(objectValue.opt("read")), flag(objectValue.opt("capture")), flag(objectValue.opt("control")),
            flag(objectValue.opt("owner")), flag(objectValue.opt("export")), flag(objectValue.opt("edit")))
    }
    private fun summary(value: JSONObject, currentTenant: String): SessionSummary {
        tenant(value, currentTenant)
        val state = value.opt("state")
        require(state is String && state in setOf("idle", "live", "draining")) { "Invalid directory metadata" }
        val access = permissions(value.opt("permissions"))
        require(access.read) { "Session read unavailable" }
        return SessionSummary(id(value.opt("id")), text(value.opt("title"), 160), state, flag(value.opt("completed")),
            integer(value.opt("version")), access,
            if (value.has("capture_paused")) flag(value.opt("capture_paused")) else false)
    }
    fun workspaces(value: JSONObject): WorkspaceDirectory {
        val rows = array(value.opt("workspaces")); val seen = mutableSetOf<String>(); val result = ArrayList<WorkspaceRow>()
        for (i in 0 until rows.length()) {
            val item = row(rows.opt(i)); val key = id(item.opt("id")); val role = item.opt("role")
            require(seen.add(key) && role is String && role in setOf("org_admin", "member")) { "Invalid directory metadata" }
            result.add(WorkspaceRow(key, text(item.opt("name"), 100), role, integer(item.opt("version"))))
        }
        val active = id(value.opt("active_tenant_id"))
        require(active in seen) { "Invalid directory metadata" }
        return WorkspaceDirectory(result.toList(), active)
    }
    fun sessions(value: JSONObject, currentTenant: String): List<SessionSummary> {
        tenant(value, currentTenant)
        val rows = array(value.opt("sessions")); val seen = mutableSetOf<String>(); val result = ArrayList<SessionSummary>()
        for (i in 0 until rows.length()) {
            val item = summary(row(rows.opt(i)), currentTenant)
            require(seen.add(item.id)) { "Invalid directory metadata" }; result.add(item)
        }
        return result.toList()
    }
    fun selected(value: JSONObject, currentTenant: String, expectedSid: String): SelectedSessionAccess {
        val item = summary(value, currentTenant)
        require(item.id == id(expectedSid) && item.permissions.read && value.has("expires_at")) { "Session read unavailable" }
        val raw = value.opt("expires_at")
        val expiry = if (raw === JSONObject.NULL) null else {
            require(raw is Number) { "Invalid directory metadata" }
            raw.toDouble().also { require(it.isFinite() && it >= 0 && it <= MAX_SAFE_INTEGER.toDouble()) { "Invalid directory metadata" } }
        }
        return SelectedSessionAccess(item, currentTenant, expiry)
    }
}
