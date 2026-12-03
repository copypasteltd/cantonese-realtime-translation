"""Windows management source + independent requirements mocks: NOT C# or WPF execution.
Only local Python standard-library source reads and synthetic fixtures are used.
No compiler, SDK, native app, service, sockets, capture, model or installation.
"""
from copy import deepcopy
from pathlib import Path
import re
import unittest
from session_management_reference import (
    MAX_SAFE, SessionManagementReference, glossary_patch, retention_patch,
    role_patch, roles, terms,
)

ROOT = Path(__file__).resolve().parents[2]
API = (ROOT / 'apps/windows/Native/ApiClient.cs').read_text(encoding='utf-8')
MODEL = (ROOT / 'apps/windows/Native/SessionManagement.cs').read_text(encoding='utf-8')
UI = (ROOT / 'apps/windows/MainWindow.cs').read_text(encoding='utf-8')
PANEL = (ROOT / 'apps/windows/SessionManagementPanel.cs').read_text(encoding='utf-8')


def section(source, first, last):
    start = source.index(first)
    return source[start:source.index(last, start + len(first))]


def role_document(flag=0, version=1):
    return {'roles': [{'user_id': 'usr_a', 'role': 'viewer', 'revoked': flag, 'version': version}]}


class WindowsManagementSourceTests(unittest.TestCase):
    def ordered(self, source, *parts):
        at = 0
        for part in parts:
            found = source.find(part, at)
            self.assertNotEqual(found, -1, part)
            at = found + len(part)

    def test_01_dedicated_fixed_transport_preserves_generic_creation_contract(self):
        send = section(API, 'private async Task<JsonElement> BoundedManagementSendAsync', 'private async Task FreshManagementAuthorityAsync')
        for suffix in ('"/roles"', '"/glossary"', '"/retention"'):
            self.assertIn(suffix, send)
        self.assertEqual(send.count('await http.SendAsync('), 1)
        self.assertNotIn('JsonContent', send)
        self.assertNotIn('SendCoreAsync', send)
        self.assertNotIn('Idempotency', send)
        self.assertIn("path.Contains('?')", section(API, 'private static HttpRequestMessage CreateRequest', '// No automatic retries'))
        self.assertEqual(section(API, 'private async Task<JsonElement> SendCoreAsync', 'private void CheckNotDisposed').count('await http.SendAsync(request)'), 1)
        self.assertNotIn('DateTimeOffset', API)

    def test_02_streaming_one_mib_including_authority_and_body_before_any_http(self):
        self.assertIn('MaxBytes = 1024 * 1024, MaxBodyBytes = 65536', MODEL)
        send = section(API, 'private async Task<JsonElement> BoundedManagementSendAsync', 'private async Task FreshManagementAuthorityAsync')
        self.ordered(send, 'SessionManagement.MaxBodyBytes', 'CancelAfter(TimeSpan.FromSeconds(15))', 'ResponseHeadersRead', 'CheckManagementResponse(scope, response)',
                     'timeout.Token.ThrowIfCancellationRequested()', 'ValidateHeaders', 'ReadAsStreamAsync', 'ReadAsync', 'memory.Length + count > SessionManagement.MaxBytes', 'memory.Write', 'length.Value != memory.Length', 'ValidatePayload', 'JsonDocument.Parse(payload)')
        self.assertIn('ManagementRoute.Authority, null, token', API)
        for entry in ('SaveSessionRoleAsync', 'SaveSessionGlossaryAsync', 'SaveSessionRetentionAsync'):
            body = API[API.index('public Task<', API.index(entry) - 40):]
            self.ordered(body, 'SessionManagement.SerializeBody', 'return SaveManagementAsync')
        self.assertIn('TranscriptExport.Wipe(body)', API)

    def test_03_json_mime_utf8_identity_encoding_and_canonical_length(self):
        headers = section(MODEL, 'internal static long? ValidateHeaders', 'internal static byte[] SerializeBody')
        for value in ('"application/json"', 'types.Length != 1', 'charsets.Length > 1', '"utf-8"', '"Content-Encoding"', '"identity"', 'values.Length != 1', 'CanonicalInteger(raw[0], MaxBytes)'):
            self.assertIn(value, headers)
        self.assertIn('UTF8Encoding StrictUtf8 = new(false, true)', MODEL)
        self.assertIn('StrictUtf8.GetCharCount(bytes)', MODEL)
        self.assertIn('DecoderFallbackException', MODEL)
        canonical = section(MODEL, 'private static long CanonicalInteger', 'public static void Expected')
        for fragment in ("text.Length > 1 && text[0] == '0'", "c is >= '0' and <= '9'", 'NumberStyles.None'):
            self.assertIn(fragment, canonical)

    def test_04_header401_before_nonce_body_cancel_resource_denial_independent(self):
        response = section(API, 'private void CheckManagementResponse', 'private enum ManagementRoute')
        self.ordered(response, 'CheckGeneration(scope.IdentityGeneration)', 'bearer != scope.Bearer', 'HttpStatusCode.Unauthorized', 'ClearCredentialsLocked()',
                     'throw new ApiHttpException(401', 'CheckManagementIdentityLocked(scope)', '403 or 404 or 410', 'DenyManagementLocked', 'CheckManagementScopeLocked(scope)', 'HttpStatusCode.Conflict')
        catch = section(PANEL, 'catch (ApiHttpException error)', 'catch (SessionManagementException error)')
        self.ordered(catch, '!MatchesManagementIdentity(ticket)', 'error.StatusCode == 401', 'error.ClearedGeneration == client.ScopeGeneration',
                     'await InvalidateCaptionScope', 'catch (SessionManagementResourceException error)', '!MatchesManagementResource(ticket)', 'error.Tenant != ticket.Tenant', 'await InvalidateCaptionScope')
        denial = catch[catch.index('catch (SessionManagementResourceException error)'):]
        for blocked in ('CurrentManagement(', 'token.IsCancellationRequested', 'client.DirectoryReady', 'client.ScopeGeneration'):
            self.assertNotIn(blocked, denial)

    def test_05_typed_roles_route_flags_unique_pairs_and_loaded_version(self):
        for value in ('saved ? Boolean(row, "revoked") : Integer(row, "revoked", 0, 1) == 1', 'Integer(row, "version", 1, MaxInteger)',
                      'keys.Add((parsed.UserId, parsed.Role))', 'RequiredArray(root, "roles", MaxRoles)', 'saved.Version != expected + 1',
                      'saved.UserId != user', 'saved.Role != role', 'saved.Revoked != revoked', 'ReferenceEquals(existing, selected)', 'selected?.Version ?? 0'):
            self.assertIn(value, MODEL)
        self.assertIn('if (!confirmed)', API)
        self.assertIn('managementConfirmRole.IsChecked != true', PANEL)
        self.assertIn('SessionManagement.RoleExpected(loaded, selected, user, role)', PANEL)
        self.assertIn('Owner is implicit', PANEL)
        self.assertIn('collector adds capture', PANEL)

    def test_06_glossary_null_empty_scalar_limits_spelling_and_honest_casefold(self):
        for value in ('value.ValueKind == JsonValueKind.Null ? null : ReadTerms(value)', 'overridden != (entries != null)',
                      'MaxTerms = 50, MaxTermScalars = 80, MaxTotalScalars = 4000', 'Rune.TryGetRuneAt', 'rune.Utf16SequenceLength',
                      'UnicodeCategory.Control', 'UnicodeCategory.Format', 'UnicodeCategory.Surrogate', 'UnicodeCategory.LineSeparator', 'UnicodeCategory.ParagraphSeparator',
                      'Normalize(NormalizationForm.FormKC)', 'result.Add(term)', 'NOT Python Unicode casefold certification', 'normalized.All(c => c <= 127)',
                      'appliesTo != "future_segments"', 'hash != effectiveHash', 'entries!.SequenceEqual(effectiveEntries)', 'CanonicalInteger(parts[1][7..], MaxInteger) != version'):
            self.assertIn(value, MODEL)
        self.assertIn('allow_active = false', API)
        self.assertIn('mode == "Inherit" ? null : SessionManagement.ParseGlossaryText', PANEL)
        self.assertIn('empty editor sends []', PANEL)
        self.assertIn('hash syntax only, no authenticity verification', PANEL)

    def test_07_retention_metadata_get_without_content_snapshot_loaded_policy_cas(self):
        load = section(API, 'private async Task<T> LoadManagementAsync', 'private async Task<T> SaveManagementAsync')
        self.assertIn('if (card != ManagementCard.Retention) await FreshManagementAuthorityAsync', load)
        self.assertIn('wire => SessionManagement.ParseRetention(wire, sid)', load)
        self.assertEqual(load.count('if (card != ManagementCard.Retention) await FreshManagementAuthorityAsync'), 2)
        self.ordered(load, 'FreshManagementAuthorityAsync', 'BoundedManagementSendAsync(scope, route', 'FreshManagementAuthorityAsync', 'managementBaselines[card]')
        retention = section(API, 'public Task<SessionRetention> SaveSessionRetentionAsync', 'private static bool IsIdentifier')
        self.assertIn('expected_version = loaded.Version', retention)
        self.assertNotIn('selectedAccess.Metadata.Version', retention)
        parse = section(MODEL, 'public static SessionRetention ParseRetention', 'public static int ParseRetentionDays')
        for text in ('Identifier(root, "session_id") != sid', 'double.IsFinite(number)', 'Boolean(root, "original_audio_stored")', '"local_sqlite_content"', 'names.SetEquals(NeedsContract)', 'saved.Version != expected + 1'):
            self.assertIn(text, parse)
        self.assertNotIn('"state"', parse)
        save = section(PANEL, 'private Task SaveManagementRetention()', 'private void ShowRetentionReceipt')
        self.ordered(save, 'SaveSessionRetentionAsync', 'ShowRetentionReceipt(saved)', 'SessionManagement.IsExpired(saved)', 'ClearExpiredManagementContent()')
        self.assertIn('if (SessionManagement.IsExpired(policy)) ClearExpiredManagementContent()', PANEL)
        self.assertIn('CancelContent(); CancelExport(); captions.Clear(); transcript.Clear()', PANEL)
        self.assertNotIn('GetSession', save)

    def test_08_fresh_owner_read_idle_ended_and_completed_glossary_guard(self):
        authority = section(MODEL, 'internal static SelectedSessionAccess ParseAuthority', 'internal static long? ValidateHeaders')
        for item in ('Identifier(root, "id") != sid', 'Identifier(root, "tenant_id") != tenant', 'Boolean(permissions, "read")', 'Boolean(permissions, "owner")',
                     'Property(root, "expires_at")', 'if (!CanRead(access))', 'if (!CanWrite(access, card))', 'Property(root, "tracks")', 'String(track, "state") != "ended"'):
            self.assertIn(item, authority)
        self.assertIn('card != ManagementCard.Glossary || !access.Metadata.Completed', MODEL)
        save = section(API, 'private async Task<T> SaveManagementAsync', 'public Task<SessionRoleRow> SaveSessionRoleAsync')
        self.ordered(save, 'CheckLoadedManagementLocked', 'BeginManagement(token)', 'FreshManagementAuthorityAsync(scope, true', '.Consumed = true', 'BoundedManagementSendAsync', 'FreshManagementAuthorityAsync(scope, false', 'RequireManagementRightsLocked(scope, false')
        self.assertEqual(save.count('BoundedManagementSendAsync'), 1)
        self.assertIn('if (saved is not SessionRetention retention || !SessionManagement.IsExpired(retention))', save)
        self.assertEqual(save.count('await FreshManagementAuthorityAsync'), 2)
        self.assertNotIn('while', save)

    def test_09_draft_freeze_poll_stability_identity_stop_background_busy_owner(self):
        for value in ('ReferenceEquals(baseline.Document, loaded)', 'baseline.Scope.IdentityGeneration != scope.IdentityGeneration', 'baseline.Scope.Bearer != scope.Bearer',
                      'baseline.Scope.Tenant != scope.Tenant', 'baseline.Scope.Sid != scope.Sid', 'TimeSpan.FromSeconds(300)', 'if (baseline.Consumed'):
            if value == 'if (baseline.Consumed':
                self.assertIn('baseline.Consumed ||', API)
            else:
                self.assertIn(value, API)
        self.assertIn('if (save) BlockManagementSave(card)', PANEL)
        self.assertIn('ReferenceEquals(managementBusyOwner, owner)', PANEL)
        observe = section(PANEL, 'private void ObserveManagementAuthority', 'private void UpdateManagementControls')
        self.assertNotIn('managementTerms.Text =', observe)
        self.assertNotIn('managementDays.Text =', observe)
        self.assertIn('Deactivated += (_, _) => CancelManagement()', UI)
        for first, last in (('private void ClearCaptionState', 'private void DropLiveCaptions'), ('private async Task Start(', 'private Task Stop('), ('private Task Stop(', 'private static async Task ClearStop'), ('private Task StopAll()', '\n}')):
            self.assertIn('CancelManagement()', section(UI, first, last))
        for text in ('contentBusyOwner != null', 'exportCancellation != null', 'TracksBusy()', 'managementBusyOwner != null'):
            self.assertIn(text, PANEL)

    def test_10_plain_wpf_cards_no_sensitive_storage_or_expanded_scope(self):
        for label in ('"Session roles"', '"Session glossary"', '"Retention metadata"', '"Load " + card', '"Reload " + card', '"Save session role"', '"Save session glossary"', '"Save retention days"'):
            self.assertIn(label, PANEL)
        self.assertIn('AutomationProperties.SetName', PANEL)
        self.assertIn('ContentTextBox(true)', PANEL)
        for forbidden in ('File.Write', 'Clipboard.', 'GetRawText()', 'ReadAsByteArrayAsync', 'Console.Write', 'Debug.Write', 'Trace.Write', 'HttpMethod.Delete', '/members', '/v1/glossary'):
            self.assertNotIn(forbidden, MODEL + PANEL + section(API, '// Management owns its nonce', 'private static bool IsIdentifier'))
        for prefix in ('Web' + 'View', 'Web' + 'Browser'):
            self.assertNotIn(prefix, UI + MODEL + PANEL + API)
        declarations = section(MODEL, 'public sealed record SessionRoleRow', '// Owned typed values')
        self.assertNotIn('JsonElement', declarations)
        self.assertNotIn('Bearer', declarations)


class WindowsManagementRequirementMockTests(unittest.TestCase):
    def ready(self, card='roles', document=None):
        state = SessionManagementReference(); state.select('ten_a', 'ses_a'); ticket = state.begin(card)
        state.loaded(ticket, document if document is not None else role_document())
        return state, ticket

    def test_11_get_integer_vs_saved_bool_roles_are_normalized_not_coerced(self):
        self.assertIs(roles(role_document(0))['roles'][0]['revoked'], False)
        self.assertIs(roles(role_document(1))['roles'][0]['revoked'], True)
        for bad in (False, True, '0', '1', 1.0, -1, 2, None):
            with self.subTest(bad=bad), self.assertRaises(ValueError): roles(role_document(bad))
        saved = {'role': dict(user_id='usr_a', role='collector', revoked=True, version=2)}
        self.assertIs(roles(saved, saved=True)['roles'][0]['revoked'], True)
        for bad in (0, 1, 'true', None):
            with self.subTest(bad=bad), self.assertRaises(ValueError): roles({'role': dict(saved['role'], revoked=bad)}, saved=True)

    def test_12_role_limit_unique_pair_safe_ids_and_versions(self):
        self.assertEqual(len(roles({'roles': [dict(user_id='usr_'+str(i), role='viewer', revoked=0, version=1) for i in range(200)]})['roles']), 200)
        duplicate = role_document(); duplicate['roles'] *= 2
        for value in (duplicate, {'roles': role_document()['roles'] * 201}):
            with self.assertRaises(ValueError): roles(value)
        for user in ('', 'a/b', 'a?x', '用戶', 'u'*129):
            bad = role_document(); bad['roles'][0]['user_id'] = user
            with self.subTest(user=user), self.assertRaises(ValueError): roles(bad)
        for version in (0, True, 1.0, MAX_SAFE+1):
            with self.subTest(version=version), self.assertRaises(ValueError): roles(role_document(version=version))

    def test_13_role_explicit_confirmation_loaded_version_and_new_zero(self):
        document = roles(role_document(version=7))
        self.assertEqual(role_patch(document, 'usr_a', 'viewer', True, True)['expected_version'], 7)
        self.assertEqual(role_patch(document, 'usr_new', 'collector', False, True)['expected_version'], 0)
        for args in (('usr_a', 'viewer', False, False), ('usr_a', 'owner', False, True), ('usr_a', 'viewer', 0, True)):
            with self.subTest(args=args), self.assertRaises(ValueError): role_patch(document, *args)
        document['roles'][0]['version'] = MAX_SAFE
        with self.assertRaises(ValueError): role_patch(document, 'usr_a', 'viewer', True, True)

    def test_14_inherit_and_empty_override_distinct_original_unicode_spelling(self):
        self.assertIsNone(glossary_patch({'version': 4}, None)['entries'])
        empty = glossary_patch({'version': 4}, [])
        self.assertEqual(empty, dict(expected_version=4, entries=[], allow_active=False))
        spelling = [dict(source='ＡＢＣ', target='粵語𠮷')]
        self.assertEqual(terms(spelling), spelling)
        self.assertEqual(terms([dict(source='𠮷'*80, target='字')])[0]['source'], '𠮷'*80)
        with self.assertRaises(ValueError): terms([dict(source='𠮷'*81, target='字')])

    def test_15_term_count_total_control_categories_and_unicode_server_collision(self):
        self.assertEqual(len(terms([dict(source=str(i), target='字') for i in range(50)])), 50)
        with self.assertRaises(ValueError): terms([dict(source=str(i), target='字') for i in range(51)])
        exact = [dict(source=str(i).ljust(40, 'a'), target='字'*40) for i in range(50)]
        self.assertEqual(sum(len(row['source'])+len(row['target']) for row in terms(exact)), 4000)
        exact[0]['target'] += '字'
        with self.assertRaises(ValueError): terms(exact)
        for bad in ('', '   ', 'a\u0000', 'a\u200d', 'a\ud800', 'a\u2028', 'a\u2029'):
            with self.subTest(bad=repr(bad)), self.assertRaises(ValueError): terms([dict(source=bad, target='字')])
        for left, right in (('ABC', 'ａｂｃ'), ('Straße', 'STRASSE'), ('σ', 'ς')):
            with self.subTest(pair=(left,right)), self.assertRaises(ValueError): terms([dict(source=left, target='x'), dict(source=right, target='y')])
        self.assertIn('server is the final authority', PANEL)

    def test_16_retention_loaded_policy_version_integer_range_and_expired_read_scope(self):
        document = dict(version=17, expired=False, accessible=True)
        for days in (0, 1, 365):
            self.assertEqual(retention_patch(document, days), {'retention_days': days, 'expected_version': 17})
        for bad in (True, 1.0, -1, 366, '1'):
            with self.subTest(bad=bad), self.assertRaises(ValueError): retention_patch(document, bad)
        for changed in (dict(expired=True), dict(accessible=False), dict(version=MAX_SAFE)):
            with self.subTest(changed=changed), self.assertRaises(ValueError): retention_patch(dict(document, **changed), 1)
        expired = dict(session_id='ses_a', version=18, expired=True, accessible=False)
        state, ticket = self.ready('retention', expired)
        self.assertEqual(state.document, expired)  # owner metadata Load itself does not need content authority
        with self.assertRaises(ValueError): state.submit({'retention_days':1}, allowed=False)
        self.assertEqual(state.posts, [])

    def test_17_conflict_and_uncertain_outcome_keep_copyable_draft_until_reload(self):
        state, ticket = self.ready('glossary', dict(version=4, entries=[]))
        state.draft = dict(version=4, entries=[dict(source='草稿',target='draft')])
        before = deepcopy(state.draft); payload = glossary_patch(state.document, state.draft['entries'])
        state.submit(payload); self.assertTrue(state.rejected(ticket,409))
        self.assertEqual(state.draft,before)
        with self.assertRaises(ValueError): state.submit(payload)
        reload_ticket = state.begin('glossary'); state.loaded(reload_ticket, dict(version=5, entries=[]))
        self.assertFalse(state.needs_reload)
        state.submit(glossary_patch(state.document, []))  # no reply: still uncertain and blocked
        with self.assertRaises(ValueError): state.submit(glossary_patch(state.document, []))
        self.assertEqual(len(state.posts),2)

    def test_18_cancelled_nonce_current401_resource403_but_old_identity_ignored(self):
        for status in (401,403,404,410):
            state, old = self.ready(); state.clear(); state.begin('roles')
            self.assertTrue(state.rejected(old,status)); self.assertIsNone(state.document)
            if status==401:self.assertIsNone(state.session)
        state, old = self.ready(); state.select('ten_b','ses_b'); current=state.begin('retention'); state.loaded(current,dict(version=8))
        self.assertFalse(state.rejected(old,401)); self.assertFalse(state.rejected(old,403))
        self.assertEqual(state.session,'ses_b'); self.assertEqual(state.document,dict(version=8))

    def test_19_stable_poll_preserves_draft_busy_owner_and_late_response(self):
        state, old = self.ready(); state.draft={'user':'copyable'}; state.metadata()
        self.assertEqual(state.draft,{'user':'copyable'})
        current=state.begin('retention'); state.release(old)
        self.assertEqual(state.busy,current)
        self.assertFalse(state.loaded(old,role_document(version=9)))
        self.assertTrue(state.loaded(current,dict(version=7)))
        state.clear(); self.assertIsNone(state.draft); self.assertIsNone(state.document)

    def test_20_mutation_idle_owner_gate_no_post_and_cross_card_load_separation(self):
        for allowed,idle in ((False,True),(True,False),(False,False)):
            state,_=self.ready()
            with self.subTest(allowed=allowed,idle=idle), self.assertRaises(ValueError): state.submit({},allowed=allowed,idle=idle)
            self.assertEqual(state.posts,[])
        state,roles_ticket=self.ready(); glossary_ticket=state.begin('glossary')
        self.assertFalse(state.loaded(roles_ticket,role_document()))
        self.assertTrue(state.loaded(glossary_ticket,dict(version=0,entries=None)))
        state.select('ten_a','ses_b')
        self.assertIsNone(state.document); self.assertIsNone(state.draft); self.assertIsNone(state.busy)


if __name__ == '__main__':
    unittest.main(verbosity=2)
