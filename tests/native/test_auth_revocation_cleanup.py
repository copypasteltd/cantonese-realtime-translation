"""Offline native source assertions and a small Python identity reference model.

No native adapter is executed/compiled: no SDK, app, service, socket, browser,
audio, model or container. Opaque objects stand for credentials and pending keys;
these checks are NOT C#/Swift/Kotlin compilation or native runtime evidence.
"""
import ast
from dataclasses import dataclass
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]
PATHS = {
    "windows": "apps/windows/Native/ApiClient.cs",
    "macos": "apps/macos/Sources/NativeAPI.swift",
    "android": "apps/android/app/src/main/java/local/cantonese/caption/NativeApi.kt",
    "ios": "apps/ios/Sources/NativeAPI.swift",
}


def masked(text):
    # Bounded brace inspection, not a C#/Swift/Kotlin parser. Preserve offsets.
    pattern = r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\''
    return re.sub(pattern, lambda m: re.sub(r"[^\n]", " ", m.group()), text, flags=re.S)


def block(text, marker):
    code = masked(text)
    opening = code.index("{", text.index(marker))
    depth = 1
    for end in range(opening + 1, len(code)):
        depth += (code[end] == "{") - (code[end] == "}")
        if depth == 0:
            return text[opening + 1:end]
    raise AssertionError("Unbalanced source block")


class AuthRevocationSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sources = {app: (ROOT / path).read_text(encoding="utf-8") for app, path in PATHS.items()}
        markers = {
            "windows": "private async Task<JsonElement> SendCoreAsync",
            "macos": "private func request<T:",
            "android": "private fun performRequest(",
            "ios": "private func request<T:",
        }
        cls.requests = {app: block(cls.sources[app], marker) for app, marker in markers.items()}
        cls.conditions = {
            "windows": "if (authenticated && response.StatusCode == System.Net.HttpStatusCode.Unauthorized)",
            "macos": "if authenticated && response.statusCode == 401 && capturedBearer == bearer",
            "android": "if (authenticated && response.code == 401)",
            "ios": "if authenticated && response.statusCode == 401 && bearer == expectedBearer",
        }
        cls.revocations = {app: block(cls.requests[app], condition) for app, condition in cls.conditions.items()}

    def assert_ordered(self, text, *parts):
        position = 0
        for part in parts:
            found = text.find(part, position)
            self.assertNotEqual(found, -1, "Missing/out-of-order source guard")
            position = found + len(part)

    def test_windows_generation_and_bearer_check_share_cleanup_lock(self):
        helper = self.requests["windows"]
        after_send = helper[helper.index("await http.SendAsync(request)"):]
        critical = block(after_send, "lock (stateGate)")
        self.assert_ordered(helper, "ticket = generation", "token = bearer", "await http.SendAsync(request)")
        self.assert_ordered(critical, "CheckGeneration(ticket)", self.conditions["windows"],
                            'if (bearer != token) throw new OperationCanceledException("API scope changed")',
                            "ClearCredentialsLocked()", 'throw new InvalidOperationException("Login required; in-memory credentials cleared")')
        self.assertNotIn("await", masked(critical))
        self.assert_ordered(after_send, "ClearCredentialsLocked()", "if (!response.IsSuccessStatusCode) throw",
                            "response.Content.ReadAsStreamAsync()")

    def test_macos_actor_checks_captured_bearer_and_preserves_login_transport(self):
        helper = self.requests["macos"]
        self.assertIn("@MainActor final class NativeAPI", self.sources["macos"])
        self.assert_ordered(helper, "let ticket = generation; let capturedBearer = bearer",
                            "await transport.data(for: request)",
                            "guard ticket == generation, !disposed, capturedBearer == bearer else { throw CancellationError() }",
                            "response as? HTTPURLResponse", self.conditions["macos"],
                            "resetCredentials()", "throw NativeFailure.loginRequired",
                            "guard data.count <=")
        for forbidden in ("clearCredentials()", "invalidateAndCancel", "dispose()", "disposed ="):
            self.assertNotIn(forbidden, self.revocations["macos"])
        self.assertIn("private lazy var transport: URLSession", self.sources["macos"])

    def test_android_rechecks_current_identity_in_cleanup_monitor_not_network(self):
        helper = self.requests["android"]
        self.assert_ordered(helper, "execute().use", "synchronized(this) { requireCurrent(identity) }",
                            self.conditions["android"], "throw HTTPRejected(401)",
                            "if (!response.isSuccessful) throw HTTPRejected(response.code)", "response.body")
        critical = block(self.revocations["android"], "synchronized(this)")
        self.assert_ordered(critical, "requireCurrent(identity)", "if (bearer == token) logout()")
        current = block(self.sources["android"], "private fun requireCurrent(")
        for guard in ("identityGeneration == identity.generation", "bearer == identity.token"):
            self.assertIn(guard, current)
        for forbidden in ("execute()", ".read(", "byteStream()"):
            self.assertNotIn(forbidden, critical)

    def test_ios_actor_checks_identity_then_resets_recreatable_transport(self):
        helper = self.requests["ios"]
        self.assertIn("actor NativeAPI", self.sources["ios"])
        self.assert_ordered(helper, "let expectedBearer = bearer", "await transport!.data(for: r)",
                            "identityGeneration == ticket, sessionID == expectedSession, bearer == expectedBearer else { throw CancellationError() }",
                            self.conditions["ios"], "invalidateIdentity()", "throw APIError.loginRequired",
                            "throw APIError.rejected(response.statusCode)", "JSONDecoder().decode")
        self.assertIn("if transport == nil { transport = ephemeralTransport(delegate: redirects) }", helper)
        reset = block(self.sources["ios"], "private func invalidateIdentity(")
        self.assertIn("transport?.invalidateAndCancel(); transport = nil", reset)

    def test_every_cleanup_clears_bearer_session_and_pending_creation_scope(self):
        checks = {
            "windows": ("private void ClearCredentialsLocked(", ("generation = Guid.NewGuid()", "bearer = null", "SessionId = null", "pendingSession = null", "pendingTracks.Clear()")),
            "macos": ("private func resetCredentials(", ("generation = UUID()", "bearer = nil", "bearerExpires = .distantPast", "sessionID = nil", "pendingSession = nil", "pendingTracks.removeAll()")),
            "android": ("@Synchronized fun logout(", ("identityGeneration += 1", "bearer = null", "sessionId = null", "pendingSession = null", "pendingTrack = null")),
            "ios": ("private func invalidateIdentity(", ("identityGeneration &+= 1", "bearer = nil", "sessionID = nil", "pendingSession = nil", "pendingTrack = nil")),
        }
        for app, (marker, fields) in checks.items():
            reset = block(self.sources[app], marker)
            for field in fields:
                self.assertIn(field, reset, app)
            self.assertNotIn("await", masked(reset), app)

    def test_anonymous_login_resets_before_request_and_403_never_triggers_cleanup(self):
        logins = {
            "windows": ("public async Task LoginAsync(", "ClearCredentialsLocked()", "SendCoreAsync(", "false, null, ticket"),
            "macos": ("func login(", "resetCredentials()", "try await request(", "authenticated: false"),
            "android": ("fun login(", "logout(); captureIdentity()", "performRequest(", "false, null, identity"),
            "ios": ("func login(", "invalidateIdentity()", "try await request(", "authenticated: false"),
        }
        for app, (marker, reset, request, anonymous) in logins.items():
            self.assert_ordered(block(self.sources[app], marker), reset, request, anonymous)
            self.assertIn(self.conditions[app], self.requests[app])
            self.assertNotIn("403", masked(self.requests[app]))

    def test_401_branch_uses_fixed_error_before_body_interpretation_and_no_retry(self):
        for app, branch in self.revocations.items():
            self.assertNotRegex(masked(branch), r"\b(?:await|catch|finally|defer|while|for)\b|JSON|response\.(?:body|Content)")
            self.assertNotRegex(branch, r"JSONDecoder|JSONSerialization|JSONObject|response\.(?:body|Content)|\$\"|\\\(")
            self.assertNotRegex(masked(self.requests[app]), r"\b(?:login|LoginAsync|Thread|Timer)\s*\(")
        self.assertEqual(self.requests["windows"].count("await http.SendAsync(request)"), 1)
        self.assertEqual(self.requests["macos"].count("await transport.data(for: request)"), 1)
        self.assertEqual(self.requests["android"].count(".execute()"), 1)
        self.assertEqual(self.requests["ios"].count("await transport!.data(for: r)"), 1)

    def test_test_module_has_only_offline_standard_library_imports(self):
        tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
        imports = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
        imports |= {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
        self.assertLessEqual(imports, {"ast", "dataclasses", "pathlib", "re", "unittest"})


@dataclass(frozen=True, repr=False)
class CapturedRequest:
    generation: int
    bearer: object
    authenticated: bool


class Superseded(Exception):
    pass


class HTTPRejected(Exception):
    def __init__(self, status):
        super().__init__("HTTP request rejected")
        self.status = status


class IdentityReference:
    """Reference transition only; opaque sentinels are not real credentials."""
    def __init__(self):
        self.generation = 0
        self.bearer = self.session = self.pending_session = None
        self.pending_tracks = {}
        self.requests = 0

    def invalidate(self):
        self.generation += 1
        self.bearer = self.session = self.pending_session = None
        self.pending_tracks.clear()

    def capture(self, authenticated=True):
        if authenticated and self.bearer is None:
            raise HTTPRejected(401)
        self.requests += 1
        return CapturedRequest(self.generation, self.bearer, authenticated)

    def require_current(self, request):
        if request.generation != self.generation or request.bearer is not self.bearer:
            raise Superseded("Request superseded")

    def begin_login(self):
        self.invalidate()
        return self.capture(authenticated=False)

    def finish_login(self, request, bearer):
        self.require_current(request)
        self.bearer = bearer

    def receive(self, request, status):
        self.require_current(request)
        if request.authenticated and status == 401:
            self.invalidate()
            raise HTTPRejected(401)
        if not 200 <= status < 300:
            raise HTTPRejected(status)


class AuthRevocationReferenceTests(unittest.TestCase):
    def ready(self, bearer=None):
        client = IdentityReference()
        client.finish_login(client.begin_login(), bearer if bearer is not None else object())
        self.populate_scope(client)
        return client

    def populate_scope(self, client):
        client.session = object()
        client.pending_session = object()
        client.pending_tracks = {"mic": object(), "system": object()}

    def scope(self, client):
        return client.generation, client.bearer, client.session, client.pending_session, client.pending_tracks.copy()

    def assert_cleared(self, client):
        self.assertIsNone(client.bearer)
        self.assertIsNone(client.session)
        self.assertIsNone(client.pending_session)
        self.assertFalse(client.pending_tracks)

    def test_current_authenticated_401_clears_all_before_throw_without_retry(self):
        client = self.ready()
        request = client.capture()
        count = client.requests
        with self.assertRaises(HTTPRejected) as rejected:
            client.receive(request, 401)
        self.assertEqual(rejected.exception.status, 401)
        self.assertEqual(str(rejected.exception), "HTTP request rejected")
        self.assert_cleared(client)
        self.assertGreater(client.generation, request.generation)
        self.assertEqual(client.requests, count)

    def test_old_401_after_new_login_cancels_without_clearing_new_scope_even_aba(self):
        for reuse_bearer in (False, True):
            client = self.ready()
            old = client.capture()
            next_bearer = client.bearer if reuse_bearer else object()
            client.finish_login(client.begin_login(), next_bearer)
            self.populate_scope(client)
            expected = self.scope(client)
            with self.assertRaises(Superseded):
                client.receive(old, 401)
            self.assertEqual(self.scope(client), expected)

    def test_changed_bearer_without_generation_change_still_cancels(self):
        client = self.ready()
        old = client.capture()
        client.bearer = object()
        expected = self.scope(client)
        with self.assertRaises(Superseded):
            client.receive(old, 401)
        self.assertEqual(self.scope(client), expected)

    def test_resource_403_including_wrong_current_password_keeps_global_scope(self):
        client = self.ready()
        request = client.capture()
        expected = self.scope(client)
        with self.assertRaises(HTTPRejected) as rejected:
            client.receive(request, 403)
        self.assertEqual(rejected.exception.status, 403)
        self.assertEqual(self.scope(client), expected)

    def test_wrong_password_anonymous_401_does_not_reset_login_generation_again(self):
        client = self.ready()
        login = client.begin_login()
        self.assert_cleared(client)
        expected = self.scope(client)
        with self.assertRaises(HTTPRejected):
            client.receive(login, 401)
        self.assertEqual(self.scope(client), expected)

    def test_anonymous_401_with_existing_scope_is_not_revocation(self):
        client = self.ready()
        request = client.capture(authenticated=False)
        expected = self.scope(client)
        with self.assertRaises(HTTPRejected):
            client.receive(request, 401)
        self.assertEqual(self.scope(client), expected)

    def test_late_anonymous_login_401_cancels_without_clearing_new_login(self):
        client = self.ready()
        old_login = client.begin_login()
        client.finish_login(client.begin_login(), object())
        self.populate_scope(client)
        expected = self.scope(client)
        with self.assertRaises(Superseded):
            client.receive(old_login, 401)
        self.assertEqual(self.scope(client), expected)

    def test_duplicate_old_401_cancels_after_first_revocation(self):
        client = self.ready()
        request = client.capture()
        with self.assertRaises(HTTPRejected):
            client.receive(request, 401)
        expected = self.scope(client)
        with self.assertRaises(Superseded):
            client.receive(request, 401)
        self.assertEqual(self.scope(client), expected)

    def test_explicit_login_after_revocation_can_establish_new_identity(self):
        client = self.ready()
        with self.assertRaises(HTTPRejected):
            client.receive(client.capture(), 401)
        login = client.begin_login()
        client.receive(login, 200)
        client.finish_login(login, object())
        self.populate_scope(client)
        expected = self.scope(client)
        client.receive(client.capture(), 200)
        self.assertEqual(self.scope(client), expected)

    def test_other_http_failures_keep_pending_creation_scope(self):
        for status in (400, 404, 409, 429, 500, 503):
            client = self.ready()
            request = client.capture()
            expected = self.scope(client)
            with self.assertRaises(HTTPRejected):
                client.receive(request, status)
            self.assertEqual(self.scope(client), expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
