"""Twenty iOS role-page source assertions + independent finite Python examples.
No Swift/Foundation/SDK/compiler/App/HTTP/browser/audio execution. The imported
oracle checks the wire/lifecycle specification, not native parser or UI behavior.
"""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import random
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
BOUNDARIES = ROOT / "tests/boundaries"
if str(BOUNDARIES) not in sys.path:
    sys.path.insert(0, str(BOUNDARIES))
from native_role_page_reference import NativeRolePages, read_page, cursor

SRC = ROOT / "apps/ios/Sources"
PAGES = (SRC / "RolePages.swift").read_text(encoding="utf-8")
VALUES = (SRC / "SessionManagement.swift").read_text(encoding="utf-8")
API = (SRC / "NativeAPI.swift").read_text(encoding="utf-8")
MODEL = (SRC / "SessionManagementModel.swift").read_text(encoding="utf-8")
APP = (SRC / "App.swift").read_text(encoding="utf-8")


def masked(text):
    return re.sub(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"',
                  lambda m: re.sub(r"[^\n]", " ", m.group()), text, flags=re.S)


def block(text, marker):
    code = masked(text)
    start = code.index("{", text.index(marker))
    depth = 1
    for end in range(start + 1, len(code)):
        depth += (code[end] == "{") - (code[end] == "}")
        if depth == 0:
            return text[start + 1:end]
    raise AssertionError("Unbalanced finite source selector, not a Swift parser: " + marker)


def page(after="0", start=3, next_cursor="60", previous=None):
    return {"roles": [{"user_id": "u" + str(start + i), "role": "viewer", "revoked": i % 2, "version": i + 1}
                      for i in range(20)],
            "directory_page": {"kind": "roles", "tenant_id": "team", "session_id": "session",
                               "version": "a" * 64, "page_size": 20, "after": after,
                               "next": next_cursor, "previous": previous,
                               "row_cursors": [str(start + i * 3) for i in range(20)]}}


class IOSRolePageSourceFiniteTests(unittest.TestCase):
    def ordered(self, text, *parts):
        position = 0
        for part in parts:
            found = text.find(part, position)
            self.assertGreaterEqual(found, 0, part)
            position = found + len(part)

    def test_01_owned_immutable_values_and_legacy_200_helper(self):
        for name in ("RolePages", "RolePageRequest", "SessionRolePageDocument"):
            self.assertIn("struct " + name + ":", PAGES)
            self.assertNotRegex(masked(block(PAGES, "struct " + name + ":")), r"\bvar \w+:")
        self.assertIn("static let pageSize = 20", PAGES)
        legacy = block(VALUES, "struct SessionRolesDocument:")
        self.assertIn("maximum: 200", legacy)
        self.assertIn("page = nil", legacy)
        self.assertIn("page: RolePages? = nil", legacy)
        self.assertIn("expiresAt: TimeInterval? = nil", block(VALUES, "struct SessionManagementLoad:"))
        for forbidden in ("URLSession", "UserDefaults", "Keychain", "Timer(", "FileManager", "print("):
            self.assertNotIn(forbidden, PAGES)

    def test_02_metadata_exact_nine_keys_and_explicit_null_not_omission(self):
        self.assertIn("decoder.container(keyedBy: MetadataKey.self)", PAGES)
        self.assertIn("all.allKeys.count == 9", PAGES)
        self.assertIn("Set(all.allKeys.map { $0.stringValue }) == required", PAGES)
        self.assertIn("c.contains(.next), c.contains(.previous)", PAGES)
        self.assertNotIn("decodeIfPresent", PAGES)
        for key in page()["directory_page"]:
            bad = page(); del bad["directory_page"][key]
            with self.assertRaises(ValueError): read_page(bad)
        bad = page(); bad["directory_page"]["private_extra"] = "not retained"
        with self.assertRaises(ValueError): read_page(bad)

    def test_03_whole_row_validation_precedes_any_public_document(self):
        wire = block(PAGES, "struct SessionRolePageDocument:")
        self.ordered(wire, "SessionManagementValidation.rows", "Set(publicRows.map", "c.decode(RolePages.self", "publicRows.count == metadata.rowCursors.count", "roles = publicRows")
        self.assertIn("SessionRoleRow(from: decoder, saved: false)", wire)
        bad = page(); bad["roles"][-1]["version"] = 0
        with self.assertRaises(ValueError): read_page(bad)
        for count in (0, 1, 19, 20):
            value = page(next_cursor=None); value["roles"] = value["roles"][:count]; value["directory_page"]["row_cursors"] = value["directory_page"]["row_cursors"][:count]
            self.assertEqual(len(read_page(value)["rows"]), count)
        bad = page(); bad["roles"].append(dict(bad["roles"][0], user_id="extra")); bad["directory_page"]["row_cursors"].append("63")
        with self.assertRaises(ValueError): read_page(bad)
        for bad in ({"roles": []}, {"roles": [], "directory_page": None}, {"roles": None, "directory_page": page()["directory_page"]}):
            with self.assertRaises(ValueError): read_page(bad)
        good = page(); good["roles"][0]["email"] = "not-public"
        self.assertNotIn("email", read_page(good)["rows"][0])

    def test_04_scope_pin_and_after_equal_request_before_publication(self):
        validate = block(PAGES, "func validate(_ request:")
        for guard in ("sameText(sessionID, session)", "sameText(tenantID, tenant)", "after == request.after", "request.directoryVersion == version", "rowCount == rowCursors.count"):
            self.assertIn(guard, validate)
        for change in ({"tenant_id": "other"}, {"session_id": "other"}, {"kind": "members"}, {"after": "1"}, {"version": "A" * 64}):
            bad = page(); bad["directory_page"].update(change)
            with self.assertRaises(ValueError): read_page(bad)
        with self.assertRaises(ValueError): read_page(page(), pin="b" * 64)

    def test_05_cursors_are_bounded_full_ascii_not_numeric_coercion(self):
        source = block(PAGES, "static func cursor(")
        for guard in ("value.utf8.count", 'value == "0" || value.utf8.first != 48', "value.utf8.allSatisfy", "number <= SessionManagementValidation.maximumInteger"):
            self.assertIn(guard, source)
        for bad in (None, True, 1, 1.0, "", "00", "01", "-1", "+1", "1.0", "1e1", "１", "1\n", "9007199254740992"):
            with self.assertRaises(ValueError): cursor(bad)
        for valid in ("0", "1", "9007199254740991"):
            self.assertEqual(cursor(valid), int(valid))

    def test_06_row_cursor_alignment_order_and_safe_integer_edges(self):
        self.assertIn("Self.cursor(cursor, positive: true)", PAGES)
        self.assertIn("current > last", PAGES)
        for cursors in (["3"], ["0"] + page()["directory_page"]["row_cursors"][1:], ["3", "3"] + page()["directory_page"]["row_cursors"][2:], list(reversed(page()["directory_page"]["row_cursors"]))):
            bad = page(); bad["directory_page"]["row_cursors"] = cursors
            with self.assertRaises(ValueError): read_page(bad)
        good = page(next_cursor=None); good["directory_page"]["row_cursors"][-1] = "9007199254740991"
        self.assertEqual(len(read_page(good)["rows"]), 20)

    def test_07_next_requires_full_page_and_last_row_previous_zero_is_pinned(self):
        self.assertIn("rowCursors.count == Self.pageSize, next == rowCursors.last", PAGES)
        self.assertIn("Self.cursor(previous) < anchor", PAGES)
        self.assertIn("RolePageRequest(after: edge, directoryVersion: version)", PAGES)
        for mutate in (lambda d: d["roles"].pop(), lambda d: d["directory_page"].update(next="59"), lambda d: d["directory_page"].update(previous="0")):
            bad = page(); mutate(bad)
            with self.assertRaises(ValueError): read_page(bad)
        next_page = page("60", 63, "120", "0")
        self.assertEqual(read_page(next_page, after="60", pin="a" * 64)["page"]["previous"], "0")
        with self.assertRaises(ValueError): read_page(next_page, after="60")

    def test_08_actual_get_types_roles_and_compound_uniqueness(self):
        self.assertIn('"expected_version", "page_size"', VALUES)
        for invalid in (True, 20.0, "20", 0, 19, 21, None):
            bad = page(); bad["directory_page"]["page_size"] = invalid
            with self.assertRaises(ValueError): read_page(bad)
        self.assertIn("Set(publicRows.map { $0.id }).count == publicRows.count", PAGES)
        for key, values in (("revoked", (True, 0.0, "0", 2, None)), ("version", (True, 0.0, "1", 0, 9007199254740992)), ("role", ("owner", "admin", None)), ("user_id", ("x/../y", "é", "a" * 129, "a\n"))):
            for invalid in values:
                bad = page(); bad["roles"][-1][key] = invalid
                with self.assertRaises(ValueError): read_page(bad)
        bad = page(); bad["roles"][-1] = dict(bad["roles"][0])
        with self.assertRaises(ValueError): read_page(bad)
        good = page(); good["roles"][1].update(user_id="u3", role="collector")
        self.assertEqual(len(read_page(good)["rows"]), 20)

    def test_09_only_fixed_management_roles_get_query_and_body_rejection(self):
        route = block(API, "private enum ManagementRoute")
        self.assertIn("case rolesPage(RolePageRequest)", route)
        self.assertIn("case .authority, .rolesPage: return false", route)
        url = block(API, "private func managementURL(")
        self.assertIn('c.percentEncodedQuery = "page_size=20&after=" + page.after', url)
        self.assertIn('"&directory_version=" + pin', url)
        self.assertIn("(c.query == nil || route.pageRequest != nil)", url)
        self.assertNotRegex(masked(url), r"\bURL\(string:|queryItems")
        request = block(API, "private func managementRequest<")
        self.ordered(request, "route.permitsBody", "managementURL(route", "transport!.bytes(for: request)")
        generic = block(API, "private func request<")
        self.assertNotIn("RolePage", generic)

    def test_10_explicit_initial_roles_load_uses_strict_paged_wire_no_fallback(self):
        load = block(API, "func loadSessionManagement(")
        self.ordered(load, "DirectoryValidation.now + 300", "beginManagement", "let before = try await managementSnapshot", "let request = try RolePageRequest()", "SessionRolePageDocument", "managementRequest(.rolesPage(request)", "wire.validated", "let after = try await managementSnapshot", "managementBaselines[card] = ManagementBaseline")
        self.assertNotIn("managementRequest(.roles,", load)
        self.assertIn("expiresAt: expiresAt", load)
        self.assertIn("document.page != nil", block(MODEL, "func load("))

    def test_11_actor_exact_current_loaded_token_document_expiry_before_nonce(self):
        loaded = block(API, "private func loadedManagement(")
        for guard in ("value.token == token", "!value.requiresReload", "managementIdentityCurrent(value.scope)", "DirectoryValidation.now < expiresAt", "document.page != nil"):
            self.assertIn(guard, loaded)
        flip = block(API, "func pageSessionRoles(")
        self.ordered(flip, "loadedManagement(.roles", "current.receiptID == loaded.receiptID", "loaded.page == page", "page.request(direction)", "beginManagement", "blockManagement(.roles", "managementSnapshot(scope")
        before = flip[:flip.index("beginManagement")]
        for forbidden in ("revokeManagement(", "invalidateManagement(", "managementBaselines[.roles] =", "managementRequest("):
            self.assertNotIn(forbidden, masked(before))
        flow = NativeRolePages(); old = flow.initial(page(), 1000); current = replace(old)
        with self.assertRaises(ValueError): flow.begin(current, "next", 1001)
        self.assertFalse(flow.blocked); self.assertIs(flow.loaded, old)

    def test_12_accept_consumes_predecessor_before_fresh_before_actual_after_get(self):
        flip = block(API, "func pageSessionRoles(")
        self.ordered(flip, "blockManagement(.roles", "let before = try await managementSnapshot", "RolePages.deadline(original: original", "managementRequest(.rolesPage(request)", "wire.validated", "let after = try await managementSnapshot", "requireManagement(scope", "managementBaselines[.roles]?.token == token", "let nextToken = UUID()", "ManagementBaseline(token: nextToken")
        self.assertEqual(flip.count("managementRequest(.rolesPage"), 1)
        self.assertEqual(flip.count("managementSnapshot("), 2)
        flow = NativeRolePages(); old = flow.initial(page(), 1000); flow.begin(old, "next", 1001)
        self.assertTrue(flow.blocked)
        with self.assertRaises(ValueError): flow.begin(old, "next", 1002)

    def test_13_original_deadline_carried_shortened_never_auth_ttl_invented(self):
        cap = block(PAGES, "static func deadline(")
        self.assertIn("min(original, contentExpiry ?? original)", cap)
        self.assertIn("DirectoryValidation.now < value", cap)
        self.assertNotIn("+ 300", cap)
        self.assertNotIn("bearerExpires", API)
        flip = block(API, "func pageSessionRoles(")
        self.assertNotIn("+ 300", flip)
        self.assertIn("original: beforeDeadline", flip)
        rng = random.Random(4242)
        for _ in range(40):
            flow = NativeRolePages(); first = flow.initial(page(), 1000, content=200000)
            for index in range(rng.randint(1, 9)):
                old = flow.loaded; op = flow.begin(old, "next", 1001 + index * 10)
                start = int(op.after) + 3
                flow.publish(op, page(op.after, start, str(start + 57), "0"), 1002 + index * 10)
                self.assertEqual(flow.loaded.deadline, first.deadline)

    def test_14_409_failure_cancel_blocks_only_owned_predecessor_no_hidden_get(self):
        flip = block(API, "func pageSessionRoles(")
        self.assertIn("catch { blockManagement(.roles, token: token, scope: scope, nonce: nonce); throw error }", flip)
        cleanup = block(API, "private func blockManagement(")
        for guard in ("managementIdentityCurrent(scope)", "managementRequestNonce == nonce", "managementBaselines[card]?.token == token"):
            self.assertIn(guard, cleanup)
        for reason in ("409", "cancel", "invalid-late-row"):
            flow = NativeRolePages(); old = flow.initial(page(), 1000); op = flow.begin(old, "next", 1001); flow.fail(op)
            self.assertTrue(flow.blocked, reason); self.assertIs(flow.loaded, old)
            with self.assertRaises(ValueError): flow.expected("u3", "viewer", 1002)
        self.assertNotIn("loadSessionManagement", block(MODEL, "private func failure("))

    def test_15_current_401_and_resource_403_precede_ordinary_cancel(self):
        request = block(API, "private func managementRequest<")
        response = request[request.index("let (stream, response)"):]
        self.ordered(response, "guard managementCredentialCurrent(scope)", "response.statusCode == 401", "invalidateIdentity()", "guard managementIdentityCurrent(scope)", "[403, 404, 410]", "managementResourceFailure", "try requireManagement(scope", "SessionManagementValidation.headers")
        failure = block(MODEL, "private func failure(")
        self.ordered(failure, "guard ctx.credentialCurrent()", "case .loginRequired", "guard ctx.identityCurrent()", "case .rejected(403)", "guard ownsResult")
        self.assertNotIn("Task.isCancelled", block(API, "private func managementResourceFailure("))

    def test_16_ui_prevalidation_no_cancel_or_clear_then_owned_busy_slot(self):
        flip = block(MODEL, "func page(_ direction: RolePageDirection, context")
        self.ordered(flip, "!busy, !roleRequiresReload, rolePageUsable", "context?.owner === ctx.owner", "let loaded = roles", "page.request(direction)", "begin(ctx)", "roleRequiresReload = true", "task = Task", "pageSessionRoles")
        for forbidden in ("cancelRequest(", "clearPrivate(", "invalidateManagement(", "clearContentCards(", "loadSessionManagement("):
            self.assertNotIn(forbidden, masked(flip))
        release = block(MODEL, "private func release(")
        self.ordered(release, "operationSerial == serial", "busyOwner == ticket", "busy = false")
        self.assertIn("roleToken == token, roles?.receiptID == loaded.receiptID", flip)

    def test_17_flip_keeps_all_literal_drafts_and_reset_confirm_success_only(self):
        flip = block(MODEL, "func page(_ direction: RolePageDirection, context")
        for name in ("roleUserID", "roleRevoked", "glossaryDraft", "retentionDraft", "glossaryMode"):
            self.assertNotRegex(masked(flip), r"\b" + name + r"\s*=(?!=)")
        self.assertNotRegex(masked(flip), r"\brole\s*=(?!=)")
        self.ordered(flip, "pageSessionRoles", "roles = document", "newRole = !document.roles.contains", "roleRequiresReload = false; roleConfirmed = false")
        flow = NativeRolePages(); old = flow.initial(page(), 1000)
        draft = {"user": " literal_ID ", "role": "collector", "revoked": True, "glossary": "原文\tTarget", "retention": "003"}
        flow.draft = deepcopy(draft); flow.confirm = True; op = flow.begin(old, "next", 1001); flow.fail(op)
        self.assertEqual(flow.draft, draft); self.assertTrue(flow.confirm)

    def test_18_success_rebinds_current_tuple_version_or_offpage_zero(self):
        flip = block(MODEL, "func page(_ direction: RolePageDirection, context")
        self.assertIn("sameText($0.userID, roleUserID) && $0.role == role", flip)
        flow = NativeRolePages(); old = flow.initial(page(), 1000); op = flow.begin(old, "next", 1001)
        value = page("60", 63, "120", "0"); value["roles"][0].update(user_id="u3", role="collector", version=44)
        flow.publish(op, value, 1002)
        self.assertEqual(flow.expected("u3", "viewer", 1003), 0)
        self.assertEqual(flow.expected("u3", "collector", 1003), 44)
        save = block(API, "func saveSessionRole(")
        self.ordered(save, "loadedManagement(.roles", "list.roles.first", "?.version ?? 0", "patch.expected_version == expected", "beginManagement")
        self.assertNotIn("directoryVersion", save)
        self.assertIn("RolePages.deadline(original: original", save)

    def test_19_expiry_save_nav_gates_plain44_buttons_one_current_page_only(self):
        self.assertIn("roleExpiresAt.map { DirectoryValidation.now < $0 }", block(MODEL, "var rolePageUsable:"))
        self.assertIn("rolePageUsable", block(MODEL, "var canSaveRole:"))
        self.assertIn("rolePageUsable", block(MODEL, "func canPage("))
        for label in ("Previous roles", "Next roles"):
            self.assertRegex(MODEL, r'Button\("' + label + r'"\).*?frame\(minWidth: 44, minHeight: 44\).*?disabled')
        self.assertIn("one current page, maximum 20", MODEL)
        self.assertIn("not a member directory", MODEL)
        flip = block(MODEL, "func page(_ direction: RolePageDirection, context")
        self.assertIn("expiresAt <= oldExpiry", flip)
        for forbidden in ("append(", "visited", "pageCache", "Timer(", "onAppear"):
            self.assertNotIn(forbidden, masked(flip))
        flow = NativeRolePages(); old = flow.initial(page(), 1000)
        with self.assertRaises(ValueError): flow.begin(old, "next", old.deadline)
        with self.assertRaises(ValueError): flow.expected("u3", "viewer", old.deadline)

    def test_20_lifecycle_clear_before_await_and_stale_callbacks_never_erase_successor(self):
        for marker in ("func stop()", "func obscured()", "func logout()", "private func beforeSwitch("):
            body = block(APP, marker)
            self.assertIn("sessionManagement.clearPrivate()", body)
            self.assertNotIn("await", masked(body[:body.index("sessionManagement.clearPrivate()")]))
        self.assertIn("roleExpiresAt = nil", block(MODEL, "private func clearContentCards("))
        self.assertIn("guard managementOwnerTicket == ticket", block(API, "func invalidateManagement("))
        flow = NativeRolePages(); old = flow.initial(page(), 1000); op = flow.begin(old, "next", 1001)
        flow.reset(); successor = flow.initial(page(), 1002)
        self.assertFalse(flow.publish(op, page("60", 63, "120", "0"), 1003)); flow.fail(op)
        self.assertIs(flow.loaded, successor); self.assertFalse(flow.blocked)
        with self.assertRaises(ValueError): flow.begin(old, "next", 1004)
        self.assertIs(flow.loaded, successor); self.assertFalse(flow.blocked)


if __name__ == "__main__":
    unittest.main()
