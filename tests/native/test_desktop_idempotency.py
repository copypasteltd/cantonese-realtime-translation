"""Desktop adapter source assertions only; NOT C#/Swift compilation or HTTP execution.

Uses only Python's standard library to inspect the real two adapter sources. No
model client, simulated native adapter, socket, audio, SDK, subprocess or package
installation is involved. Existing native/source-check suites remain unchanged.
"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
WINDOWS = (ROOT / "apps/windows/Native/ApiClient.cs").read_text(encoding="utf-8")
MACOS = (ROOT / "apps/macos/Sources/NativeAPI.swift").read_text(encoding="utf-8")


def section(text, start, end):
    """Select existing source between explicit declarations, not an emulated parser."""
    first = text.index(start)
    return text[first:text.index(end, first + len(start))]


class DesktopIdempotencySourceTests(unittest.TestCase):
    def assert_ordered(self, text, *needles):
        position = 0
        for needle in needles:
            found = text.find(needle, position)
            self.assertNotEqual(found, -1, f"Missing/out-of-order source fragment: {needle}")
            position = found + len(needle)

    def test_source_optional_helpers_keep_old_calls_compatible(self):
        self.assertIn("bool authenticated = true, string? idempotencyKey = null", WINDOWS)
        self.assertIn("authenticated: Bool = true, idempotencyKey: String? = nil", MACOS)
        self.assertIn("public async Task CreateSessionAsync()", WINDOWS)
        self.assertIn("public async Task<JsonElement> CreateTrackAsync(string sourceType)", WINDOWS)
        self.assertIn("func createSession(title: String)", MACOS)
        self.assertIn("func createTrack(source: NativeSource, clientInstance: String)", MACOS)

    def test_source_windows_header_whitelist_and_creation_only(self):
        paths = section(WINDOWS, "private static bool IsCreationPath", "private static HttpRequestMessage CreateRequest")
        self.assertIn('path == "/v1/sessions"', paths)
        self.assertIn("parts.Length == 5", paths)
        self.assertIn('IsIdentifier(parts[3]) && parts[4] == "tracks"', paths)
        helper = section(WINDOWS, "private static HttpRequestMessage CreateRequest", "// No automatic retries")
        self.assert_ordered(helper,
                            "if (idempotencyKey != null)",
                            "method != HttpMethod.Post || !authenticated || body == null || !IsCreationPath(path)",
                            "idempotencyKey.Length is < 16 or > 128",
                            "!idempotencyKey.All(c =>",
                            "c is >= 'A' and <= 'Z' or >= 'a' and <= 'z' or >= '0' and <= '9' or '_' or '-'",
                            'request.Headers.Add("Idempotency-Key", idempotencyKey)')
        self.assertIn('Guid.NewGuid().ToString("N")', WINDOWS)

    def test_source_macos_header_whitelist_and_creation_only(self):
        paths = section(MACOS, "private func creationPath", "private func makeRequest")
        for text in ['path == "v1/sessions"', "parts.count == 4", 'parts[3] == "tracks"', 'identifier(String(parts[2]))']:
            self.assertIn(text, paths)
        helper = section(MACOS, "private func makeRequest", "// One HTTP attempt only")
        self.assert_ordered(helper,
                            "if let idempotencyKey",
                            'request.httpMethod == "POST", authenticated, creationPath(path)',
                            "(16...128).contains(idempotencyKey.utf8.count)",
                            "idempotencyKey.unicodeScalars.allSatisfy",
                            "(65...90).contains(scalar.value) || (97...122).contains(scalar.value)",
                            "(48...57).contains(scalar.value) || scalar.value == 95 || scalar.value == 45",
                            'request.setValue(idempotencyKey, forHTTPHeaderField: "Idempotency-Key")')
        self.assertIn("let key = UUID().uuidString", MACOS)

    def test_source_helpers_perform_one_attempt_and_preserve_failure_keys(self):
        windows = section(WINDOWS, "private async Task<JsonElement> SendCoreAsync", "private void CheckNotDisposed")
        macos = section(MACOS, "private func request<T: Decodable>", "private func identifier")
        self.assertEqual(windows.count("await http.SendAsync(request)"), 1)
        self.assertEqual(macos.count("await transport.data(for: request)"), 1)
        self.assertIn("if (!response.IsSuccessStatusCode) throw", windows)
        self.assertIn("throw NativeFailure.rejected(response.statusCode, code)", macos)
        for helper in [windows, macos]:
            for forbidden in ["while (", "while ", "for (", "Task.Delay", "Task.sleep", "pendingSession =", "pendingTracks.", "retry("]:
                self.assertNotIn(forbidden, helper)
        # The macOS API reports only bounded machine codes (including the two 409 outcomes).
        self.assertIn('"^[A-Za-z0-9_]{1,64}$"', macos)

    def test_source_windows_session_stages_stable_body_until_success(self):
        create = section(WINDOWS, "public async Task CreateSessionAsync", "public Task<JsonElement> SnapshotAsync")
        self.assert_ordered(create,
                            "if (pendingSession == null)",
                            "generation = Guid.NewGuid(); SessionId = null; pendingTracks.Clear()",
                            "pendingSession = new PendingCreation",
                            "operation = pendingSession; operation.CheckReplayWindow(); ticket = generation",
                            'SendCoreAsync(HttpMethod.Post, "/v1/sessions", operation.Body, true, operation.Key, ticket)',
                            "CheckGeneration(ticket)",
                            "!ReferenceEquals(pendingSession, operation)",
                            "SessionId = id; pendingSession = null")
        self.assertEqual(create.count("new PendingCreation"), 1)
        self.assertNotIn("catch", create)
        self.assertNotIn("finally", create)

    def test_source_windows_track_keeps_client_instance_and_bounded_source_slots(self):
        self.assertIn("Dictionary<string, PendingCreation> pendingTracks", WINDOWS)
        create = section(WINDOWS, "public async Task<JsonElement> CreateTrackAsync", "public Task<JsonElement> RenewTrackAsync")
        self.assert_ordered(create,
                            'sourceType is not ("mic" or "system")',
                            "sessionId = SessionId",
                            "!pendingTracks.TryGetValue(sourceType, out var pending) || pending.Tag != sessionId",
                            "pending = new PendingCreation(sessionId, new { source_type = sourceType, client_instance =",
                            '"windows-" + Guid.NewGuid().ToString("N")',
                            "pendingTracks[sourceType] = pending",
                            "operation = pending; operation.CheckReplayWindow(); ticket = generation",
                            "operation.Body, true, operation.Key, ticket",
                            "ValidateTrackGrant(result)",
                            "CheckGeneration(ticket)",
                            "SessionId != sessionId",
                            "!ReferenceEquals(current, operation)",
                            "pendingTracks.Remove(sourceType)")
        self.assertEqual(create.count("Guid.NewGuid()"), 1)
        self.assertEqual(create.count("pendingTracks[sourceType] ="), 1)
        self.assertNotIn("catch", create)
        self.assertNotIn("finally", create)

    def test_source_windows_invalid_success_grant_cannot_clear_pending(self):
        validation = section(WINDOWS, "private static void ValidateTrackGrant", "public async Task<JsonElement> CreateTrackAsync")
        for text in ['result.GetProperty("track")', 'IsIdentifier(id)', 'GetProperty("epoch").TryGetUInt32(out _)',
                     'GetProperty("sample_rate").GetInt32() != 16000', 'string.IsNullOrWhiteSpace(token)',
                     'Encoding.UTF8.GetByteCount(token) > 1024', 'GetProperty("expires_in").GetInt32() is <= 0 or > 300',
                     'GetProperty("ws_url").GetString() != "/v1/streams"', 'throw new InvalidOperationException']:
            self.assertIn(text, validation)
        create = section(WINDOWS, "public async Task<JsonElement> CreateTrackAsync", "public Task<JsonElement> RenewTrackAsync")
        self.assert_ordered(create, "await SendCoreAsync", "ValidateTrackGrant(result)", "pendingTracks.Remove(sourceType)")

    def test_source_macos_session_uses_effective_title_tag_and_generation(self):
        self.assertIn("private var pendingSession: PendingCreation?", MACOS)
        create = section(MACOS, "func createSession(title:", "func snapshot()")
        self.assert_ordered(create,
                            "let effectiveTitle = String(title.prefix(160))",
                            'let tag = [effectiveTitle, "conversation", "yue-zh-CN"]',
                            "if pendingSession?.tag != tag",
                            "generation = UUID(); sessionID = nil; pendingTracks.removeAll()",
                            'PendingCreation(tag: tag, body: ["title": effectiveTitle',
                            "try operation.checkReplayWindow()",
                            "let ticket = generation",
                            "body: operation.body, idempotencyKey: operation.key",
                            "guard ticket == generation, !disposed, pendingSession?.key == operation.key",
                            "sessionID = try identifier(value.session.id)",
                            "pendingSession = nil")
        self.assertEqual(create.count("PendingCreation(tag:"), 1)
        self.assertNotIn("catch", create)
        self.assertNotIn("defer", create)

    def test_source_macos_track_tags_session_source_instance_without_unbounded_map(self):
        self.assertIn("case mic, system", MACOS)
        self.assertIn("private var pendingTracks: [NativeSource: PendingCreation] = [:]", MACOS)
        create = section(MACOS, "func createTrack(source:", "// Called at 240s")
        self.assert_ordered(create,
                            "let tag = [id, source.rawValue, clientInstance]",
                            "if pendingTracks[source]?.tag != tag",
                            'pendingTracks[source] = PendingCreation(tag: tag, body: ["source_type": source.rawValue, "client_instance": clientInstance])',
                            "try operation.checkReplayWindow()",
                            "let ticket = generation",
                            "body: operation.body, idempotencyKey: operation.key",
                            "guard ticket == generation, !disposed, sessionID == id, pendingTracks[source]?.key == operation.key",
                            "pendingTracks.removeValue(forKey: source)")
        self.assertNotIn("pendingTracks[tag]", MACOS)
        self.assertNotIn("pendingTracks[clientInstance]", MACOS)
        self.assertNotIn("catch", create)
        self.assertNotIn("defer", create)
        self.assertIn("options: [.sortedKeys]", MACOS)

    def test_source_windows_login_logout_dispose_invalidate_old_scope(self):
        reset = section(WINDOWS, "private void ClearCredentialsLocked", "public void ClearCredentials()")
        self.assert_ordered(reset, "generation = Guid.NewGuid()", "bearer = null", "SessionId = null", "pendingSession = null", "pendingTracks.Clear()")
        login = section(WINDOWS, "public async Task LoginAsync", "public async Task LogoutAsync")
        self.assert_ordered(login, "ClearCredentialsLocked(); ticket = generation", "await SendCoreAsync", "CheckGeneration(ticket); bearer = token")
        logout = section(WINDOWS, "public async Task LogoutAsync", "public async Task CreateSessionAsync")
        self.assert_ordered(logout, '"/v1/auth/logout"', "ClearCredentialsLocked()", "await http.SendAsync(request)")
        self.assertNotIn("finally", logout)
        dispose = WINDOWS[WINDOWS.index("public void Dispose()") :]
        self.assert_ordered(dispose, "ClearCredentialsLocked(); disposed = true", "http.Dispose()")
        core = section(WINDOWS, "private async Task<JsonElement> SendCoreAsync", "private void CheckNotDisposed")
        self.assert_ordered(core, "expectedGeneration.Value != ticket", "token = bearer", "await http.SendAsync(request)", "CheckGeneration(ticket)")
        self.assertEqual(core.count("CheckGeneration(ticket)"), 2)
        self.assertIn("private readonly object stateGate = new()", WINDOWS)
        self.assertIn("lock (stateGate)", WINDOWS)

    def test_source_macos_login_logout_dispose_invalidate_old_scope(self):
        self.assertIn("@MainActor final class NativeAPI", MACOS)
        reset = section(MACOS, "private func resetCredentials()", "func clearCredentials()")
        self.assert_ordered(reset, "generation = UUID()", "bearer = nil", "sessionID = nil", "pendingSession = nil", "pendingTracks.removeAll()")
        login = section(MACOS, "func login(email:", "func createSession(title:")
        self.assert_ordered(login, "resetCredentials()", "let ticket = generation", "try await request", "guard ticket == generation, !disposed", "bearer = value.token")
        logout = section(MACOS, "func logout()", "private func resetCredentials()")
        self.assert_ordered(logout, 'makeRequest("v1/auth/logout"', "resetCredentials()", "await transport.data(for: logoutRequest)")
        self.assertNotIn("defer {", logout)
        clear = section(MACOS, "func clearCredentials()", "func dispose()")
        self.assert_ordered(clear, "resetCredentials()", "transport.invalidateAndCancel()")
        dispose = MACOS[MACOS.index("func dispose()") :]
        self.assert_ordered(dispose, "disposed = true", "clearCredentials()")

    def test_source_auth_renew_complete_snapshot_never_send_creation_header(self):
        windows = [section(WINDOWS, "public async Task LoginAsync", "public async Task LogoutAsync"),
                   section(WINDOWS, "public async Task LogoutAsync", "public async Task CreateSessionAsync"),
                   section(WINDOWS, "public Task<JsonElement> RenewTrackAsync", "public void Dispose()"),
                   section(WINDOWS, "public Task<JsonElement> SnapshotAsync", "public async Task<JsonElement> CreateTrackAsync")]
        macos = [section(MACOS, "func login(email:", "func createSession(title:"),
                 section(MACOS, "func snapshot()", "func createTrack(source:"),
                 section(MACOS, "func renewTrack(id:", "private func resetCredentials()")]
        for method in windows + macos:
            self.assertNotIn("operation.Key", method)
            self.assertNotIn("operation.key", method)
            self.assertNotIn("idempotencyKey:", method)
        self.assertEqual(WINDOWS.count("operation.Body, true, operation.Key, ticket"), 2)
        self.assertEqual(MACOS.count("body: operation.body, idempotencyKey: operation.key"), 2)

    def test_source_replay_window_expires_fail_closed_without_rotating_key(self):
        windows = section(WINDOWS, "public void CheckReplayWindow()", "private readonly HttpClient http")
        self.assertIn("Stopwatch.GetElapsedTime(StartedAt) >= TimeSpan.FromHours(24)", windows)
        self.assertIn("Stopwatch.GetTimestamp()", WINDOWS)
        self.assertNotIn("DateTimeOffset", WINDOWS)
        self.assertIn("throw new InvalidOperationException", windows)
        macos = section(MACOS, "func checkReplayWindow()", "private var pendingSession:")
        self.assertIn("ContinuousClock().now < replayDeadline", macos)
        self.assertIn("ContinuousClock().now.advanced(by: .seconds(24 * 60 * 60))", MACOS)
        self.assertIn("throw NativeFailure.interrupted", macos)
        for check in [windows, macos]:
            for forbidden in ["Guid.NewGuid", "UUID()", "pendingSession =", "pendingTracks."]:
                self.assertNotIn(forbidden, check)

    def test_source_macos_actual_remaining_ttl_accepts_positive_up_to_300(self):
        for start, end in [("func createTrack(source:", "// Called at 240s"), ("func renewTrack(id:", "func completeSession()")]:
            method = section(MACOS, start, end)
            self.assertIn("value.expiresIn > 0, value.expiresIn <= 300", method)
            self.assertNotIn("value.expiresIn == 300", method)

    def test_source_no_key_logging_storage_or_background_retry(self):
        for text in [WINDOWS, MACOS]:
            for forbidden in ["File.Write", "File.Append", "Console.Write", "Debug.Write", "Trace.Write", "UserDefaults.", "NSLog(", "print(", "localStorage", "Task.Run", "Task.detached", "Timer(", "?token=", "?password="]:
                self.assertNotIn(forbidden, text)
            # Values are never interpolated into user-visible errors or URLs.
            self.assertNotRegex(text, r'\$"[^"\n]*\{(?:idempotencyKey|operation\.Key)\}')
            self.assertNotIn(r"\(idempotencyKey)", text)
            self.assertNotIn(r"\(operation.key)", text)
        self.assertIn("AllowAutoRedirect = false, UseCookies = false", WINDOWS)
        self.assertIn("URLSessionConfiguration.ephemeral", MACOS)
        self.assertIn("completionHandler(nil)", MACOS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
