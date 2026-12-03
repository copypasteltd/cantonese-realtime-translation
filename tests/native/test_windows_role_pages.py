"""Twenty Windows role-page source/independent finite checks, NOT C# or WPF execution.
Only local text reads and parent-owned Python protocol/capability fixtures; no native
compiler/SDK/App, listener, network, audio, provider, model, install or container.
"""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests/boundaries'))
from native_role_page_reference import MAX, META, NativeRolePages, cursor, read_page

API = (ROOT / 'apps/windows/Native/ApiClient.cs').read_text(encoding='utf-8')
MODEL = (ROOT / 'apps/windows/Native/SessionManagement.cs').read_text(encoding='utf-8')
PAGE = (ROOT / 'apps/windows/Native/RolePages.cs').read_text(encoding='utf-8')
PANEL = (ROOT / 'apps/windows/SessionManagementPanel.cs').read_text(encoding='utf-8')
WINDOW = (ROOT / 'apps/windows/MainWindow.cs').read_text(encoding='utf-8')
PIN = 'b' * 64


def section(text, first, last):
    start = text.index(first)
    return text[start:text.index(last, start + len(first))]


def document(count=20, after='0', previous=None, more=True, first=1):
    anchors = [str(first + i * 3) for i in range(count)]
    return {'roles': [dict(user_id='user_' + str(first + i), role='viewer', revoked=i % 2, version=i + 1)
                      for i in range(count)],
            'directory_page': dict(kind='roles', tenant_id='team', session_id='session', version=PIN,
                                   page_size=20, after=after, next=anchors[-1] if count == 20 and more else None,
                                   previous=previous, row_cursors=anchors)}


class WindowsRolePageSourceTests(unittest.TestCase):
    def ordered(self, text, *fragments):
        offset = 0
        for part in fragments:
            index = text.find(part, offset)
            self.assertNotEqual(index, -1, part)
            offset = index + len(part)

    def test_01_immutable_page_optional_constructor_and_legacy_200_helper(self):
        self.assertIn('public const int PageSize = 20', PAGE)
        for field in ('TenantId', 'SessionId', 'Version', 'After', 'Next', 'Previous', 'RowCursors'):
            self.assertIn(field + ' { get; }', PAGE)
        self.assertIn('Array.AsReadOnly(cursors.ToArray())', PAGE)
        self.assertIn('RolePages? page = null', MODEL)
        self.assertIn('MaxRoles = 200', MODEL)
        self.assertIn('RequiredArray(root, "roles", MaxRoles)', MODEL)
        entry = section(API, 'public Task<SessionRoles> GetSessionRolesAsync', 'public Task<SessionGlossary> GetSessionGlossaryAsync')
        self.assertIn('LoadSessionRolePageAsync(null, null, token)', entry)
        self.assertNotIn('SessionManagement.ParseRoles,', entry)

    def test_02_exact_metadata_scope_pin_and_canonical_ascii_safe_cursors(self):
        for key in META:
            self.assertIn('"' + key + '"', PAGE)
        for fragment in ('names.SetEquals', '!names.Add(property.Name)', 'actualSize != PageSize', 'Text(value, "kind") != "roles"',
                         'Text(value, "tenant_id") != tenant', 'Text(value, "session_id") != sid', 'Text(value, "after") != after',
                         'version != pin', 'NullableCursor(value, "next")', 'NullableCursor(value, "previous")',
                         'NumberStyles.None', 'SessionManagement.MaxInteger', "value[0] == '0'", "c is >= '0' and <= '9'",
                         'cursor <= last', 'rowCursors.GetArrayLength() != rowCount', 'Cursor(previous) >= Cursor(after)', 'next != cursors[^1]'):
            self.assertIn(fragment, PAGE)
        self.assertNotIn('double', PAGE)
        self.assertNotIn('GetRawText', PAGE)

    def test_03_full_rows_before_publication_with_current_pair_identity(self):
        parse = section(MODEL, 'public static SessionRoles ParseRolePage', 'private static SessionRoleRow ParseRole')
        self.ordered(parse, 'RequiredArray(root, "roles", RolePages.PageSize)', 'foreach', 'ParseRole(row, saved: false)',
                     'keys.Add((parsed.UserId, parsed.Role))', 'RolePages.Parse', 'return new SessionRoles(result, page)')
        for fragment in ('Integer(row, "revoked", 0, 1)', 'Integer(row, "version", 1, MaxInteger)', 'ReferenceEquals(existing, selected)', 'selected?.Version ?? 0'):
            self.assertIn(fragment, MODEL)
        self.assertNotIn('JsonElement', section(MODEL, 'public sealed record SessionRoleRow', 'public sealed record GlossaryTerm'))

    def test_04_fixed_dedicated_role_get_query_not_generic_or_post_query(self):
        send = section(API, 'private async Task<JsonElement> BoundedManagementSendAsync', 'private async Task FreshManagementAuthorityAsync')
        self.assertIn('RolePage,', API)
        self.assertIn('RolePageQuery? rolePage = null', send)
        self.assertIn('route == ManagementRoute.RolePage ? body != null || rolePage == null : rolePage != null', send)
        self.assertIn('ManagementRoute.Roles or ManagementRoute.RolePage => "/roles"', send)
        self.assertIn('new HttpRequestMessage(body == null ? HttpMethod.Get : HttpMethod.Post', send)
        self.assertIn('private RolePageQuery(string after, string? version)', PAGE)
        self.assertIn('new(page.Edge(direction), page.Version)', PAGE)
        self.assertIn('?page_size=20&after=', PAGE)
        self.assertIn('&directory_version=', PAGE)
        generic = section(API, 'private static HttpRequestMessage CreateRequest', '// No automatic retries')
        self.assertIn("path.Contains('?')", generic)
        self.assertNotIn('rolePage', generic)
        self.assertEqual(send.count('await http.SendAsync('), 1)

    def test_05_prevalidate_exact_baseline_and_edge_before_nonce_cancel_http(self):
        load = section(API, 'private async Task<SessionRoles> LoadSessionRolePageAsync', 'public Task<SessionGlossary> GetSessionGlossaryAsync')
        self.ordered(load, 'token.ThrowIfCancellationRequested()', 'CheckLoadedManagementLocked(current, ManagementCard.Roles, loaded)',
                     'page.TenantId != tenant', 'RolePageQuery.Continue(page, direction.Value)', 'RolePages.CheckRequest',
                     'BeginManagement(token)', 'previous.Consumed = true', 'FreshManagementAuthorityAsync', 'BoundedManagementSendAsync')
        self.assertIn('baseline.Consumed || !ReferenceEquals(baseline.Document, loaded)', API)
        self.assertIn('RolePageDirection.Previous => Previous', PAGE)
        self.assertIn('RolePageDirection.Next => Next', PAGE)
        self.assertIn('?? throw new SessionManagementException(ManagementStatus.ReloadRequired)', PAGE)
        preflight = load[:load.index('operation = BeginManagement(token)')]
        self.assertNotIn('CancelManagementOperationLocked()', preflight)
        self.assertNotIn('managementBaselines.Remove', preflight)

    def test_06_fresh_authority_both_sides_and_scoped_successor_safe_failure(self):
        load = section(API, 'private async Task<SessionRoles> LoadSessionRolePageAsync', 'public Task<SessionGlossary> GetSessionGlossaryAsync')
        self.ordered(load, 'await FreshManagementAuthorityAsync', 'await BoundedManagementSendAsync', 'SessionManagement.ParseRolePage',
                     'await FreshManagementAuthorityAsync', 'ReferenceEquals(owned, previous)', 'new ManagementBaseline(scope, next, loadedAt, expiresAt)')
        self.assertEqual(load.count('await FreshManagementAuthorityAsync'), 2)
        catch = load[load.index('        catch'): ]
        for guard in ('generation == scope.IdentityGeneration', 'bearer == scope.Bearer', 'SessionId == scope.Sid',
                      'workspaces.ActiveTenantId == scope.Tenant', 'managementNonce == scope.Nonce', 'ReferenceEquals(owned, previous)'):
            self.assertIn(guard, catch)
        self.assertNotIn('await ', catch)
        self.assertNotIn('managementBaselines.Clear', catch)
        self.assertIn('FinishManagement(cancellation)', catch)

    def test_07_original_monotonic_lifetime_and_known_content_expiry_not_new_auth_ttl(self):
        self.assertIn('loadedAt ?? Stopwatch.GetTimestamp()', API)
        self.assertIn('previous?.LoadedAt ?? Stopwatch.GetTimestamp()', API)
        self.assertIn('RolePageContentExpiry(previous?.ContentExpiresAt, selectedAccess?.ExpiresAt)', API)
        self.assertIn('Math.Min(carried.Value, current.Value)', API)
        self.assertIn('Stopwatch.GetElapsedTime(loadedAt) >= TimeSpan.FromSeconds(300)', API)
        self.assertIn('SessionManagement.NowSeconds >= expiresAt.Value', API)
        self.assertIn('public bool IsSessionRolePageUsable(SessionRoles loaded)', API)
        flip = section(PANEL, 'private Task FlipManagementRoles', 'private void ShowManagementRolePage')
        self.assertNotIn('rolesLoadedAt =', flip)
        self.assertIn('api?.IsSessionRolePageUsable(loadedRoles) == true', PANEL)
        management = section(API, '// Management owns its nonce', 'private static bool IsIdentifier')
        for invented in ('bearerExpiresAt', 'authExpiresAt', 'BearerDeadline'):
            self.assertNotIn(invented, management + PAGE + PANEL)

    def test_08_current_401_resource_fence_and_streaming_limits_remain(self):
        response = section(API, 'private void CheckManagementResponse', 'private enum ManagementRoute')
        self.ordered(response, 'CheckGeneration(scope.IdentityGeneration)', 'bearer != scope.Bearer', 'HttpStatusCode.Unauthorized',
                     'ClearCredentialsLocked()', 'CheckManagementIdentityLocked(scope)', '403 or 404 or 410',
                     'DenyManagementLocked', 'CheckManagementScopeLocked(scope)', 'HttpStatusCode.Conflict')
        send = section(API, 'private async Task<JsonElement> BoundedManagementSendAsync', 'private async Task FreshManagementAuthorityAsync')
        self.ordered(send, 'SessionManagement.MaxBodyBytes', 'CancelAfter(TimeSpan.FromSeconds(15))', 'ResponseHeadersRead',
                     'CheckManagementResponse(scope, response)', 'timeout.Token.ThrowIfCancellationRequested()', 'ValidateHeaders',
                     'ReadAsStreamAsync', 'ReadAsync', 'memory.Length + count > SessionManagement.MaxBytes', 'ValidatePayload', 'JsonDocument.Parse(payload)')
        self.assertIn('MaxBytes = 1024 * 1024, MaxBodyBytes = 65536', MODEL)
        self.assertNotIn('SendCoreAsync', send)

    def test_09_explicit_keyboard_buttons_pending_reload_before_catches_and_honest_hints(self):
        for label in ('"Previous roles"', '"Next roles"', 'Off-page keys use version 0', 'One current page of at most 20', 'no bearer expiry is known locally'):
            self.assertIn(label, PANEL)
        button = section(PANEL, 'private Button ManagementButton', 'private object? LoadedManagement')
        self.assertIn('MinHeight = 44', button)
        self.assertIn('AutomationProperties.SetName(button, label)', button)
        run = section(PANEL, 'private async Task RunManagement', 'private Task LoadManagementCard')
        self.ordered(run, 'else if (card == ManagementCard.Roles) BlockManagementSave(card)', 'try { await action', 'catch (ApiHttpException', 'catch (SessionManagementException')
        self.assertIn('rolePageReady && loadedRoles!.Page!.Previous != null', PANEL)
        self.assertIn('rolePageReady && loadedRoles!.Page!.Next != null', PANEL)
        observe = section(PANEL, 'private void ObserveManagementAuthority', 'private void UpdateManagementControls')
        controls = section(PANEL, 'private void UpdateManagementControls', 'private bool MatchesManagementIdentity')
        self.assertNotIn('GetSession', observe + controls)

    def test_10_flip_preserves_fields_success_only_confirmation_current_row_and_owned_finally(self):
        flip = section(PANEL, 'private Task FlipManagementRoles', 'private void ShowManagementRolePage')
        self.ordered(flip, 'ManagementLoadFresh', 'if (edge == null)', 'RunManagement', 'GetSessionRolePageAsync',
                     'CurrentManagement(ticket, token)', 'ReferenceEquals(loadedRoles, loaded)', 'resettingManagement = true',
                     'loadedRoles = next', 'next.Roles.SingleOrDefault(row => row.UserId == user && row.Role == role)',
                     'managementConfirmRole.IsChecked = false', 'rolesReloadRequired = false')
        for forbidden in ('ClearManagementCard', 'DiscardManagementCard', 'CancelManagement()', 'managementUser.Clear',
                          'managementUser.Text =', 'managementRole.SelectedItem =', 'managementRoleAction.Selected', 'managementTerms.Text =', 'managementDays.Text ='):
            self.assertNotIn(forbidden, flip)
        self.assertIn('ReferenceEquals(managementBusyOwner, owner)', PANEL)
        self.assertIn('ReferenceEquals(managementCancellation, cancellation)', PANEL)
        self.assertIn('rolesReloadRequired || !ManagementLoadFresh(ManagementCard.Roles) || managementConfirmRole.IsChecked != true', PANEL)
        save = section(API, 'private async Task<T> SaveManagementAsync', 'public Task<SessionRoleRow> SaveSessionRoleAsync')
        self.ordered(save, 'CheckLoadedManagementLocked', 'BeginManagement(token)', '.Consumed = true', 'BoundedManagementSendAsync')
        self.assertIn('Deactivated += (_, _) => CancelManagement()', WINDOW)
        for first, last in (('private void ClearCaptionState', 'private void DropLiveCaptions'), ('private async Task Start(', 'private Task Stop('),
                            ('private Task Stop(', 'private static async Task ClearStop'), ('private Task StopAll()', '\n}')):
            self.assertIn('CancelManagement()', section(WINDOW, first, last))


class WindowsRolePageFiniteReferenceTests(unittest.TestCase):
    def ready(self, now=0, content=None):
        state = NativeRolePages(); loaded = state.initial(document(), now=now, content=content)
        return state, loaded

    def test_11_typed_bounded_detached_rows_strip_private_fields(self):
        value = document(); value['roles'][0]['private_source'] = {'secret': 'fixture-only'}
        parsed = read_page(value)
        self.assertEqual(len(parsed['rows']), 20)
        self.assertIs(parsed['rows'][0]['revoked'], False)
        self.assertIs(parsed['rows'][1]['revoked'], True)
        self.assertNotIn('private_source', parsed['rows'][0])
        value['roles'][0]['user_id'] = 'changed'; value['directory_page']['row_cursors'][0] = '999'
        self.assertEqual(parsed['rows'][0]['user_id'], 'user_1')
        self.assertEqual(parsed['page']['row_cursors'][0], '1')
        self.assertEqual(read_page(document(count=0))['rows'], [])

    def test_12_all_nine_metadata_fields_required_no_extra_exact_scope_and_integer_size(self):
        for key in META:
            bad = document(); del bad['directory_page'][key]
            with self.subTest(missing=key), self.assertRaises(ValueError): read_page(bad)
        cases = [('extra', 1), ('kind', 'members'), ('tenant_id', 'other'), ('session_id', 'other'),
                 ('session_id', None), ('after', '1'), ('after', 0), ('page_size', 19), ('page_size', True), ('page_size', 20.0)]
        for key, value in cases:
            bad = document(); bad['directory_page'][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError): read_page(bad)
        for value in ({'roles': []}, {'roles': [], 'directory_page': None}, {'directory_page': document()['directory_page']}):
            with self.assertRaises(ValueError): read_page(value)

    def test_13_cursor_fullmatch_safe_bound_types_scope_and_pin(self):
        for raw in ('', '00', '01', '+1', '-1', '1.0', '1e2', ' 1', '1\n', '１２', str(MAX + 1), 0, 1.0, False, None):
            with self.subTest(raw=raw), self.assertRaises(ValueError): cursor(raw)
        for raw in ('0', '1', str(MAX)):
            self.assertEqual(cursor(raw), int(raw))
        for pin in ('A' * 64, 'a' * 63, 'g' * 64, PIN + '\n', None):
            bad = document(after='2', previous='0', first=3)
            with self.subTest(pin=pin), self.assertRaises(ValueError): read_page(bad, after='2', pin=pin)
        for key, value in (('row_cursors', ['1'] * 20), ('row_cursors', ['0'] + document()['directory_page']['row_cursors'][1:]),
                           ('row_cursors', document()['directory_page']['row_cursors'][:-1]), ('version', 'a' * 64)):
            bad = document(); bad['directory_page'][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError): read_page(bad, pin=PIN)

    def test_14_malformed_last_row_rejects_whole_page_and_no_coercion_or_owner(self):
        for field, value in [('revoked', True), ('revoked', 1.0), ('revoked', '1'), ('revoked', 2), ('version', 0),
                             ('version', True), ('version', 1.0), ('version', MAX + 1), ('role', 'owner'),
                             ('user_id', ''), ('user_id', 'u/1'), ('user_id', 'user\n'), ('user_id', '用戶'), ('user_id', 'u' * 129)]:
            bad = document(); bad['roles'][-1][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError): read_page(bad)
        bad = document(); bad['roles'][-1] = deepcopy(bad['roles'][0])
        with self.assertRaises(ValueError): read_page(bad)
        valid = document(); valid['roles'][-1]['user_id'] = valid['roles'][0]['user_id']; valid['roles'][-1]['role'] = 'collector'
        self.assertEqual(len(read_page(valid)['rows']), 20)
        with self.assertRaises(ValueError): read_page(document(count=21))

    def test_15_previous_zero_pin_and_last_row_only_full_page_next(self):
        state, loaded = self.ready(); op = state.begin(loaded, 'next', now=1)
        next_page = document(after=op.after, previous='0', first=60)
        self.assertTrue(state.publish(op, next_page, now=2))
        back = state.begin(state.loaded, 'previous', now=3)
        self.assertEqual(back.after, '0'); self.assertTrue(state.publish(back, document(), now=4))
        for count, next_value, previous in ((19, '55', None), (0, '1', None), (20, '57', None), (20, '58', '0')):
            bad = document(count=count); bad['directory_page']['next'] = next_value; bad['directory_page']['previous'] = previous
            with self.subTest(count=count, next_value=next_value, previous=previous), self.assertRaises(ValueError): read_page(bad)
        for previous in (None, '58', '59', '-1'):
            bad = document(after='58', previous=previous, first=60)
            with self.assertRaises(ValueError): read_page(bad, after='58', pin=PIN)

    def test_16_replaced_and_wrong_edge_rejected_before_request_or_current_pending_changes(self):
        state, loaded = self.ready(); state.confirm = True; state.draft = {'user': 'typed', 'role': 'collector'}
        for wrong, direction in ((deepcopy(loaded), 'next'), (loaded, 'previous'), (loaded, 'offset'), (loaded, None)):
            with self.assertRaises(ValueError): state.begin(wrong, direction, now=1)
            self.assertEqual(state.request, 0); self.assertIsNone(state.pending); self.assertFalse(state.blocked); self.assertTrue(state.confirm)
        current = state.begin(loaded, 'next', now=2)
        with self.assertRaises(ValueError): state.begin(deepcopy(loaded), 'next', now=3)
        self.assertIs(state.pending, current); self.assertEqual(state.request, 1); self.assertEqual(state.draft['user'], 'typed')

    def test_17_accepted_failure_or_conflict_blocks_only_page_without_erasing_draft(self):
        for outcome in ('cancel', '409', 'malformed', 'transport'):
            state, loaded = self.ready(); state.draft = {'user': 'typed', 'role': 'collector', 'action': 'Revoke', 'glossary': 'keep'}; state.confirm = True
            op = state.begin(loaded, 'next', now=1)
            self.assertTrue(state.blocked); self.assertIs(state.loaded, loaded)
            state.fail(op)
            self.assertEqual(state.draft, {'user': 'typed', 'role': 'collector', 'action': 'Revoke', 'glossary': 'keep'})
            self.assertTrue(state.confirm); self.assertIs(state.loaded, loaded)
            with self.subTest(outcome=outcome), self.assertRaises(ValueError): state.expected('user_1', 'viewer', now=2)
            with self.assertRaises(ValueError): state.begin(loaded, 'previous', now=2)
            replacement = state.initial(document(), now=3)
            self.assertIsNot(replacement, loaded); self.assertFalse(state.blocked)

    def test_18_original_deadline_content_minimum_expiry_at_equality_no_renewal(self):
        state, loaded = self.ready(now=100, content=200000); self.assertEqual(loaded.deadline, 200000)
        op = state.begin(loaded, 'next', now=1000); self.assertTrue(state.publish(op, document(after=op.after, previous='0', first=60), now=199999, content=999999))
        self.assertEqual(state.loaded.deadline, 200000)
        with self.assertRaises(ValueError): state.begin(state.loaded, 'previous', now=200000)
        state, loaded = self.ready(now=100); self.assertEqual(loaded.deadline, 300100)
        op = state.begin(loaded, 'next', now=101)
        self.assertTrue(state.publish(op, document(after=op.after, previous='0', first=60), now=102, content=200))
        self.assertEqual(state.loaded.deadline, 200)
        with self.assertRaises(ValueError): state.begin(state.loaded, 'next', now=200)
        with self.assertRaises(ValueError): NativeRolePages().initial(document(), now=10, content=10)

    def test_19_late_failure_and_response_cannot_clear_successor_or_resurrect_reset(self):
        state, loaded = self.ready(); op = state.begin(loaded, 'next', now=1)
        self.assertTrue(state.publish(op, document(after=op.after, previous='0', first=60), now=2))
        successor = state.loaded; state.fail(op); self.assertIs(state.loaded, successor); self.assertFalse(state.blocked)
        self.assertFalse(state.publish(op, document(after=op.after, previous='0', first=60), now=3))
        second = state.begin(successor, 'previous', now=4); state.draft = {'user': 'private'}; state.confirm = True
        state.reset(); self.assertIsNone(state.loaded); self.assertEqual(state.draft, {}); self.assertFalse(state.confirm)
        state.fail(second); self.assertFalse(state.publish(second, document(), now=5)); self.assertIsNone(state.loaded)
        replacement = state.initial(document(), now=6); state.fail(second); self.assertIs(state.loaded, replacement)

    def test_20_bounded_walk_current_row_cas_offpage_zero_confirm_only_success(self):
        state, loaded = self.ready(); state.draft = {'user': 'user_1', 'role': 'viewer', 'action': 'Revoke', 'retention': '30'}; state.confirm = True
        self.assertEqual(state.expected('user_1', 'viewer', now=0), 1)
        expected_draft = deepcopy(state.draft)
        for index in range(1, 50):
            op = state.begin(state.loaded, 'next', now=index * 2)
            state.confirm = True
            self.assertTrue(state.publish(op, document(after=op.after, previous='0', first=index * 100), now=index * 2 + 1))
            self.assertEqual(len(state.loaded.document['rows']), 20); self.assertFalse(state.confirm)
            self.assertEqual(state.draft, expected_draft); self.assertEqual(state.loaded.deadline, loaded.deadline)
            self.assertEqual(state.expected('user_1', 'viewer', now=index * 2 + 1), 0)
            self.assertEqual(state.expected('user_' + str(index * 100), 'viewer', now=index * 2 + 1), 1)
        self.assertEqual(set(vars(state)), {'generation', 'request', 'loaded', 'pending', 'blocked', 'draft', 'confirm'})
        self.assertIn('selectedManagementRole = next.Roles.SingleOrDefault', PANEL)
        self.assertIn('ReferenceEquals(existing, selected)', MODEL)


if __name__ == '__main__':
    unittest.main()
