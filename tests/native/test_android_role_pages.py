"""Twenty Android source/finite role-page methods; not Kotlin, Android or UI execution.

The independent finite oracle is imported read-only. No socket, SDK/compiler, app,
listener, audio, model/provider or native test is started by this suite.
"""
from copy import deepcopy
from pathlib import Path
import random
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/boundaries"))
from native_role_page_reference import MAX, NativeRolePages, cursor, read_page
from test_auth_revocation_cleanup import block

BASE = ROOT / "apps/android/app/src/main/java/local/cantonese/caption"
PAGE = (BASE / "RolePages.kt").read_text(encoding="utf-8")
MODEL = (BASE / "SessionManagement.kt").read_text(encoding="utf-8")
API = (BASE / "NativeApi.kt").read_text(encoding="utf-8")
PANEL = (BASE / "SessionManagementPanel.kt").read_text(encoding="utf-8")
PIN = "a" * 64


def document(after="0", start=3, count=20, more=True, previous=None):
    positions = [str(start + i * 3) for i in range(count)]
    return {"roles": [{"user_id": "u" + str(start + i), "role": "viewer", "revoked": i % 2, "version": i + 1}
                      for i in range(count)],
            "directory_page": {"kind": "roles", "tenant_id": "team", "session_id": "session", "version": PIN,
                               "page_size": 20, "after": after, "next": positions[-1] if more and positions else None,
                               "previous": previous, "row_cursors": positions}}


def ordered(test, source, *parts):
    position = 0
    for part in parts:
        index = source.find(part, position)
        test.assertGreaterEqual(index, 0, part)
        position = index + len(part)


class AndroidRolePagesSourceFiniteTests(unittest.TestCase):
    def test_01_actual_initial_roles_load_paged_legacy_helper_remains(self):
        load = block(API, "fun loadManagement(")
        self.assertIn("ManagementCard.ROLES -> SessionManagement.rolePage(", load)
        self.assertNotIn("SessionManagement.roles(value)", load)
        self.assertIn("else if (!saving && card == ManagementCard.ROLES) RolePageRequest()", API)
        self.assertIn('val after: String = "0", val version: String? = null', PAGE)
        self.assertIn('rows(value.opt("roles"), 200)', block(MODEL, "fun roles("))
        self.assertIn("val page: RolePages? = null", MODEL)
        self.assertEqual(len(read_page(document())["rows"]), 20)
        with self.assertRaises(ValueError): read_page({"roles": document()["roles"]})

    def test_02_metadata_exact_keys_scope_and_request_pin(self):
        base = document()
        mutations = [{"kind": "members"}, {"tenant_id": "other"}, {"session_id": "other"},
                     {"tenant_id": "team\n"}, {"after": "1"}, {"version": "A" * 64},
                     {"page_size": True}, {"page_size": 20.0}, {"page_size": 19}, {"extra": 1}]
        for change in mutations:
            value = deepcopy(base); value["directory_page"].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError): read_page(value)
        for key in base["directory_page"]:
            value = deepcopy(base); del value["directory_page"][key]
            with self.subTest(missing=key), self.assertRaises(ValueError): read_page(value)
        with self.assertRaises(ValueError): read_page(base, pin="b" * 64)
        self.assertIn("meta.length() == keys.size && keys.all { meta.has(it) }", PAGE)
        self.assertIn("request.version == null || request.version == version", PAGE)
        self.assertIn('meta.get("after") == request.after', PAGE)

    def test_03_cursor_ascii_canonical_safe_bounds(self):
        for value in ("", "00", "01", "+1", "-1", " 1", "1 ", "1\n", "1.0", "1e1", "１", 1, True, None, str(MAX + 1)):
            with self.subTest(value=value), self.assertRaises(ValueError): cursor(value)
        self.assertEqual(cursor(str(MAX)), MAX)
        value = document(count=1, start=MAX, more=False)
        self.assertEqual(read_page(value)["page"]["row_cursors"], [str(MAX)])
        self.assertIn('Regex("0|[1-9][0-9]{0,15}").matches(value)', PAGE)
        self.assertIn("it <= SessionManagement.MAX_SAFE_INTEGER", PAGE)
        self.assertNotIn("getLong(", PAGE); self.assertNotIn("optString(", PAGE)

    def test_04_late_invalid_row_rejects_before_publication(self):
        flow = NativeRolePages(); old = flow.initial(document(), 1000); op = flow.begin(old, "next", 1001)
        for field, bad in (("user_id", "x/unsafe"), ("role", "owner"), ("revoked", True), ("revoked", 1.0),
                           ("revoked", "1"), ("version", 0), ("version", True), ("version", 1.0), ("version", MAX + 1)):
            value = document("60", 63, previous="0"); value["roles"][-1][field] = bad
            with self.subTest(field=field, bad=bad), self.assertRaises(ValueError): flow.publish(op, value, 1002)
            self.assertIs(flow.loaded, old); self.assertTrue(flow.blocked)
        parse = block(PAGE, "internal fun parse(")
        ordered(self, parse, "for (index", 'actualInteger(row.get("version")', "return ManagementRoles(")
        self.assertIn("value is Int || value is Long", PAGE)
        self.assertNotIn("toDouble", PAGE); self.assertNotIn("toBoolean", PAGE)

    def test_05_compound_key_identity_closed_roles_and_row_types(self):
        value = document(count=2, more=False); value["roles"][1].update(user_id=value["roles"][0]["user_id"], role="collector")
        self.assertEqual(len(read_page(value)["rows"]), 2)
        value["roles"][1]["role"] = "viewer"
        with self.assertRaises(ValueError): read_page(value)
        for user in ("", "é", "x" * 129, "line\n", "x:y"):
            value = document(); value["roles"][-1]["user_id"] = user
            with self.subTest(user=user), self.assertRaises(ValueError): read_page(value)
        self.assertIn("mutableSetOf<Pair<String, SessionRole>>()", PAGE)
        self.assertIn("require(seen.add(Pair(user, role)))", PAGE)
        self.assertIn("SessionRole.values().find { it.wire == rawRole }", PAGE)
        self.assertIn('Regex("[A-Za-z0-9_-]{1,128}").matches(value)', MODEL)

    def test_06_row_cursor_alignment_monotonic_and_full_next(self):
        for mutation in (lambda v: v["directory_page"]["row_cursors"].pop(),
                         lambda v: v["directory_page"]["row_cursors"].__setitem__(1, "3"),
                         lambda v: v["directory_page"].update(next="59"),
                         lambda v: v["roles"].append(deepcopy(v["roles"][-1]))):
            value = document(); mutation(value)
            with self.assertRaises(ValueError): read_page(value)
        for count in range(20):
            value = document(count=count, more=False); self.assertEqual(len(read_page(value)["rows"]), count)
            if count:
                value["directory_page"]["next"] = value["directory_page"]["row_cursors"][-1]
                with self.assertRaises(ValueError): read_page(value)
        for literal in ("list.length() <= PAGE_SIZE", "rawCursors.length() == list.length()", "position > last", "rows.size == PAGE_SIZE", "cursors.lastOrNull() == next"):
            self.assertIn(literal, PAGE)

    def test_07_previous_zero_pin_noninitial_and_missing_null_distinction(self):
        value = document("60", 63, previous="0")
        self.assertEqual(read_page(value, after="60", pin=PIN)["page"]["previous"], "0")
        with self.assertRaises(ValueError): read_page(value, after="60")
        for previous in (None, "60", "63", "00", 0):
            bad = deepcopy(value); bad["directory_page"]["previous"] = previous
            with self.subTest(previous=previous), self.assertRaises(ValueError): read_page(bad, after="60", pin=PIN)
        for field in ("previous", "next"):
            bad = document(); del bad["directory_page"][field]
            with self.assertRaises(ValueError): read_page(bad)
        self.assertIn('require(after == "0" || version != null)', PAGE)
        self.assertIn("RolePageRequest(requireNotNull(edge)", PAGE)
        self.assertIn("cursor(previous) < anchor", PAGE)
        self.assertIn("require(value.has(key)); val raw = value.get(key)", PAGE)
        self.assertIn("raw === JSONObject.NULL", PAGE)

    def test_08_detached_immutable_whitelist_no_private_row_retention(self):
        value = document(); value["roles"][0].update(email="ignored", rowid=999)
        parsed = read_page(value); value["roles"][0]["user_id"] = "changed"
        self.assertEqual(set(parsed["rows"][0]), {"user_id", "role", "revoked", "version"})
        self.assertEqual(parsed["rows"][0]["user_id"], "u3")
        self.assertIn("class RolePages private constructor", PAGE)
        self.assertIn("Collections.unmodifiableList(ArrayList(rowCursors))", PAGE)
        self.assertIn("Collections.unmodifiableList(ArrayList(rows))", MODEL)
        self.assertIn("ManagementRole(user, role, revoked, revision)", PAGE)
        self.assertNotIn("JSONObject", PAGE[PAGE.index("class RolePages private constructor"):PAGE.index("companion object")])
        self.assertNotIn("data class", PAGE)

    def test_09_fixed_query_is_roles_get_only_not_generic_transport(self):
        send = block(API, "private fun managementSend(")
        self.assertIn('"?page_size=20&after="', PAGE); self.assertIn('"&directory_version="', PAGE)
        self.assertIn("!authority && body == null && !operation.saving && operation.card == ManagementCard.ROLES", send)
        self.assertIn("rolePage === operation.rolePage", send)
        self.assertIn("authority || body != null || operation.card != ManagementCard.ROLES || rolePage != null", send)
        self.assertIn("val query = rolePage?.fixedQuery()", send)
        self.assertIn("if (body == null) request.get() else request.post(", send)
        for forbidden in ("addQueryParameter", "performRequest(", "Idempotency-Key", "URLEncoder", "toHttpUrl"):
            self.assertNotIn(forbidden, send)
        self.assertNotIn("RolePage", block(API, "private fun performRequest("))
        self.assertNotIn("query", block(PANEL, "private fun page("))

    def test_10_begin_validates_current_object_edge_before_any_cancellation(self):
        begin = block(API, "@Synchronized fun beginManagement(card:")
        ordered(self, begin, "if (pageDirection != null)", "require(!saving && card == ManagementCard.ROLES)",
                "requireManagementBaseline(card, loaded, tenant, sid)", "page.continuation(pageDirection)",
                "managementContext?.operation?.cancel()", "managementSaveBlocked = true", "ManagementOperation(")
        baseline = block(API, "private fun requireManagementBaseline(")
        for literal in ("requireCurrent(baseline.identity)", "!managementSaveBlocked", "baseline.loaded === loaded", "loaded.document.card == card", "loaded.tenantId == tenant", "loaded.sessionId == sid", "< loaded.deadline"):
            self.assertIn(literal, baseline)
        wrapper = API[API.index("object NativeAccount"):]
        wrapper = block(wrapper, "@Synchronized fun beginManagement(card:")
        ordered(self, wrapper, "value.beginManagement(card, saving, loaded, pageDirection)", "NativeStartGate.cancel()", "managementTicket?.operation?.cancel()", "managementSerial += 1")
        self.assertIn("pageDirection: RolePageDirection? = null", API)

    def test_11_wrong_replaced_expired_or_unadvertised_page_does_not_erase_successor(self):
        flow = NativeRolePages(); old = flow.initial(document(), 1000); flow.reset(); current = flow.initial(document(), 2000)
        for value, direction, now in ((old, "next", 2001), (current, "invalid", 2001), (current, "previous", 2001), (current, "next", current.deadline)):
            serial = flow.request
            with self.subTest(direction=direction, now=now), self.assertRaises(ValueError): flow.begin(value, direction, now)
            self.assertIs(flow.loaded, current); self.assertFalse(flow.blocked); self.assertIsNone(flow.pending); self.assertEqual(flow.request, serial)
        begin = block(API, "@Synchronized fun beginManagement(card:")
        self.assertNotIn("after:", begin); self.assertNotIn("url:", begin)
        self.assertIn("check(page.tenantId == tenant && page.sessionId == sid)", begin)

    def test_12_original_monotonic_deadline_carried_and_content_only_shortens(self):
        rng = random.Random(2035)
        for _ in range(30):
            flow = NativeRolePages(); first = flow.initial(document(), 1000, content=250000); deadline = first.deadline; now = 1000
            for _ in range(rng.randint(1, 15)):
                old = flow.loaded; op = flow.begin(old, "next", now + 1); after = old.document["page"]["next"]; now += 20
                flow.publish(op, document(after, int(after) + 3, previous="0"), now)
                self.assertEqual(flow.loaded.deadline, deadline)
        load = block(API, "fun loadManagement(")
        self.assertIn("requireNotNull(operation.loaded).deadline", load)
        self.assertIn("ManagementLoaded(operation.tenantId, operation.sessionId, document, deadline)", load)
        deadline = block(API, "private fun rolePageDeadline(")
        for literal in ("elapsedRealtime()", "System.currentTimeMillis()", "access?.expiresAt", "minOf(original, now + remaining)"):
            self.assertIn(literal, deadline)
        self.assertNotIn("bearerExpires", API); self.assertNotIn("authExpires", API)
        self.assertIn("< deadline", load)

    def test_13_fresh_owner_before_and_after_actual_get_preserves_bounds(self):
        load = block(API, "fun loadManagement(")
        ordered(self, load, "managementAuthorizationSnapshot(context, false)", "val value = managementSend(context, rolePage = operation.rolePage)",
                "SessionManagement.rolePage(", "managementAuthorizationSnapshot(context, false)", "requireManagementCurrent(context)", "managementBaseline = ManagementBaseline(")
        send = block(API, "private fun managementSend(")
        self.assertEqual(send.count(".execute()"), 1)
        self.assertIn('header("Accept-Encoding", "identity")', send)
        self.assertIn("SessionManagement.readJSON(response)", send)
        self.assertIn("const val MAX_BYTES = 1024 * 1024", MODEL)
        self.assertIn("const val MAX_REQUEST_BYTES = 65536", MODEL)
        self.assertIn(".readTimeout(15, TimeUnit.SECONDS)", API)
        self.assertIn("bytes.size <= SessionManagement.MAX_REQUEST_BYTES", send)
        self.assertIn("checkCurrent(); val size = input.read(chunk); checkCurrent()", MODEL)

    def test_14_current_401_credential_and_403_resource_before_ordinary_cancel(self):
        send = block(API, "private fun managementSend("); response = send[send.index("call.execute()"):]
        ordered(self, response, "requireManagementCredential(context)", "response.code == 401", "logout()", "managementCredentialCleared", "requireManagementIdentity(context)",
                "response.code in setOf(403, 404, 410)", "managementResourceRejectedLocked(context", "requireManagementCurrent(context)")
        credential = block(API, "private fun requireManagementCredential(")
        for forbidden in ("sessionId", "nonce", "cancelled", "identityGeneration"):
            self.assertNotIn(forbidden, credential)
        failure = block(API, "fun managementFailure(")
        ordered(self, failure, "managementCredentialRevoked(rejected)", "if (!accountMatches(scope))")
        self.assertIn("rejected.managementTenant == ticket.operation.tenantId", failure)

    def test_15_accepted_page_failure_and_409_block_until_reload_without_retry(self):
        flow = NativeRolePages(); old = flow.initial(document(), 1000); flow.draft = {"user": "typed", "role": "controller", "revoked": True}; flow.confirm = True
        op = flow.begin(old, "next", 1001); self.assertTrue(flow.blocked); flow.fail(op)
        self.assertIs(flow.loaded, old); self.assertTrue(flow.confirm); self.assertEqual(flow.draft["user"], "typed")
        with self.assertRaises(ValueError): flow.expected("u3", "viewer", 1002)
        with self.assertRaises(ValueError): flow.begin(old, "next", 1002)
        load = block(API, "fun loadManagement(")
        self.assertIn("blockOwnedRolePage(context); throw failure", load)
        self.assertEqual(load.count("val value = managementSend("), 1)
        blocker = block(API, "private fun blockOwnedRolePage(")
        for literal in ("managementContext === context", "nonce == operation.nonce", "managementBaseline?.loaded === operation.loaded", "managementSaveBlocked = true"):
            self.assertIn(literal, blocker)
        self.assertNotIn("managementBaseline = null", blocker)
        self.assertNotIn("loadManagement(", block(PANEL, "private fun dispatch("))

    def test_16_late_old_response_and_cleanup_cannot_touch_new_owner(self):
        flow = NativeRolePages(); old = flow.initial(document(), 1000); op = flow.begin(old, "next", 1001); flow.reset(); successor = flow.initial(document(), 1002)
        self.assertFalse(flow.publish(op, document("60", 63, previous="0"), 1003)); flow.fail(op)
        self.assertIs(flow.loaded, successor); self.assertFalse(flow.blocked)
        cancel = block(API, "@Synchronized fun cancelManagement(")
        self.assertIn("managementContext?.operation === operation", cancel)
        dispatch = block(PANEL, "private fun dispatch(")
        ordered(self, dispatch, "NativeAccount.managementFailureCurrent(operation)", "nonce != uiNonce", "ticket !== operation", "if (busyOwner === operation) busyOwner = null")
        self.assertIn("managementContext?.operation?.nonce == context.operation.nonce", API)
        self.assertIn("requireManagementCurrent(context)", block(API, "fun loadManagement("))
        self.assertIn("operation.loaded != null && managementBaseline?.loaded === operation.loaded", block(API, "fun loadManagement("))

    def test_17_ui_explicit_buttons_accepted_flip_blocks_before_io_no_clear_load(self):
        page = block(PANEL, "private fun page(")
        self.assertIn('control("Previous roles")', PANEL); self.assertIn('control("Next roles")', PANEL)
        for forbidden in ("clear()", "clearMemory(", "load(ManagementCard", "userId.setText", "confirmation.isChecked"):
            self.assertNotIn(forbidden, page)
        ordered(self, page, "managementCanPage(owner, baseline, direction)", "beforeRequest()", "dispatch(")
        dispatch = block(PANEL, "private fun dispatch(")
        ordered(self, dispatch, "NativeAccount.beginManagement(card, saving, baseline, pageDirection)", "ticket = operation", "if (saving || pageDirection != null) reloadRequired = true", "io.execute")
        self.assertIn("Executors.newSingleThreadExecutor()", PANEL)
        render = block(PANEL, "fun render(")
        self.assertIn("elapsedRealtime() >= current.deadline", render)
        self.assertIn("NativeAccount.managementCanPage(owner, current, RolePageDirection.PREVIOUS)", render)
        self.assertNotIn("loadManagement(", render); self.assertNotIn("page(RolePageDirection", render)
        self.assertIn("minHeight = 48", PANEL)

    def test_18_flip_preserves_typed_fields_rebinds_current_tuple_or_zero(self):
        flow = NativeRolePages(); old = flow.initial(document(), 1000); flow.draft = {"user": "u3", "role": "collector", "revoked": True, "other": "draft"}; flow.confirm = True
        op = flow.begin(old, "next", 1001); value = document("60", 63, previous="0"); value["roles"][0].update(user_id="u3", role="viewer", version=18)
        flow.publish(op, value, 1002)
        self.assertEqual(flow.draft, {"user": "u3", "role": "collector", "revoked": True, "other": "draft"}); self.assertFalse(flow.confirm)
        self.assertEqual(flow.expected("u3", "collector", 1003), 0); self.assertEqual(flow.expected("u3", "viewer", 1003), 18)
        show = block(PANEL, "private fun show("); start = show.index("if (!saved && preserveRoleDraft)"); finish = show.index("} else if (!saved)", start); flip = show[start:finish]
        self.assertIn("selectedRole = card.rows.find { it.userId == userId.text.toString() && it.role == draftRole }", flip)
        self.assertIn("newRole = selectedRole == null", flip); self.assertIn("confirmation.isChecked = false", flip)
        for forbidden in ("userId.setText", "text.clear", "revoked.isChecked =", "draftRole =", "glossary.", "days."):
            self.assertNotIn(forbidden, flip)
        self.assertIn("card.rows.any { row -> row === it }", block(PANEL, "private fun save("))

    def test_19_save_cas_uses_current_row_not_directory_pin_and_disables_navigation(self):
        save = block(API, "fun saveManagement(")
        self.assertIn("document.rows.find { it.userId == mutation.userId && it.role == mutation.role }?.version ?: 0L", save)
        self.assertNotIn(".page", save); self.assertNotIn("directory_version", save)
        ordered(self, save, "managementSaveBlocked = true", "managementAuthorizationSnapshot(context, true)", "managementSend(context, body = mutation.body)")
        mutation = block(MODEL, "fun roleMutation(")
        self.assertIn("require(confirmed)", mutation); self.assertIn("?.version ?: 0L", mutation)
        can_page = block(API, "@Synchronized fun managementCanPage(loaded:")
        self.assertIn("requireManagementBaseline(", can_page)
        self.assertIn("reloadRequired = saved", block(PANEL, "private fun show("))
        for direction in ("previousRoles", "nextRoles"):
            self.assertIn(direction + ".isEnabled = enabled && roles && !reloadRequired", PANEL)

    def test_20_stop_lifecycle_private_clear_one_current_page_no_cache(self):
        flow = NativeRolePages(); loaded = flow.initial(document(), 1000)
        for step in range(50):
            op = flow.begin(loaded, "next", 1001 + step * 2); after = loaded.document["page"]["next"]
            flow.publish(op, document(after, int(after) + 3, previous="0"), 1002 + step * 2); loaded = flow.loaded
            self.assertLessEqual(len(loaded.document["rows"]), 20)
        op = flow.begin(loaded, "next", 1200); flow.reset(); self.assertFalse(flow.publish(op, document(op.after, int(op.after) + 3, previous="0"), 1201))
        self.assertIsNone(flow.loaded); self.assertIsNone(flow.pending)
        self.assertIn('background = true; clear("Background:', PANEL)
        self.assertIn("ticket?.operation?.cancel(); NativeAccount.cancelManagement(ticket)", block(PANEL, "fun clear("))
        for marker in ("fun resetDirectory(", "fun invalidateSession(", "@Synchronized fun logout("):
            self.assertIn("clearManagementLocked()", block(API, marker))
        for forbidden in ("SharedPreferences", "onSaveInstanceState", "FileOutputStream", "Log.", "ClipboardManager", "visitedPages", "pageHistory"):
            self.assertNotIn(forbidden, PAGE + MODEL + PANEL)
        self.assertIn("One current role page, at most 20 rows; not a member directory", PANEL)
        self.assertIn("internal fun releaseLoaded() { loaded = null }", MODEL)
        ordered(self, block(API, "fun loadManagement("), "operation.releaseLoaded()", "managementBaseline = ManagementBaseline(context.identity, result)")
        self.assertNotIn("bounded to 200;", PANEL)


if __name__ == "__main__":
    unittest.main()
