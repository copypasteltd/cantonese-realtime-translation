using System.Diagnostics;
using System.Globalization;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using CantoneseCaption.Windows.Native;
namespace CantoneseCaption.Windows;

public sealed partial class MainWindow
{
    private readonly ComboBox managementRoles = new() { MinHeight = 44, DisplayMemberPath = nameof(SessionRoleRow.Label) };
    private readonly ComboBox managementRole = new() { MinHeight = 44, ItemsSource = new[] { "viewer", "collector", "controller" }, SelectedIndex = 0 };
    private readonly ComboBox managementRoleAction = new() { MinHeight = 44, ItemsSource = new[] { "Grant", "Revoke" }, SelectedIndex = 0 };
    private readonly TextBox managementUser = new();
    private readonly CheckBox managementConfirmRole = new() { Content = "I explicitly confirm this session capability grant or revocation.", MinHeight = 44 };
    private readonly ComboBox managementGlossaryMode = new() { MinHeight = 44, ItemsSource = new[] { "Inherit", "Override" }, SelectedIndex = 0 };
    private readonly TextBox managementTerms = ContentTextBox(true), managementEffectiveTerms = ContentTextBox(true), managementGlossaryReceipt = ContentTextBox(true);
    private readonly TextBox managementDays = new() { IsReadOnly = true }, managementRetentionReceipt = ContentTextBox(true);
    private readonly TextBox managementRoleReceipt = ContentTextBox(true);
    private readonly TextBlock managementRolePageState = new() { Text = "One current role page · explicit Load required", TextWrapping = TextWrapping.Wrap };
    private readonly TextBlock managementState = new() { Text = "Session owner management · explicitly Load each card", TextWrapping = TextWrapping.Wrap };
    private readonly List<(Button Button, ManagementCard Card, string Action)> managementActions = new();
    private SessionRoles? loadedRoles;
    private SessionRoleRow? selectedManagementRole;
    private SessionGlossary? loadedGlossary;
    private SessionRetention? loadedRetention;
    private bool rolesReloadRequired, glossaryReloadRequired, retentionReloadRequired, resettingManagement;
    private long managementSerial, rolesLoadedAt, glossaryLoadedAt, retentionLoadedAt;
    private object? managementBusyOwner;
    private CancellationTokenSource? managementCancellation;
    private sealed record ManagementTicket(ApiClient Client, Guid Identity, Guid Generation, string Tenant, string Sid, long Serial, long DirectorySerial);
    private static StackPanel ManagementCardPanel(Panel parent, string heading, string help)
    {
        var card = new StackPanel { Margin = new Thickness(0, 16, 0, 8) };
        card.Children.Add(new TextBlock { Text = heading, FontSize = 20, FontWeight = FontWeights.SemiBold });
        card.Children.Add(new TextBlock { Text = help, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 6, 0, 6) });
        parent.Children.Add(card); return card;
    }
    private void AddSessionManagement(Panel parent)
    {
        parent.Children.Add(new TextBlock { Text = "Session owner management · source only", FontSize = 22, Margin = new Thickness(0, 16, 0, 4) });
        parent.Children.Add(new TextBlock { Text = "Independent cards, explicit reads and saves. All local capture/start/stop, content and export work must be idle. Saves additionally recheck owner + read, server idle state and every known track ended; this client is stricter than the role server. Account/workspace membership alone is not session ownership. Drafts stay only in these controls and are selectable as plain text.", TextWrapping = TextWrapping.Wrap });
        var roles = ManagementCardPanel(parent, "Session roles", "Owner is implicit. Viewer grants read; collector adds capture; controller grants read + control only. Select a loaded row for its version, or explicitly begin a new user + role with expected version 0. One current page of at most 20 grants; this is not a workspace member editor. Off-page keys use version 0 and may conflict; locate the intended page before Save.");
        AddManagementLoads(roles, ManagementCard.Roles);
        var rolePages = new WrapPanel();
        rolePages.Children.Add(ManagementButton("Previous roles", ManagementCard.Roles, "previous", () => FlipManagementRoles(RolePageDirection.Previous)));
        rolePages.Children.Add(ManagementButton("Next roles", ManagementCard.Roles, "next", () => FlipManagementRoles(RolePageDirection.Next)));
        roles.Children.Add(rolePages); roles.Children.Add(managementRolePageState);
        AddField(roles, "Existing session user + role grant (loaded rows only)", managementRoles);
        roles.Children.Add(ManagementButton("Use selected grant", ManagementCard.Roles, "select", SelectManagementRole));
        roles.Children.Add(ManagementButton("New user + role (version 0)", ManagementCard.Roles, "new", NewManagementRole));
        AddField(roles, "Exact user ID (safe ASCII, 1–128 characters)", managementUser);
        AddField(roles, "Capability role", managementRole); AddField(roles, "Grant or revoke", managementRoleAction);
        AutomationProperties.SetName(managementConfirmRole, "Confirm session role capability change"); roles.Children.Add(managementConfirmRole);
        roles.Children.Add(ManagementButton("Save session role", ManagementCard.Roles, "save", SaveManagementRole));
        AddField(roles, "Loaded version and confirmed server role receipt (read-only)", managementRoleReceipt);

        var glossary = ManagementCardPanel(parent, "Session glossary", "Inherit sends null and uses workspace terms. Override with an empty editor sends [] and explicitly disables inherited terms. One TAB between source and target on each row; at most 50 terms, 80 Unicode scalar values per field and 4000 total. Original spelling is preserved. ASCII duplicate checks are conservative; the server is the final authority for Unicode NFKC/casefold collisions. This native client does not certify full Python casefold equivalence.");
        AddManagementLoads(glossary, ManagementCard.Glossary);
        AddField(glossary, "Session glossary mode", managementGlossaryMode);
        AddField(glossary, "Session terms draft (source TAB target; empty Override is explicit empty)", managementTerms);
        glossary.Children.Add(ManagementButton("Save session glossary", ManagementCard.Glossary, "save", SaveManagementGlossary));
        AddField(glossary, "Effective terms for future_segments only (read-only)", managementEffectiveTerms);
        AddField(glossary, "Session/effective versions and hashes (syntax checked; no authenticity claim)", managementGlossaryReceipt);

        var retention = ManagementCardPanel(parent, "Retention metadata", "Owner metadata can be read after content expiry without a transcript snapshot. Days are strict decimal 0–365. 0 means session lifetime plus 60 seconds after completion; SQLite content is still stored. Positive days expire from session creation and shortening can expire immediately. Scope is logical local SQLite content only: backups, exported files, object storage and physical SQLite/WAL erasure need separate contracts. No deletion action is provided.");
        AddManagementLoads(retention, ManagementCard.Retention);
        AddField(retention, "Retention days draft (0–365)", managementDays);
        retention.Children.Add(ManagementButton("Save retention days", ManagementCard.Retention, "save", SaveManagementRetention));
        AddField(retention, "Retention status and loaded policy version (read-only)", managementRetentionReceipt);
        parent.Children.Add(managementState);
        var cancel = new Button { Content = "Cancel management and clear drafts", MinHeight = 44, Margin = new Thickness(0, 6, 8, 8) };
        AutomationProperties.SetName(cancel, "Cancel session management and clear drafts");
        cancel.Click += (_, _) => CancelManagement(); parent.Children.Add(cancel);
        managementRoles.SelectionChanged += (_, _) => { if (!resettingManagement) managementConfirmRole.IsChecked = false; };
        managementUser.TextChanged += (_, _) => { if (!resettingManagement) managementConfirmRole.IsChecked = false; };
        managementRole.SelectionChanged += (_, _) => { if (!resettingManagement) managementConfirmRole.IsChecked = false; };
        managementRoleAction.SelectionChanged += (_, _) => { if (!resettingManagement) managementConfirmRole.IsChecked = false; };
        managementGlossaryMode.SelectionChanged += (_, _) => UpdateManagementControls();
        UpdateManagementControls();
    }
    private void AddManagementLoads(Panel parent, ManagementCard card)
    {
        var row = new WrapPanel();
        row.Children.Add(ManagementButton("Load " + card, card, "load", () => LoadManagementCard(card, false)));
        row.Children.Add(ManagementButton("Reload " + card + " (replace draft)", card, "reload", () => LoadManagementCard(card, true)));
        parent.Children.Add(row);
    }
    private Button ManagementButton(string label, ManagementCard card, string actionName, Func<Task> action)
    {
        var button = new Button { Content = label, MinHeight = 44, Padding = new Thickness(12, 6, 12, 6), Margin = new Thickness(0, 6, 8, 8) };
        AutomationProperties.SetName(button, label); managementActions.Add((button, card, actionName));
        button.Click += async (_, _) =>
        {
            if (closing || busy || captureGateBusyOwner != null || TracksBusy() || managementBusyOwner != null || contentBusyOwner != null || exportCancellation != null) return;
            var client = api; var identity = uiIdentity;
            try { await action(); }
            catch { if (!closing && identity == uiIdentity && ReferenceEquals(client, api)) managementState.Text = "Management validation failed · check the labelled fields and current owner session. No response body displayed and no automatic retry."; }
            UpdateExportControls();
        };
        return button;
    }
    private object? LoadedManagement(ManagementCard card) => card switch
    { ManagementCard.Roles => loadedRoles, ManagementCard.Glossary => loadedGlossary, ManagementCard.Retention => loadedRetention, _ => null };
    private bool ManagementReloadRequired(ManagementCard card) => card switch
    { ManagementCard.Roles => rolesReloadRequired, ManagementCard.Glossary => glossaryReloadRequired, ManagementCard.Retention => retentionReloadRequired, _ => true };
    private bool ManagementLoadFresh(ManagementCard card)
    {
        var at = card switch { ManagementCard.Roles => rolesLoadedAt, ManagementCard.Glossary => glossaryLoadedAt, _ => retentionLoadedAt };
        return LoadedManagement(card) != null && Stopwatch.GetElapsedTime(at) < TimeSpan.FromSeconds(300) &&
            (card != ManagementCard.Roles || (loadedRoles != null && api?.IsSessionRolePageUsable(loadedRoles) == true));
    }
    private void BlockManagementSave(ManagementCard card)
    {
        switch (card) { case ManagementCard.Roles: rolesReloadRequired = true; break; case ManagementCard.Glossary: glossaryReloadRequired = true; break; case ManagementCard.Retention: retentionReloadRequired = true; break; }
    }
    private void ClearManagementCard(ManagementCard card)
    {
        resettingManagement = true;
        try
        {
            switch (card)
            {
                case ManagementCard.Roles:
                    loadedRoles = null; selectedManagementRole = null; rolesReloadRequired = false; rolesLoadedAt = 0;
                    managementRolePageState.Text = "One current role page · explicit Load required";
                    managementRoles.ItemsSource = null; managementRoles.SelectedIndex = -1; managementUser.Clear(); managementRole.SelectedIndex = 0;
                    managementRoleAction.SelectedIndex = 0; managementConfirmRole.IsChecked = false; managementRoleReceipt.Clear(); break;
                case ManagementCard.Glossary:
                    loadedGlossary = null; glossaryReloadRequired = false; managementGlossaryMode.SelectedIndex = 0;
                    managementTerms.Clear(); managementEffectiveTerms.Clear(); managementGlossaryReceipt.Clear(); break;
                case ManagementCard.Retention:
                    loadedRetention = null; retentionReloadRequired = false; managementDays.Clear(); managementRetentionReceipt.Clear(); break;
            }
        }
        finally { resettingManagement = false; }
    }
    private void CancelManagement()
    {
        managementSerial++; var pending = managementCancellation; managementCancellation = null; managementBusyOwner = null;
        pending?.Cancel(); api?.CancelManagement();
        foreach (var card in Enum.GetValues<ManagementCard>()) ClearManagementCard(card);
        managementState.Text = "Management cleared · explicit Load required; no request made"; UpdateManagementControls();
    }
    private void ObserveManagementAuthority()
    {
        // Ordinary validated metadata NEVER repopulates a draft. Known owner/read/expiry loss clears private cards.
        var access = api?.SelectedAccess;
        if (access == null || !access.Metadata.Permissions.Owner || !access.Metadata.Permissions.Read) { CancelManagement(); return; }
        if (!SessionManagement.CanRead(access))
        {
            if (loadedRoles != null) { api?.DiscardManagementCard(ManagementCard.Roles); ClearManagementCard(ManagementCard.Roles); }
            if (loadedGlossary != null) { api?.DiscardManagementCard(ManagementCard.Glossary); ClearManagementCard(ManagementCard.Glossary); }
        }
    }
    private void UpdateManagementControls()
    {
        var idle = !closing && !busy && captureGateBusyOwner == null && !TracksBusy() && contentBusyOwner == null && exportCancellation == null && managementBusyOwner == null;
        var scoped = api != null && selectedTenantId != null && selectedSessionId != null && api.DirectoryReady && api.ActiveTenantId == selectedTenantId && api.SessionId == selectedSessionId;
        foreach (var (button, card, action) in managementActions)
        {
            var loaded = LoadedManagement(card) != null;
            var canWrite = SessionManagement.CanWrite(api?.SelectedAccess, card) && !ManagementReloadRequired(card) && ManagementLoadFresh(card);
            if (card == ManagementCard.Retention && loadedRetention != null && SessionManagement.IsExpired(loadedRetention)) canWrite = false;
            var rolePageReady = card == ManagementCard.Roles && loadedRoles?.Page != null && !rolesReloadRequired && ManagementLoadFresh(ManagementCard.Roles);
            button.IsEnabled = idle && scoped && (action switch { "save" => loaded && canWrite, "load" => !loaded && !ManagementReloadRequired(card),
                "previous" => rolePageReady && loadedRoles!.Page!.Previous != null, "next" => rolePageReady && loadedRoles!.Page!.Next != null,
                "select" or "new" => loaded && !rolesReloadRequired && ManagementLoadFresh(ManagementCard.Roles), _ => true });
        }
        managementRoles.IsEnabled = idle && loadedRoles != null;
        var roleEdit = idle && scoped && loadedRoles != null && !rolesReloadRequired && ManagementLoadFresh(ManagementCard.Roles);
        managementUser.IsReadOnly = !roleEdit || selectedManagementRole != null;
        managementRole.IsEnabled = roleEdit && selectedManagementRole == null; managementRoleAction.IsEnabled = managementConfirmRole.IsEnabled = roleEdit;
        managementGlossaryMode.IsEnabled = idle && scoped && loadedGlossary != null && !glossaryReloadRequired;
        managementTerms.IsReadOnly = !idle || loadedGlossary == null || glossaryReloadRequired || managementGlossaryMode.SelectedItem as string != "Override";
        managementDays.IsReadOnly = !idle || loadedRetention == null || retentionReloadRequired || SessionManagement.IsExpired(loadedRetention);
    }
    private bool MatchesManagementIdentity(ManagementTicket ticket) => !closing && ReferenceEquals(api, ticket.Client) && uiIdentity == ticket.Identity;
    private bool MatchesManagementResource(ManagementTicket ticket) => MatchesManagementIdentity(ticket) &&
        selectedTenantId == ticket.Tenant && selectedSessionId == ticket.Sid && directorySerial == ticket.DirectorySerial;
    private bool CurrentManagement(ManagementTicket ticket, CancellationToken token) => MatchesManagementResource(ticket) &&
        managementSerial == ticket.Serial && !token.IsCancellationRequested && !TracksBusy() && ticket.Client.ScopeGeneration == ticket.Generation &&
        ticket.Client.DirectoryReady && ticket.Client.ActiveTenantId == ticket.Tenant && ticket.Client.SessionId == ticket.Sid;
    private async Task RunManagement(ManagementCard card, bool save, Func<ManagementTicket, CancellationToken, Task> action)
    {
        var client = api; var tenant = selectedTenantId; var sid = selectedSessionId;
        if (client == null || tenant == null || sid == null || closing || busy || captureGateBusyOwner != null || TracksBusy() || contentBusyOwner != null || exportCancellation != null || managementBusyOwner != null ||
            !client.DirectoryReady || client.ActiveTenantId != tenant || client.SessionId != sid) throw new SessionManagementException(ManagementStatus.Busy);
        using var cancellation = new CancellationTokenSource(); managementCancellation = cancellation; var owner = new object(); managementBusyOwner = owner;
        var ticket = new ManagementTicket(client, uiIdentity, client.ScopeGeneration, tenant, sid, ++managementSerial, directorySerial);
        if (save) BlockManagementSave(card);
        else if (card == ManagementCard.Roles) BlockManagementSave(card); // Accepted reads also block Save/navigation until full publication.
        if (card == ManagementCard.Roles) managementRolePageState.Text = "Roles pending · Save and navigation require successful page or explicit Reload";
        managementState.Text = save ? "Checking fresh owner/read + idle ended tracks, then one CAS Save" : "Explicit bounded management Load pending"; UpdateExportControls();
        try { await action(ticket, cancellation.Token); }
        catch (ApiHttpException error)
        {
            // Same-credential 401 cannot be swallowed by cancellation or API self-invalidation; replacement account wins first.
            if (!MatchesManagementIdentity(ticket)) return;
            if (error.StatusCode == 401 && error.ClearedGeneration == client.ScopeGeneration)
            { await InvalidateCaptionScope(client, "Login required · management, content, captions and exports cleared"); return; }
            if (!CurrentManagement(ticket, cancellation.Token)) return;
            managementState.Text = save ? "Save rejected or unconfirmed · draft and loaded version retained; Save blocked until explicit Reload. No retry." : "Management Load rejected · explicit Reload available; no response body displayed.";
        }
        catch (SessionManagementResourceException error)
        {
            // Full UI scope, independent of API nonce/token/canUse: its own known-denial cleanup already cancelled the operation.
            if (!MatchesManagementResource(ticket) || error.RequestGeneration != ticket.Generation || error.Tenant != ticket.Tenant || error.Sid != ticket.Sid) return;
            if (error.StatusCode == 403) client.InvalidateDirectory();
            await InvalidateCaptionScope(client, "Management resource unavailable · private state cleared; select an authorized session");
        }
        catch (SessionManagementException error)
        {
            if (!CurrentManagement(ticket, cancellation.Token)) return;
            managementState.Text = save || error.Status is ManagementStatus.Conflict or ManagementStatus.ReloadRequired
                ? "Conflict or unconfirmed Save · copyable draft and loaded version retained; Save blocked until explicit Reload. No automatic GET/retry."
                : "Management validation failed · explicit Reload required; no response body displayed.";
        }
        catch
        {
            if (!CurrentManagement(ticket, cancellation.Token)) return;
            managementState.Text = save ? "Save outcome uncertain · copyable draft and loaded version retained; Save blocked until explicit Reload. The server may have applied it."
                : "Load failed or cancelled · no document installed; explicit Reload available.";
        }
        finally
        {
            if (ReferenceEquals(managementBusyOwner, owner))
            {
                if (card == ManagementCard.Roles && rolesReloadRequired && MatchesManagementResource(ticket))
                    managementRolePageState.Text = "Explicit Reload required · Save and navigation blocked; prior validated display, if any, and typed fields retained";
                managementBusyOwner = null;
            }
            if (ReferenceEquals(managementCancellation, cancellation)) managementCancellation = null;
            UpdateExportControls();
        }
    }
    private Task LoadManagementCard(ManagementCard card, bool reload)
    {
        if (!reload && (LoadedManagement(card) != null || ManagementReloadRequired(card))) throw new SessionManagementException(ManagementStatus.ReloadRequired);
        ClearManagementCard(card); api?.DiscardManagementCard(card);
        return RunManagement(card, false, async (ticket, token) =>
        {
            switch (card)
            {
                case ManagementCard.Roles:
                    var roles = await ticket.Client.GetSessionRolesAsync(token); if (!CurrentManagement(ticket, token)) return;
                    loadedRoles = roles; rolesLoadedAt = Stopwatch.GetTimestamp(); rolesReloadRequired = false; managementRoles.ItemsSource = roles.Roles;
                    managementRoleReceipt.Text = "Loaded " + roles.Roles.Count + " user + role grants in this page. Select a row or explicitly begin a new grant.";
                    ShowManagementRolePage(roles); break;
                case ManagementCard.Glossary:
                    var glossary = await ticket.Client.GetSessionGlossaryAsync(token); if (!CurrentManagement(ticket, token)) return;
                    loadedGlossary = glossary; glossaryLoadedAt = Stopwatch.GetTimestamp();
                    managementGlossaryMode.SelectedItem = glossary.Override ? "Override" : "Inherit";
                    managementTerms.Text = glossary.Entries == null ? "" : SessionManagement.FormatGlossaryText(glossary.Entries); ShowGlossaryReceipt(glossary); break;
                case ManagementCard.Retention:
                    var policy = await ticket.Client.GetSessionRetentionAsync(token); if (!CurrentManagement(ticket, token)) return;
                    loadedRetention = policy; retentionLoadedAt = Stopwatch.GetTimestamp(); managementDays.Text = policy.RetentionDays.ToString(CultureInfo.InvariantCulture); ShowRetentionReceipt(policy);
                    if (SessionManagement.IsExpired(policy)) ClearExpiredManagementContent(); break;
            }
            managementState.Text = card + " loaded explicitly · draft populated once; normal caption metadata preserves it. Save rechecks server authority.";
        });
    }
    private Task FlipManagementRoles(RolePageDirection direction)
    {
        var loaded = loadedRoles ?? throw new SessionManagementException(ManagementStatus.ReloadRequired);
        if (rolesReloadRequired || !ManagementLoadFresh(ManagementCard.Roles) || loaded.Page == null)
            throw new SessionManagementException(ManagementStatus.ReloadRequired);
        var edge = direction switch { RolePageDirection.Previous => loaded.Page.Previous, RolePageDirection.Next => loaded.Page.Next,
            _ => throw new SessionManagementException(ManagementStatus.InvalidRequest) };
        if (edge == null) throw new SessionManagementException(ManagementStatus.ReloadRequired); // Previous "0" is a real advertised edge.
        var user = managementUser.Text; var role = managementRole.SelectedItem as string;
        return RunManagement(ManagementCard.Roles, false, async (ticket, token) =>
        {
            var next = await ticket.Client.GetSessionRolePageAsync(loaded, direction, token);
            if (!CurrentManagement(ticket, token) || !ReferenceEquals(loadedRoles, loaded)) return;
            resettingManagement = true;
            try
            {
                loadedRoles = next; managementRoles.ItemsSource = next.Roles;
                selectedManagementRole = next.Roles.SingleOrDefault(row => row.UserId == user && row.Role == role);
                managementRoles.SelectedItem = selectedManagementRole;
                managementConfirmRole.IsChecked = false; rolesReloadRequired = false;
            }
            finally { resettingManagement = false; }
            // Keep rolesLoadedAt, exact user/role/action, glossary and retention drafts. Never reuse a prior row object for CAS.
            managementRoleReceipt.Text = selectedManagementRole == null
                ? "Typed key is off this page · expected version 0; an existing off-page pair may conflict. Locate its page before Save."
                : "Current-page key rebound · expected version " + selectedManagementRole.Version;
            ShowManagementRolePage(next);
            managementState.Text = "Role page replaced · typed user, role, action and other card drafts preserved; confirm again before Save. Original load deadline unchanged.";
        });
    }
    private void ShowManagementRolePage(SessionRoles roles)
    {
        managementRolePageState.Text = "Current role page: " + roles.Roles.Count + "/20 rows · Previous " + (roles.Page?.Previous != null ? "available" : "unavailable") +
            " · Next " + (roles.Page?.Next != null ? "available" : "unavailable") + ". Load expires within the original 300 seconds or known content expiry; no bearer expiry is known locally.";
    }
    private Task SelectManagementRole()
    {
        var row = managementRoles.SelectedItem as SessionRoleRow ?? throw new SessionManagementException(ManagementStatus.InvalidRequest);
        if (loadedRoles == null || !loadedRoles.Roles.Any(item => ReferenceEquals(item, row)) || rolesReloadRequired || !ManagementLoadFresh(ManagementCard.Roles)) throw new SessionManagementException(ManagementStatus.ReloadRequired);
        resettingManagement = true;
        try { selectedManagementRole = row; managementUser.Text = row.UserId; managementRole.SelectedItem = row.Role; managementRoleAction.SelectedItem = row.Revoked ? "Grant" : "Revoke"; managementConfirmRole.IsChecked = false; }
        finally { resettingManagement = false; }
        managementRoleReceipt.Text = "Selected loaded grant · expected version " + row.Version; UpdateManagementControls(); return Task.CompletedTask;
    }
    private Task NewManagementRole()
    {
        if (loadedRoles == null || rolesReloadRequired || !ManagementLoadFresh(ManagementCard.Roles)) throw new SessionManagementException(ManagementStatus.ReloadRequired);
        resettingManagement = true;
        try { selectedManagementRole = null; managementRoles.SelectedIndex = -1; managementUser.Clear(); managementRole.SelectedIndex = 0; managementRoleAction.SelectedIndex = 0; managementConfirmRole.IsChecked = false; }
        finally { resettingManagement = false; }
        managementRoleReceipt.Text = "Explicit new user + role · expected version 0; an existing pair must be selected from loaded rows."; UpdateManagementControls(); return Task.CompletedTask;
    }
    private Task SaveManagementRole()
    {
        var loaded = loadedRoles ?? throw new SessionManagementException(ManagementStatus.ReloadRequired);
        if (rolesReloadRequired || !ManagementLoadFresh(ManagementCard.Roles) || managementConfirmRole.IsChecked != true) throw new SessionManagementException(ManagementStatus.InvalidRequest);
        var selected = selectedManagementRole; var user = managementUser.Text; var role = managementRole.SelectedItem as string ?? "";
        var action = managementRoleAction.SelectedItem as string; if (action is not ("Grant" or "Revoke")) throw new SessionManagementException(ManagementStatus.InvalidRequest);
        var revoked = action == "Revoke"; SessionManagement.RoleExpected(loaded, selected, user, role);
        return RunManagement(ManagementCard.Roles, true, async (ticket, token) =>
        {
            var saved = await ticket.Client.SaveSessionRoleAsync(loaded, selected, user, role, revoked, true, token);
            if (!CurrentManagement(ticket, token)) return;
            managementRoleReceipt.Text = "Server confirmed: " + saved.Label + ". Loaded list is unchanged; explicit Reload establishes a new baseline.";
            managementState.Text = "Session role confirmed · Save blocked until explicit Reload; no permissions inferred locally.";
        });
    }
    private Task SaveManagementGlossary()
    {
        var loaded = loadedGlossary ?? throw new SessionManagementException(ManagementStatus.ReloadRequired);
        if (glossaryReloadRequired || managementGlossaryMode.SelectedItem is not string mode || mode is not ("Inherit" or "Override")) throw new SessionManagementException(ManagementStatus.InvalidRequest);
        SessionManagement.Expected(loaded.Version);
        var terms = mode == "Inherit" ? null : SessionManagement.ParseGlossaryText(managementTerms.Text);
        return RunManagement(ManagementCard.Glossary, true, async (ticket, token) =>
        {
            var saved = await ticket.Client.SaveSessionGlossaryAsync(loaded, terms, token); if (!CurrentManagement(ticket, token)) return;
            ShowGlossaryReceipt(saved); managementState.Text = "Glossary confirmed for future_segments only · existing segments unchanged; draft retained and Save blocked until explicit Reload.";
        });
    }
    private void ShowGlossaryReceipt(SessionGlossary value)
    {
        managementEffectiveTerms.Text = SessionManagement.FormatGlossaryText(value.EffectiveEntries);
        managementGlossaryReceipt.Text = "Session version " + value.Version + " · " + (value.Override ? "Override" : "Inherit") + "\r\nSession hash: " + value.ContentHash +
            "\r\nEffective version: " + value.EffectiveVersion + "\r\nEffective hash: " + value.EffectiveHash + "\r\nApplies to: " + value.AppliesTo + " · hash syntax only, no authenticity verification";
    }
    private Task SaveManagementRetention()
    {
        var loaded = loadedRetention ?? throw new SessionManagementException(ManagementStatus.ReloadRequired);
        if (retentionReloadRequired || SessionManagement.IsExpired(loaded)) throw new SessionManagementException(ManagementStatus.ReloadRequired);
        var days = SessionManagement.ParseRetentionDays(managementDays.Text); SessionManagement.Expected(loaded.Version);
        return RunManagement(ManagementCard.Retention, true, async (ticket, token) =>
        {
            var saved = await ticket.Client.SaveSessionRetentionAsync(loaded, days, token); if (!CurrentManagement(ticket, token)) return;
            loadedRetention = saved; ShowRetentionReceipt(saved);
            if (SessionManagement.IsExpired(saved))
            {
                // A valid shortening receipt may expire immediately. Clear private content/export, retain scoped metadata only.
                ClearExpiredManagementContent();
            }
            managementState.Text = "Retention server receipt confirmed · " + (SessionManagement.IsExpired(saved)
                ? "expired/read-only; private captions, content and export cleared; no content read after Save."
                : "fresh owner/read rechecked; Save blocked until explicit Reload.");
        });
    }
    private void ClearExpiredManagementContent()
    {
        CancelContent(); CancelExport(); captions.Clear(); transcript.Clear();
        ClearManagementCard(ManagementCard.Roles); ClearManagementCard(ManagementCard.Glossary);
    }
    private void ShowRetentionReceipt(SessionRetention value)
    {
        managementRetentionReceipt.Text = "Session: " + value.SessionId + "\r\nPolicy version: " + value.Version + " · days: " + value.RetentionDays +
            "\r\nExpires at (epoch seconds): " + (value.ExpiresAt?.ToString("R", CultureInfo.InvariantCulture) ?? "null") +
            "\r\nCompleted: " + value.Completed + " · exists: " + value.Exists + " · expired: " + value.Expired + " · blocked: " + value.Blocked + " · accessible: " + value.Accessible +
            "\r\nOriginal audio stored: false · deletion scope: local_sqlite_content\r\nNeeds contracts: database_backups, exported_files, object_storage, physical_sqlite_erasure";
    }
}
