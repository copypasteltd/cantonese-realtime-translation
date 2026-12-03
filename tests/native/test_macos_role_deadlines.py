"""Six offline source + finite Python local-rolecap deadline regressions.
Not Swift/Foundation/URLSession/MainActor execution or native timing evidence.
No services, sockets, browser, audio, model/provider, SDK/compiler/App or install.
The finite oracle is independent of the source assertions and uses explicit times;
these local caps neither implement server authorization/CAS nor claim rollback.
"""
from dataclasses import dataclass
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "apps/macos/Sources"
API = (SRC / "NativeAPI.swift").read_text(encoding="utf-8")
DOC = (SRC / "SessionManagement.swift").read_text(encoding="utf-8")
MODEL = (SRC / "SessionManagementModel.swift").read_text(encoding="utf-8")
FIXED = "https://caption.invalid/v1/sessions/sid_a/roles"
SCOPE = ("credential-a", "generation-a", "bearer-a", "tenant-a", "sid_a")


def span(text, first, last):
    at = text.index(first)
    return text[at:text.index(last, at + len(first))]


SAVE = span(API, "func saveSessionRole(", "func loadSessionGlossary(")
PAGE = span(API, "func pageSessionRoles(", "func loadSessionRoles()")
LOAD = span(API, "func loadSessionRoles()", "func saveSessionRole(")
REQUEST = span(API, "private func managementRequest<", "private func managementSnapshot(")
CAPTURE = span(API, "private func captureRoleManagementDeadline(", "private func requireManagementBaseline(")


def captured_cap(now, loaded=None, cached=None, bearer=1000):
    values = [now + 300 if loaded is None else loaded, bearer]
    return min(values + ([] if cached is None else [cached]))


def fresh_cap(captured, now, content=None, bearer=1000):
    return min(captured, now + 300, bearer, content if content is not None else float("inf"))


def guarded_role_dispatch(now, deadline, method="POST", body=b"{}", url=FIXED):
    """Only the additional local role guard; not general transport admission."""
    if deadline is None:
        return
    if method != "POST" or body is None or len(body) > 65536 or url != FIXED:
        raise ValueError("fixed-role-request")
    if now >= deadline:
        raise ValueError("reload-required")


def response_outcome(sent_scope, current_scope, sent_nonce, current_nonce, status, cancelled=False):
    if (sent_scope[0], sent_scope[2]) != (current_scope[0], current_scope[2]):
        return "ignored"
    if status == 401:
        return "credential"
    if sent_scope != current_scope:
        return "ignored"
    if status in (403, 404, 410):
        return "resource"
    if cancelled or sent_nonce != current_nonce:
        return "ignored"
    return {200: "verified", 409: "conflict"}.get(status, "failed")


@dataclass(frozen=True)
class Baseline:
    token: object
    scope: tuple
    expires: float
    expected: int = 7


@dataclass(frozen=True)
class Attempt:
    baseline: Baseline
    nonce: int
    captured: float


class FiniteRoleSave:
    """Finite state examples only, not an implementation of the native adapter."""
    def __init__(self, deadline=300, cached=None, bearer=1000):
        self.scope, self.nonce = SCOPE, 1
        self.baseline = Baseline(object(), self.scope, deadline)
        self.cached, self.bearer = cached, bearer
        self.consumed = False
        self.display = (("target", "viewer", False, 7),)
        self.draft = ("target", "viewer", True, True)
        self.trace, self.receipt = [], None

    def begin(self, token, now, expected=7):
        loaded = self.baseline
        if (token is not loaded.token or self.consumed or loaded.scope != self.scope
                or now >= loaded.expires or expected != loaded.expected):
            raise ValueError("reload-required")
        cap = captured_cap(now, loaded.expires, self.cached, self.bearer)
        self.consumed = True
        self.nonce += 1
        return Attempt(loaded, self.nonce, cap)

    def check_current(self, attempt):
        if attempt.nonce != self.nonce or attempt.baseline.scope != self.scope:
            raise ValueError("stale-operation")

    def fresh_before(self, attempt, now, content=None, owner=True, idle=True):
        self.check_current(attempt)
        self.trace.append("GET authority before")
        if not owner or not idle or (content is not None and now >= content):
            raise ValueError("fresh-authority")
        self.cached = content
        return fresh_cap(attempt.captured, now, content, self.bearer)

    def dispatch(self, attempt, now, cap):
        self.check_current(attempt)
        guarded_role_dispatch(now, cap)
        self.trace.append("POST roles")

    def complete(self, attempt, now, receipt=("target", "viewer", True, 8), owner=True, idle=True):
        self.check_current(attempt)
        if not self.trace or self.trace[-1] != "POST roles" or now >= self.bearer:
            raise ValueError("no-current-receipt")
        if receipt != ("target", "viewer", True, attempt.baseline.expected + 1):
            raise ValueError("receipt-mismatch")
        self.trace.append("GET authority after")
        if not owner or not idle:
            raise ValueError("fresh-authority")
        self.receipt = receipt
        return receipt  # Deliberately no post-result local cap rule or writable replacement.


class MacRoleDeadlineTests(unittest.TestCase):
    def has(self, text, *needles):
        for needle in needles:
            self.assertIn(needle, text)

    def ordered(self, text, *needles):
        offset = 0
        for needle in needles:
            at = text.find(needle, offset)
            self.assertGreaterEqual(at, 0, needle)
            offset = at + len(needle)

    def test_01_slow_fresh_owner_crosses_original_deadline_without_post_or_retry(self):
        self.ordered(SAVE, "requireManagementBaseline(.roles", "captureRoleManagementDeadline(loaded)",
                     "consumeManagement(.roles", "let before = try await managementSnapshot",
                     "min(capturedDeadline, managementDeadline(before))", "roleMutationDeadline: deadline")
        self.ordered(REQUEST, "checkManagementRequest(scope, nonce: nonce)", "if let roleMutationDeadline",
                     "guard Date() < roleMutationDeadline", "transport.bytes(for: request)")
        self.assertNotIn("catch", SAVE)
        self.assertNotIn("loadSessionRoles(", SAVE)
        for dispatch_time in (300, 301, 900):
            with self.subTest(dispatch_time=dispatch_time):
                state = FiniteRoleSave()
                baseline, draft, rows = state.baseline, state.draft, state.display
                op = state.begin(baseline.token, 299)
                cap = state.fresh_before(op, dispatch_time, content=950)
                with self.assertRaisesRegex(ValueError, "reload-required"):
                    state.dispatch(op, dispatch_time, cap)
                self.assertEqual(state.trace, ["GET authority before"])
                self.assertTrue(state.consumed)
                self.assertIs(state.baseline, baseline)
                self.assertIs(state.draft, draft)
                self.assertIs(state.display, rows)
                self.assertIsNone(state.receipt)
                with self.assertRaises(ValueError):
                    state.begin(baseline.token, dispatch_time + 1)

    def test_02_cached_earlier_expiry_survives_later_page_fresh_before_and_after(self):
        self.has(CAPTURE, "loaded?.expiresAt", "bearerExpires", "selectedAccess?.expiresAt")
        self.ordered(PAGE, "captureRoleManagementDeadline(loaded)", "consumeManagement(.roles",
                     "let before = try await managementSnapshot", "min(capturedDeadline, managementDeadline(before))",
                     "guard Date() < deadline", "makeManagementRolePageRequest",
                     "let after = try await managementSnapshot", "min(deadline, managementDeadline(after))")
        self.ordered(LOAD, "captureRoleManagementDeadline()", "let before = try await managementSnapshot",
                     "min(initialDeadline, managementDeadline(before))", "min(deadline, managementDeadline(after))")
        # Ordinary selected snapshot knows E=120, original role baseline D=300.
        # Fresh authority remembers 800/900, but output cannot move back above E.
        for cached in (80, 120, 299):
            cap = captured_cap(10, loaded=300, cached=cached)
            before = fresh_cap(cap, 20, content=800)
            after = fresh_cap(before, 30, content=900)
            self.assertEqual(after, cached)
            self.assertGreater(min(300, 20 + 300, 800), cached)  # Refuted old formula.
            initial = captured_cap(10, cached=cached)
            self.assertEqual(fresh_cap(fresh_cap(initial, 20, 800), 30, 900), cached)
        expired = captured_cap(119, loaded=300, cached=120)
        with self.assertRaisesRegex(ValueError, "reload-required"):
            guarded_role_dispatch(120, fresh_cap(expired, 120, content=800))

    def test_03_bearer_and_fresh_content_caps_only_shorten(self):
        self.has(CAPTURE, "min(loaded?.expiresAt ?? managementDeadline(), bearerExpires)",
                 "min(deadline, Date(timeIntervalSince1970: expiry))")
        deadline = span(API, "private func managementDeadline(", "private func captureRoleManagementDeadline(")
        self.has(deadline, "min(bearerExpires, Date().addingTimeInterval(300))", "snapshot?.expiresAt")
        for loaded, cached, bearer, before, after, expected in (
                (300, 280, 90, 800, 900, 90), (300, 120, 1000, 80, 900, 80),
                (300, None, 1000, None, 50, 50), (300, 120, 1000, None, None, 120)):
            with self.subTest(expected=expected):
                cap = captured_cap(1, loaded, cached, bearer)
                cap = fresh_cap(cap, 2, before, bearer)
                cap = fresh_cap(cap, 3, after, bearer)
                self.assertEqual(cap, expected)
        state = FiniteRoleSave(deadline=300, cached=250)
        op = state.begin(state.baseline.token, 1)
        cap = state.fresh_before(op, 2, content=80)
        state.cached = 900  # Later selected cache cannot extend this attempt's captured cap.
        with self.assertRaisesRegex(ValueError, "reload-required"):
            state.dispatch(op, 80, cap)
        self.assertEqual(state.trace, ["GET authority before"])

    def test_04_old_token_cas_nonce_scope_and_auth_before_cancel_remain(self):
        baseline = span(API, "private func requireManagementBaseline(", "private func consumeManagement(")
        self.has(baseline, "loaded.token == token", "!loaded.consumed", "Date() < loaded.expiresAt",
                 "loaded.scope.credentialGeneration == scope.credentialGeneration",
                 "loaded.scope.generation == scope.generation", "loaded.scope.bearer == scope.bearer",
                 "loaded.scope.tenantID == scope.tenantID", "loaded.scope.sessionID == scope.sessionID")
        self.has(SAVE, "$0.userID == userID && $0.role == role", "?.version ?? 0) == expected", "guard confirmed")
        response = REQUEST[REQUEST.index("let (bytes, rawResponse)"):]
        self.ordered(response, "checkManagementCredentialIdentity(scope)", "response.statusCode == 401",
                     "resetCredentials()", "checkManagementIdentity(scope)", "case 403:", "case 404:",
                     "case 410:", "checkManagementRequest(scope, nonce: nonce)")
        for bad_token, bad_version in ((object(), 7), (None, 6)):
            state = FiniteRoleSave()
            with self.assertRaises(ValueError):
                state.begin(bad_token if bad_token is not None else state.baseline.token, 1, bad_version)
            self.assertEqual(state.nonce, 1)
            self.assertFalse(state.consumed)
            self.assertEqual(state.trace, [])
        state = FiniteRoleSave()
        op = state.begin(state.baseline.token, 1)
        cap = state.fresh_before(op, 2)
        successor = Baseline(object(), state.scope, 300)
        state.baseline, state.consumed, state.nonce = successor, False, state.nonce + 1
        with self.assertRaisesRegex(ValueError, "stale-operation"):
            state.dispatch(op, 3, cap)
        self.assertIs(state.baseline, successor)
        self.assertFalse(state.consumed)
        self.assertNotIn("POST roles", state.trace)
        self.assertEqual(response_outcome(SCOPE, SCOPE, 1, 2, 401, True), "credential")
        for status in (403, 404, 410):
            self.assertEqual(response_outcome(SCOPE, SCOPE, 1, 2, status, True), "resource")
        different_resource = SCOPE[:-1] + ("sid_b",)
        different_account = ("credential-b",) + SCOPE[1:]
        self.assertEqual(response_outcome(SCOPE, different_resource, 1, 2, 401, True), "credential")
        self.assertEqual(response_outcome(SCOPE, different_resource, 1, 2, 403, True), "ignored")
        self.assertEqual(response_outcome(SCOPE, different_account, 1, 2, 401, True), "ignored")

    def test_05_valid_dispatch_late_verified_receipt_is_readonly_not_rollback(self):
        self.ordered(SAVE, "roleMutationDeadline: deadline", "try reply.validate(",
                     "await managementSnapshot(scope, nonce: nonce, mutation: true)", "return reply")
        after_post = SAVE[SAVE.index("try reply.validate("):]
        self.assertNotIn("deadline", after_post)
        self.assertNotIn("Date()", after_post)
        self.assertNotIn("managementBaselines", after_post)
        self.assertNotIn("roleMutationDeadline", REQUEST[REQUEST.index("let (bytes, rawResponse)"):])
        model_save = MODEL[MODEL.index("func save(_ card:"):]
        self.ordered(model_save, "requiresReload.insert(card)", "ctx.owner.saveSessionRole",
                     "guard ownsResult", "roleReceipt = reply.role")
        role_result = span(model_save, "let reply = try await ctx.owner.saveSessionRole", "case .glossary:")
        self.assertNotIn("writableLoad", role_result)
        self.assertNotIn("expiresAt", role_result)
        state = FiniteRoleSave()
        baseline, draft, rows = state.baseline, state.draft, state.display
        op = state.begin(baseline.token, 298)
        cap = state.fresh_before(op, 299, content=900)
        state.dispatch(op, 299, cap)
        self.assertEqual(state.complete(op, 310), ("target", "viewer", True, 8))
        self.assertEqual(state.trace, ["GET authority before", "POST roles", "GET authority after"])
        self.assertTrue(state.consumed)
        self.assertIs(state.baseline, baseline)
        self.assertIs(state.draft, draft)
        self.assertIs(state.display, rows)
        with self.assertRaises(ValueError):
            state.begin(baseline.token, 311)
        for receipt, owner in ((("target", "viewer", True, 9), True),
                               (("other", "viewer", True, 8), True),
                               (("target", "viewer", True, 8), False)):
            rejected = FiniteRoleSave()
            attempt = rejected.begin(rejected.baseline.token, 298)
            ready = rejected.fresh_before(attempt, 299, content=900)
            rejected.dispatch(attempt, 299, ready)
            with self.assertRaises(ValueError):
                rejected.complete(attempt, 310, receipt, owner)
            self.assertIsNone(rejected.receipt)
            self.assertTrue(rejected.consumed)

    def test_06_optional_dispatch_cap_is_only_body_post_fixed_roles_no_query_expansion(self):
        self.has(REQUEST, "roleMutationDeadline: Date? = nil", 'request.httpMethod == "POST"',
                 "let body = request.httpBody", "makeManagementRequest(.roles, scope: scope, body: body)",
                 "request.url == fixed.url")
        self.assertEqual(API.count("roleMutationDeadline: deadline"), 1)
        self.assertEqual(API.count("captureRoleManagementDeadline(loaded)"), 2)
        self.assertEqual(REQUEST.count("transport.bytes(for: request)"), 1)
        generic = span(API, "private func makeManagementRequest(", "private func makeManagementRolePageRequest(")
        self.has(generic, "components.queryItems = nil", "url.query == nil",
                 "url.scheme == origin.url.scheme", "url.host == origin.url.host",
                 "url.port == origin.url.port", "SessionManagementValidation.maximumBodyBytes")
        self.has(REQUEST, "data.count < SessionManagementValidation.maximumBytes",
                 "SessionManagementValidation.headers(response)", "validateJSON(data)")
        self.has(DOC, "maximumBytes = 1 * 1024 * 1024", "maximumBodyBytes = 65_536")
        guarded_role_dispatch(1, 2, body=b"x" * 65536)
        for change in ({"method": "GET"}, {"body": None}, {"body": b"x" * 65537},
                       {"url": FIXED + "?after=0"}, {"url": FIXED + "#fragment"},
                       {"url": FIXED.replace("/roles", "/glossary")},
                       {"url": FIXED.replace("sid_a", "sid_b")},
                       {"url": FIXED.replace("caption.invalid", "other.invalid")}):
            with self.subTest(change=tuple(change)), self.assertRaisesRegex(ValueError, "fixed-role-request"):
                guarded_role_dispatch(1, 2, **change)
        # nil adds no deadline policy; it does not authorize any otherwise-invalid request.
        guarded_role_dispatch(999, None)
        for new_capability in ("Task.sleep", "Timer(", "UserDefaults", "Idempotency-Key"):
            self.assertNotIn(new_capability, CAPTURE + REQUEST)


if __name__ == "__main__":
    unittest.main(verbosity=2)
