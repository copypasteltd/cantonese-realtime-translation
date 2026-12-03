"""20 offline macOS source + independent finite role-page checks, NOT Swift execution.
No native compiler/SDK/App, listeners/services/network/browser/audio/model/provider/install.
The Python oracle constrains examples; it does not execute Foundation, MainActor or SwiftUI.
"""
from copy import deepcopy
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
REFERENCE = ROOT / "tests/boundaries"
if str(REFERENCE) not in sys.path:
    sys.path.insert(0, str(REFERENCE))
from native_role_page_reference import MAX, NativeRolePages, cursor, read_page

SRC = ROOT / "apps/macos/Sources"
PAGE = (SRC / "RolePages.swift").read_text(encoding="utf-8")
DOC = (SRC / "SessionManagement.swift").read_text(encoding="utf-8")
API = (SRC / "NativeAPI.swift").read_text(encoding="utf-8")
MODEL = (SRC / "SessionManagementModel.swift").read_text(encoding="utf-8")
APP = (SRC / "App.swift").read_text(encoding="utf-8")
WORKSPACE = (SRC / "WorkspaceModel.swift").read_text(encoding="utf-8")
PIN = "a" * 64


def span(text, start, end):
    at = text.index(start)
    return text[at:text.index(end, at + len(start))]


def document(after="0", count=20, more=True, previous=None):
    anchor = int(after)
    cursors = [str(anchor + (i + 1) * 3) for i in range(count)]
    rows = [dict(user_id="user_" + c, role="viewer", revoked=i % 2, version=i + 1)
            for i, c in enumerate(cursors)]
    return dict(roles=rows, directory_page=dict(kind="roles", tenant_id="team", session_id="session",
        version=PIN, page_size=20, after=after, next=cursors[-1] if count == 20 and more else None,
        previous=("0" if previous is None else previous) if anchor else None, row_cursors=cursors))


class MacRolePageTests(unittest.TestCase):
    def has(self, text, *needles):
        for needle in needles:
            self.assertIn(needle, text)

    def ordered(self, text, *needles):
        offset = 0
        for needle in needles:
            found = text.find(needle, offset)
            self.assertGreaterEqual(found, 0, needle)
            offset = found + len(needle)

    def test_01_metadata_exact_dynamic_keys_and_mandatory_explicit_null(self):
        self.has(PAGE, "keyedBy: DynamicKeys.self", "dynamic.allKeys.count == 9",
                 "Set(dynamic.allKeys.map { $0.stringValue }) == expected", "c.contains(.next), c.contains(.previous)",
                 "c.decodeNil(forKey: .next)", "c.decodeNil(forKey: .previous)")
        self.assertNotIn("decodeIfPresent", PAGE)
        original = document(count=0)
        self.assertEqual(read_page(original)["rows"], [])
        for key in original["directory_page"]:
            with self.subTest(key=key):
                bad = deepcopy(original); del bad["directory_page"][key]
                with self.assertRaises(ValueError): read_page(bad)
        bad = deepcopy(original); bad["directory_page"]["private"] = 1
        with self.assertRaises(ValueError): read_page(bad)

    def test_02_one_strict_twenty_row_page_keeps_legacy_200_decoder_only(self):
        self.has(PAGE, "static let pageSize = 20", "maximum: RolePages.pageSize", "rows.count <= Self.pageSize")
        self.has(DOC, "let page: RolePages?", "page: RolePages? = nil", "maximum: 200", "page = nil")
        for count in range(21):
            self.assertEqual(len(read_page(document(count=count))["rows"]), count)
        with self.assertRaises(ValueError): read_page(document(count=21))
        with self.assertRaises(ValueError): read_page({"roles": []})

    def test_03_full_safe_identifiers_closed_roles_and_compound_uniqueness(self):
        row = span(DOC, "struct SessionRoleRow:", "struct SessionRoleDocument:")
        self.has(row, "SessionManagementValidation.identifier(userID)", 'userID + "/" + role.rawValue')
        self.has(DOC, "case viewer, collector, controller")
        self.has(PAGE, "seen.insert(row.id).inserted")
        for user in ("", "a" * 129, "a/b", "a\n", "aé", "a＿"):
            bad = document(count=1); bad["roles"][0]["user_id"] = user
            with self.subTest(user=user), self.assertRaises(ValueError): read_page(bad)
        bad = document(count=2); bad["roles"][1] = deepcopy(bad["roles"][0])
        with self.assertRaises(ValueError): read_page(bad)
        bad["roles"][1]["role"] = "collector"
        self.assertEqual(len(read_page(bad)["rows"]), 2)
        bad["roles"][1]["role"] = "owner"
        with self.assertRaises(ValueError): read_page(bad)

    def test_04_actual_integer_row_types_safe_versions_and_page_size(self):
        self.has(DOC, '"revoked", "page_size"', "c.decode(Int.self, forKey: .revoked)",
                 "raw == 0 || raw == 1", "integer(version, minimum: 1)")
        self.has(PAGE, "c.decode(Int.self, forKey: .pageSize) == Self.pageSize")
        for field, values in (("revoked", (True, False, 0.0, "0", -1, 2, None)),
                              ("version", (True, False, 1.0, "1", -1, 0, MAX + 1, None))):
            for value in values:
                bad = document(count=1); bad["roles"][0][field] = value
                with self.subTest(field=field, value=value), self.assertRaises(ValueError): read_page(bad)
        good = document(count=1); good["roles"][0]["version"] = MAX
        self.assertEqual(read_page(good)["rows"][0]["version"], MAX)
        for value in (True, 20.0, "20", 0, 19, 21):
            bad = document(); bad["directory_page"]["page_size"] = value
            with self.assertRaises(ValueError): read_page(bad)

    def test_05_canonical_ascii_cursors_include_zero_and_safe_max(self):
        decimal = span(DOC, "static func decimal(", "static func retentionDays(")
        self.has(decimal, "value.utf8.count <= 16", "(48...57).contains($0)", 'value == "0"', "result <= maximum")
        self.has(PAGE, "maximum: SessionManagementValidation.maximumVersion")
        for valid in ("0", "1", "9", "10000", str(MAX)):
            self.assertEqual(cursor(valid), int(valid))
        for invalid in ("", "00", "01", "+1", "-1", "1.0", "1e2", "１", "١", "1\n", " 1", str(MAX + 1), 1, 1.0, True):
            with self.subTest(value=invalid), self.assertRaises(ValueError): cursor(invalid)

    def test_06_scope_kind_after_and_pin_all_bound_before_publication(self):
        self.has(PAGE, 'c.decode(String.self, forKey: .kind) == "roles"', "self.tenantID == tenantID",
                 "self.sessionID == sessionID", "after == request.after", "request.directoryVersion == version")
        for key, value in (("kind", "members"), ("tenant_id", "other"), ("session_id", "else"),
                           ("after", "3"), ("version", "A" * 64), ("version", "b" * 64)):
            bad = document(); bad["directory_page"][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError): read_page(bad, pin=PIN)
        with self.assertRaises(ValueError): read_page(document(after="60"), after="60")
        self.assertEqual(read_page(document(after="60"), after="60", pin=PIN)["page"]["after"], "60")

    def test_07_row_cursor_alignment_strict_order_and_bad_last_row_atomicity(self):
        self.has(PAGE, "rowCursors.count == rows.count", "zip(rows, rowCursors)", "number > last",
                 "try page.validate(rows: roles)")
        for cursors in (("0", "6"), ("3", "3"), ("6", "3"), ("3",), ("3", "6", "9"), ("3", str(MAX + 1))):
            bad = document(count=2); bad["directory_page"]["row_cursors"] = list(cursors)
            with self.subTest(cursors=cursors), self.assertRaises(ValueError): read_page(bad)
        state = NativeRolePages(); prior = state.initial(document(), now=0); op = state.begin(prior, "next", 1)
        bad = document(after=op.after); bad["roles"][-1]["version"] = True
        with self.assertRaises(ValueError): state.publish(op, bad, now=2)
        self.assertIs(state.loaded, prior); self.assertTrue(state.blocked)
        state.fail(op)

    def test_08_next_full_last_cursor_and_previous_zero_are_not_offsets(self):
        self.has(PAGE, "rows.count == Self.pageSize, next == rowCursors.last", "guard let edge",
                 "Self.cursor(previous) < anchor", "Request(after: edge, directoryVersion: version)")
        for count in range(20):
            bad = document(count=count); bad["directory_page"]["next"] = "60"
            with self.assertRaises(ValueError): read_page(bad)
        bad = document(); bad["directory_page"]["next"] = "59"
        with self.assertRaises(ValueError): read_page(bad)
        page = read_page(document(after="60"), after="60", pin=PIN)
        self.assertEqual(page["page"]["previous"], "0")
        for previous in (None, "60", "61", "00", 0):
            bad = document(after="60"); bad["directory_page"]["previous"] = previous
            with self.assertRaises(ValueError): read_page(bad, after="60", pin=PIN)

    def test_09_fixed_roles_get_query_not_generic_or_query_post(self):
        generic = span(API, "private func makeManagementRequest(", "private func makeManagementRolePageRequest(")
        specific = span(API, "private func makeManagementRolePageRequest(", "private func managementRequest<")
        self.has(generic, "SessionManagementCard?", "components.queryItems = nil", "url.query == nil")
        self.assertNotIn("RolePages", generic)
        self.has(specific, "makeManagementRequest(.roles, scope: scope)", 'request.httpMethod == "GET"',
                 "request.httpBody == nil", "components.queryItems = try page.queryItems()", '"/roles"',
                 "url.scheme == origin.url.scheme", "url.host == origin.url.host", "url.port == origin.url.port")
        self.has(PAGE, 'URLQueryItem(name: "page_size", value: "20")', 'URLQueryItem(name: "after", value: after)',
                 'URLQueryItem(name: "directory_version", value: directoryVersion)', "fileprivate init(after:")
        self.assertNotIn('"POST"', specific)
        self.assertEqual(PAGE.count("URLQueryItem(name:"), 3)

    def test_10_actual_default_load_is_strict_paged_with_before_after_owner(self):
        load = span(API, "func loadSessionRoles()", "func saveSessionRole(")
        self.ordered(load, "RolePages.Request.initial", "await managementSnapshot", "RolePages.WireDocument",
                     "makeManagementRolePageRequest", "wire.document", "await managementSnapshot", "checkManagementRequest",
                     "managementBaselines[.roles] =", "return SessionManagementLoad")
        self.assertEqual(load.count("await managementSnapshot"), 2)
        self.assertNotIn("let value: SessionRoleDocument = try await managementRequest", load)
        self.assertNotIn("catch", load)
        self.has(MODEL, "let receipt = try await ctx.owner.loadSessionRoles()")

    def test_11_current_token_scope_expiry_and_edge_precheck_before_nonce_io(self):
        page = span(API, "func pageSessionRoles(", "func loadSessionRoles()")
        self.ordered(page, "requireManagementBaseline(.roles, token: token", "loaded.roles?.page", "selectedAccess?.expired != true",
                     "page.continuation(direction)", "Task.checkCancellation()", "consumeManagement(.roles", "await managementSnapshot")
        baseline = span(API, "private func requireManagementBaseline(", "private func consumeManagement(")
        self.has(baseline, "loaded.token == token", "!loaded.consumed", "Date() < loaded.expiresAt",
                 "loaded.scope.credentialGeneration == scope.credentialGeneration", "loaded.scope.generation == scope.generation",
                 "loaded.scope.bearer == scope.bearer", "loaded.scope.tenantID == scope.tenantID", "loaded.scope.sessionID == scope.sessionID")
        state = NativeRolePages(); old = state.initial(document(), 0)
        with self.assertRaises(ValueError): state.begin(old, "previous", 1)
        self.assertEqual(state.request, 0); self.assertFalse(state.blocked)
        successor = state.initial(document(), 5)
        with self.assertRaises(ValueError): state.begin(old, "next", 6)
        with self.assertRaises(ValueError): state.begin(successor, "next", successor.deadline)
        self.assertEqual(state.request, 0); self.assertIs(state.loaded, successor)

    def test_12_original_deadline_and_token_rotate_never_renew_on_flips(self):
        page = span(API, "func pageSessionRoles(", "func loadSessionRoles()")
        self.has(page, "capturedDeadline = captureRoleManagementDeadline(loaded)",
                 "min(capturedDeadline, managementDeadline(before))", "min(deadline, managementDeadline(after))",
                 "nextToken = UUID()", "token: nextToken")
        self.assertNotIn("addingTimeInterval", page)
        clamp = span(API, "private func captureRoleManagementDeadline(", "private func requireManagementBaseline(")
        self.has(clamp, "loaded?.expiresAt", "bearerExpires", "selectedAccess?.expiresAt", "min(deadline, Date(timeIntervalSince1970: expiry))")
        self.has(MODEL, "receipt.expiresAt <= load.expiresAt", "receipt.token != load.token")
        state = NativeRolePages(); first = state.initial(document(), 0, content=250000)
        old = first
        for now in range(1, 10001, 1000):
            op = state.begin(old, "next", now)
            self.assertTrue(state.publish(op, document(after=op.after), now + 1, content=999999))
            self.assertLessEqual(state.loaded.deadline, first.deadline)
            self.assertIsNot(state.loaded, old); old = state.loaded
        op = state.begin(old, "next", 12000)
        state.publish(op, document(after=op.after), 12001, content=15000)
        self.assertEqual(state.loaded.deadline, 15000)
        self.has(API, "min(bearerExpires, Date().addingTimeInterval(300))", "snapshot?.expiresAt")

    def test_13_failure_cancel_conflict_block_owned_page_not_successor(self):
        page = span(API, "func pageSessionRoles(", "func loadSessionRoles()")
        caught = page[page.index("} catch {"):]
        self.assertNotIn("managementBaselines", caught); self.assertNotIn("removeAll", page)
        self.has(API, "current.token == loaded.token, current.consumed")
        for cause in ("cancel", "409", "malformed", "timeout"):
            state = NativeRolePages(); old = state.initial(document(), 0); op = state.begin(old, "next", 1)
            state.fail(op)
            self.assertTrue(state.blocked, cause); self.assertIs(state.loaded, old)
            with self.assertRaises(ValueError): state.begin(old, "next", 2)
            with self.assertRaises(ValueError): state.expected("user_3", "viewer", 2)
            state.reset(); newer = state.initial(document(count=2), 3)
            state.fail(op); self.assertIs(state.loaded, newer); self.assertFalse(state.blocked)
            self.assertFalse(state.publish(op, document(after=op.after), 4))

    def test_14_current_401_and_resource_403_fences_stay_before_cancel(self):
        transport = span(API, "private func managementRequest<", "private func managementSnapshot(")
        after = transport[transport.index("let (bytes, rawResponse)"):]
        self.ordered(after, "checkManagementCredentialIdentity(scope)", "response.statusCode == 401", "resetCredentials()",
                     "checkManagementIdentity(scope)", "case 403:", "case 404:", "case 410:",
                     "checkManagementRequest(scope, nonce: nonce)", "response.statusCode == 409")
        credential = span(API, "private func checkManagementCredentialIdentity(", "private func checkManagementIdentity(")
        for forbidden in ("Task.checkCancellation", "managementNonce", "scope.sessionID", "scope.tenantID"):
            self.assertNotIn(forbidden, credential)
        failure = span(MODEL, "private func failure(", "private func record<")
        self.ordered(failure, "ctx.isCurrentAccount()", "case .loginRequired", "ctx.isCurrent()", "case .rejected(403", "guard ownsResult")

    def test_15_model_precheck_owns_operation_without_cancel_or_clear(self):
        page = span(MODEL, "func page(_ direction: RolePages.Direction, context", "func save(_ card:")
        self.ordered(page, "guard canPage(direction)", "oldPage.continuation(direction)", "requiresReload.insert(.roles)",
                     "begin(ctx", "task = Task", "ctx.owner.pageSessionRoles")
        self.assertNotIn("clearCard(", page); self.assertNotIn("cancelRequest()", page)
        self.has(page, "loads[.roles]?.token == load.token", "defer { release(ctx, expected: expected, ticket: ticket) }")
        release = span(MODEL, "private func release(", "private func failure(")
        self.has(release, "serial == expected, busyOwner == ticket")
        state = NativeRolePages(); old = state.initial(document(), 0); op = state.begin(old, "next", 1)
        request = state.request
        with self.assertRaises(ValueError): state.begin(old, "next", 2)
        self.assertEqual(state.request, request); self.assertIs(state.pending, op)

    def test_16_success_preserves_literal_drafts_failure_keeps_confirmation(self):
        page = span(MODEL, "func page(_ direction: RolePages.Direction, context", "func save(_ card:")
        for field in ('roleUserID', 'role', 'revoked', 'glossaryText', 'glossaryMode', 'daysText', 'roleReceipt'):
            self.assertNotRegex(page, r'(?m)^\s*' + re.escape(field) + r'\s*=(?!=)')
        self.ordered(page, "try record(receipt", "roles = receipt.document", "existingRole =", "roleConfirmed = false", "requiresReload.remove(.roles)")
        self.assertNotIn("roleConfirmed =", page[page.index("} catch {"):])
        literal = dict(user_id="user_3", role="controller", revoked=True, glossary=" 粵語\t literal ", retention="030")
        state = NativeRolePages(); old = state.initial(document(), 0); state.draft = deepcopy(literal); state.confirm = True
        op = state.begin(old, "next", 1); state.fail(op)
        self.assertEqual(state.draft, literal); self.assertTrue(state.confirm)
        state.initial(document(), 3); op = state.begin(state.loaded, "next", 4)
        state.publish(op, document(after=op.after), 5)
        self.assertEqual(state.draft, literal); self.assertFalse(state.confirm)

    def test_17_selected_key_rebinds_only_current_page_or_offpage_zero(self):
        self.has(MODEL, "existingRole = receipt.document.roles.contains { $0.userID == roleUserID && $0.role == role }",
                 "if existingRole { return found?.version }", "return found == nil ? 0 : nil")
        state = NativeRolePages(); old = state.initial(document(), 0)
        self.assertEqual(state.expected("user_3", "viewer", 1), 1)
        op = state.begin(old, "next", 2); state.publish(op, document(after=op.after), 3)
        self.assertEqual(state.expected("user_3", "viewer", 4), 0)
        self.assertEqual(state.expected("user_63", "viewer", 4), 1)
        self.assertEqual(state.expected("user_63", "collector", 4), 0)

    def test_18_sparse_navigation_one_current_page_and_bounded_memory_shape(self):
        state = NativeRolePages(); state.initial(document(), 0)
        for now in range(1, 51):
            old = state.loaded; op = state.begin(old, "next", now)
            state.publish(op, document(after=op.after), now)
            self.assertEqual(len(state.loaded.document["rows"]), 20)
            self.assertNotIn("history", vars(state)); self.assertNotIn("pages", vars(state))
        old = state.loaded; op = state.begin(old, "previous", 52)
        self.assertEqual(op.after, "0")
        state.publish(op, document(), 53)
        self.assertEqual(state.loaded.document["page"]["after"], "0")
        self.has(MODEL, "roles = receipt.document")
        self.assertNotIn("roles.append(", MODEL)
        self.assertNotIn("pageHistory", API + MODEL)

    def test_19_save_cas_current_row_not_pin_consumes_requires_explicit_reload(self):
        save = span(API, "func saveSessionRole(", "func loadSessionGlossary()")
        self.ordered(save, "guard confirmed", "requireManagementBaseline(.roles", "rows.first", "?.version ?? 0) == expected",
                     "consumeManagement(.roles", "await managementSnapshot", "body: body", "reply.validate")
        self.assertNotIn("directoryVersion", save); self.assertNotIn("loadSessionRoles", save)
        model = span(MODEL, "func save(_ card:", '\n    }\n')
        self.ordered(model, "requiresReload.insert(card)", "begin(ctx", "task = Task", "ctx.owner.saveSessionRole")
        self.assertNotIn("requiresReload.remove", model); self.assertNotIn("clearCard(", model)
        state = NativeRolePages(); old = state.initial(document(), 0); op = state.begin(old, "next", 1)
        with self.assertRaises(ValueError): state.expected("user_3", "viewer", 2)
        state.fail(op)
        with self.assertRaises(ValueError): state.expected("new", "collector", 3)

    def test_20_explicit_44_point_buttons_bounds_and_existing_lifecycle_clear(self):
        roles = span(APP, 'DisclosureGroup("Session roles', 'DisclosureGroup("Session glossary')
        self.has(roles, 'Button("Previous roles") { management.page(.previous) }.frame(minHeight: 44)',
                 'Button("Next roles") { management.page(.next) }.frame(minHeight: 44)',
                 "!management.canPage(.previous)", "!management.canPage(.next)", "document.roles.count", "/ 20 rows",
                 "not a member directory", "Owner is implicit", "CAS version 0")
        self.assertNotIn(".task", roles); self.assertNotIn("onAppear", roles); self.assertNotIn("onChange", roles)
        for start, end in (("func start()", "func stop(reason:"), ("func stop(reason:", "func completeSession()")):
            self.ordered(span(WORKSPACE, start, end), "management.clearPrivate()", "invalidateManagementRequests()", "Task {")
        self.has(WORKSPACE, "func backgrounded() { clearCaptureGate(); cancelManagement() }")
        state = NativeRolePages(); old = state.initial(document(), 0); state.draft = {"private": "copy"}; op = state.begin(old, "next", 1)
        state.reset(); self.assertFalse(state.publish(op, document(after=op.after), 2)); self.assertEqual(state.draft, {})
        transport = span(API, "private func managementRequest<", "private func managementSnapshot(")
        self.has(transport, "transport.bytes(for: request)", "data.count < SessionManagementValidation.maximumBytes")
        self.has(DOC, "maximumBytes = 1 * 1024 * 1024", "maximumBodyBytes = 65_536")


if __name__ == "__main__":
    unittest.main(verbosity=2)
