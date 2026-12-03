using System.Diagnostics;
using System.IO;
using Microsoft.Win32;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Threading;
using CantoneseCaption.Windows.Native;
namespace CantoneseCaption.Windows;
public sealed partial class MainWindow : Window
{
    private sealed class TrackUi
    {
        public readonly string Type;
        public readonly ComboBox Devices = new() { MinHeight = 44, MinWidth = 300 };
        public readonly TextBlock State = new() { Text = "Stopped · no endpoint selected", TextWrapping = TextWrapping.Wrap };
        public readonly ProgressBar Meter = new() { Minimum = 0, Maximum = 1, Height = 16 };
        public WasapiSource? Source;
        public AudioStream? Stream;
        public CancellationTokenSource? Starting;
        public Task? StopTask;
        public long Samples;
        public double Peak;
        public TrackUi(string type) { Type = type; }
    }
    private readonly TrackUi mic = new("mic"), system = new("system");
    private readonly DispatcherTimer timer = new() { Interval = TimeSpan.FromSeconds(1) };
    private readonly TextBlock status = new() { Text = "SOURCE ONLY · not_built / all device and network behavior unverified", TextWrapping = TextWrapping.Wrap };
    private readonly TextBox origin = new() { Text = "http://127.0.0.1:18930" }, email = new();
    private readonly TextBox transcript = new() { IsReadOnly = true, AcceptsReturn = true, MinHeight = 150, TextWrapping = TextWrapping.Wrap, VerticalScrollBarVisibility = ScrollBarVisibility.Auto };
    private readonly PasswordBox password = new();
    private readonly CheckBox consent = new() { Content = "I authorize the selected source capture (upload only with Start upload).", Margin = new Thickness(0, 12, 0, 8) };
    private ApiClient? api;
    private bool busy, closing;
    private Guid busyTicket = Guid.NewGuid();
    private readonly ComboBox workspacePicker = new() { MinHeight = 44, DisplayMemberPath = nameof(WorkspaceEntry.Label) };
    private readonly ComboBox sessionPicker = new() { MinHeight = 44, DisplayMemberPath = nameof(SessionMetadata.Label) };
    private readonly TextBlock directoryState = new() { Text = "Workspace unknown · log in, then explicitly Refresh workspaces", TextWrapping = TextWrapping.Wrap };
    private long directorySerial;
    private string? selectedTenantId;
    private sealed record DirectoryTicket(ApiClient Client, Guid Identity, long Serial, Guid Generation, string? Tenant);
    private readonly ComboBox exportFormat = new() { MinHeight = 44, ItemsSource = Enum.GetValues<TranscriptFormat>(), SelectedIndex = 0 };
    private readonly ComboBox exportEdition = new() { MinHeight = 44, ItemsSource = Enum.GetValues<TranscriptEdition>(), SelectedIndex = 0 };
    private Button? exportButton, exportCancelButton;
    private CancellationTokenSource? exportCancellation;
    private TranscriptExportReceipt? exportReceipt;
    private long exportSerial;
    private sealed record ExportTicket(ApiClient Client, Guid Identity, Guid Generation, string Tenant, string Sid, long Serial, long DirectorySerial);
    private readonly ComboBox contentSegments = new() { MinHeight = 44 };
    private readonly TextBox contentSegmentId = new(), contentQuery = new();
    private readonly TextBox contentMachine = ContentTextBox(true), contentHistoryText = ContentTextBox(true), contentHumanHistory = ContentTextBox(true);
    private readonly TextBox contentSource = ContentTextBox(true), contentTranslation = ContentTextBox(true), contentReason = ContentTextBox(true);
    private readonly TextBlock contentState = new() { Text = "Owner content · explicit selection/load only; no background review requests", TextWrapping = TextWrapping.Wrap };
    private readonly List<Button> contentActions = new();
    private Button? contentSave, contentPrevious, contentNext;
    private Button? machineHistoryPrevious, machineHistoryNext, humanHistoryPrevious, humanHistoryNext;
    private CancellationTokenSource? contentCancellation;
    private TranscriptHistory? loadedHistory;
    private TranscriptSearchPage? contentPage;
    private string? contentSegment;
    private long contentSerial, contentSelectionSerial;
    private object? contentBusyOwner;
    private bool contentConflict, contentReloadRequired;
    private sealed record ContentTicket(ApiClient Client, Guid Identity, Guid Generation, string Tenant, string Sid,
        string? Segment, long Serial, long SelectionSerial, long DirectorySerial);
    private readonly CaptionProjection captions = new();
    private readonly CaptionChangeFeed captionChanges = new();
    private readonly long captionClockOrigin = Stopwatch.GetTimestamp();
    private object? snapshotBusyOwner;
    private CancellationTokenSource? snapshotCancellation;
    private TimeSpan CaptionNow() => Stopwatch.GetElapsedTime(captionClockOrigin);
    private void ResetCaptionChangeFeed()
    {
        captionChanges.Reset(); snapshotCancellation?.Cancel();
    }
    private string? selectedSessionId;
    private Guid uiIdentity = Guid.NewGuid();
    private long snapshotSerial, lastSnapshotAt;
    private bool snapshotPending, snapshotAttempted;
    private sealed record SnapshotTicket(ApiClient Client, string Sid, Guid UiIdentity, long Serial, Guid ApiGeneration, bool Automatic)
    {
        public string? Tenant { get; init; }
        public long DirectorySerial { get; init; }
        public Guid Credential { get; init; }
    }
    public MainWindow()
    {
        Title = "粤语字幕 · Windows dual-track source preview"; Width = 880; Height = 900; MinWidth = 640; MinHeight = 600;
        FontSize = 16; Background = Brushes.White; Foreground = Brushes.Black;
        var panel = new StackPanel { Margin = new Thickness(24) };
        panel.Children.Add(new TextBlock { Text = "Windows audio workspace", FontSize = 28, FontWeight = FontWeights.SemiBold });
        panel.Children.Add(new TextBlock { Text = "Mic and selected speaker loopback are independent tracks. No playback, auto-fallback, or fake captions. Loopback captures all audio rendered to that endpoint, not just a meeting app.", TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 8, 0, 10) });
        AddField(panel, "API origin (HTTPS; HTTP loopback only)", origin); AddField(panel, "Email", email); AddField(panel, "Password (memory only)", password);
        var identity = new WrapPanel();
        identity.Children.Add(ActionButton("Login", Login)); identity.Children.Add(ActionButton("Logout", Logout)); identity.Children.Add(ActionButton("Create session", CreateSession)); identity.Children.Add(ActionButton("Refresh subtitle snapshot", Snapshot)); panel.Children.Add(identity);
        AddField(panel, "Workspace (explicit refresh, pick, then select)", workspacePicker);
        var workspaceActions = new WrapPanel();
        workspaceActions.Children.Add(ActionButton("Refresh workspaces", RefreshWorkspaces));
        workspaceActions.Children.Add(ActionButton("Select workspace", SelectWorkspace)); panel.Children.Add(workspaceActions);
        AddField(panel, "Session (list permissions are hints; selection rechecks server)", sessionPicker);
        var sessionActions = new WrapPanel();
        sessionActions.Children.Add(ActionButton("Refresh sessions", RefreshSessions));
        sessionActions.Children.Add(ActionButton("Select session", SelectSession)); panel.Children.Add(sessionActions);
        panel.Children.Add(directoryState);
        AddField(panel, "Export format (TXT / JSON / SRT / VTT)", exportFormat);
        AddField(panel, "Export edition (Machine / Reviewed)", exportEdition);
        var exportActions = new WrapPanel();
        exportButton = ActionButton("Export (save copy)", ExportTranscript);
        exportCancelButton = ActionButton("Cancel export", () => { CancelExport(); return Task.CompletedTask; }, true);
        exportActions.Children.Add(exportButton); exportActions.Children.Add(exportCancelButton); panel.Children.Add(exportActions);
        panel.Children.Add(new TextBlock { Text = "Owner export: explicit download then choose a new local file; never overwrite. No content preview or server filename. Source only: native dialog/filesystem not verified.", TextWrapping = TextWrapping.Wrap });
        UpdateExportControls();

        AddCaptureGate(panel);
        AddTranscriptContent(panel);
        AddSessionManagement(panel);
        AddLoginInventory(panel);
        panel.Children.Add(consent);
        AddTrack(panel, mic, "Microphone · physical capture endpoint");
        AddTrack(panel, system, "System audio · WASAPI shared render loopback");
        panel.Children.Add(ActionButton("Stop ALL capture now, then drain", StopAll, true));
        panel.Children.Add(status); panel.Children.Add(new TextBlock { Text = "Authenticated server subtitle snapshot", Margin = new Thickness(0, 12, 0, 4) }); panel.Children.Add(transcript);
        panel.Children.Add(new TextBlock { Text = "Privacy: no sound device/privacy settings changed. No audio source is created on launch/login/session creation. Device removal or format change stops the affected track; choose a device and start again. Build and physical behavior remain unverified.", TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 12, 0, 0) });
        Content = new ScrollViewer { Content = panel, VerticalScrollBarVisibility = ScrollBarVisibility.Auto };
        timer.Tick += (_, _) => MeterTick();
        origin.TextChanged += (_, _) => { ResetCaptionChangeFeed(); snapshotSerial++; CancelCaptureGate(); };
        Deactivated += (_, _) => { ResetCaptionChangeFeed(); snapshotSerial++; CancelCaptureGate(); };
        Deactivated += (_, _) => CancelManagement();
        Deactivated += (_, _) => { CancelLogins(); password.Clear(); };
        Closing += async (_, e) => {
            if (closing) return; e.Cancel = true; closing = true;
            ClearCaptionState(); selectedSessionId = null; ClearDirectoryUi(true); timer.Stop();
            var client = api; api = null; client?.ClearCredentials();
            await StopAll(); client?.Dispose(); password.Clear(); Close();
        };
    }
    private void AddTrack(Panel panel, TrackUi t, string title)
    {
        var box = new StackPanel { Margin = new Thickness(0, 12, 0, 0) };
        box.Children.Add(new TextBlock { Text = title, FontWeight = FontWeights.SemiBold });
        box.Children.Add(new TextBlock { Text = AudioOutputProfile.ProcessingSummary, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 4, 0, 8) });
        AutomationProperties.SetName(t.Devices, title + " device selection"); box.Children.Add(t.Devices);
        var buttons = new WrapPanel();
        buttons.Children.Add(ActionButton("List " + t.Type + " devices", () => RefreshDevices(t)));
        buttons.Children.Add(ActionButton("Start " + t.Type + " local diagnostic", () => Start(t, false)));
        buttons.Children.Add(ActionButton("Start " + t.Type + " upload", () => Start(t, true)));
        buttons.Children.Add(ActionButton("Stop " + t.Type + " now", () => Stop(t), true));
        box.Children.Add(buttons); box.Children.Add(t.Meter); box.Children.Add(t.State); panel.Children.Add(box);
    }
    private static void AddField(Panel p, string text, Control field)
    {
        p.Children.Add(new TextBlock { Text = text, Margin = new Thickness(0, 8, 0, 4) }); field.MinHeight = 44;
        AutomationProperties.SetName(field, text); p.Children.Add(field);
    }
    private Button ActionButton(string label, Func<Task> action, bool stop = false)
    {
        var button = new Button { Content = label, MinHeight = 44, Padding = new Thickness(12, 6, 12, 6), Margin = new Thickness(0, 6, 8, 8) };
        button.Click += async (_, _) => {
            var identityAction = label is "Login" or "Logout";
            if (!stop && (closing || (label != "Logout" && captureGateBusyOwner != null) || (!identityAction && (busy || managementBusyOwner != null || contentBusyOwner != null || exportCancellation != null)))) return;
            var owner = Guid.NewGuid(); var client = api; var identity = uiIdentity;
            if (!stop) { busyTicket = owner; busy = true; }
            UpdateExportControls();
            try { await action(); }
            catch (Exception failure)
            {
                var error = failure as ApiHttpException;
                if (error == null && failure.Data["http_status"] is int code && code == 401 && failure.Data["cleared_generation"] is Guid cleared)
                    error = new ApiHttpException(401, "Login required; in-memory credentials cleared", cleared);
                if (client != null && error != null && ReferenceEquals(api, client) && !closing &&
                    (error.StatusCode == 401 ? error.ClearedGeneration == client.ScopeGeneration : error.RequestGeneration == client.ScopeGeneration))
                {
                    if (error.StatusCode == 403) client.InvalidateDirectory();
                    if (error.StatusCode is 401 or 403 or 404 or 410)
                        await InvalidateCaptionScope(client, error.StatusCode == 401 ? "Login required · all account directories/captions cleared" : "Resource unavailable · refresh workspaces or select an authorized session");
                }
                else if (!closing && busyTicket == owner && (ReferenceEquals(api, client) || identity == uiIdentity))
                    status.Text = "Action failed · verify selection and server permissions. No credentials or response body logged; no automatic retry.";
            }
            finally { if (!stop && busyTicket == owner) busy = false; }
            UpdateExportControls();
        }; return button;
    }
    private Task RefreshDevices(TrackUi t)
    {
        if (t.Source != null || t.Starting != null || t.StopTask != null) throw new InvalidOperationException("Stop this track before choosing");
        t.Devices.ItemsSource = WasapiSource.ListEndpoints(t.Type); t.Devices.SelectedIndex = -1;
        t.State.Text = "Choose a concrete endpoint; listing did not start capture."; return Task.CompletedTask;
    }
    private void ClearCaptionState()
    {
        ResetCaptionChangeFeed();
        CancelCaptureGate(); CancelLogins(); CancelManagement(); CancelContent(); CancelExport();
        uiIdentity = Guid.NewGuid(); snapshotSerial++; captions.Clear(); transcript.Clear();
    }
    private void DropLiveCaptions()
    {
        ResetCaptionChangeFeed();
        snapshotSerial++; captions.DropPartials(); transcript.Text = captions.Current.Render();
    }
    private bool HasUploadingTrack() => new[] { mic, system }.Any(t => t.Source != null && t.Stream != null && t.StopTask == null);
    private void MeterTick()
    {
        if (closing) return;
        UpdateExportControls();
        foreach (var t in new[] { mic, system })
        {
            t.Source?.CheckEndpoint(); t.Meter.Value = Volatile.Read(ref t.Peak);
            if (t.Source != null && t.StopTask == null) t.State.Text = $"{t.Type}: {(t.Stream == null ? "LOCAL ONLY" : "UPLOADING")} · {Interlocked.Read(ref t.Samples):N0} PCM16k samples · peak {t.Peak:P0}";
        }
        if (!busy && HasUploadingTrack()) _ = RefreshSnapshot(true);
    }
    private void ClearDirectoryUi(bool includeWorkspaces)
    {
        CancelCaptureGate(); CancelLogins(); CancelManagement(); CancelContent(); directorySerial++; sessionPicker.ItemsSource = null; sessionPicker.SelectedIndex = -1;
        directoryState.Text = "Session not selected · refresh/select an authorized session";
        if (includeWorkspaces)
        {
            selectedTenantId = null; workspacePicker.ItemsSource = null; workspacePicker.SelectedIndex = -1;
            directoryState.Text = "Workspace unknown · explicitly Refresh workspaces; no session/capture requests allowed";
        }
    }
    private DirectoryTicket DirectoryScope(ApiClient client) => new(client, uiIdentity, ++directorySerial, client.ScopeGeneration, client.ActiveTenantId);
    private bool OwnsDirectory(DirectoryTicket ticket) => !closing && ReferenceEquals(api, ticket.Client) &&
        uiIdentity == ticket.Identity && directorySerial == ticket.Serial;
    private bool CurrentDirectory(DirectoryTicket ticket) => OwnsDirectory(ticket) && ticket.Client.DirectoryReady &&
        ticket.Client.ScopeGeneration == ticket.Generation && ticket.Client.ActiveTenantId == ticket.Tenant;
    private void ApplyWorkspaces(WorkspaceView view)
    {
        selectedTenantId = view.ActiveTenantId; workspacePicker.ItemsSource = view.Workspaces;
        workspacePicker.SelectedItem = view.Workspaces.FirstOrDefault(row => row.Id == view.ActiveTenantId);
        directoryState.Text = "Server reports active workspace · " + (workspacePicker.SelectedItem as WorkspaceEntry)?.Name +
            " · recovery home may still require explicit Select workspace; then Refresh sessions";
    }
    private async Task RefreshWorkspaces()
    {
        var client = api ?? throw new InvalidOperationException("Login first");
        ClearCaptionState(); selectedSessionId = null; ClearDirectoryUi(true);
        client.InvalidateDirectory();
        var stopping = StopAll(); // Synchronously requests both physical stops before any await.
        var ticket = DirectoryScope(client);
        await stopping; if (!OwnsDirectory(ticket)) return;
        var request = client.ListWorkspacesAsync(); ticket = ticket with { Generation = client.ScopeGeneration };
        var view = await request;
        if (!OwnsDirectory(ticket) || client.ScopeGeneration != ticket.Generation || !client.DirectoryReady || client.ActiveTenantId != view.ActiveTenantId) return;
        ApplyWorkspaces(view);
    }
    private async Task SelectWorkspace()
    {
        var client = api ?? throw new InvalidOperationException("Login first");
        if (workspacePicker.SelectedItem is not WorkspaceEntry selected) throw new InvalidOperationException("Refresh and pick a workspace");
        ClearCaptionState(); selectedSessionId = null; ClearDirectoryUi(true);
        client.InvalidateDirectory();
        var stopping = StopAll();
        var ticket = DirectoryScope(client);
        await stopping; if (!OwnsDirectory(ticket)) return;
        // Never short-circuit a same-id selection: recovery home may not yet be the token's selected tenant.
        var request = client.SelectWorkspaceAsync(selected.Id); ticket = ticket with { Generation = client.ScopeGeneration };
        var view = await request;
        if (!OwnsDirectory(ticket) || client.ScopeGeneration != ticket.Generation || !client.DirectoryReady || client.ActiveTenantId != view.ActiveTenantId) return;
        ApplyWorkspaces(view); // Requested id is NOT assumed selected. No automatic session request.
    }
    private async Task RefreshSessions()
    {
        var client = api ?? throw new InvalidOperationException("Login first");
        if (!client.DirectoryReady || selectedTenantId == null || client.ActiveTenantId != selectedTenantId) throw new InvalidOperationException("Refresh workspaces first");
        ClearCaptionState(); selectedSessionId = null; ClearDirectoryUi(false); client.ClearSessionSelection();
        var ticket = DirectoryScope(client); var stopping = StopAll();
        await stopping; if (!CurrentDirectory(ticket)) return;
        var view = await client.ListSessionsAsync();
        if (!CurrentDirectory(ticket) || selectedTenantId != ticket.Tenant) return;
        sessionPicker.ItemsSource = view.Sessions; sessionPicker.SelectedIndex = -1;
        directoryState.Text = "Sessions refreshed · choose then Select session; list capture flags are hints only";
    }
    private async Task SelectSession()
    {
        var client = api ?? throw new InvalidOperationException("Login first");
        if (!client.DirectoryReady || client.ActiveTenantId != selectedTenantId || sessionPicker.SelectedItem is not SessionMetadata selected)
            throw new InvalidOperationException("Refresh and choose a session first");
        ClearCaptionState(); selectedSessionId = null; client.ClearSessionSelection();
        var ticket = DirectoryScope(client); var stopping = StopAll();
        await stopping; if (!CurrentDirectory(ticket)) return;
        var request = client.SelectSessionAsync(selected.Id); ticket = ticket with { Generation = client.ScopeGeneration };
        var snapshot = await request;
        if (!CurrentDirectory(ticket) || selectedTenantId != ticket.Tenant || client.SessionId != selected.Id) return;
        var next = captions.Accept(snapshot, selected.Id);
        selectedSessionId = selected.Id; transcript.Text = next.Render();
        directoryState.Text = client.SelectedAccess!.Metadata.Label;
        status.Text = client.SelectedAccess.Quality;
    }
    private async Task Login()
    {
        ClearCaptionState(); selectedSessionId = null;
        ClearDirectoryUi(true);
        var identity = uiIdentity;
        var previous = api; api = null; previous?.ClearCredentials();
        await StopAll(); previous?.Dispose(); if (closing || identity != uiIdentity) return;
        var client = new ApiClient(origin.Text.Trim()); api = client;
        try
        {
            await client.LoginAsync(email.Text.Trim(), password.Password);
            if (!closing && ReferenceEquals(api, client) && identity == uiIdentity) status.Text = "Logged in · bearer only in memory · explicitly Refresh workspaces; no automatic network/capture";
        }
        finally { if (identity == uiIdentity && ReferenceEquals(api, client)) password.Clear(); }
    }
    private async Task Logout()
    {
        ClearCaptionState(); selectedSessionId = null;
        ClearDirectoryUi(true); var identity = uiIdentity;
        var client = api; api = null;
        // LogoutAsync invalidates in-memory credentials synchronously before its first await.
        var logout = client?.LogoutAsync() ?? Task.CompletedTask;
        try { await StopAll(); await logout; }
        finally { client?.Dispose(); if (identity == uiIdentity) password.Clear(); }
        if (!closing && identity == uiIdentity && api == null) status.Text = "Logged out · workspace/session directories and captions cleared";
    }
    private async Task CreateSession()
    {
        if (api == null || !api.DirectoryReady || api.ActiveTenantId != selectedTenantId || new[] { mic, system }.Any(t => t.Source != null || t.Starting != null || t.StopTask != null)) throw new InvalidOperationException("Stop tracks first");
        ClearCaptionState(); selectedSessionId = null;
        ClearDirectoryUi(false);
        var client = api; var ticket = DirectoryScope(client);
        var request = client.CreateSessionAsync(); ticket = ticket with { Generation = client.ScopeGeneration };
        await request;
        if (!CurrentDirectory(ticket) || selectedTenantId != ticket.Tenant || client.SelectedAccess == null) return;
        selectedSessionId = client.SessionId; directoryState.Text = client.SelectedAccess.Metadata.Label;
        status.Text = client.SelectedAccess.Quality + " · session created; explicit source/start still required";
    }
    private Task Snapshot() => RefreshSnapshot(false);
    private bool MatchesUiScope(SnapshotTicket ticket) => !closing && ReferenceEquals(api, ticket.Client) &&
        uiIdentity == ticket.UiIdentity && selectedSessionId == ticket.Sid &&
        directorySerial == ticket.DirectorySerial && selectedTenantId == ticket.Tenant;
    private bool MatchesUiTicket(SnapshotTicket ticket) => MatchesUiScope(ticket) && snapshotSerial == ticket.Serial;
    private bool IsCurrentSnapshot(SnapshotTicket ticket) => MatchesUiTicket(ticket) &&
        ticket.Client.SessionId == ticket.Sid && ticket.Client.ScopeGeneration == ticket.ApiGeneration &&
        ticket.Client.DirectoryReady && ticket.Client.ActiveTenantId == ticket.Tenant &&
        (!ticket.Automatic || HasUploadingTrack());
    // Stop invalidates caption rendering, not a same-identity authorization rejection.
    private bool IsCurrentRejection(SnapshotTicket ticket, ApiHttpException error) => MatchesUiScope(ticket) &&
        (error.StatusCode == 401
            ? ticket.Client.SessionId == null && error.ClearedGeneration == ticket.Client.ScopeGeneration
            : snapshotSerial == ticket.Serial && ticket.Client.SessionId == ticket.Sid && ticket.Client.ScopeGeneration == ticket.ApiGeneration);
    private Task InvalidateCaptionScope(ApiClient client, string message)
    {
        ClearCaptionState(); selectedSessionId = null; client.ClearSessionSelection();
        ClearDirectoryUi(!client.DirectoryReady);
        // Stop both owned physical sources immediately; draining is allowed only after capture stops.
        foreach (var track in new[] { mic, system })
        {
            track.Starting?.Cancel(); track.Source?.RequestStopForFailure("Caption session authorization unavailable");
        }
        status.Text = message; return StopAll();
    }
    private async Task RefreshSnapshot(bool automatic)
    {
        if (closing || snapshotPending || captureGateBusyOwner != null || (automatic && (busy || managementBusyOwner != null ||
            contentBusyOwner != null || loginBusyOwner != null || exportCancellation != null || !HasUploadingTrack()))) return;
        var client = api; var sid = selectedSessionId;
        if (client == null || sid == null || !client.DirectoryReady || client.ActiveTenantId != selectedTenantId)
        {
            if (!automatic) status.Text = "Select/create an authenticated session before refreshing captions";
            return;
        }
        if (client.SessionId != sid) { await InvalidateCaptionScope(client, "Session scope changed · select/create a session again"); return; }
        if (automatic && snapshotAttempted && Stopwatch.GetElapsedTime(lastSnapshotAt) < TimeSpan.FromSeconds(1)) return;
        using var cancellation = new CancellationTokenSource(); snapshotCancellation = cancellation;
        var owner = new object(); snapshotBusyOwner = owner;
        snapshotPending = true; snapshotAttempted = true; lastSnapshotAt = Stopwatch.GetTimestamp();
        var ticket = new SnapshotTicket(client, sid, uiIdentity, ++snapshotSerial, client.ScopeGeneration, automatic);
        ticket = ticket with { Tenant = selectedTenantId, DirectorySerial = directorySerial, Credential = client.CredentialGeneration };
        CaptionChangeFeed.Proposal? proposal = null;
        try
        {
            if (automatic)
            {
                var after = captionChanges.Cursor;
                var page = await client.ReadCaptionEventsAsync(after, cancellation.Token);
                if (!IsCurrentSnapshot(ticket) || cancellation.IsCancellationRequested) return;
                proposal = captionChanges.Prepare(after, page, CaptionNow());
                if (!proposal.RequiresRefresh)
                {
                    // Only a whole validated quiet delta may skip GET. Captions/permissions/capture cache retain their old age.
                    captionChanges.Commit(proposal, false, CaptionNow()); return;
                }
            }
            // Manual, preflight and final refreshes always perform the existing actual full session GET.
            var contentHadEdit = TranscriptContent.CanEdit(client.SelectedAccess);
            var snapshot = await client.SnapshotAsync();
            if (!IsCurrentSnapshot(ticket)) return;
            if (!TranscriptContent.CanRead(client.SelectedAccess) || (contentHadEdit && !TranscriptContent.CanEdit(client.SelectedAccess))) CancelContent();
            ObserveManagementAuthority(); ObserveCaptureGateAuthority();
            var next = captions.Accept(snapshot, ticket.Sid);
            // A manual read can finish while local Stop is still draining and server state is live.
            // Validate every row first, then suppress both live collections before display.
            if (new[] { mic, system }.Any(track => track.StopTask != null))
            {
                captions.DropPartials(); next = captions.Current;
            }
            transcript.Text = next.Render();
            status.Text = client.SelectedAccess!.Quality + " · temporary original text is not translated/final";
            if (HasUploadingTrack() && !client.CaptureAllowed)
            {
                DropLiveCaptions();
                var stopping = StopAll(); // Stops physical tracks synchronously; no UI writes after await.
                await stopping;
            }
            // DropLiveCaptions/Stop/failure can reset the feed; never commit an old proposal afterwards.
            if (!IsCurrentSnapshot(ticket) || cancellation.IsCancellationRequested) return;
            if (proposal != null) captionChanges.Commit(proposal, true, CaptionNow(), next.Partials.Count > 0 || next.Drafts.Count > 0);
            else captionChanges.RememberFullSnapshot(CaptionNow(), next.Partials.Count > 0 || next.Drafts.Count > 0);
        }
        catch (CaptionEventAuthorityException error)
        {
            // Parent credential authority comes before ordinary SnapshotTicket/render serial suppression.
            if (closing || !ReferenceEquals(api, client)) return;
            if (error.StatusCode == 401)
            {
                if (client.TakeCaptionEventClearance(error, ticket.Credential, ticket.ApiGeneration, ticket.Tenant, ticket.Sid))
                    await InvalidateCaptionScope(client, "Login required · account, session and captions cleared; capture stopped");
                return;
            }
            // Same-resource Stop/producer cancellation must not swallow a known 403/404/410. New resource/login wins.
            if (!MatchesUiScope(ticket) || !client.TakeCaptionEventClearance(error, ticket.Credential, ticket.ApiGeneration, ticket.Tenant, ticket.Sid)) return;
            if (error.StatusCode == 403) client.InvalidateDirectory();
            await InvalidateCaptionScope(client, "Session unavailable · captions cleared and capture stopped; select/create a session again");
        }
        catch (ApiHttpException error) when (error.StatusCode is 401 or 403 or 404 or 410)
        {
            if (!IsCurrentRejection(ticket, error)) return;
            if (error.StatusCode == 403) client.InvalidateDirectory();
            await InvalidateCaptionScope(client, error.StatusCode == 401
                ? "Login required · account, session and captions cleared; capture stopped"
                : "Session unavailable · captions cleared and capture stopped; select/create a session again");
        }
        catch
        {
            if (IsCurrentSnapshot(ticket))
            {
                DropLiveCaptions();
                status.Text = "Subtitle refresh failed · live text cleared; last validated durable captions retained. No response body logged";
            }
            else if (MatchesUiScope(ticket) && (client.SessionId != ticket.Sid || client.ScopeGeneration != ticket.ApiGeneration))
                await InvalidateCaptionScope(client, "Session scope changed · captions cleared and capture stopped");
        }
        finally
        {
            captionChanges.Abandon(proposal);
            if (ReferenceEquals(snapshotBusyOwner, owner)) { snapshotBusyOwner = null; snapshotPending = false; }
            if (ReferenceEquals(snapshotCancellation, cancellation)) snapshotCancellation = null;
        }
    }
    private static TextBox ContentTextBox(bool readOnly) => new()
    { IsReadOnly = readOnly, AcceptsReturn = true, AcceptsTab = true, MinHeight = 80, MaxHeight = 260,
      TextWrapping = TextWrapping.Wrap, VerticalScrollBarVisibility = ScrollBarVisibility.Auto };
    private bool resettingContent;
    private void AddTranscriptContent(Panel panel)
    {
        panel.Children.Add(new TextBlock { Text = "Owner transcript review · explicit requests only", FontSize = 22, Margin = new Thickness(0, 16, 0, 4) });
        panel.Children.Add(new TextBlock { Text = "Plain text only. Machine/current history are read-only; human overrides are separate. Stop all tracks before using content controls. Machine and human history independently replace at most 20 rows per pinned page; search replaces at most 50 choices per page. Nothing is auto-saved or written to disk.", TextWrapping = TextWrapping.Wrap });
        AddField(panel, "Literal search query (1–500 Unicode code points)", contentQuery);
        var search = new WrapPanel();
        search.Children.Add(ContentButton("Search", () => SearchContent(0, contentQuery.Text)));
        contentPrevious = ContentButton("Prev", () => SearchContent(Math.Max(0, (contentPage?.Offset ?? 0) - TranscriptContent.SearchLimit), contentPage?.Query ?? ""));
        contentNext = ContentButton("Next", () => SearchContent(contentPage?.NextOffset ?? 0, contentPage?.Query ?? ""));
        search.Children.Add(contentPrevious); search.Children.Add(contentNext);
        search.Children.Add(ContentButton("Clear content", () => { CancelContent(); return Task.CompletedTask; }, true)); panel.Children.Add(search);
        AddField(panel, "Segment choices (current page, or explicit durable snapshot choices)", contentSegments);
        var choices = new WrapPanel();
        choices.Children.Add(ContentButton("Use current durable segment IDs", UseDurableContentChoices));
        choices.Children.Add(ContentButton("Select segment", SelectContentSegment)); panel.Children.Add(choices);
        AddField(panel, "Or enter exact safe segment ID, then Select segment", contentSegmentId);
        var review = new WrapPanel();
        review.Children.Add(ContentButton("Load history", LoadContentHistory));
        review.Children.Add(ContentButton("Reload (replace draft explicitly)", LoadContentHistory));
        contentSave = ContentButton("Save human edit", SaveContentEdit); review.Children.Add(contentSave); panel.Children.Add(review);
        panel.Children.Add(contentState);
        AddField(panel, "Machine current (read-only)", contentMachine);
        AddField(panel, "Machine history (read-only; numeric row IDs)", contentHistoryText);
        AddField(panel, "Human edit history (read-only)", contentHumanHistory);
        var historyPages = new WrapPanel();
        machineHistoryPrevious = ContentButton("Prev machine history", () => NavigateContentHistory(true, false));
        machineHistoryNext = ContentButton("Next machine history", () => NavigateContentHistory(true, true));
        humanHistoryPrevious = ContentButton("Prev human history", () => NavigateContentHistory(false, false));
        humanHistoryNext = ContentButton("Next human history", () => NavigateContentHistory(false, true));
        foreach (var button in new[] { machineHistoryPrevious, machineHistoryNext, humanHistoryPrevious, humanHistoryNext }) historyPages.Children.Add(button);
        panel.Children.Add(historyPages);
        AddField(panel, "Human source override draft (effective baseline; unchanged fields omitted)", contentSource);
        AddField(panel, "Human translated override draft", contentTranslation);
        AddField(panel, "Optional reason (up to 1000 Unicode code points)", contentReason);
        contentQuery.TextChanged += (_, _) => { if (!resettingContent) CancelContent(false); };
        contentSegmentId.TextChanged += (_, _) => { if (!resettingContent) ResetContentSelection(); };
        contentSegments.SelectionChanged += (_, _) => { if (!resettingContent) ResetContentSelection(); };
        UpdateContentControls();
    }
    private Button ContentButton(string label, Func<Task> action, bool clear = false)
    {
        var button = new Button { Content = label, MinHeight = 44, Padding = new Thickness(12, 6, 12, 6), Margin = new Thickness(0, 6, 8, 8) };
        AutomationProperties.SetName(button, label);
        button.Click += async (_, _) =>
        {
            if (closing || (!clear && (busy || captureGateBusyOwner != null || TracksBusy() || contentBusyOwner != null || managementBusyOwner != null || exportCancellation != null))) return;
            var identity = uiIdentity; var client = api;
            try { await action(); }
            catch { if (!closing && identity == uiIdentity && ReferenceEquals(client, api)) contentState.Text = "Content validation failed · verify selection, text bounds and owner permission; nothing applied"; }
            UpdateContentControls();
        };
        if (!clear) contentActions.Add(button);
        return button;
    }
    private void CancelContentRequest()
    {
        contentSerial++; var pending = contentCancellation; contentCancellation = null;
        pending?.Cancel(); api?.CancelContent(); contentBusyOwner = null;
    }
    private void ClearContentEditor()
    {
        loadedHistory = null; contentConflict = false; contentReloadRequired = false;
        contentMachine.Clear(); contentHistoryText.Clear(); contentHumanHistory.Clear();
        contentSource.Clear(); contentTranslation.Clear(); contentReason.Clear();
        contentSource.IsReadOnly = contentTranslation.IsReadOnly = contentReason.IsReadOnly = true;
    }
    private void ResetContentSelection()
    {
        CancelContentRequest(); contentSelectionSerial++; contentSegment = null; ClearContentEditor();
        contentState.Text = "Select an exact segment, then explicitly Load history"; UpdateContentControls();
    }
    private void CancelContent(bool clearInputs = true)
    {
        CancelContentRequest(); contentSelectionSerial++; contentSegment = null; contentPage = null; ClearContentEditor();
        resettingContent = true;
        try
        {
            contentSegments.ItemsSource = null; contentSegments.SelectedIndex = -1;
            if (clearInputs) { contentQuery.Clear(); contentSegmentId.Clear(); }
        }
        finally { resettingContent = false; }
        contentState.Text = "Content cleared · no request made; explicit Load/Search required"; UpdateContentControls();
    }
    private void UpdateContentControls()
    {
        var idle = !closing && !busy && captureGateBusyOwner == null && !TracksBusy() && contentBusyOwner == null && managementBusyOwner == null && exportCancellation == null;
        foreach (var action in contentActions) action.IsEnabled = idle;
        contentQuery.IsReadOnly = contentSegmentId.IsReadOnly = !idle;
        contentSegments.IsEnabled = idle;
        if (contentPrevious != null) contentPrevious.IsEnabled = idle && contentPage?.Offset > 0;
        if (contentNext != null) contentNext.IsEnabled = idle && contentPage?.CanNext == true;
        var editable = idle && loadedHistory != null && contentSegment == loadedHistory.SegmentId && TranscriptContent.CanEdit(api?.SelectedAccess);
        contentSource.IsReadOnly = contentTranslation.IsReadOnly = contentReason.IsReadOnly = !editable;
        if (contentSave != null) contentSave.IsEnabled = editable && !contentConflict && !contentReloadRequired &&
            loadedHistory!.EditVersion <= TranscriptContent.MaxExpectedVersion;
        var historyPage = loadedHistory?.Page;
        var canPage = idle && !contentConflict && !contentReloadRequired && TranscriptContent.CanRead(api?.SelectedAccess);
        if (machineHistoryPrevious != null) machineHistoryPrevious.IsEnabled = canPage && historyPage?.MachinePrevious != null;
        if (machineHistoryNext != null) machineHistoryNext.IsEnabled = canPage && historyPage?.MachineNext != null;
        if (humanHistoryPrevious != null) humanHistoryPrevious.IsEnabled = canPage && historyPage?.HumanPrevious != null;
        if (humanHistoryNext != null) humanHistoryNext.IsEnabled = canPage && historyPage?.HumanNext != null;
    }
    private Task UseDurableContentChoices()
    {
        ResetContentSelection(); contentPage = null;
        var ids = captions.Current.Durable.Select(row => row.Id).Where(WorkspaceDirectory.IsIdentifier).Distinct(StringComparer.Ordinal).Take(200).ToArray();
        resettingContent = true;
        try { contentSegments.ItemsSource = ids; contentSegments.SelectedIndex = -1; contentSegmentId.Clear(); }
        finally { resettingContent = false; }
        contentState.Text = "Up to 200 IDs from the current validated durable snapshot · pick, Select segment, then Load history";
        return Task.CompletedTask;
    }
    private Task SelectContentSegment()
    {
        var segment = contentSegmentId.Text != "" ? contentSegmentId.Text : contentSegments.SelectedItem as string;
        if (segment == null || !WorkspaceDirectory.IsIdentifier(segment)) throw new InvalidOperationException("Invalid segment selection");
        ResetContentSelection(); contentSegment = segment;
        contentState.Text = "Segment selected · Load history explicitly; selection made no request";
        return Task.CompletedTask;
    }
    private bool MatchesContentIdentity(ContentTicket ticket) => !closing && ReferenceEquals(api, ticket.Client) && uiIdentity == ticket.Identity;
    private bool CurrentContent(ContentTicket ticket, CancellationToken token) => !token.IsCancellationRequested && !TracksBusy() && CurrentContent(ticket);
    private bool CurrentContent(ContentTicket ticket) => MatchesContentIdentity(ticket) &&
        !TracksBusy() && contentSerial == ticket.Serial && contentSelectionSerial == ticket.SelectionSerial &&
        contentSegment == ticket.Segment && selectedTenantId == ticket.Tenant && selectedSessionId == ticket.Sid && directorySerial == ticket.DirectorySerial &&
        ticket.Client.ScopeGeneration == ticket.Generation && ticket.Client.DirectoryReady && ticket.Client.ActiveTenantId == ticket.Tenant && ticket.Client.SessionId == ticket.Sid;
    private async Task RunContent(Func<ContentTicket, CancellationToken, Task> action)
    {
        var client = api; var tenant = selectedTenantId; var sid = selectedSessionId;
        if (client == null || tenant == null || sid == null || TracksBusy() || busy || captureGateBusyOwner != null || contentBusyOwner != null || managementBusyOwner != null || exportCancellation != null ||
            !client.DirectoryReady || client.ActiveTenantId != tenant || client.SessionId != sid) throw new InvalidOperationException("Select owner session and stop all tracks");
        // No pending owner exists here. Do NOT clear the API loaded history needed by CAS Save.
        using var cancellation = new CancellationTokenSource(); contentCancellation = cancellation;
        var owner = new object(); contentBusyOwner = owner;
        var ticket = new ContentTicket(client, uiIdentity, client.ScopeGeneration, tenant, sid, contentSegment, ++contentSerial, contentSelectionSerial, directorySerial);
        contentState.Text = "Checking current owner permission · bounded content request pending"; UpdateContentControls();
        try { await action(ticket, cancellation.Token); }
        catch (ApiHttpException error)
        {
            // Same-identity authorization authority wins cancellation/display serial; a replacement identity wins FIRST.
            if (!MatchesContentIdentity(ticket)) return;
            if (error.StatusCode == 401 && error.ClearedGeneration == client.ScopeGeneration)
            { await InvalidateCaptionScope(client, "Login required · all content/account state cleared; owned capture stopped"); return; }
            // Known permission denial clears/cancels the API baseline itself; check UI selection scope, not that cancellation.
            if (!CurrentContent(ticket)) return;
            if (error.RequestGeneration == client.ScopeGeneration && error.StatusCode is 403 or 404 or 410)
            {
                if (error.StatusCode == 403) client.InvalidateDirectory();
                await InvalidateCaptionScope(client, "Content unavailable · select an authorized session; bearer retained unless login rejected"); return;
            }
            contentState.Text = "Content request rejected · draft retained; no automatic retry or response body displayed";
        }
        catch (TranscriptContentException error) when (error.Status == TranscriptContentStatus.HistoryChanged)
        {
            if (!CurrentContent(ticket, cancellation.Token)) return;
            contentConflict = true;
            contentState.Text = "History changed · copyable draft, baseline and current page retained; Save/paging disabled until explicit Reload. No automatic retry";
        }
        catch (TranscriptContentException)
        {
            if (!CurrentContent(ticket, cancellation.Token)) return;
            contentConflict = true;
            contentState.Text = "Edit conflict · draft and loaded version retained. Explicit Reload replaces draft; no retry or auto-save";
        }
        catch
        {
            if (CurrentContent(ticket, cancellation.Token)) contentState.Text = "Content validation/request failed · draft retained; nothing applied. No response body or credentials displayed";
        }
        finally
        {
            // An older response cannot release a newer operation's busy owner or unlock its editor.
            if (ReferenceEquals(contentBusyOwner, owner)) contentBusyOwner = null;
            if (ReferenceEquals(contentCancellation, cancellation)) contentCancellation = null;
            UpdateContentControls();
        }
    }
    private Task LoadContentHistory()
    {
        var segment = contentSegment ?? throw new InvalidOperationException("Select a segment first");
        CancelContentRequest(); ClearContentEditor();
        return RunContent(async (ticket, token) =>
        {
            var next = await ticket.Client.GetTranscriptHistoryAsync(segment, token);
            if (!CurrentContent(ticket, token)) return;
            ApplyContentHistory(next);
            contentState.Text = "Validated machine/human history loaded · edit version " + next.EditVersion + "; Save sends changed human fields only";
        });
    }
    private void ApplyContentHistory(TranscriptHistory next, bool preserveDraft = false)
    {
        loadedHistory = next; contentConflict = false; contentReloadRequired = false;
        contentMachine.Text = "Revision " + next.Machine.Revision + " / source revision " + next.Machine.SourceRevision + "\r\n" + next.Machine.SourceText + "\r\n" + (next.Machine.TranslatedText ?? "");
        contentHistoryText.Text = string.Join("\r\n\r\n", next.History.Select(row => "Row " + row.RowId + " · revision " + row.Machine.Revision + "\r\n" + row.Machine.SourceText + "\r\n" + (row.Machine.TranslatedText ?? "")));
        contentHumanHistory.Text = string.Join("\r\n\r\n", next.HumanEdits.Select(row => "Human version " + row.EditVersion + " · machine revision " + row.MachineRevision + "\r\nSource override: " + (row.SourceText ?? "(follows machine)") + "\r\nTranslation override: " + (row.TranslatedText ?? "(follows machine)") + "\r\nReason: " + (row.Reason ?? "")));
        if (!preserveDraft)
        { contentSource.Text = next.EffectiveSource; contentTranslation.Text = next.EffectiveTranslation; contentReason.Clear(); }
    }
    private Task NavigateContentHistory(bool machine, bool forward)
    {
        var loaded = loadedHistory ?? throw new InvalidOperationException("Load history first");
        var page = loaded.Page ?? throw new InvalidOperationException("Reload for paged history");
        if (contentConflict || contentReloadRequired) throw new InvalidOperationException("Explicit Reload required before paging");
        var cursor = machine ? (forward ? page.MachineNext : page.MachinePrevious) : (forward ? page.HumanNext : page.HumanPrevious);
        if (cursor == null) return Task.CompletedTask;
        return RunContent(async (ticket, token) =>
        {
            var next = await ticket.Client.GetTranscriptHistoryPageAsync(loaded, machine ? cursor : page.MachineAfter, machine ? page.HumanAfter : cursor, token);
            if (!CurrentContent(ticket, token) || !ReferenceEquals(loadedHistory, loaded)) return;
            ApplyContentHistory(next, preserveDraft: true);
            contentState.Text = "Validated pinned page replaced · machine cursor " + next.Page!.MachineAfter + " / human cursor " + next.Page.HumanAfter + "; draft and edit baseline preserved";
        });
    }
    private Task SearchContent(int offset, string query)
    {
        if (query == "") { CancelContent(false); return Task.CompletedTask; } // Clearing never sends HTTP.
        TranscriptContent.ValidateQuery(query); TranscriptContent.ValidateOffset(offset); ResetContentSelection();
        return RunContent(async (ticket, token) =>
        {
            var page = await ticket.Client.SearchTranscriptAsync(query, offset, token);
            if (!CurrentContent(ticket, token)) return;
            contentPage = page; resettingContent = true;
            try { contentSegments.ItemsSource = page.Segments.Select(row => row.SegmentId).ToArray(); contentSegments.SelectedIndex = -1; contentSegmentId.Clear(); }
            finally { resettingContent = false; }
            contentState.Text = "Literal search page replaced choices · offset " + page.Offset + " · " + page.Segments.Count + " results; select then Load history. A final partial page is allowed";
        });
    }
    private Task SaveContentEdit()
    {
        var segment = contentSegment ?? throw new InvalidOperationException("Select a segment first");
        var loaded = loadedHistory ?? throw new InvalidOperationException("Load history first");
        if (contentConflict || contentReloadRequired) throw new InvalidOperationException("Explicit Reload required after conflict or Save");
        var draftSource = contentSource.Text; var draftTranslation = contentTranslation.Text; var reason = contentReason.Text;
        TranscriptContent.BuildEditPatch(loaded, draftSource, draftTranslation, reason);
        return RunContent(async (ticket, token) =>
        {
            var next = await ticket.Client.SaveTranscriptEditAsync(segment, loaded, draftSource, draftTranslation, reason, token);
            if (!CurrentContent(ticket, token)) return;
            ApplyContentHistory(next); contentReloadRequired = true; // Verified row only; the old page pin is invalid after Save.
            contentState.Text = "Server confirmed human edit version " + next.EditVersion + " · machine text unchanged; Save/paging disabled until explicit Reload establishes a new pin";
        });
    }
    private bool TracksBusy() => new[] { mic, system }.Any(t => t.Source != null || t.Starting != null || t.StopTask != null);
    private void UpdateExportControls()
    {
        UpdateContentControls(); UpdateManagementControls(); UpdateLoginControls(); UpdateCaptureGateControls();
        if (exportButton != null) exportButton.IsEnabled = !closing && !busy && captureGateBusyOwner == null && !TracksBusy() && contentBusyOwner == null && managementBusyOwner == null && exportCancellation == null;
        if (exportCancelButton != null) exportCancelButton.IsEnabled = exportCancellation != null && !closing;
        exportFormat.IsEnabled = exportEdition.IsEnabled = !closing && !busy && !TracksBusy();
    }
    private void CancelExport()
    {
        exportSerial++; var pending = exportCancellation; exportCancellation = null;
        pending?.Cancel(); exportReceipt?.Dispose(); exportReceipt = null; api?.DiscardExport();
        UpdateExportControls();
    }
    private bool MatchesExportIdentity(ExportTicket ticket) => !closing && ReferenceEquals(api, ticket.Client) && uiIdentity == ticket.Identity;
    private bool CurrentExport(ExportTicket ticket, CancellationToken token) => MatchesExportIdentity(ticket) &&
        exportSerial == ticket.Serial && !token.IsCancellationRequested && !TracksBusy() &&
        selectedTenantId == ticket.Tenant && selectedSessionId == ticket.Sid && directorySerial == ticket.DirectorySerial &&
        ticket.Client.ScopeGeneration == ticket.Generation && ticket.Client.DirectoryReady &&
        ticket.Client.ActiveTenantId == ticket.Tenant && ticket.Client.SessionId == ticket.Sid;
    private async Task ExportTranscript()
    {
        var client = api ?? throw new InvalidOperationException("Login/select session first");
        var sid = selectedSessionId; var tenant = selectedTenantId;
        if (captureGateBusyOwner != null || TracksBusy() || contentBusyOwner != null || managementBusyOwner != null || sid == null || tenant == null || client.SessionId != sid || !client.DirectoryReady || client.ActiveTenantId != tenant ||
            exportFormat.SelectedItem is not TranscriptFormat format || exportEdition.SelectedItem is not TranscriptEdition edition)
            throw new InvalidOperationException("Stop capture and select an authorized export session");
        CancelExport();
        using var cancellation = new CancellationTokenSource(); exportCancellation = cancellation;
        var ticket = new ExportTicket(client, uiIdentity, client.ScopeGeneration, tenant, sid, ++exportSerial, directorySerial);
        TranscriptExportReceipt? receipt = null; UpdateExportControls();
        try
        {
            // API performs FreshSnapshotAsync BEFORE the dedicated export GET with this captured scope.
            receipt = await client.ExportTranscriptAsync(format, edition, cancellation.Token);
            if (!CurrentExport(ticket, cancellation.Token)) return;
            exportReceipt = receipt;
            await client.RevalidateExportReceiptAsync(receipt, cancellation.Token);
            if (!CurrentExport(ticket, cancellation.Token)) return;
            var dialog = new SaveFileDialog
            {
                Title = "Save transcript copy as a NEW local file", FileName = receipt.DefaultFileName,
                Filter = "Transcript (*." + TranscriptExport.FormatName(format) + ")|*." + TranscriptExport.FormatName(format),
                DefaultExt = "." + TranscriptExport.FormatName(format), AddExtension = true,
                OverwritePrompt = false, CheckPathExists = true, ValidateNames = true
            };
            if (dialog.ShowDialog(this) != true || !CurrentExport(ticket, cancellation.Token)) return;
            // Modal dialogs pump messages: scope/expiry/owner permissions are fetched again AFTER the dialog.
            await client.RevalidateExportReceiptAsync(receipt, cancellation.Token);
            if (!CurrentExport(ticket, cancellation.Token)) return;
            client.RevalidateExportReceipt(receipt);
            client.SaveExportNewFile(receipt, dialog.FileName); // Synchronous; no identity-interleaving await before commit.
            status.Text = "Saved new copy · " + Path.GetFileName(dialog.FileName) + " · " + receipt.Length +
                " bytes · payload SHA-256 " + receipt.PayloadSha256[..12] + " · result-version " + receipt.ResultVersion[..12] +
                " (different digests; not an immutable server snapshot guarantee)";
        }
        catch (ApiHttpException error)
        {
            // New UI identity first. A current 401 authority wins even after Cancel/serial invalidation.
            if (!MatchesExportIdentity(ticket)) return;
            if (error.StatusCode == 401 && error.ClearedGeneration == client.ScopeGeneration)
            {
                await InvalidateCaptionScope(client, "Login required · directories, captions and export cleared; capture stopped"); return;
            }
            if (!CurrentExport(ticket, cancellation.Token)) return;
            if (error.RequestGeneration == client.ScopeGeneration && error.StatusCode is 403 or 404 or 410)
            {
                if (error.StatusCode == 403) client.InvalidateDirectory();
                await InvalidateCaptionScope(client, "Export unavailable · select an authorized session; no file saved"); return;
            }
            status.Text = "Export failed · no file saved; no response body or credentials displayed";
        }
        catch
        {
            if (CurrentExport(ticket, cancellation.Token)) status.Text = "Export cancelled or failed · no completed copy; existing files are never overwritten";
        }
        finally
        {
            receipt?.Dispose();
            if (ReferenceEquals(exportReceipt, receipt)) exportReceipt = null;
            if (ReferenceEquals(exportCancellation, cancellation))
            {
                exportCancellation = null; if (receipt != null) client.DiscardExport(receipt);
            }
            UpdateExportControls();
        }
    }
    private async Task Start(TrackUi t, bool upload)
    {
        if (captureGateBusyOwner != null) throw new CaptureGateException(CaptureGateStatus.Busy);
        ResetCaptionChangeFeed(); snapshotSerial++;
        CancelCaptureGate(); CancelLogins(); CancelManagement(); CancelContent(); CancelExport();
        if (consent.IsChecked != true || t.Devices.SelectedItem is not CaptureEndpoint selected || t.Source != null || t.Starting != null || t.StopTask != null) throw new InvalidOperationException("Select and authorize a source first");
        using var start = new CancellationTokenSource(); t.Starting = start; t.Devices.IsEnabled = false; t.State.Text = "Preparing selected track · capture not yet started";
        AudioStream? candidate = null; WasapiSource? source = null;
        try {
            if (upload) {
                var client = api ?? throw new InvalidOperationException("Login/select session first");
                var sid = selectedSessionId;
                if (!client.DirectoryReady || selectedTenantId == null || client.ActiveTenantId != selectedTenantId || sid == null ||
                    client.SessionId != sid || !client.CaptureAllowed) throw new InvalidOperationException("Select an authorized capture session first");
                var ticket = new DirectoryTicket(client, uiIdentity, directorySerial, client.ScopeGeneration, client.ActiveTenantId);
                await client.RefreshCapturePermissionAsync(); start.Token.ThrowIfCancellationRequested();
                // List hints/UI grants never authorize a mutation: check fresh snapshot and current scope after await.
                if (!CurrentDirectory(ticket) || selectedTenantId != ticket.Tenant || selectedSessionId != sid || client.SessionId != sid || !client.CaptureAllowed)
                    throw new OperationCanceledException("Capture scope changed");
                var track = await client.CreateTrackAsync(t.Type); start.Token.ThrowIfCancellationRequested();
                if (!CurrentDirectory(ticket) || selectedTenantId != ticket.Tenant || selectedSessionId != sid || !client.CaptureAllowed)
                    throw new OperationCanceledException("Capture scope changed");
                candidate = new AudioStream();
                candidate.Status += m => Dispatcher.BeginInvoke(new Action(() => { if (CurrentDirectory(ticket) && selectedSessionId == sid) status.Text = m; }));
                var boundStream = candidate;
                candidate.Failed += m => {
                    if (ReferenceEquals(t.Stream, boundStream)) t.Source?.RequestStopForFailure(m);
                    Dispatcher.BeginInvoke(new Action(() => { if (ReferenceEquals(t.Stream, boundStream)) { t.State.Text = m; _ = Stop(t, m); } }));
                };
                await candidate.ConnectAsync(client, track); start.Token.ThrowIfCancellationRequested();
                if (!CurrentDirectory(ticket) || selectedTenantId != ticket.Tenant || selectedSessionId != sid || !client.CaptureAllowed)
                    throw new OperationCanceledException("Capture scope changed before physical start");
            }
            source = new WasapiSource(t.Type, selected.Id); var sink = candidate;
            source.Samples += (pcm, peak) => {
                if (sink != null && !sink.TryEnqueue(pcm)) throw new IOException("Track queue full/disconnected; stop source");
                Interlocked.Add(ref t.Samples, pcm.Length / 2); Volatile.Write(ref t.Peak, peak);
            };
            var boundSource = source;
            source.Failed += m => Dispatcher.BeginInvoke(new Action(() => { if (ReferenceEquals(t.Source, boundSource)) { t.State.Text = m; _ = Stop(t, m); } }));
            t.Source = source; t.Stream = candidate; t.Samples = 0; t.Peak = 0;
            source.Start(); timer.Start();
            t.State.Text = upload ? "UPLOADING selected source · ACK is not ASR completion" : "LOCAL ONLY · real samples metered and discarded; no upload";
        } catch {
            t.Source = null; t.Stream = null;
            if (source != null) try { await source.DisposeAsync(); } catch { }
            if (candidate != null) await candidate.DisposeAsync();
            t.State.Text = "Not capturing · start cancelled/failed · choose and start explicitly"; t.Devices.IsEnabled = true; throw;
        } finally { t.Starting = null; UpdateExportControls(); }
    }
    private Task Stop(TrackUi t, string? reason = null)
    {
        CancelCaptureGate(); CancelLogins(); CancelManagement(); CancelContent(); DropLiveCaptions(); t.Starting?.Cancel();
        if (t.StopTask != null) return t.StopTask;
        if (t.Source == null && t.Stream == null) return Task.CompletedTask;
        var task = StopCore(t, reason); t.StopTask = task;
        return ClearStop(t, task);
    }
    private static async Task ClearStop(TrackUi t, Task task) { try { await task; } finally { t.StopTask = null; } }
    private async Task StopCore(TrackUi t, string? reason)
    {
        var source = t.Source; var stream = t.Stream; var complete = true;
        t.State.Text = "Stopping physical capture first · then flushing final partial PCM and transport queue";
        try { if (source != null) await source.StopAsync(); } catch { complete = false; }
        finally { if (source != null) try { await source.DisposeAsync(); } catch { complete = false; } t.Source = null; t.Peak = 0; t.Meter.Value = 0; }
        if (stream != null) { try { await stream.EndAsync(); } catch { complete = false; } finally { await stream.DisposeAsync(); t.Stream = null; } }
        t.Devices.IsEnabled = true;
        t.State.Text = $"{reason ?? "Stopped"} · {(complete ? "capture stopped; queued audio drain acknowledged (not ASR final)" : "capture stop/drain unconfirmed; do not infer completion")}";
    }
    private Task StopAll()
    {
        CancelCaptureGate(); CancelLogins(); CancelManagement(); CancelContent();
        // Both stop requests execute synchronously before awaiting either track's transport drain.
        foreach (var track in new[] { mic, system })
        {
            track.Starting?.Cancel(); track.Source?.RequestStopForFailure("Explicit stop/scope change");
        }
        return Task.WhenAll(Stop(mic), Stop(system));
    }
}
