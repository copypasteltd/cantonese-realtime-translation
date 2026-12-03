package local.cantonese.caption

import org.json.JSONArray
import org.json.JSONObject
import java.util.Collections

// App-local, detached consistency metadata. A directory pin is NOT authority or a row CAS version.
enum class RolePageDirection { PREVIOUS, NEXT }

internal class RolePageRequest(val after: String = "0", val version: String? = null) {
    init { RolePages.cursor(after); version?.let { RolePages.pin(it) }; require(after == "0" || version != null) }
    fun fixedQuery(): String = "?page_size=20&after=" + after + (version?.let { "&directory_version=" + it } ?: "")
}

class RolePages private constructor(val tenantId: String, val sessionId: String, val version: String,
    val after: String, val next: String?, val previous: String?, rowCursors: List<String>) {
    val rowCursors: List<String> = Collections.unmodifiableList(ArrayList(rowCursors))
    internal fun continuation(direction: RolePageDirection): RolePageRequest {
        val edge = when (direction) { RolePageDirection.PREVIOUS -> previous; RolePageDirection.NEXT -> next }
        return RolePageRequest(requireNotNull(edge) { "No advertised role page" }, version)
    }
    companion object {
        const val PAGE_SIZE = 20
        internal fun cursor(value: Any?): Long {
            require(value is String && Regex("0|[1-9][0-9]{0,15}").matches(value)) { "Canonical ASCII cursor required" }
            return value.toLong().also { require(it <= SessionManagement.MAX_SAFE_INTEGER) }
        }
        internal fun pin(value: Any?): String {
            require(value is String && Regex("[0-9a-f]{64}").matches(value)); return value
        }
        private fun actualInteger(value: Any?, minimum: Long, maximum: Long): Long {
            require(value is Int || value is Long) { "Actual integer required" }
            return (value as Number).toLong().also { require(it in minimum..maximum) }
        }
        private fun nullableCursor(value: JSONObject, key: String): String? {
            require(value.has(key)); val raw = value.get(key)
            if (raw === JSONObject.NULL) return null
            cursor(raw); return raw as String
        }
        // Whole wire document is validated before constructing any publishable roles/page value.
        internal fun parse(value: JSONObject, tenant: String, sid: String, request: RolePageRequest): ManagementRoles {
            SessionManagement.id(tenant); SessionManagement.id(sid)
            val anchor = cursor(request.after)
            val meta = value.get("directory_page"); require(meta is JSONObject)
            val keys = setOf("kind", "tenant_id", "session_id", "version", "page_size", "after", "next", "previous", "row_cursors")
            require(meta.length() == keys.size && keys.all { meta.has(it) })
            require(meta.get("kind") == "roles" && SessionManagement.id(meta.get("tenant_id")) == tenant &&
                SessionManagement.id(meta.get("session_id")) == sid)
            val version = pin(meta.get("version")); require(request.version == null || request.version == version)
            require(actualInteger(meta.get("page_size"), PAGE_SIZE.toLong(), PAGE_SIZE.toLong()) == PAGE_SIZE.toLong())
            require(meta.get("after") == request.after); cursor(meta.get("after"))
            val list = value.get("roles"); require(list is JSONArray && list.length() <= PAGE_SIZE)
            val rawCursors = meta.get("row_cursors"); require(rawCursors is JSONArray && rawCursors.length() == list.length())
            val next = nullableCursor(meta, "next"); val previous = nullableCursor(meta, "previous")
            if (anchor == 0L) require(previous == null) else require(previous != null && cursor(previous) < anchor)
            val rows = ArrayList<ManagementRole>(); val cursors = ArrayList<String>(); val seen = mutableSetOf<Pair<String, SessionRole>>()
            var last = anchor
            for (index in 0 until list.length()) {
                val rawCursor = rawCursors.get(index); val position = cursor(rawCursor); require(position > last); last = position
                val row = list.get(index); require(row is JSONObject)
                val user = SessionManagement.id(row.get("user_id")); val rawRole = row.get("role"); require(rawRole is String)
                val role = requireNotNull(SessionRole.values().find { it.wire == rawRole })
                val revoked = actualInteger(row.get("revoked"), 0, 1) == 1L
                val revision = actualInteger(row.get("version"), 1, SessionManagement.MAX_SAFE_INTEGER)
                require(seen.add(Pair(user, role)))
                // Ignore private row fields; retain only these four whitelisted public fields.
                rows.add(ManagementRole(user, role, revoked, revision)); cursors.add(rawCursor as String)
            }
            if (next != null) require(rows.size == PAGE_SIZE && cursors.lastOrNull() == next && cursor(next) > anchor)
            return ManagementRoles(rows, RolePages(tenant, sid, version, request.after, next, previous, cursors))
        }
    }
}
