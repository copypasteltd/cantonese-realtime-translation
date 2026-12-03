"""Six Android source + finite Python role-Save deadline checks, not native execution.

The explicit-clock oracle below models only local dispatch/receipt obligations. It
does not execute Kotlin/OkHttp, compile an SDK target, open sockets, start services,
or establish Android clock, cancellation, suspension or UI timing guarantees.
Existing focused tests and product helpers are read/imported only, never changed.
"""
from dataclasses import dataclass
import math
from pathlib import Path
import unittest

from test_auth_revocation_cleanup import block

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "apps/android/app/src/main/java/local/cantonese/caption"
API = (BASE / "NativeApi.kt").read_text(encoding="utf-8")
MODEL = (BASE / "SessionManagement.kt").read_text(encoding="utf-8")
PANEL = (BASE / "SessionManagementPanel.kt").read_text(encoding="utf-8")
SEND = block(API, "private fun managementSend(")
SAVE = block(API, "fun saveManagement(")


def ordered(test, source, *parts):
    position = 0
    for part in parts:
        index = source.find(part, position)
        test.assertGreaterEqual(index, 0, part)
        position = index + len(part)


def clamp(original, now, wall, content=None):
    """Finite counterpart of the existing content-to-monotonic min, in ms."""
    if content is None:
        return original
    if not math.isfinite(content):
        raise ValueError("nonfinite content expiry")
    return min(original, now + int(min(300000, max(0, content - wall))))


def role_post(card="roles", body=True, saving=True, authority=False, query=False):
    if card != "roles" or not body or not saving or authority or query:
        raise ValueError("role Save POST only")


@dataclass(frozen=True, eq=False)
class Loaded:
    deadline: int
    version: int = 9
    page: bool = True


@dataclass(eq=False)
class Attempt:
    loaded: Loaded
    credential: object
    resource: object
    deadline: int
    cancelled: bool = False
    attached: bool = False
    posted: bool = False


class RoleSaveFinite:
    """Independent explicit steps; request strings are records, never HTTP."""
    def __init__(self, deadline=301000, content=None):
        self.loaded = Loaded(deadline)
        self.credential = object()
        self.resource = object()
        self.operation = None
        self.blocked = False
        self.content = content
        self.calls = []
        self.cleared = None
        self.draft = {"user": "typed_user", "role": "controller", "revoked": True}

    def current(self, operation):
        if (operation.credential is not self.credential or operation.resource is not self.resource
                or self.operation is not operation or operation.cancelled):
            raise ValueError("superseded")

    def start(self, now, wall=1000000, loaded=None, expected=9, request_size=128):
        candidate = self.loaded if loaded is None else loaded
        if candidate is not self.loaded or self.blocked or now >= candidate.deadline:
            raise ValueError("Reload required")
        if expected != candidate.version or request_size > 65536:
            raise ValueError("invalid mutation")
        operation = Attempt(candidate, self.credential, self.resource, candidate.deadline)
        self.operation = operation
        self.blocked = True
        operation.deadline = clamp(operation.deadline, now, wall, self.content)
        return operation

    def response(self, operation, status):
        # Authoritative denials precede ordinary operation/cancel checks, never TTL.
        if operation.credential is not self.credential:
            raise ValueError("superseded credential")
        if status == 401:
            self.cleared = "credential"; self.loaded = None; self.credential = object()
            raise ValueError("401")
        if operation.resource is not self.resource:
            raise ValueError("superseded resource")
        if status in (403, 404, 410):
            self.cleared = "resource"; self.loaded = None
            raise ValueError(str(status))
        self.current(operation)
        if status != 200:
            raise ValueError(str(status))

    def fresh(self, operation, now, wall=1000000, content=None, status=200):
        self.calls.append("GET authority")
        self.response(operation, status)
        self.content = content
        operation.deadline = clamp(operation.deadline, now, wall, self.content)
        if now >= operation.deadline:
            raise ValueError("Reload required")

    def dispatch(self, operation, now, wall=1000000):
        role_post()
        operation.attached = True
        try:
            self.current(operation)
            operation.deadline = clamp(operation.deadline, now, wall, self.content)
            if now >= operation.deadline:
                raise ValueError("Reload required")
            self.calls.append("POST roles"); operation.posted = True
        except Exception:
            operation.attached = False
            raise

    def finish(self, operation, now, wall=1000000, status=200, receipt=None, content=None):
        if not operation.posted:
            raise ValueError("not dispatched")
        try:
            self.response(operation, status)
            receipt = {"version": 10, **self.draft} if receipt is None else receipt
            if (receipt != {"version": operation.loaded.version + 1, **self.draft}
                    or type(receipt.get("revoked")) is not bool):
                raise ValueError("unverified receipt")
            # Existing post-result fresh owner check remains; no local TTL predicate.
            self.calls.append("GET authority"); self.response(operation, 200)
            self.content = content
            self.loaded = Loaded(clamp(operation.deadline, now, wall, content),
                                 receipt["version"], page=False)
            return self.loaded
        finally:
            operation.attached = False

    def can_save(self, now):
        return self.loaded is not None and not self.blocked and now < self.loaded.deadline

    def can_page(self, now):
        return self.can_save(now) and self.loaded.page


class AndroidRoleDeadlinesSourceFiniteTests(unittest.TestCase):
    def test_01_original_boundary_is_checked_at_owned_dispatch(self):
        ordered(self, SAVE, "RoleSaveDeadline(loaded.deadline)",
                "managementBaseline?.loaded === loaded", "< loaded.deadline",
                "managementSaveBlocked = true", "managementAuthorizationSnapshot(context, true)",
                "managementSend(context, body = mutation.body, roleSave = roleSave)")
        ordered(self, SEND, "operation.attach(call)", "if (roleSave != null)",
                "requireManagementCurrent(context)", "rolePageDeadline(roleSave.deadline, managementAccess)",
                "< roleSave.deadline", "call.execute()", "operation.detach(call)")
        current = block(API, "private fun requireManagementCurrent(")
        self.assertNotIn("deadline", current)
        for dispatch_at, accepted in ((300999, True), (301000, False), (301001, False)):
            flow = RoleSaveFinite(); old = flow.loaded; draft = dict(flow.draft)
            operation = flow.start(300997); flow.fresh(operation, 300998)
            if accepted:
                flow.dispatch(operation, dispatch_at)
                self.assertEqual(flow.calls, ["GET authority", "POST roles"])
            else:
                with self.assertRaisesRegex(ValueError, "Reload"):
                    flow.dispatch(operation, dispatch_at)
                self.assertEqual(flow.calls, ["GET authority"])
                self.assertFalse(operation.attached)
            self.assertIs(flow.loaded, old); self.assertEqual(flow.draft, draft)
            self.assertTrue(flow.blocked)
        expired = RoleSaveFinite()
        with self.assertRaisesRegex(ValueError, "Reload"): expired.start(301000)
        self.assertEqual(expired.calls, []); self.assertFalse(expired.blocked)

    def test_02_slow_fresh_authority_consumes_but_never_posts_after_expiry(self):
        after_fresh = SAVE[SAVE.index("managementAuthorizationSnapshot(context, true)"):]
        ordered(self, after_fresh, "if (roleSave != null)", "requireManagementCurrent(context)",
                "roleSave.deadline = rolePageDeadline(roleSave.deadline, managementAccess)",
                '< roleSave.deadline) { "Role page expired; Reload required" }',
                "managementSend(context, body = mutation.body, roleSave = roleSave)")
        before_post = after_fresh[:after_fresh.index("val value")]
        for forbidden in ("managementBaseline = null", "managementSaveBlocked = false", "loadManagement("):
            self.assertNotIn(forbidden, before_post)
        for fresh_at in (301000, 301001, 601000):
            flow = RoleSaveFinite(); old = flow.loaded; draft = dict(flow.draft)
            operation = flow.start(300999)
            with self.assertRaisesRegex(ValueError, "Reload"): flow.fresh(operation, fresh_at)
            self.assertEqual(flow.calls, ["GET authority"])
            self.assertIs(flow.loaded, old); self.assertEqual(flow.draft, draft)
            self.assertTrue(flow.blocked); self.assertFalse(flow.can_save(fresh_at))
            self.assertFalse(flow.can_page(fresh_at))

    def test_03_finite_content_clamp_never_extends_original_or_known_minimum(self):
        deadline = block(API, "private fun rolePageDeadline(")
        for token in ("access?.expiresAt", "coerceIn(0.0, 300_000.0)", "minOf(original, now + remaining)"):
            self.assertIn(token, deadline)
        self.assertIn("roleSave?.let { it.deadline = rolePageDeadline(it.deadline, managementAccess) }", SAVE)
        self.assertIn("require(it.isFinite())", block(MODEL, "private fun expiry("))
        self.assertIn("roleSave == null || (!authority && body != null && operation.saving && operation.card == ManagementCard.ROLES && rolePage == null)", SEND)
        self.assertNotIn("300_000", SAVE + SEND)
        cases = ((None, 301000), (1000500, 1500), (1000000.5, 1000),
                 (999999, 1000), (1e20, 301000))
        for content, expected in cases:
            with self.subTest(content=content):
                self.assertEqual(clamp(301000, 1000, 1000000, content), expected)
        flow = RoleSaveFinite(content=1000500); operation = flow.start(1000)
        flow.fresh(operation, 1100, wall=1000100, content=None)
        self.assertEqual(operation.deadline, 1500)
        with self.assertRaisesRegex(ValueError, "Reload"): flow.dispatch(operation, 1500)
        flow = RoleSaveFinite(); operation = flow.start(1000)
        flow.fresh(operation, 1100, wall=1000100, content=1000600)
        self.assertEqual(operation.deadline, 1600)
        flow.content = 1000101
        with self.assertRaisesRegex(ValueError, "Reload"): flow.dispatch(operation, 1101, wall=1000101)
        for bad in (math.inf, -math.inf, math.nan):
            with self.assertRaises(ValueError): clamp(301000, 1000, 1000000, bad)
        role_post()
        for invalid in ({"card": "retention"}, {"card": "glossary"}, {"body": False},
                        {"authority": True}, {"query": True}, {"saving": False}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError): role_post(**invalid)

    def test_04_old_owner_cannot_post_and_authority_denials_still_win(self):
        response = SEND[SEND.index("call.execute()"):]
        ordered(self, response, "requireManagementCredential(context)", "response.code == 401",
                "logout()", "requireManagementIdentity(context)", "response.code in setOf(403, 404, 410)",
                "managementResourceRejectedLocked", "requireManagementCurrent(context)")
        self.assertNotIn("roleSave", response); self.assertNotIn("deadline", response)
        credential = block(API, "private fun requireManagementCredential(")
        self.assertNotIn("cancelled", credential); self.assertNotIn("sessionId", credential)
        for status in (401, 403, 404, 410):
            flow = RoleSaveFinite(); operation = flow.start(1000); operation.cancelled = True
            flow.operation = object()
            with self.assertRaisesRegex(ValueError, str(status)): flow.fresh(operation, 301001, status=status)
            self.assertEqual(flow.cleared, "credential" if status == 401 else "resource")
            self.assertNotIn("POST roles", flow.calls)
        for status, replacement in ((401, "credential"), (403, "resource")):
            flow = RoleSaveFinite(); operation = flow.start(1000)
            setattr(flow, replacement, object()); successor = Loaded(500000); flow.loaded = successor
            with self.assertRaisesRegex(ValueError, "superseded"): flow.response(operation, status)
            self.assertIs(flow.loaded, successor); self.assertIsNone(flow.cleared)
        flow = RoleSaveFinite(); operation = flow.start(1000); flow.fresh(operation, 1001)
        successor = Loaded(500000); flow.loaded = successor; flow.operation = object(); flow.blocked = False
        with self.assertRaisesRegex(ValueError, "superseded"): flow.dispatch(operation, 301001)
        self.assertIs(flow.loaded, successor); self.assertFalse(flow.blocked)
        self.assertEqual(flow.calls, ["GET authority"]); self.assertFalse(operation.attached)

    def test_05_no_retry_reload_or_general_transport_and_bounds_unchanged(self):
        self.assertEqual(SEND.count("call.execute()"), 1)
        self.assertEqual(SAVE.count("managementAuthorizationSnapshot(context, true)"), 2)
        ordered(self, SAVE, "mutation.body.toByteArray(Charsets.UTF_8)",
                "bytes.size <= SessionManagement.MAX_REQUEST_BYTES", "managementSaveBlocked = true",
                "managementAuthorizationSnapshot(context, true)")
        for forbidden in ("loadManagement(", "managementSaveBlocked = false", "while (", "retry(", "Timer", "schedule("):
            self.assertNotIn(forbidden, SAVE + SEND)
        self.assertIn("else managementSend(context, body = mutation.body)", SAVE)
        self.assertIn("const val MAX_BYTES = 1024 * 1024", MODEL)
        self.assertIn("const val MAX_REQUEST_BYTES = 65536", MODEL)
        self.assertIn("MAX_BYTES - count", block(MODEL, "fun readJSON("))
        self.assertIn("retryOnConnectionFailure(false)", API)
        self.assertNotIn("RoleSaveDeadline", block(API, "private fun performRequest("))
        self.assertNotIn("loadManagement(", block(PANEL, "private fun dispatch("))
        flow = RoleSaveFinite(); old = flow.loaded
        with self.assertRaises(ValueError): flow.start(1000, request_size=65537)
        with self.assertRaises(ValueError): flow.start(1000, expected=8)
        with self.assertRaises(ValueError): flow.start(1000, loaded=Loaded(old.deadline))
        self.assertEqual(flow.calls, []); self.assertFalse(flow.blocked); self.assertIs(flow.loaded, old)
        operation = flow.start(1000, request_size=65536); flow.fresh(operation, 1001); flow.dispatch(operation, 1002)
        with self.assertRaisesRegex(ValueError, "409"): flow.finish(operation, 1003, status=409)
        self.assertEqual(flow.calls, ["GET authority", "POST roles"])
        self.assertIs(flow.loaded, old); self.assertTrue(flow.blocked)
        with self.assertRaisesRegex(ValueError, "Reload"): flow.start(1004)
        self.assertEqual(flow.calls, ["GET authority", "POST roles"])

    def test_06_valid_late_verified_receipt_is_read_only_not_new_success_rule(self):
        after_post = SAVE[SAVE.index("val saved = SessionManagement.saved("):]
        ordered(self, after_post, "SessionManagement.saved(value, mutation, operation.sessionId)",
                "managementAuthorizationSnapshot(context, true)", "requireManagementCurrent(context)",
                "operation.releaseLoaded()", "ManagementLoaded(operation.tenantId, operation.sessionId, saved,",
                "rolePageDeadline(requireNotNull(roleSave).deadline, managementAccess)")
        for forbidden in ("elapsedRealtime()", "< roleSave.deadline", "managementSaveBlocked = false", "300_000"):
            self.assertNotIn(forbidden, after_post)
        self.assertNotIn("deadline", block(API, "fun managementPrivateAllowed("))
        self.assertIn("reloadRequired = saved", block(PANEL, "private fun show("))
        self.assertIn("role.version == mutation.expectedVersion + 1", block(MODEL, "fun saved("))
        for late in (301000, 301001, 601000):
            flow = RoleSaveFinite(); old = flow.loaded; draft = dict(flow.draft)
            operation = flow.start(300997); flow.fresh(operation, 300998); flow.dispatch(operation, 300999)
            receipt = flow.finish(operation, late)
            self.assertIs(flow.loaded, receipt); self.assertIsNot(receipt, old)
            self.assertEqual(receipt.deadline, old.deadline); self.assertEqual(receipt.version, 10)
            self.assertTrue(flow.blocked); self.assertFalse(flow.can_save(late)); self.assertFalse(flow.can_page(late))
            self.assertEqual(flow.draft, draft)
            self.assertEqual(flow.calls, ["GET authority", "POST roles", "GET authority"])
        flow = RoleSaveFinite(content=1000500); operation = flow.start(1000)
        flow.fresh(operation, 1100); flow.dispatch(operation, 1499)
        receipt = flow.finish(operation, 2000)
        self.assertEqual(receipt.deadline, 1500); self.assertTrue(flow.blocked)
        self.assertFalse(flow.can_save(2000)); self.assertFalse(flow.can_page(2000))
        flow = RoleSaveFinite(); operation = flow.start(300997)
        flow.fresh(operation, 300998); flow.dispatch(operation, 300999); old = flow.loaded
        with self.assertRaisesRegex(ValueError, "unverified"):
            flow.finish(operation, 301001, receipt={"version": 10, **flow.draft, "revoked": 1})
        self.assertIs(flow.loaded, old); self.assertTrue(flow.blocked)
        self.assertEqual(flow.calls, ["GET authority", "POST roles"])


if __name__ == "__main__":
    unittest.main()
