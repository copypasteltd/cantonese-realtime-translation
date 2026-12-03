using System.Diagnostics;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using CantoneseCaption.Windows.Native;
namespace CantoneseCaption.Windows;

public sealed partial class MainWindow
{
    private readonly ComboBox captureGateAction = new() { MinHeight = 44, ItemsSource = new[] { "Pause new tracks", "Resume new-track admission" }, SelectedIndex = -1 };
    private readonly CheckBox captureGateConfirm = new() { Content = "I explicitly confirm this stop-first new-track policy change.", MinHeight = 44 };
    private readonly TextBox captureGateDocument = ContentTextBox(true);
    private readonly TextBlock captureGateState = new() { Text = "Capture gate · explicit Load only; source only / not_built", TextWrapping = TextWrapping.Wrap };
    private Button? captureGateLoad, captureGateSave;
    private CaptureGateDocument? loadedCaptureGate;
    private bool captureGateReloadRequired;
    private long captureGateSerial, captureGateLoadedAt;
    private Guid? captureGateBusyOwner;
    private CancellationTokenSource? captureGateCancellation;
    private sealed record CaptureGateTicket(ApiClient Client, Guid Identity, Guid Credential, Guid Resource, string Tenant, string Sid, long Directory, long Serial);
    private void AddCaptureGate(Panel parent)
    {
        // Deliberately outside the owner-only content/management cards: controller needs read AND control, not ownership.
        parent.Children.Add(new TextBlock { Text = "Stop-first new-track admission · source only", FontSize = 22, Margin = new Thickness(0, 16, 0, 4) });
        parent.Children.Add(new TextBlock { Text = "Read + control required. Stop and settle every track before Save. This changes NEW tracks only: not live pause, handoff or resume of an old stream. Resume never starts a microphone, asks permission or grants capture. Explicit Refresh subtitle snapshot revalidates capture after Save. No model readiness is required for this policy.", TextWrapping = TextWrapping.Wrap });
        var actions = new WrapPanel();
        captureGateLoad = CaptureGateButton("Load / Reload capture gate", LoadCaptureGate);
        captureGateSave = CaptureGateButton("Save capture gate", SaveCaptureGate);
        actions.Children.Add(captureGateLoad); actions.Children.Add(captureGateSave);
        actions.Children.Add(CaptureGateButton("Cancel capture gate and clear", () => { CancelCaptureGate(); return Task.CompletedTask; }, true)); parent.Children.Add(actions);
        AddField(parent, "New-track admission action (explicit choice)", captureGateAction);
        AutomationProperties.SetName(captureGateConfirm, "Confirm stop-first new-track capture gate change"); parent.Children.Add(captureGateConfirm);
        AddField(parent, "Loaded policy / verified receipt (read-only; independent gate version)", captureGateDocument); parent.Children.Add(captureGateState);
        captureGateAction.SelectionChanged += (_, _) => { captureGateConfirm.IsChecked = false; UpdateCaptureGateControls(); };
        captureGateConfirm.Checked += (_, _) => UpdateCaptureGateControls(); captureGateConfirm.Unchecked += (_, _) => UpdateCaptureGateControls();
        UpdateCaptureGateControls();
    }
    private bool CaptureGateIdle() => !closing && !busy && !TracksBusy() && !snapshotPending && contentBusyOwner == null &&
        managementBusyOwner == null && loginBusyOwner == null && exportCancellation == null && captureGateBusyOwner == null;
    private bool CaptureGateScoped() => api != null && Uri.TryCreate(origin.Text.Trim(), UriKind.Absolute, out var configured) && configured == api.Origin &&
        selectedTenantId != null && selectedSessionId != null && api.DirectoryReady &&
        api.ActiveTenantId == selectedTenantId && api.SessionId == selectedSessionId;
    private bool? CaptureGateTarget() => captureGateAction.SelectedIndex switch { 0 => true, 1 => false, _ => null };
    private Button CaptureGateButton(string label, Func<Task> action, bool escape = false)
    {
        var button = new Button { Content = label, MinHeight = 44, Padding = new Thickness(12, 6, 12, 6), Margin = new Thickness(0, 6, 8, 8) };
        AutomationProperties.SetName(button, label);
        button.Click += async (_, _) =>
        {
            if (closing || (!escape && !CaptureGateIdle())) return;
            var client = api; var identity = uiIdentity;
            try { await action(); }
            catch { if (!closing && ReferenceEquals(api, client) && uiIdentity == identity) captureGateState.Text = "Capture gate unavailable · verify scope, read + control and the labelled confirmation; explicitly Load again. No automatic retry."; }
            UpdateExportControls();
        };
        return button;
    }
    private void UpdateCaptureGateControls()
    {
        if (loadedCaptureGate != null && (!CaptureGateScoped() || api?.CaptureGateAuthorityAvailable != true)) { CancelCaptureGate(); return; }
        var idle = CaptureGateIdle(); var scoped = CaptureGateScoped(); var target = CaptureGateTarget();
        var fresh = loadedCaptureGate != null && CaptureGate.Fresh(captureGateLoadedAt, 300) && !captureGateReloadRequired;
        if (captureGateLoad != null) captureGateLoad.IsEnabled = idle && scoped && api!.CanReadCaptureGate;
        captureGateAction.IsEnabled = captureGateConfirm.IsEnabled = idle && scoped && fresh;
        if (captureGateSave != null) captureGateSave.IsEnabled = idle && scoped && fresh && api!.CanWriteCaptureGate &&
            target.HasValue && target.Value != loadedCaptureGate!.Paused && loadedCaptureGate.Version <= CaptureGate.MaxExpectedVersion && captureGateConfirm.IsChecked == true;
    }
    private void CancelCaptureGate()
    {
        // Only this operation and its draft are cleared; an old finally cannot unlock a successor.
        captureGateSerial++; var pending = captureGateCancellation; captureGateCancellation = null;
        var owner = captureGateBusyOwner; captureGateBusyOwner = null;
        pending?.Cancel(); api?.CancelCaptureGate();
        if (owner.HasValue && busyTicket == owner.Value) busy = false;
        loadedCaptureGate = null; captureGateReloadRequired = false; captureGateConfirm.IsChecked = false;
        captureGateAction.SelectedIndex = -1; captureGateDocument.Clear();
        captureGateState.Text = "Capture gate cleared · explicit Load required; no request made"; UpdateCaptureGateControls();
    }
    private void ObserveCaptureGateAuthority()
    {
        // Ordinary unchanged snapshots never rebase the gate version, action or confirmation.
        var access = api?.SelectedAccess;
        if (!CaptureGateScoped() || api?.CaptureGateAuthorityAvailable != true || !CaptureGate.ReadControl(access) || !CaptureGate.Unexpired(access)) CancelCaptureGate();
    }
    private bool MatchesCaptureGateClient(CaptureGateTicket ticket) => !closing && ReferenceEquals(api, ticket.Client);
    private bool MatchesCaptureGateResource(CaptureGateTicket ticket) => MatchesCaptureGateClient(ticket) && uiIdentity == ticket.Identity &&
        selectedTenantId == ticket.Tenant && selectedSessionId == ticket.Sid && directorySerial == ticket.Directory;
    private bool CurrentCaptureGate(CaptureGateTicket ticket, Guid owner, CancellationToken token) => MatchesCaptureGateResource(ticket) &&
        !token.IsCancellationRequested && captureGateBusyOwner == owner && captureGateSerial == ticket.Serial &&
        ticket.Client.CredentialGeneration == ticket.Credential && ticket.Client.ScopeGeneration == ticket.Resource &&
        ticket.Client.DirectoryReady && ticket.Client.ActiveTenantId == ticket.Tenant && ticket.Client.SessionId == ticket.Sid;
    private async Task RunCaptureGate(bool save, Func<CaptureGateTicket, Guid, CancellationToken, Task> action)
    {
        if (!CaptureGateIdle() || !CaptureGateScoped() || api == null || !api.CanReadCaptureGate || (save && !api.CanWriteCaptureGate))
            throw new CaptureGateException(CaptureGateStatus.Busy);
        var client = api; var tenant = selectedTenantId!; var sid = selectedSessionId!;
        using var cancellation = new CancellationTokenSource(); captureGateCancellation = cancellation;
        var owner = Guid.NewGuid(); captureGateBusyOwner = owner; busyTicket = owner; busy = true;
        var ticket = new CaptureGateTicket(client, uiIdentity, client.CredentialGeneration, client.ScopeGeneration, tenant, sid, directorySerial, ++captureGateSerial);
        if (save) { captureGateReloadRequired = true; captureGateConfirm.IsChecked = false; }
        captureGateState.Text = save ? "One confirmed stop-first policy POST pending · no automatic retry" : "Explicit bounded gate Load pending"; UpdateExportControls();
        try { await action(ticket, owner, cancellation.Token); }
        catch (CaptureGateAuthorityException error)
        {
            // Credential/API-instance first, NOT display identity, SID, token, busy owner or operation cancellation.
            if (!MatchesCaptureGateClient(ticket)) return;
            if (error.StatusCode == 401)
            {
                if (client.TakeCaptureGateClearance(error, ticket.Credential, ticket.Resource, ticket.Tenant, ticket.Sid))
                    await InvalidateCaptionScope(client, "Login required · capture gate and all private account state cleared; owned capture stopped");
                return;
            }
            // Producer may already have cleared selectedAccess/cancelled its nonce. Consume its private proof under the full parent resource identity.
            if (!MatchesCaptureGateResource(ticket) || !client.TakeCaptureGateClearance(error, ticket.Credential, ticket.Resource, ticket.Tenant, ticket.Sid)) return;
            await InvalidateCaptionScope(client, "Capture gate forbidden, missing or expired · private state cleared; select an authorized session");
        }
        catch (CaptureGateException error)
        {
            if (!CurrentCaptureGate(ticket, owner, cancellation.Token)) return;
            captureGateState.Text = error.Status == CaptureGateStatus.Conflict
                ? "Capture gate conflict or stop required · loaded version retained; Save blocked until explicit Load. No automatic GET or retry."
                : save ? "Save unavailable or uncertain · loaded version retained; Save blocked until explicit Load; the server may have applied it."
                : "Gate unavailable · explicitly Refresh selected metadata if stale, then Load again. No response body displayed.";
        }
        catch
        {
            if (!CurrentCaptureGate(ticket, owner, cancellation.Token)) return;
            captureGateState.Text = save ? "Save outcome uncertain · server may have applied it. Loaded version retained; Save blocked until explicit Load. No retry."
                : "Gate Load failed or cancelled · explicitly Load again; no response body displayed.";
        }
        finally
        {
            if (captureGateBusyOwner == owner) { captureGateBusyOwner = null; if (busyTicket == owner) busy = false; }
            if (ReferenceEquals(captureGateCancellation, cancellation)) captureGateCancellation = null;
            UpdateExportControls();
        }
    }
    private Task LoadCaptureGate()
    {
        if (!CaptureGateIdle()) throw new CaptureGateException(CaptureGateStatus.Busy);
        CancelCaptureGate(); // Reset confirmation and opaque baseline before any await; never from mount/poll/login.
        return RunCaptureGate(false, async (ticket, owner, token) =>
        {
            var next = await ticket.Client.LoadCaptureGateAsync(token);
            if (!CurrentCaptureGate(ticket, owner, token)) return;
            loadedCaptureGate = next; captureGateLoadedAt = Stopwatch.GetTimestamp(); captureGateReloadRequired = false; captureGateConfirm.IsChecked = false;
            captureGateDocument.Text = DescribeCaptureGate(next);
            captureGateState.Text = "Policy loaded explicitly · choose a different action and confirm. Completed sessions are read-only. No capture source was started.";
        });
    }
    private Task SaveCaptureGate()
    {
        var loaded = loadedCaptureGate ?? throw new CaptureGateException(CaptureGateStatus.ReloadRequired);
        var target = CaptureGateTarget(); var confirmed = captureGateConfirm.IsChecked == true;
        if (captureGateReloadRequired || !CaptureGate.Fresh(captureGateLoadedAt, 300) || !target.HasValue || !confirmed || target.Value == loaded.Paused || loaded.Version > CaptureGate.MaxExpectedVersion)
            throw new CaptureGateException(CaptureGateStatus.InvalidRequest);
        return RunCaptureGate(true, async (ticket, owner, token) =>
        {
            var saved = await ticket.Client.SaveCaptureGateAsync(loaded, target.Value, confirmed, token);
            if (!CurrentCaptureGate(ticket, owner, token)) return;
            captureGateDocument.Text = "Loaded baseline:\r\n" + DescribeCaptureGate(loaded) + "\r\n\r\nVerified server receipt:\r\n" + DescribeCaptureGate(saved);
            captureGateState.Text = "Server confirmed independent gate version " + saved.Version + " · Save blocked until explicit Load. Capture authority invalidated until real Refresh; Resume did not start a source.";
        });
    }
    private static string DescribeCaptureGate(CaptureGateDocument value) => "Session: " + value.SessionId + "\r\nPaused: " + value.Paused +
        "\r\nIndependent gate version: " + value.Version + "\r\nScope: " + value.Scope + "\r\nRequires explicit NEW Start: true\r\nApplies after ALL tracks ended: true";
}
