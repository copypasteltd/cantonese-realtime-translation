"""Twenty iOS T10 source checks plus finite independent contract/mock examples.
No Swift/Foundation execution, compiler/SDK/app/browser/audio/services or real HTTP.
Python oracle results are not evidence of native decoding, UI or platform behavior.
"""
from pathlib import Path
import re
import sys
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from session_management_reference import (
    SessionManagementReference, roles, terms, role_patch, glossary_patch, retention_patch,
)

ROOT = HERE.parents[1]
SRC = ROOT / "apps/ios/Sources"
API = (SRC / "NativeAPI.swift").read_text(encoding="utf-8")
APP = (SRC / "App.swift").read_text(encoding="utf-8")
VALUES = (SRC / "SessionManagement.swift").read_text(encoding="utf-8")
MODEL = (SRC / "SessionManagementModel.swift").read_text(encoding="utf-8")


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
    raise AssertionError("Unbalanced source check, not a Swift parser: " + marker)


def role_document(flag=0, version=3):
    return {"roles": [{"user_id": "user_A", "role": "collector", "revoked": flag, "version": version}]}


def policy(expired=False):
    return {"session_id": "session_A", "retention_days": 30, "version": 12,
            "expired": expired, "accessible": not expired}


class IOSSessionManagementSourceMockTests(unittest.TestCase):
    def ordered(self, text, *parts):
        position = 0
        for part in parts:
            found = text.find(part, position)
            self.assertGreaterEqual(found, 0, part)
            position = found + len(part)

    def test_01_owned_sendable_models_plain_native_memory_only(self):
        self.assertIn("sources: [Sources]", (SRC.parent / "project.yml").read_text(encoding="utf-8"))
        for name in ("SessionRolesDocument", "SessionRoleReply", "SessionGlossaryDocument", "SessionRetentionDocument", "SessionManagementAuthority"):
            self.assertRegex(VALUES, r"struct " + name + r": Decodable, Sendable")
        self.assertIn("@MainActor final class SessionManagementModel", MODEL)
        self.assertIn("let sessionManagement = SessionManagementModel()", APP)
        for forbidden in ("UserDefaults.", "Keychain.", "FileManager", "UIPasteboard", "NSLog(", "print(", "WKWebView", "URLSession", "onAppear", "Timer("):
            self.assertNotIn(forbidden, VALUES + MODEL)
        for plain in ("UITextView()", "view.dataDetectorTypes = []", "view.allowsEditingTextAttributes = false", "view.isSelectable = true", "view.text = text"):
            self.assertIn(plain, MODEL)

    def test_02_fixed_routes_and_existing_generic_timeout_contract(self):
        route = block(API, "private func managementURL(")
        for part in ('"/v1/sessions/"', '"/roles"', '"/glossary"', '"/retention"', "url.scheme == origin.scheme", "url.host == origin.host", "url.port == origin.port", "c.query == nil", "c.fragment == nil"):
            self.assertIn(part, route)
        for part in ("queryItems", "token", "delete", "tenant/glossary", "workspaces/"):
            self.assertNotIn(part, route)
        generic = block(API, "private func request<")
        self.assertIn(".data(for: r)", generic)
        self.assertNotIn("management", generic)
        self.assertIn("guard authenticated, body != nil, createPath", generic)
        self.assertIn("c.timeoutIntervalForRequest = 15; c.timeoutIntervalForResource = 30", API)

    def test_03_streams_one_mib_including_fresh_authority(self):
        request = block(API, "private func managementRequest<")
        self.assertIn("maximumBytes = 1_048_576", VALUES)
        self.assertNotIn(".data(for:", request)
        self.ordered(request, "body.count <= SessionManagementValidation.maximumBodyBytes", "await transport!.bytes(for: request)", "for try await byte in stream", "bytes.count < SessionManagementValidation.maximumBytes", "bytes.append(byte)")
        self.assertIn("maximumBodyBytes = 65_536", VALUES)
        fresh = block(API, "private func managementSnapshot(")
        self.assertIn("managementRequest(.authority", fresh)
        self.assertNotRegex(masked(fresh), r"\bsnapshot\(|\brequest\(")
        self.assertNotIn("Idempotency-Key", request)

    def test_04_header_unicode_and_integer_spelling_preflight(self):
        headers = block(VALUES, "static func headers(")
        for part in ("fields.count <= 1", '!value.contains(",")', '!value.contains("\\r")', '!value.contains("\\n")', 'parts.first == "application/json"', 'encoding.lowercased() != "identity"', 'raw == "0" || raw.utf8.first != 48', "count <= maximumBytes"):
            self.assertIn(part, headers)
        request = block(API, "private func managementRequest<")
        self.ordered(request, "SessionManagementValidation.headers(response)", "for try await byte in stream", "length == bytes.count", "SessionManagementJSON.validate(bytes)", "JSONDecoder().decode(T.self, from: bytes)")
        lexical = block(VALUES, "enum SessionManagementJSON")
        for part in ("SnapshotJSON.validateUnicode(data)", '"version", "revoked", "retention_days", "expected_version"', "raw.allSatisfy", "raw.count == 1 || raw.first != 48"):
            self.assertIn(part, lexical)

    def test_05_current_401_beats_nonce_cancel_body_but_not_old_identity(self):
        request = block(API, "private func managementRequest<")
        response = request[request.index("let (stream, response)"):]
        self.ordered(response, "guard managementCredentialCurrent(scope)", "response as? HTTPURLResponse", "response.statusCode == 401", "invalidateIdentity(); throw APIError.loginRequired", "guard managementIdentityCurrent(scope)", "try requireManagement(scope", "SessionManagementValidation.headers(response)")
        credential = block(API, "private func managementCredentialCurrent(")
        self.assertIn("identityGeneration == scope.identity.generation && bearer == scope.identity.token", credential)
        self.assertNotRegex(masked(credential), r"sessionID|tenant|managementRequestNonce|Task.isCancelled")
        # Finite contract example: same generation/bearer with changed resource still handles 401.
        captured = {"generation": 4, "bearer": "A", "sid": "old", "tenant": "t"}
        current_auth = dict(captured, sid="new", tenant="other")
        same_credential = lambda x: (x["generation"], x["bearer"]) == (captured["generation"], captured["bearer"])
        self.assertTrue(same_credential(current_auth))
        self.assertFalse(same_credential(dict(current_auth, generation=5)))
        self.assertFalse(same_credential(dict(current_auth, bearer="B")))
        ref = SessionManagementReference(); ref.select("tenant_A", "session_A")
        old = ref.begin("roles"); current = ref.begin("glossary")
        self.assertTrue(ref.rejected(old, 401)); self.assertIsNone(ref.session)
        ref.select("tenant_B", "session_B"); newest = ref.begin("retention")
        self.assertFalse(ref.rejected(current, 401)); self.assertEqual(ref.busy, newest)

    def test_06_resource_denial_old_nonce_and_self_invalidation_reach_parent(self):
        request = block(API, "private func managementRequest<")
        response = request[request.index("let (stream, response)"):]
        self.ordered(response, "guard managementIdentityCurrent(scope)", "[403, 404, 410]", "managementResourceFailure(failure", "try requireManagement(scope")
        cleanup = block(API, "private func managementResourceFailure(")
        self.assertIn("guard managementIdentityCurrent(scope)", cleanup)
        for forbidden in ("nonce", "Task.isCancelled", "requireManagement"):
            self.assertNotIn(forbidden, masked(cleanup))
        fail = block(MODEL, "private func failure(")
        self.ordered(fail, "guard ctx.credentialCurrent()", "case .loginRequired", "clearPrivate(); await ctx.authorityFailure(error)", "guard ctx.identityCurrent()", "case .rejected(403)", "guard ownsResult")
        self.ordered(block(APP, "private func managementFailed("), "guard signedIn, api === owner, identityGeneration == identity", "case .loginRequired", "guard current(owner, identity: identity, session: sid)")
        parent = block(APP, "private func managementFailed(")
        self.assertIn("current(owner, identity: identity, session: sid), workspaceID == tenant", parent)
        self.assertNotRegex(masked(parent), r"canUse|canSave|Task.isCancelled|operationSerial|actorTicket")
        ref = SessionManagementReference(); ref.select("t", "s"); old = ref.begin("roles"); ref.begin("glossary")
        self.assertTrue(ref.rejected(old, 403)); self.assertIsNone(ref.document)

    def test_07_route_specific_revoked_actual_types_normalize_boolean(self):
        row = block(VALUES, "struct SessionRoleRow:")
        self.assertIn("if saved { revoked = try c.decode(Bool.self", row)
        self.assertIn("let flag = try c.decode(Int.self", row)
        self.assertIn("flag == 0 || flag == 1", row)
        self.assertIn("revoked = flag == 1", row)
        self.assertFalse(roles(role_document(0))["roles"][0]["revoked"])
        self.assertTrue(roles({"role": role_document(True)["roles"][0]}, saved=True)["roles"][0]["revoked"])
        for invalid in (True, False, "0", "1", 0.0, 2, None):
            with self.assertRaises((ValueError, TypeError)):
                roles(role_document(invalid))
        with self.assertRaises(ValueError):
            roles({"role": role_document(1)["roles"][0]}, saved=True)

    def test_08_role_lists_fail_closed_duplicate_keys_and_safe_versions(self):
        doc = block(VALUES, "struct SessionRolesDocument:")
        self.assertIn("maximum: 200", doc)
        self.assertIn("Set(roles.map { $0.id }).count == roles.count", doc)
        self.assertIn('userID + ":" + role.rawValue', VALUES)
        self.assertIn("maximumExpectedVersion: Int64 = 9_007_199_254_740_990", VALUES)
        for bad in (role_document(version=0), role_document(version=True), role_document(version=2**53)):
            with self.assertRaises(ValueError): roles(bad)
        duplicate = role_document(); duplicate["roles"] *= 2
        with self.assertRaises(ValueError): roles(duplicate)
        with self.assertRaises(ValueError): roles({"roles": [dict(role_document()["roles"][0], user_id="u" + str(i)) for i in range(201)]})

    def test_09_role_loaded_row_cas_or_explicit_new_zero_and_confirmation(self):
        loaded = roles(role_document())
        self.assertEqual(role_patch(loaded, "user_A", "collector", True, True)["expected_version"], 3)
        self.assertEqual(role_patch(loaded, "new_user", "viewer", False, True)["expected_version"], 0)
        for invalid in (("user_A", "owner", False, True), ("user_A", "viewer", False, False)):
            with self.assertRaises(ValueError): role_patch(loaded, *invalid)
        save = block(API, "func saveSessionRole(")
        self.ordered(save, "loadedManagement(.roles", "patch.expected_version == expected", "SessionManagementValidation.body(patch)", "managementSnapshot(scope", "blockManagement(.roles", "managementRequest(.roles", "patch.validate(value.role)")
        self.assertIn("roleExpectedVersion", MODEL)
        self.assertIn("I explicitly confirm", MODEL)
        self.assertIn("row.version == expected_version + 1", VALUES)

    def test_10_glossary_inherit_null_and_empty_override_are_distinct(self):
        self.assertIsNone(glossary_patch({"version": 4}, None)["entries"])
        self.assertEqual(glossary_patch({"version": 4}, [])["entries"], [])
        patch = block(VALUES, "struct SessionGlossaryPatch:")
        self.assertIn("try c.encodeNil(forKey: .entries)", patch)
        self.assertIn("allow_active = false", patch)
        self.assertIn("value.version == expected_version + 1", patch)
        self.assertIn("SessionManagementValidation.sameTerms(entries, value.entries)", patch)
        self.assertIn("glossaryMode == .inherit ? nil", MODEL)

    def test_11_terms_bounds_unicode_categories_and_spelling(self):
        original = [{"source": " Ａ ", "target": "e\u0301"}]
        self.assertEqual(terms(original), original)
        for entry in ([{"source": "a" * 81, "target": "b"}], [{"source": "x", "target": "\u200d"}], [{"source": "x", "target": "\u2028"}], [{"source": " ", "target": "b"}]):
            with self.assertRaises(ValueError): terms(entry)
        with self.assertRaises(ValueError): terms([{"source": str(i), "target": "b"} for i in range(51)])
        with self.assertRaises(ValueError): terms([{"source": str(i).ljust(80, "a"), "target": "b" * 80} for i in range(26)])
        self.assertIn("unicodeScalars.count", VALUES)
        self.assertIn("precomposedStringWithCompatibilityMapping", VALUES)
        self.assertIn("total <= 4000", VALUES)
        self.assertIn("case .control, .format, .surrogate, .lineSeparator, .paragraphSeparator", VALUES)

    def test_12_exact_utf8_and_honest_unicode_casefold_limit(self):
        self.assertIn("a.utf8.elementsEqual(b.utf8)", VALUES)
        self.assertIn("Data(normalized.utf8)", VALUES)
        self.assertIn("normalized.utf8.allSatisfy({ $0 < 128 })", VALUES)
        self.assertIn("Swift lowercase is NOT Python Unicode casefold", VALUES)
        self.assertIn("do not certify Python Unicode casefold parity", MODEL)
        for entries in ([{"source": "A", "target": "1"}, {"source": " a ", "target": "2"}], [{"source": "Straße", "target": "1"}, {"source": "STRASSE", "target": "2"}]):
            with self.assertRaises(ValueError): terms(entries)
        # Python examples document the server boundary, not native casefold execution.
        self.assertNotEqual("é".encode(), "e\u0301".encode())

    def test_13_glossary_effective_version_hash_and_future_boundary(self):
        doc = block(VALUES, "struct SessionGlossaryDocument:")
        for part in ("c.contains(.entries)", "decodeNil(forKey: .entries)", "self.override == (entries != nil)", 'applies_to == "future_segments"', "effective.validateVersion(session: version)", "sameTerms(entries, effective.entries)", "content_hash == effective.content_hash"):
            self.assertIn(part, doc)
        version = block(VALUES, "func validateVersion(session:")
        for part in ('hasPrefix("tenant")', 'hasPrefix("session")', 'digits == "0" || digits.first != "0"', "== session"):
            self.assertIn(part, version)
        self.assertIn("value.utf8.count == 64", block(VALUES, "static func hash("))
        self.assertIn("Hashes have syntax checks only, without authenticity verification", MODEL)
        self.assertIn("Loaded effective terms", MODEL)
        self.assertNotIn("SHA256.hash", VALUES)

    def test_14_retention_exact_status_fixed_contracts_and_canonical_days(self):
        doc = block(VALUES, "struct SessionRetentionDocument:")
        for key in ("exists", "expired", "blocked", "accessible", "original_audio_stored", "deletion_scope", "needs_contract"):
            self.assertIn(key, doc)
        self.assertIn("accessible == !(expired || blocked)", doc)
        self.assertIn("Set(needs_contract) == Self.requiredContracts", doc)
        self.assertNotIn("case state", doc)
        self.assertIn("guard value.isFinite", doc)
        self.assertIn('text == "0" || text.utf8.first != 48', block(VALUES, "static func retentionDays("))
        self.assertEqual(retention_patch(policy(), 365), {"retention_days": 365, "expected_version": 12})
        for days in (-1, 366, True, 1.0, "30"):
            with self.assertRaises(ValueError): retention_patch(policy(), days)

    def test_15_retention_get_has_no_content_snapshot_before_or_after(self):
        load = block(API, "func loadSessionManagement(")
        branch = load[load.index("if card == .retention {"):load.index("} else {")]
        self.assertIn("managementRequest(.retention", branch)
        self.assertIn("policy.validate(session: session)", branch)
        self.assertNotIn("managementSnapshot", branch)
        allows = block(APP, "func canLoadManagement(")
        self.assertIn("return card == .retention || SessionManagementValidation.permits(selectedAccess)", allows)
        self.assertIn("policy.contentUnavailable", branch)
        self.assertIn("Owner retention metadata remains read-only", MODEL)
        with self.assertRaises(ValueError): retention_patch(policy(expired=True), 1)

    def test_16_all_posts_fresh_idle_ended_tracks_and_own_card_cas(self):
        authority = block(VALUES, "func authorize(session:")
        for part in ("permissions.owner, permissions.read", "DirectoryValidation.now < expiresAt!", 'state == "idle"', 'tracks.allSatisfy({ $0.state == "ended" })', "!glossary || !completed"):
            self.assertIn(part, authority)
        for marker, card in (("func saveSessionRole(", "roles"), ("func saveSessionGlossary(", "glossary"), ("func saveSessionRetention(", "retention")):
            save = block(API, marker)
            self.ordered(save, "loadedManagement(." + card, "SessionManagementValidation.body(patch)", "beginManagement", "managementSnapshot(scope", "writing: true", "blockManagement(." + card, "managementRequest(." + card)
        retention = block(API, "func saveSessionRetention(")
        self.assertIn("patch.expected_version == loaded.version", retention)
        self.assertNotIn("selectedAccess?.version", retention)
        self.assertIn("glossary: true", block(API, "func saveSessionGlossary("))

    def test_17_immediate_expired_success_keeps_receipt_clears_private_content(self):
        save = block(API, "func saveSessionRetention(")
        self.ordered(save, "managementRequest(.retention", "patch.validate(value, session: session)", "if value.contentUnavailable", "managementContentExpired(scope)", "} else { _ = try await managementSnapshot")
        expired = block(API, "private func managementContentExpired(")
        for part in ("revokeExport(); revokeContent(); selectedAccess = nil", "managementBaselines[.roles] = nil", "managementBaselines[.glossary] = nil"):
            self.assertIn(part, expired)
        self.assertNotIn("sessionID = nil", expired)
        parent = block(APP, "private func managementContentExpired(")
        self.assertIn("transcriptContent.clearPrivate()", parent)
        self.assertIn("resetCaptions(); selectedAccess = nil", parent)
        self.assertNotIn("sessionManagement.clearPrivate()", parent)
        self.ordered(block(MODEL, "func saveRetention()"), "try patch.validate(reply", "savedRetention = reply", "if reply.contentUnavailable", "ctx.contentExpired()")

    def test_18_conflict_uncertainty_copyable_drafts_require_explicit_reload(self):
        ref = SessionManagementReference(); ref.select("t", "s"); ticket = ref.begin("glossary")
        ref.loaded(ticket, {"version": 2}); ref.draft = "literal\ncopyable\tdraft"
        ref.submit({"entries": []}); ref.rejected(ticket, 409)
        self.assertEqual(ref.draft, "literal\ncopyable\tdraft"); self.assertTrue(ref.needs_reload)
        with self.assertRaises(ValueError): ref.submit({"entries": None})
        fail = block(MODEL, "private func failure(")
        self.assertIn("requiresReload(card)", fail)
        self.assertNotIn("glossaryDraft =", fail); self.assertNotIn("retentionDraft =", fail)
        self.assertNotIn("loadSessionManagement", fail)
        for part in ("Explicit Reload", "copyable draft retained", "Save uncertain"):
            self.assertIn(part, fail)
        self.assertIn("view.isSelectable = true", MODEL)

    def test_19_polling_lifecycle_and_mutual_busy_clear_before_await(self):
        observe = block(MODEL, "func observe(")
        self.assertNotIn("load(", observe); self.assertNotIn("glossaryDraft =", observe)
        ref = SessionManagementReference(); ref.select("t", "s"); ticket = ref.begin("roles"); ref.loaded(ticket, role_document()); ref.draft = "preserve"; ref.metadata()
        self.assertEqual(ref.draft, "preserve")
        for marker in ("private func invalidateIdentity()", "private func beforeSwitch(", "func createSession()", "func start(", "func stop()", "func obscured()", "func logout()", "func credentialsEdited()"):
            value = block(APP, marker)
            self.assertIn("sessionManagement.clearPrivate()", value, marker)
            self.assertNotIn("await", masked(value[:value.index("sessionManagement.clearPrivate()")]))
        self.assertIn("var resourceBusy: Bool { transcriptContent.busy || transcriptExport.busy || sessionManagement.busy }", APP)
        self.assertIn("!resourceBusy", block(APP, "func start("))
        self.assertIn("!transcriptContent.busy, !transcriptExport.busy", block(APP, "func canLoadManagement("))
        self.assertIn(".onDisappear { model.obscured() }", APP)

    def test_20_per_card_tokens_full_parent_scope_and_old_finally_fence(self):
        for token in ("roleToken", "glossaryToken", "retentionToken"):
            self.assertIn(token, MODEL)
        self.assertIn("[SessionManagementCard: ManagementBaseline]", API)
        loaded = block(API, "private func loadedManagement(")
        for part in ("value.token == token", "!value.requiresReload", "value.document.card == card", "managementIdentityCurrent(value.scope)", "value.scope.session == session", "value.scope.tenant == tenant"):
            self.assertIn(part, loaded)
        cancel = block(API, "func invalidateManagement(")
        self.assertIn("guard managementOwnerTicket == ticket", cancel)
        ctx = block(APP, "private func managementContext(")
        self.assertIn("self.current(owner, identity: identity, session: sid) && self.workspaceID == tenant", ctx)
        release = block(MODEL, "private func release(")
        for part in ("ctx.identityCurrent()", "context?.owner === ctx.owner", "operationSerial == serial", "busyOwner == ticket"):
            self.assertIn(part, release)
        ref = SessionManagementReference(); ref.select("t", "s"); old = ref.begin("roles"); newer = ref.begin("retention"); ref.release(old)
        self.assertEqual(ref.busy, newer); ref.select("new_t", "new_s"); self.assertFalse(ref.loaded(old, role_document()))


if __name__ == "__main__":
    unittest.main()
