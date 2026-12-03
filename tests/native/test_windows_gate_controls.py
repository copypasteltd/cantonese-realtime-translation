"""Twenty Windows gate source/finite-reference tests ONLY; native target remains not_built.

No C#/.NET compiler/SDK/App, listener, browser, audio, provider, container,
install or real network. These assertions inspect actual API/UI source and the
lead-owned read-only oracles; they do not execute the Windows decoder or WPF.
"""
from copy import deepcopy
from pathlib import Path
import re
import unittest

from capture_gate_reference import MAX_SAFE, CaptureGateReference, can_capture, capture_paused, document
from native_gate_reference import NativeGateLifecycle

ROOT = Path(__file__).resolve().parents[2]
MODEL = (ROOT / "apps/windows/Native/CaptureGate.cs").read_text(encoding="utf-8")
API = (ROOT / "apps/windows/Native/ApiClient.cs").read_text(encoding="utf-8")
PANEL = (ROOT / "apps/windows/CaptureGatePanel.cs").read_text(encoding="utf-8")
UI = (ROOT / "apps/windows/MainWindow.cs").read_text(encoding="utf-8")
MANAGEMENT = (ROOT / "apps/windows/SessionManagementPanel.cs").read_text(encoding="utf-8")
DIRECTORY = (ROOT / "apps/windows/Native/WorkspaceDirectory.cs").read_text(encoding="utf-8")


def section(text, first, last):
    start = text.index(first)
    return text[start:text.index(last, start + len(first))]


def policy(paused=False, version=0):
    return dict(session_id="session", paused=paused, version=version, scope="new_tracks_only",
                requires_explicit_start=True, applies_after_all_tracks_ended=True)


def loaded(paused=False, version=0):
    state = NativeGateLifecycle(); state.login(); ticket = state.begin()
    state.accept(ticket, policy(paused, version)); state.finish(ticket)
    return state


class WindowsGateControlsTests(unittest.TestCase):
    def ordered(self, source, *parts):
        offset = 0
        for part in parts:
            index = source.find(part, offset)
            self.assertNotEqual(index, -1, "missing/out-of-order gate guard: " + part)
            offset = index + len(part)

    def test_01_closed_six_fields_and_actual_boolean_flags(self):
        parse = section(MODEL, "public static CaptureGateDocument Parse(", "public static CaptureGateDocument ParseSaved")
        self.ordered(parse, "JsonValueKind.Object", "!names.Add(property.Name)", "!names.SetEquals(Fields)", 'String(root, "scope") != "new_tracks_only"')
        self.assertIn("JsonValueKind.True or JsonValueKind.False", MODEL)
        self.assertEqual(document(policy(), "session"), policy())
        for key in policy():
            value = policy(); del value[key]
            with self.subTest(key=key), self.assertRaises(ValueError): document(value, "session")
        for key in ("paused", "requires_explicit_start", "applies_after_all_tracks_ended"):
            for bad in (None, 0, 1, "true", [], {}):
                value = policy(); value[key] = bad
                with self.subTest(key=key, bad=bad), self.assertRaises(ValueError): document(value, "session")
        with self.assertRaises(ValueError): document(dict(policy(), extra=True), "session")

    def test_02_version_zero_max_actual_types_and_canonical_lexeme(self):
        for version in (0, 1, MAX_SAFE): self.assertEqual(document(policy(version=version), "session")["version"], version)
        for bad in (True, False, "0", 0.0, None, -1, MAX_SAFE + 1):
            with self.subTest(bad=bad), self.assertRaises(ValueError): document(policy(version=bad), "session")
        self.assertIn("CanonicalInteger(version.GetRawText(), MaxInteger)", MODEL)
        canonical = section(MODEL, "private static long CanonicalInteger", "private static string String")
        for guard in ("text[0] == '0'", "c is >= '0' and <= '9'", "NumberStyles.None", "number > maximum"):
            self.assertIn(guard, canonical)
        self.assertIn("loaded.Version > MaxExpectedVersion", MODEL)
        state = loaded(version=MAX_SAFE); state.confirmed = True
        with self.assertRaises(ValueError): state.submit(state.loaded, True)
        self.assertEqual(state.posts, [])

    def test_03_read_control_controller_without_owner_or_model_ready(self):
        rights = section(MODEL, "public static bool ReadControl", "public static bool AllTracksEnded")
        self.assertIn("Metadata.Permissions.Read && access.Metadata.Permissions.Control", rights)
        for forbidden in ("Permissions.Owner", "Permissions.Capture", "Quality", "ready", "SessionManagement"):
            self.assertNotIn(forbidden, rights)
        integration = section(UI, "        AddCaptureGate(panel);", "        panel.Children.Add(consent);")
        self.ordered(integration, "AddCaptureGate(panel)", "AddTranscriptContent(panel)", "AddSessionManagement(panel)")
        state = loaded(); state.confirmed = True; state.submit(state.loaded, True, read=True, control=True)
        self.assertEqual(state.posts, [dict(expected_version=0, paused=True, confirmed=True)])
        for capability in ("read", "control"):
            state = loaded(); state.confirmed = True
            with self.assertRaises(ValueError): state.submit(state.loaded, True, **{capability: False})
            self.assertEqual(state.posts, [])

    def test_04_selected_sid_tenant_omission_mismatch_and_full_scope(self):
        selected = section(DIRECTORY, "public static SelectedSessionAccess ParseSelectedSession", "public static bool IsIdentifier")
        self.assertIn('metadata.Id != expectedSid', selected)
        self.assertIn('row.TryGetProperty("tenant_id", out _) && ReadIdentifier(row, "tenant_id") != expectedTenant', selected)
        scope = section(API, "private sealed record CaptureGateScope", "private sealed class CaptureGateBaseline")
        for field in ("Guid Credential", "Guid Generation", "string Bearer", "string Tenant", "string Sid", "long Nonce"):
            self.assertIn(field, scope)
        identity = section(API, "private void CheckCaptureGateIdentityLocked", "private void CheckCaptureGateOperationLocked")
        self.ordered(identity, "CheckCaptureGateCredentialLocked", "CheckGeneration(scope.Generation)", "SessionId != scope.Sid", "workspaces.ActiveTenantId != scope.Tenant")
        for bad in ("", "wrong", "session/a", "會議", "a" * 129):
            with self.assertRaises(ValueError): document(policy(), bad)

    def test_05_dedicated_stream_128k_15seconds_fixed_path_and_post4096(self):
        send = section(API, "private async Task<CaptureGateDocument> BoundedCaptureGateSendAsync", "public async Task<CaptureGateDocument> LoadCaptureGateAsync")
        self.ordered(send, "body?.Length > CaptureGate.MaxBodyBytes", '"/v1/sessions/" + scope.Sid + "/capture-gate"', "CancelAfter(TimeSpan.FromSeconds(15))", "ResponseHeadersRead", "CheckCaptureGateResponse(scope, response)", "timeout.Token.ThrowIfCancellationRequested()", "CaptureGate.ValidateHeaders", "ReadAsStreamAsync", "ReadAsync", "memory.Length + count > CaptureGate.MaxBytes", "memory.Write", "length.Value != memory.Length", "ValidatePayload(payload)", "JsonDocument.Parse(payload)")
        self.assertIn("MaxBytes = 128 * 1024, MaxBodyBytes = 4096", MODEL)
        self.assertEqual(send.count("await http.SendAsync("), 1)
        for forbidden in ("FreshSnapshot", "ManagementRoute", "SendCoreAsync", "JsonContent.Create", "Idempotency-Key", "EnsureSuccessStatusCode", "ReadAsStringAsync"):
            self.assertNotIn(forbidden, send)

    def test_06_mime_utf8_identity_canonical_length_and_cleanup(self):
        headers = section(MODEL, "internal static long? ValidateHeaders", "internal static void ValidatePayload")
        for guard in ('"application/json"', '"utf-8"', '"identity"', "charsets.Length > 1", "CanonicalInteger(raw[0], MaxBytes)"):
            self.assertIn(guard, headers)
        self.assertIn("UTF8Encoding StrictUtf8 = new(false, true)", MODEL)
        self.assertIn("catch (DecoderFallbackException)", MODEL)
        send = section(API, "private async Task<CaptureGateDocument> BoundedCaptureGateSendAsync", "public async Task<CaptureGateDocument> LoadCaptureGateAsync")
        self.assertIn("Array.Clear(buffer)", send); self.assertIn("Array.Clear(payload)", send); self.assertIn("Array.Clear(owned.Array)", send)
        body = section(MODEL, "public static byte[] Serialize", "internal static long? ValidateHeaders")
        self.ordered(body, "JsonSerializer.SerializeToUtf8Bytes", "body.Length > MaxBodyBytes", "Array.Clear(body)")
        self.assertNotIn("DateTimeOffset", API)

    def test_07_wrong_opaque_baseline_rejected_before_new_nonce(self):
        save = section(API, "public async Task<CaptureGateDocument> SaveCaptureGateAsync", "// Separate GET boundary")
        self.ordered(save, "CheckLoadedCaptureGateLocked(CaptureGateScopeLocked(), loaded)", "CaptureGate.Serialize(loaded, paused, confirmed)", "BeginCaptureGateLocked(token)", ".Consumed = true", "BoundedCaptureGateSendAsync(scope, body, loaded, paused")
        baseline = section(API, "private CaptureGateBaseline CheckLoadedCaptureGateLocked", "private (CaptureGateScope Scope")
        for guard in ("!ReferenceEquals(baseline.Document, loaded)", "baseline.Consumed", "baseline.Scope.Credential", "baseline.Scope.Generation", "baseline.Scope.Bearer", "baseline.Scope.Tenant", "baseline.Scope.Sid", "Fresh(baseline.LoadedAt, 300)"):
            self.assertIn(guard, baseline)
        state = loaded(); previous = state.loaded; state.clear(); new = state.begin(); state.accept(new, policy()); state.finish(new)
        successor = state.loaded; state.confirmed = True
        for old in (None, previous, deepcopy(successor)):
            with self.assertRaises(ValueError): state.submit(old, True)
            self.assertIs(state.loaded, successor)
        self.assertEqual(state.posts, [])

    def test_08_one_shot_confirmation_noop_deadline_and_no_retries(self):
        for paused, now, confirmed in ((False, 1001, True), (True, 1300, True), (True, 1001, False)):
            state = loaded(); state.confirmed = confirmed
            with self.assertRaises(ValueError): state.submit(state.loaded, paused, now=now)
            self.assertEqual(state.posts, [])
        state = loaded(); state.confirmed = True; baseline = state.loaded; state.submit(baseline, True)
        self.assertTrue(baseline["consumed"]); self.assertFalse(state.confirmed)
        with self.assertRaises(ValueError): state.submit(baseline, True)
        self.assertEqual(len(state.posts), 1)
        save = section(API, "public async Task<CaptureGateDocument> SaveCaptureGateAsync", "// Separate GET boundary")
        self.assertEqual(save.count("await BoundedCaptureGateSendAsync"), 1)
        self.assertNotIn("LoadCaptureGateAsync(", save)
        self.assertNotIn("Snapshot", save)
        self.assertIn("loaded.Paused == paused", MODEL)

    def test_09_current401_precedes_resource_nonce_cancel_and_new_account_protected(self):
        response = section(API, "private void CheckCaptureGateResponse", "internal bool TakeCaptureGateClearance")
        self.ordered(response, "CheckCaptureGateCredentialLocked(scope)", "HttpStatusCode.Unauthorized", "ClearCredentialsLocked()", "CaptureGateClearance(error, scope", "CheckCaptureGateIdentityLocked(scope)", "CheckCaptureGateOperationLocked(scope)")
        credential = section(API, "private void CheckCaptureGateCredentialLocked", "private void CheckCaptureGateIdentityLocked")
        self.assertIn("credentialGeneration != scope.Credential || bearer != scope.Bearer", credential)
        for forbidden in ("SessionId", "captureGateNonce", "directoryReady", "IsCancellationRequested"):
            self.assertNotIn(forbidden, credential)
        catch = section(PANEL, "catch (CaptureGateAuthorityException error)", "catch (CaptureGateException error)")
        self.ordered(catch, "!MatchesCaptureGateClient(ticket)", "error.StatusCode == 401", "TakeCaptureGateClearance", "await InvalidateCaptionScope", "!MatchesCaptureGateResource(ticket)")
        state = loaded(); pending = state.begin(); state.select("tenant", "other"); self.assertTrue(state.denied(pending, 401))
        state = loaded(); pending = state.begin(); state.login(); current = state.account
        self.assertFalse(state.denied(pending, 401)); self.assertEqual(state.account, current)

    def test_10_full_resource403_404_410_before_own_cancel_and_producer_proof(self):
        response = section(API, "private void CheckCaptureGateResponse", "internal bool TakeCaptureGateClearance")
        self.ordered(response, "CheckCaptureGateIdentityLocked(scope)", "403 or 404 or 410", "ClearCaptureGateLocked()", "selectedAccess = null", "CaptureGateClearance(error, scope", "CheckCaptureGateOperationLocked(scope)")
        proof = section(API, "internal bool TakeCaptureGateClearance", "private async Task<CaptureGateDocument> BoundedCaptureGateSendAsync")
        self.assertIn("!ReferenceEquals(proof.Error, error)", proof)
        self.assertIn("proof.ResultGeneration != generation", proof)
        denial = section(PANEL, "// Producer may already have cleared", "catch (CaptureGateException error)")
        self.ordered(denial, "!MatchesCaptureGateResource(ticket)", "TakeCaptureGateClearance", "await InvalidateCaptionScope")
        for forbidden in ("CurrentCaptureGate(", "token.IsCancellationRequested", "client.CanRead", "client.SelectedAccess"):
            self.assertNotIn(forbidden, denial)
        for status in (403, 404, 410):
            state = loaded(); pending = state.begin(); state.clear(); self.assertTrue(state.denied(pending, status))
            state = loaded(); pending = state.begin(); state.select("other", "other"); self.assertFalse(state.denied(pending, status))

    def test_11_409_uncertainty_success_freeze_save_keep_readonly_baseline(self):
        self.assertIn("captureGateReloadRequired = true; captureGateConfirm.IsChecked = false", PANEL)
        self.assertIn("Save blocked until explicit Load", PANEL)
        self.assertIn('"Loaded baseline:\\r\\n"', PANEL)
        response = section(API, "private void CheckCaptureGateResponse", "internal bool TakeCaptureGateClearance")
        conflict = response[response.index("if (response.StatusCode == System.Net.HttpStatusCode.Conflict)"):]
        self.assertIn("CaptureGateStatus.Conflict", conflict)
        self.assertNotIn("ClearCredentials", conflict); self.assertNotIn("ClearCaptureGateLocked", conflict)
        state = CaptureGateReference(); state.load(); state.confirmed = True; state.version += 1
        with self.assertRaisesRegex(ValueError, "version_conflict"): state.submit(True)
        self.assertTrue(state.blocked); self.assertEqual(state.loaded["version"], 0); self.assertEqual(len(state.posts), 1)
        with self.assertRaises(ValueError): state.submit(True)

    def test_12_verified_receipt_checks_plus_one_exact_target_sid(self):
        saved = section(MODEL, "public static CaptureGateDocument ParseSaved", "public static byte[] Serialize")
        self.ordered(saved, "Parse(root, loaded.SessionId)", "saved.Version != loaded.Version + 1", "saved.Paused != paused")
        for changed in (dict(version=7), dict(version=9), dict(paused=True), dict(session_id="other")):
            state = loaded(paused=True, version=7); state.confirmed = True; base = state.loaded; pending = state.submit(base, False)
            with self.subTest(changed=changed), self.assertRaises(ValueError): state.saved(pending, base, False, dict(policy(False, 8), **changed))
        state = loaded(paused=True, version=7); state.confirmed = True; base = state.loaded; pending = state.submit(base, False)
        self.assertTrue(state.saved(pending, base, False, policy(False, 8)))

    def test_13_resume_never_grants_capture_until_fresh_real_get(self):
        save = section(API, "public async Task<CaptureGateDocument> SaveCaptureGateAsync", "// Separate GET boundary")
        self.assertIn("freshCaptureRequired = true; captureCacheRevision++", save)
        self.assertNotIn("selectedAccess = null", save)
        self.assertNotIn("Capture = true", save)
        self.assertIn("!freshCaptureRequired && SessionId != null", API)
        track = section(API, "public async Task<JsonElement> CreateTrackAsync", "public Task<JsonElement> RenewTrackAsync")
        self.ordered(track, "freshCaptureRequired ||", "!selectedAccess.CanCapture", "new PendingCreation")
        fresh = section(API, "private async Task<JsonElement> SnapshotValidatedAsync", "private static void ValidateTrackGrant")
        self.ordered(fresh, "captureRevision = captureCacheRevision", "await SendCoreAsync(HttpMethod.Get", "WorkspaceDirectory.ParseSelectedSession", "captureRevision != captureCacheRevision", "RememberCaptureGateSnapshotLocked(snapshot)")
        state = loaded(True, 7); state.confirmed = True; state.refresh_capture(True); base = state.loaded
        pending = state.submit(base, False); self.assertTrue(state.saved(pending, base, False, policy(False, 8)))
        self.assertFalse(state.capture_fresh); state.refresh_capture(False); self.assertFalse(state.capture_fresh)
        state.refresh_capture(True); self.assertTrue(state.capture_fresh)

    def test_14_ordinary_snapshot_never_rebases_loaded_gate_or_confirmation(self):
        remember = section(API, "private void RememberCaptureGateSnapshotLocked", "private void ResetCaptureGateSelectionLocked")
        observe = section(PANEL, "private void ObserveCaptureGateAuthority", "private bool MatchesCaptureGateClient")
        for forbidden in ("new CaptureGateBaseline", "loadedCaptureGate =", "captureGateAction.SelectedIndex =", "captureGateConfirm.IsChecked ="):
            self.assertNotIn(forbidden, remember + observe)
        self.assertIn("ObserveManagementAuthority(); ObserveCaptureGateAuthority();", UI)
        state = loaded(version=4); base = state.loaded; state.confirmed = True
        for _ in range(30): state.observe()
        self.assertIs(state.loaded, base); self.assertEqual(base["document"]["version"], 4); self.assertTrue(state.confirmed)
        for changed in (dict(read=False), dict(control=False), dict(expired=True)):
            changed_state = loaded(); changed_state.observe(**changed); self.assertIsNone(changed_state.loaded)

    def test_15_explicit_load_action_confirmation_save_cancel_only(self):
        add = section(PANEL, "private void AddCaptureGate", "private bool CaptureGateIdle")
        for control in ('"Load / Reload capture gate"', '"Save capture gate"', '"Cancel capture gate and clear"', "captureGateAction", "captureGateConfirm", "ContentTextBox(true)"):
            self.assertIn(control, PANEL)
        button = section(PANEL, "private Button CaptureGateButton", "private void UpdateCaptureGateControls")
        self.assertIn("MinHeight = 44", button); self.assertIn("AutomationProperties.SetName", add)
        self.assertIn("captureGateAction.SelectionChanged", add)
        self.assertIn("captureGateConfirm.IsChecked = false", add)
        for forbidden in ("WebBrowser", "Clipboard", "File.Write", "Preferences", "DispatcherTimer", "Loaded +=", "Task.Run"):
            self.assertNotIn(forbidden, PANEL)
        self.assertEqual(PANEL.count("await ticket.Client.LoadCaptureGateAsync(token)"), 1)
        for forbidden in ("LoadCaptureGateAsync", "SaveCaptureGateAsync"):
            self.assertNotIn(forbidden, UI)
        self.assertNotIn("await", add)

    def test_16_busy_interlock_both_directions_and_logout_stop_cancel_escape(self):
        idle = section(PANEL, "private bool CaptureGateIdle", "private bool CaptureGateScoped")
        for blocker in ("!busy", "!TracksBusy()", "!snapshotPending", "contentBusyOwner == null", "managementBusyOwner == null", "loginBusyOwner == null", "exportCancellation == null"):
            self.assertIn(blocker, idle)
        self.assertIn("busyTicket = owner; busy = true", PANEL)  # existing LoginIdle/account buttons use this shared busy owner.
        action = section(UI, "private Button ActionButton", "private Task RefreshDevices")
        self.assertIn('label != "Logout" && captureGateBusyOwner != null', action)
        self.assertIn("if (!stop", action)
        for first, last in (("private Button ContentButton", "private void CancelContentRequest"), ("private async Task RunContent", "private Task LoadContentHistory"), ("private async Task ExportTranscript()", "private async Task Start("), ("private async Task Start(", "private Task Stop(")):
            self.assertIn("captureGateBusyOwner != null", section(UI, first, last))
        for first, last in (("private Button ManagementButton", "private object? LoadedManagement"), ("private async Task RunManagement", "private Task LoadManagementCard")):
            self.assertIn("captureGateBusyOwner != null", section(MANAGEMENT, first, last))
        self.assertIn("(!escape && !CaptureGateIdle())", PANEL)

    def test_17_scope_start_stop_background_clear_before_await(self):
        for first, last in (("private void ClearCaptionState", "private void DropLiveCaptions"), ("private void ClearDirectoryUi", "private DirectoryTicket DirectoryScope"), ("private async Task Start(", "private Task Stop("), ("private Task Stop(", "private static async Task ClearStop"), ("private Task StopAll()", "        return Task.WhenAll")):
            part = section(UI, first, last); self.assertIn("CancelCaptureGate()", part)
            if "await " in part: self.assertLess(part.index("CancelCaptureGate()"), part.index("await "))
        self.assertIn("Deactivated += (_, _) => { ResetCaptionChangeFeed(); snapshotSerial++; CancelCaptureGate(); }", UI)
        self.assertIn("origin.TextChanged += (_, _) => { ResetCaptionChangeFeed(); snapshotSerial++; CancelCaptureGate(); }", UI)
        self.assertIn("configured == api.Origin", PANEL)
        for marker in ("public void ClearSessionSelection", "private void ResetDirectoryLocked", "private void ClearCredentialsLocked"):
            part = API[API.index(marker):API.index(marker)+650]
            self.assertIn("ResetCaptureGateSelectionLocked()", part)
        state = loaded(); state.confirmed = True; state.clear(); self.assertIsNone(state.loaded); self.assertFalse(state.confirmed)

    def test_18_old_results_and_finally_cannot_repopulate_or_unlock_successor(self):
        self.assertIn("if (captureGateBusyOwner == owner)", PANEL)
        self.assertIn("if (ReferenceEquals(captureGateCancellation, cancellation))", PANEL)
        self.assertIn("if (ReferenceEquals(captureGateCancellation, cancellation))", API)
        current = section(PANEL, "private bool CurrentCaptureGate", "private async Task RunCaptureGate")
        for guard in ("MatchesCaptureGateResource(ticket)", "!token.IsCancellationRequested", "captureGateBusyOwner == owner", "captureGateSerial == ticket.Serial", "CredentialGeneration == ticket.Credential", "ScopeGeneration == ticket.Resource"):
            self.assertIn(guard, current)
        state = loaded(); state.confirmed = True; base = state.loaded; old = state.submit(base, True)
        state.clear(); new = state.begin()
        self.assertFalse(state.saved(old, base, True, policy(True, 1))); state.finish(old)
        self.assertEqual(state.busy, new); self.assertIsNone(state.loaded)

    def test_19_stop_first_completed_all_ended_and_no_source_side_effects(self):
        for changed in (dict(idle=False), dict(all_ended=False), dict(completed=True)):
            state = loaded(); state.confirmed = True
            with self.subTest(changed=changed), self.assertRaises(ValueError): state.submit(state.loaded, True, **changed)
            self.assertEqual(state.posts, [])
        self.assertIn('!access!.Metadata.Completed && access.Metadata.State == "idle" && allEnded', MODEL)
        self.assertIn('state.GetString() != "ended"', MODEL)
        read = section(MODEL, "public static bool CanRead", "public static bool CanWrite")
        self.assertNotIn("Completed", read)
        for forbidden in ("WasapiSource", "AudioStream", "ConnectAsync", "RefreshDevices", "CreateTrackAsync", "source.Start", "provider.health", "capabilities.ready"):
            self.assertNotIn(forbidden, MODEL + PANEL + section(API, "// Dedicated capture gate:", "// Separate GET boundary"))
        source = CaptureGateReference(); source.load(); source.confirmed = True; source.submit(True)
        source.load(); source.confirmed = True; source.submit(False); self.assertEqual(source.started, 0)
        snap = dict(capture_paused=True, state="idle", completed=False, expires_at=2000, permissions=dict(read=True, capture=True))
        self.assertTrue(capture_paused(snap)); self.assertFalse(can_capture(snap))

    def test_20_controller_role_help_is_read_control_only_no_elevation(self):
        self.assertIn("controller grants read + control only.", MANAGEMENT)


if __name__ == "__main__":
    unittest.main()
