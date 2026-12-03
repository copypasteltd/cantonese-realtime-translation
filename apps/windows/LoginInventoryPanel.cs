using System.Diagnostics;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using CantoneseCaption.Windows.Native;
namespace CantoneseCaption.Windows;

public sealed partial class MainWindow
{
    private readonly ListBox loginRows = new() { MinHeight = 88, MaxHeight = 240, DisplayMemberPath = nameof(LoginCredential.Label) };
    private readonly PasswordBox loginPassword = new();
    private readonly CheckBox loginConfirmed = new() { Content = "Select a loaded login credential before confirming revoke", MinHeight = 44 };
    private readonly TextBlock loginState = new() { Text = "Login credentials · explicitly Load; physical devices are not attested", TextWrapping = TextWrapping.Wrap };
    private Button? loginLoad, loginNext, loginRevoke;
    private LoginPage? loadedLogins;
    private LoginCredential? selectedLogin;
    private bool loginReloadRequired, resettingLogins;
    private long loginSerial, loginsLoadedAt;
    private Guid? loginBusyOwner;
    private CancellationTokenSource? loginCancellation;
    private sealed record LoginTicket(ApiClient Client, Guid Identity, Guid Generation, long Serial);
    private sealed record LoginWork(LoginTicket Ticket, Guid Owner, CancellationTokenSource Cancellation);
    private void AddLoginInventory(Panel parent)
    {
        parent.Children.Add(new TextBlock { Text = "Account login credentials · source only", FontSize = 22, Margin = new Thickness(0, 16, 0, 4) });
        parent.Children.Add(new TextBlock { Text = "This lists account cookie/bearer credentials, not attested physical devices, hardware or locations. Each explicit page replaces up to 50 rows. Changes between pages can remove or omit rows; Refresh starts again. No session or workspace selection is required. Stop all local capture before account management.", TextWrapping = TextWrapping.Wrap });
        var actions = new WrapPanel();
        loginLoad = LoginButton("Load / Refresh login credentials", () => LoadLoginPage(false));
        loginNext = LoginButton("Next login credentials", () => LoadLoginPage(true));
        actions.Children.Add(loginLoad); actions.Children.Add(loginNext);
        actions.Children.Add(LoginButton("Cancel login request and clear", () => { CancelLogins(); return Task.CompletedTask; }, true)); parent.Children.Add(actions);
        AddField(parent, "Loaded login credentials (select one row; unknown creation time is shown explicitly)", loginRows);
        AutomationProperties.SetName(loginConfirmed, "Confirm revoke of the exact selected login credential"); parent.Children.Add(loginConfirmed);
        AddField(parent, "Current account password (secure input; cleared immediately on submit)", loginPassword);
        parent.Children.Add(new TextBlock { Text = "Revoke affects only the selected credential and tracks issued by it. Revoking the current credential signs out this account here. Other credentials and their collectors remain signed in. A failed or timed-out request may have committed: explicitly Refresh; no automatic retry or password save.", TextWrapping = TextWrapping.Wrap });
        loginRevoke = LoginButton("Revoke selected login credential", RevokeSelectedLogin); parent.Children.Add(loginRevoke); parent.Children.Add(loginState);
        loginRows.SelectionChanged += (_, _) =>
        {
            if (resettingLogins) return;
            loginConfirmed.IsChecked = false; loginPassword.Clear(); selectedLogin = null;
            if (loginRows.SelectedItem is LoginCredential row && loadedLogins?.Logins.Any(item => ReferenceEquals(item, row)) == true) selectedLogin = row;
            loginConfirmed.Content = selectedLogin == null ? "Select a loaded login credential before confirming revoke" :
                "I confirm revoke only " + selectedLogin.LoginId + (selectedLogin.IsCurrent ? " · current credential (sign out here)" : " · other credential");
            UpdateLoginControls();
        };
        loginConfirmed.Checked += (_, _) => UpdateLoginControls(); loginConfirmed.Unchecked += (_, _) => UpdateLoginControls();
        loginPassword.PasswordChanged += (_, _) => UpdateLoginControls();
        UpdateLoginControls();
    }
    private bool LoginIdle() => !closing && !busy && !TracksBusy() && contentBusyOwner == null && managementBusyOwner == null &&
        exportCancellation == null && loginBusyOwner == null;
    private Button LoginButton(string label, Func<Task> action, bool escape = false)
    {
        var button = new Button { Content = label, MinHeight = 44, Padding = new Thickness(12, 6, 12, 6), Margin = new Thickness(0, 6, 8, 8) };
        AutomationProperties.SetName(button, label);
        button.Click += async (_, _) =>
        {
            if (closing || (!escape && !LoginIdle())) return;
            var client = api; var identity = uiIdentity;
            try { await action(); }
            catch { loginPassword.Clear(); if (!closing && ReferenceEquals(api, client) && uiIdentity == identity) loginState.Text = "Invalid login selection or password · explicitly Refresh before another revoke; no request retry"; }
            UpdateExportControls();
        };
        return button;
    }
    private void ClearLoginRows()
    {
        loadedLogins = null; selectedLogin = null; loginReloadRequired = false; loginPassword.Clear(); loginConfirmed.IsChecked = false;
        resettingLogins = true;
        try { loginRows.ItemsSource = null; loginRows.SelectedIndex = -1; }
        finally { resettingLogins = false; }
        loginConfirmed.Content = "Select a loaded login credential before confirming revoke";
    }
    private void CancelLogins()
    {
        loginSerial++; var pending = loginCancellation; loginCancellation = null; var owner = loginBusyOwner; loginBusyOwner = null;
        pending?.Cancel(); api?.CancelLogins();
        if (owner.HasValue && busyTicket == owner.Value) busy = false;
        ClearLoginRows(); loginState.Text = "Login list and password cleared · explicit Load required; no request made"; UpdateLoginControls();
    }
    private bool LoginPasswordPresent() { using var secure = loginPassword.SecurePassword; return secure.Length > 0; }
    private void UpdateLoginControls()
    {
        var idle = LoginIdle() && api != null; var fresh = loadedLogins != null && LoginInventory.IsFresh(loginsLoadedAt) && !loginReloadRequired;
        if (loginLoad != null) loginLoad.IsEnabled = idle;
        if (loginNext != null) loginNext.IsEnabled = idle && fresh && loadedLogins?.NextAfter != null;
        loginRows.IsEnabled = idle && fresh; loginPassword.IsEnabled = idle && fresh && selectedLogin != null;
        loginConfirmed.IsEnabled = idle && fresh && selectedLogin != null;
        if (loginRevoke != null) loginRevoke.IsEnabled = idle && fresh && selectedLogin != null && loginConfirmed.IsChecked == true && LoginPasswordPresent();
    }
    private LoginWork BeginLoginWork()
    {
        if (!LoginIdle() || api == null) throw new LoginInventoryException(LoginInventoryStatus.InvalidRequest);
        var cancellation = new CancellationTokenSource(); var owner = Guid.NewGuid(); loginCancellation = cancellation; loginBusyOwner = owner;
        busyTicket = owner; busy = true;
        var ticket = new LoginTicket(api, uiIdentity, api.ScopeGeneration, ++loginSerial);
        UpdateExportControls(); return new LoginWork(ticket, owner, cancellation);
    }
    private bool MatchesLoginIdentity(LoginTicket ticket) => !closing && ReferenceEquals(api, ticket.Client) && uiIdentity == ticket.Identity;
    private bool CurrentLoginWork(LoginWork work) => MatchesLoginIdentity(work.Ticket) && work.Ticket.Client.ScopeGeneration == work.Ticket.Generation &&
        loginSerial == work.Ticket.Serial && !work.Cancellation.IsCancellationRequested;
    private void FinishLoginWork(LoginWork work)
    {
        if (ReferenceEquals(loginCancellation, work.Cancellation)) loginCancellation = null;
        if (loginBusyOwner == work.Owner) { loginBusyOwner = null; if (busyTicket == work.Owner) busy = false; }
        work.Cancellation.Dispose(); UpdateExportControls();
    }
    private Task ClearLoginAccountUi(LoginTicket ticket)
    {
        // Called only with producer clearance after API instance + UI identity checks, before any cleanup await.
        ClearCaptionState(); selectedSessionId = null; ClearDirectoryUi(true); password.Clear();
        foreach (var track in new[] { mic, system }) { track.Starting?.Cancel(); track.Source?.RequestStopForFailure("Account login credential revoked or expired"); }
        status.Text = "Login required · account directories, captions, content, export and login list cleared; capture stopped";
        return StopAll();
    }
    private async Task LoadLoginPage(bool next)
    {
        var previous = loadedLogins;
        if (next && (previous?.NextAfter == null || loginReloadRequired)) throw new LoginInventoryException(LoginInventoryStatus.ReloadRequired);
        var work = BeginLoginWork(); ClearLoginRows(); UpdateExportControls();
        try
        {
            var page = await work.Ticket.Client.ListLoginsAsync(next ? previous : null, next, work.Cancellation.Token);
            if (!CurrentLoginWork(work)) return;
            loadedLogins = page; loginsLoadedAt = Stopwatch.GetTimestamp(); loginRows.ItemsSource = page.Logins; loginRows.SelectedIndex = -1;
            loginState.Text = "Loaded " + page.Logins.Count + " login credentials · select and confirm one exact target; Refresh is explicit";
        }
        catch (ApiHttpException error)
        {
            if (!MatchesLoginIdentity(work.Ticket)) return;
            if (error.StatusCode == 401 && error.ClearedGeneration == work.Ticket.Client.ScopeGeneration) { await ClearLoginAccountUi(work.Ticket); return; }
            if (CurrentLoginWork(work)) loginState.Text = "Login credential request rejected · explicitly Load again";
        }
        catch (LoginInventoryException error) { if (CurrentLoginWork(work)) loginState.Text = LoginFailure(error.Status); }
        catch { if (CurrentLoginWork(work)) loginState.Text = "Login list canceled or unavailable · explicitly Load again; no automatic retry"; }
        finally { FinishLoginWork(work); }
    }
    private Task RevokeSelectedLogin()
    {
        // This method is deliberately synchronous: only the bounded serialized body crosses an await.
        var enteredPassword = loginPassword.Password; loginPassword.Clear(); var confirmed = loginConfirmed.IsChecked == true;
        var needsReload = loginReloadRequired; loginConfirmed.IsChecked = false; loginReloadRequired = true;
        LoginWork? work = null;
        try
        {
            var loaded = loadedLogins ?? throw new LoginInventoryException(LoginInventoryStatus.ReloadRequired);
            var selected = selectedLogin ?? throw new LoginInventoryException(LoginInventoryStatus.InvalidRequest);
            if (needsReload || !confirmed || !LoginInventory.IsFresh(loginsLoadedAt) || !loaded.Logins.Any(row => ReferenceEquals(row, selected)))
                throw new LoginInventoryException(LoginInventoryStatus.InvalidRequest);
            work = BeginLoginWork();
            var request = work.Ticket.Client.RevokeLoginAsync(loaded, selected, enteredPassword, confirmed, work.Cancellation.Token);
            return CompleteLoginRevoke(work, request);
        }
        catch { if (work != null) FinishLoginWork(work); UpdateLoginControls(); throw; }
        finally { enteredPassword = string.Empty; }
    }
    private async Task CompleteLoginRevoke(LoginWork work, Task<LoginRevocation> request)
    {
        try
        {
            var result = await request;
            // Account API + UI identity FIRST, then private producer proof; never gate self-cleanup on SID or cancellation.
            if (!MatchesLoginIdentity(work.Ticket)) return;
            if (result.RequiresLogin && work.Ticket.Client.TakeLoginClearance(result, work.Ticket.Generation) is Guid cleared &&
                cleared == work.Ticket.Client.ScopeGeneration) { await ClearLoginAccountUi(work.Ticket); return; }
            if (!CurrentLoginWork(work)) return;
            ClearLoginRows(); loginState.Text = "Selected login credential revoked · " + result.RevokedTracks + " tracks ended; explicitly Refresh to load another target";
        }
        catch (ApiHttpException error)
        {
            if (!MatchesLoginIdentity(work.Ticket)) return;
            if (error.StatusCode == 401 && error.ClearedGeneration == work.Ticket.Client.ScopeGeneration) { await ClearLoginAccountUi(work.Ticket); return; }
            if (CurrentLoginWork(work)) loginState.Text = "Revoke outcome unconfirmed · explicitly Refresh; no automatic retry";
        }
        catch (LoginInventoryException error) { if (CurrentLoginWork(work)) loginState.Text = LoginFailure(error.Status); }
        catch { if (CurrentLoginWork(work)) loginState.Text = "Revoke outcome unconfirmed · explicitly Refresh; it may have committed. Password discarded; no automatic retry"; }
        finally { FinishLoginWork(work); }
    }
    private static string LoginFailure(LoginInventoryStatus status) => status switch
    {
        LoginInventoryStatus.WrongPassword => "Current password was not accepted · this login remains signed in; explicitly Refresh before another revoke",
        LoginInventoryStatus.NotFound => "Selected login credential is no longer available · explicitly Refresh; this account remains signed in",
        LoginInventoryStatus.Conflict => "Account security changed · revoke blocked until explicit Refresh",
        LoginInventoryStatus.TooLarge => "Login inventory limit or response size exceeded · request not displayed; explicitly Refresh",
        LoginInventoryStatus.InvalidRequest => "Invalid loaded selection, confirmation or current password · explicitly Refresh",
        _ => "Login credential response or outcome unconfirmed · explicitly Refresh; no automatic retry"
    };
}
