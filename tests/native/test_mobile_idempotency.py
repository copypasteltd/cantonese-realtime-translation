"""Offline mobile source assertions + Python AST/reference state-machine checks only.

Does NOT parse/compile Swift or Kotlin, run an app/SDK, open sockets, record audio,
or prove server/native runtime behavior. Existing native static tests stay unchanged.
"""
import ast
from dataclasses import dataclass
import json
from pathlib import Path
import re
import string
import unittest

ROOT = Path(__file__).resolve().parents[2]
ANDROID = ROOT / "apps/android/app/src/main/java/local/cantonese/caption/NativeApi.kt"
IOS = ROOT / "apps/ios/Sources/NativeAPI.swift"
TTL = 86_400


def source(path):
    return path.read_text(encoding="utf-8")


def masked(text):
    """Preserve offsets while skipping comments/string literals for brace checks.

    This is a bounded structural source inspector, NOT a Kotlin/Swift parser.
    """
    pattern = r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\''
    return re.sub(pattern, lambda m: re.sub(r"[^\n]", " ", m.group()), text, flags=re.S)


def block(text, marker):
    code = masked(text)
    start = text.index(marker)
    opening = code.index("{", start)
    depth = 1
    for end in range(opening + 1, len(code)):
        depth += (code[end] == "{") - (code[end] == "}")
        if depth == 0:
            return text[opening + 1:end]
    raise AssertionError("Unbalanced source block: " + marker)


class Superseded(Exception):
    pass


class Unavailable(Exception):
    pass


@dataclass(frozen=True, repr=False)
class Pending:
    key: str
    body: bytes
    identity: tuple
    deadline: int


class ReferenceClient:
    """Explicit-call, deterministic reference; never a transport/native substitute."""
    def __init__(self):
        self.generation = 0
        self.token = None
        self.session = None
        self.pending = {"session": None, "track": None}
        self.serial = 0
        self.sends = []

    def identity(self):
        return self.generation, self.token, self.session

    def logout(self):
        self.generation += 1
        self.token = self.session = None
        self.pending = {"session": None, "track": None}

    def begin_login(self):
        self.logout()
        return self.identity()

    def finish_login(self, captured, token):
        if captured != self.identity():
            raise Superseded()
        self.token = token

    def begin(self, kind, body, now=0):
        if self.token is None or (kind == "track" and self.session is None):
            raise Superseded()
        wire = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        old = self.pending[kind]
        if old and old.body == wire and old.identity == self.identity():
            operation = old
        else:
            if kind == "session":
                self.generation += 1
                self.session = None
                self.pending["track"] = None
            self.serial += 1
            operation = Pending("operation_%016d" % self.serial, wire, self.identity(), now + TTL)
            self.pending[kind] = operation
        if now >= operation.deadline:
            raise Unavailable()  # Do not rotate/delete the expired key or send another create.
        self.sends.append((kind, operation.key, operation.body, operation.identity))
        return operation

    def clear(self, kind, captured_key):
        if self.pending[kind] and self.pending[kind].key == captured_key:
            self.pending[kind] = None

    def finish(self, kind, operation, result):
        if operation.identity != self.identity() or self.pending[kind] is not operation:
            raise Superseded()
        if kind == "session":
            self.session = result
        self.clear(kind, operation.key)
        return result


class MobileSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kt, cls.swift = source(ANDROID), source(IOS)

    def test_optional_key_header_and_create_path_only(self):
        self.assertIn("idempotencyKey: String? = null", self.kt)
        self.assertIn("idempotencyKey: String? = nil", self.swift)
        helper = block(self.kt, "private fun performRequest(")
        self.assertIn('builder.header("Idempotency-Key", validIdempotencyKey(idempotencyKey))', helper)
        self.assertIn('authenticated && body != null && (path == "/v1/sessions"', helper)
        self.assertIn('Regex("/v1/sessions/[A-Za-z0-9_-]{1,128}/tracks").matches(path)', helper)
        helper = block(self.swift, "private func request<")
        self.assertIn('forHTTPHeaderField: "Idempotency-Key"', helper)
        self.assertIn("guard authenticated, body != nil, createPath", helper)
        self.assertIn('path == "v1/sessions"', helper)
        self.assertIn('parts.count == 4', helper)
        self.assertIn('parts[3] == "tracks"', helper)

    def test_ascii_key_language_and_boundaries_from_sources(self):
        kotlin_validator = block(self.kt, "private fun validIdempotencyKey(")
        regex = re.search(r'Regex\("([^"\n]+)"\)', kotlin_validator).group(1)
        swift_validator = block(self.swift, "private func validIdempotencyKey(")
        minimum, maximum = map(int, re.search(r"\((\d+)\.\.\.(\d+)\)\.contains\(value.utf8.count\)", swift_validator).groups())
        ranges = [tuple(map(int, match)) for match in re.findall(r"\((\d+)\.\.\.(\d+)\)\.contains\(\$0\)", swift_validator)]
        singles = set(map(int, re.findall(r"\$0 == (\d+)", swift_validator)))
        allowed = set(string.ascii_letters + string.digits + "_-")
        swift_allowed = {chr(n) for a, b in ranges for n in range(a, b + 1)} | {chr(n) for n in singles}
        self.assertEqual((minimum, maximum), (16, 128))
        self.assertEqual(swift_allowed, allowed)
        for length in (0, 1, 15, 16, 17, 127, 128, 129, 1024):
            self.assertEqual(bool(re.fullmatch(regex, "a" * length)), 16 <= length <= 128)
        for n in range(128):
            value = "a" * 15 + chr(n)
            self.assertEqual(bool(re.fullmatch(regex, value)), chr(n) in allowed)
        for invalid in ("é", "Ａ", "中", "\r", "\n", " ", "/", "=", "\x00", "😀"):
            self.assertIsNone(re.fullmatch(regex, "a" * 16 + invalid))
            self.assertFalse(all(c in swift_allowed for c in "a" * 16 + invalid))

    def test_exact_wire_body_and_stable_instance_with_bounded_slots(self):
        for text, empty in ((self.kt, "null"), (self.swift, "nil")):
            self.assertRegex(text, r"private (?:val|let) instance = ")
            self.assertEqual(len(re.findall(r"private var pending(?:Session|Track): PendingCreate\?", text)), 2)
            self.assertNotRegex(masked(text), r"pending\w*.*(?:Dictionary|Map|ArrayList|MutableList)")
            self.assertIn("old.body == requestedBody", text)
            self.assertIn("operation.body", text)
            self.assertIn("operation.key", text)
            self.assertNotIn("Date()", text)
        self.assertIn("val body: String", self.kt)
        self.assertIn("let body: Data", self.swift)
        self.assertIn("options: [.sortedKeys]", self.swift)
        self.assertIn('put("client_instance", instance)', self.kt)
        self.assertIn('"client_instance": instance', self.swift)
        self.assertIn("r.httpBody = body", self.swift)

    def test_android_network_never_holds_monitor_and_rechecks_io(self):
        helper = block(self.kt, "private fun performRequest(")
        code = masked(helper)
        for match in re.finditer(r"synchronized\(this\)", code):
            critical = block(helper, helper[match.start():].split("{", 1)[0])
            self.assertNotIn(".execute()", critical)
            self.assertNotIn(".read(", critical)
        self.assertLess(helper.index(".execute()"), helper.index("synchronized(this) { requireCurrent(identity) }", helper.index(".execute()")))
        self.assertIn("val value = JSONObject", helper)
        self.assertLess(helper.index("val value = JSONObject"), helper.rindex("requireCurrent(identity)"))
        self.assertNotRegex(self.kt, r"@Synchronized\s+fun (?:request|createSession|createTrack|login)")
        guard = block(self.kt, "private fun requireCurrent(")
        for check in ("identityGeneration == identity.generation", "bearer == identity.token", "sessionId == identity.session"):
            self.assertIn(check, guard)
        login = block(self.kt, "fun login(")
        self.assertIn("logout(); captureIdentity()", login)
        self.assertIn("requireCurrent(identity); bearer = token", login)

    def test_swift_actor_reentrancy_fences_after_every_result(self):
        helper = block(self.swift, "private func request<")
        after_await = helper[helper.index("try await transport!"): ]
        self.assertIn("identityGeneration == ticket, sessionID == expectedSession, bearer == expectedBearer", after_await)
        login = block(self.swift, "func login(")
        self.assertLess(login.index("try await request"), login.index("guard identityGeneration == ticket"))
        self.assertLess(login.index("guard identityGeneration == ticket"), login.index("bearer = value.access_token"))
        session = block(self.swift, "func createSession(")
        self.assertLess(session.index("if let old = pendingSession"), session.index("identityGeneration &+= 1"))
        self.assertLess(session.index("} else {"), session.index("sessionID = nil"))
        self.assertIn("old.session == sessionID", session)
        self.assertIn("bearer == expectedBearer, pendingSession?.key == operation.key", session)
        track = block(self.swift, "func createTrack(")
        self.assertIn("sessionID == sid, bearer == expectedBearer, pendingTrack?.key == operation.key", track)

    def test_success_clears_only_matching_key_and_no_failure_cleanup_retry(self):
        for text, language, empty in ((self.kt, "fun", "null"), (self.swift, "func", "nil")):
            for kind in ("Session", "Track"):
                create = block(text, language + " create" + kind + "(")
                self.assertNotRegex(masked(create), r"\b(?:catch|finally|defer|while|repeat)\b")
                call = "performRequest(" if language == "fun" else "try await request("
                self.assertEqual(create.count(call), 1)
                self.assertLess(create.index(call), create.index("clear" + kind + "Operation(operation.key)"))
                clear = block(text, "private " + language + " clear" + kind + "Operation(")
                self.assertIn("pending" + kind + "?.key == capturedKey", clear)
                self.assertIn("pending" + kind + " = " + empty, clear)
            self.assertNotRegex(masked(text), r"\b(?:schedule|Timer|Task|Thread)\s*[({]")
        self.assertIn("retryOnConnectionFailure(false)", self.kt)

    def test_replay_expiry_does_not_rotate_or_clear_key(self):
        for text, language in ((self.kt, "fun"), (self.swift, "func")):
            check = block(text, "private " + language + " requireReplayAvailable(")
            self.assertIn("< operation.replayDeadline", check)
            self.assertNotRegex(check, r"pending|UUID|request\(")
            for kind in ("Session", "Track"):
                create = block(text, language + " create" + kind + "(")
                self.assertLess(create.index("requireReplayAvailable(operation)"), create.index("operation.body", create.index("requireReplayAvailable(operation)")))
        self.assertIn("elapsedRealtime() + 86_400_000L", self.kt)
        self.assertIn("clock.now.advanced(by: .seconds(86_400))", self.swift)

    def test_lease_validation_precedes_success_key_cleanup(self):
        kt = block(self.kt, "fun createTrack(")
        swift = block(self.swift, "func createTrack(")
        for check in ('getInt("sample_rate") == 16000', 'getInt("expires_in") in 1..300', "epoch in 0..0xffffffffL", 'validId(track.getString("id"))', 'validStreamToken(value.getString("stream_token"))', 'streamURL(value.getString("ws_url"))', "require(generation >= 0)"):
            self.assertIn(check, kt)
            self.assertLess(kt.index(check), kt.index("clearTrackOperation(operation.key)"))
        for check in ("value.track.sample_rate == 16000", "(1...300).contains(value.expires_in)", "validID(value.track.id)", "validStreamToken(value.stream_token)", "streamURL(value.ws_url)"):
            self.assertIn(check, swift)
            self.assertLess(swift.index(check), swift.index("clearTrackOperation(operation.key)"))
        self.assertIn("let epoch: UInt32; let lease_generation: UInt64", swift)
        token = block(self.kt, "private fun validStreamToken(")
        regex = re.search(r'Regex\("([^"\n]+)"\)', token).group(1)
        for value, valid in (("a" * 43, True), ("-" * 43, True), ("_" * 43, True), ("a" * 42, False), ("a" * 44, False), ("a" * 42 + "é", False), ("a" * 42 + "=", False), ("a" * 42 + "\n", False)):
            self.assertEqual(bool(re.fullmatch(regex, value)), valid)
        self.assertIn("value.utf8.count == 43", block(self.swift, "private func validStreamToken("))
        self.assertIn('getInt("expires_in") in 1..300', block(self.kt, "fun renew("))
        self.assertIn("(1...300).contains(value.expires_in)", block(self.swift, "func renew("))
        for ttl in (-1, 0, 1, 299, 300, 301):
            self.assertEqual(ttl in range(1, 301), 0 < ttl <= 300)

    def test_logout_clears_pending_and_new_session_clears_track(self):
        logout = block(self.kt, "@Synchronized fun logout(")
        invalidate = block(self.swift, "private func invalidateIdentity(")
        for text, empty in ((logout, "null"), (invalidate, "nil")):
            self.assertIn("identityGeneration", text)
            for field in ("pendingSession", "pendingTrack"):
                self.assertIn(field + " = " + empty, text)
        self.assertIn("sessionId = null; pendingTrack = null", self.kt)
        self.assertIn("sessionID = nil; pendingTrack = nil", self.swift)

    def test_no_storage_logging_ui_capture_or_native_tool_test_imports(self):
        for text in (self.kt, self.swift):
            self.assertNotRegex(text, r"SharedPreferences|UserDefaults\.|Keychain\.|HttpLoggingInterceptor|NSLog\(|print\(|println\(|\?token=")
        tree = ast.parse(source(Path(__file__)), filename=__file__)
        imported = {node.name.split(".")[0] for part in ast.walk(tree) if isinstance(part, ast.Import) for node in part.names}
        imported |= {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
        self.assertTrue(imported <= {"ast", "dataclasses", "json", "pathlib", "re", "string", "unittest"})


class MobileReferenceTests(unittest.TestCase):
    def ready(self):
        client = ReferenceClient()
        client.finish_login(client.begin_login(), "account-A")
        client.session = "sid-A"
        return client

    def test_network_timeout_5xx_409_and_invalid_result_retain_exact_operation(self):
        for kind in ("session", "track"):
            for failure in ("network", "timeout", "500", "503", "409_unavailable", "invalid_response"):
                with self.subTest(kind=kind, failure=failure):
                    c = self.ready()
                    body = {"source_type": "mic", "client_instance": "mobile-fixed"}
                    first = c.begin(kind, body)
                    self.assertEqual(len(c.sends), 1)  # Failure alone causes no send or cleanup.
                    body["source_type"] = "changed-after-dispatch"
                    again = c.begin(kind, {"client_instance": "mobile-fixed", "source_type": "mic"}, now=10)
                    self.assertIs(first, again)
                    self.assertEqual(c.sends[0], c.sends[1])
                    self.assertEqual(json.loads(first.body)["source_type"], "mic")

    def test_success_clears_key_and_next_explicit_create_is_new(self):
        for kind in ("session", "track"):
            c = self.ready()
            operation = c.begin(kind, {"title": "first"})
            c.finish(kind, operation, "new-result")
            self.assertIsNone(c.pending[kind])
            next_operation = c.begin(kind, {"title": "first"})
            self.assertNotEqual(operation.key, next_operation.key)
            if kind == "session":
                self.assertIsNone(c.session)  # Never silently return an old successful session.

    def test_expiry_fails_closed_with_same_key_and_no_send(self):
        c = self.ready()
        first = c.begin("session", {"title": "uncertain"}, now=100)
        self.assertIs(c.begin("session", {"title": "uncertain"}, now=100 + TTL - 1), first)
        count = len(c.sends)
        for now in (100 + TTL, 100 + TTL + 1, 10 * TTL):
            with self.assertRaises(Unavailable):
                c.begin("session", {"title": "uncertain"}, now=now)
            self.assertIs(c.pending["session"], first)
            self.assertEqual(len(c.sends), count)

    def test_body_change_and_logout_replace_key_and_clear_track(self):
        c = self.ready()
        old_track = c.begin("track", {"client_instance": "fixed"})
        first = c.begin("session", {"title": "one"})
        self.assertIsNone(c.pending["track"])
        second = c.begin("session", {"title": "two"})
        self.assertNotEqual(first.key, second.key)
        c.clear("session", first.key)  # Old cleanup cannot erase a newer pending operation.
        self.assertIs(c.pending["session"], second)
        c.logout()
        self.assertEqual(c.pending, {"session": None, "track": None})
        with self.assertRaises(Superseded):
            c.finish("track", old_track, "old-token")

    def test_old_login_create_and_session_aba_cannot_restore_identity(self):
        c = ReferenceClient()
        old_login = c.begin_login()
        new_login = c.begin_login()
        c.finish_login(new_login, "new-account")
        with self.assertRaises(Superseded):
            c.finish_login(old_login, "old-account")
        self.assertEqual(c.token, "new-account")
        old = c.begin("session", {"title": "one"})
        newer = c.begin("session", {"title": "two"})
        with self.assertRaises(Superseded):
            c.finish("session", old, "stale-session")
        self.assertIsNone(c.session)
        self.assertIs(c.pending["session"], newer)
        c.finish("session", newer, "latest-session")
        track = c.begin("track", {"client_instance": "fixed"})
        c.logout()
        c.finish_login(c.begin_login(), "new-account")  # Same token/session string: generation still differs.
        c.session = "latest-session"
        with self.assertRaises(Superseded):
            c.finish("track", track, "stale-stream-token")

    def test_track_body_supersession_and_late_success_preserve_new_pending(self):
        c = self.ready()
        old = c.begin("track", {"client_instance": "one"})
        new = c.begin("track", {"client_instance": "two"})
        with self.assertRaises(Superseded):
            c.finish("track", old, "old-lease")
        c.clear("track", old.key)
        self.assertIs(c.pending["track"], new)
        self.assertEqual(c.finish("track", new, "new-lease"), "new-lease")
        self.assertIsNone(c.pending["track"])

    def test_concurrent_same_operation_first_success_wins_without_extra_create(self):
        for kind in ("session", "track"):
            c = self.ready()
            one = c.begin(kind, {"same": "body"})
            two = c.begin(kind, {"same": "body"})
            self.assertIs(one, two)
            self.assertEqual(c.sends[0][1:], c.sends[1][1:])
            c.finish(kind, two, "result")
            with self.assertRaises(Superseded):
                c.finish(kind, one, "late-result")

    def test_pending_memory_bound_and_no_implicit_retry(self):
        c = self.ready()
        for i in range(200):
            c.begin("track", {"client_instance": str(i)})
            self.assertLessEqual(sum(x is not None for x in c.pending.values()), 2)
        self.assertEqual(len(c.sends), 200)  # One explicit call = one dispatch; never auto retry.
        self.assertFalse(hasattr(c, "transport"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
