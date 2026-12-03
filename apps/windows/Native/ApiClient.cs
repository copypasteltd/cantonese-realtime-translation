using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json;
namespace CantoneseCaption.Windows.Native;
// Status-only exception: response bodies and credentials never become error messages.
public sealed class ApiHttpException(int statusCode, string message, Guid? clearedGeneration = null, Guid? requestGeneration = null) : InvalidOperationException(message)
{
    public int StatusCode { get; } = statusCode;
    public Guid? ClearedGeneration { get; } = clearedGeneration;
    public Guid? RequestGeneration { get; } = requestGeneration;
}
public sealed class ApiClient : IDisposable
{
    // Creation keys and exact request bodies live only in this instance, never in logs or storage.
    private sealed class PendingCreation(string tag, object body)
    {
        public string Key { get; } = Guid.NewGuid().ToString("N");
        public string Tag { get; } = tag;
        public object Body { get; } = body;
        public long StartedAt { get; } = Stopwatch.GetTimestamp();
        public void CheckReplayWindow()
        {
            // Do not silently rotate an ambiguous operation into a second resource after retention.
            if (Stopwatch.GetElapsedTime(StartedAt) >= TimeSpan.FromHours(24))
                throw new InvalidOperationException("Creation recovery window expired; sign in again to begin a new operation explicitly");
        }
    }
    private readonly HttpClient http;
    private readonly object stateGate = new();
    private string? bearer;
    private Guid generation = Guid.NewGuid();
    private bool disposed;
    private WorkspaceView workspaces = WorkspaceView.Empty;
    private SessionDirectory sessions = SessionDirectory.Empty;
    private bool directoryReady, selectingWorkspace;
    private long directorySerial;
    private SelectedSessionAccess? selectedAccess;
    public WorkspaceView Workspaces => Volatile.Read(ref workspaces);
    public SessionDirectory Sessions => Volatile.Read(ref sessions);
    public string? ActiveTenantId { get { lock (stateGate) { return directoryReady ? workspaces.ActiveTenantId : null; } } }
    public bool DirectoryReady { get { lock (stateGate) { return directoryReady && !selectingWorkspace; } } }
    public SelectedSessionAccess? SelectedAccess { get { lock (stateGate) { return selectedAccess; } } }
    public bool CaptureAllowed { get { lock (stateGate) { return directoryReady && !selectingWorkspace && !freshCaptureRequired && SessionId != null && selectedAccess?.Metadata.Id == SessionId && selectedAccess.CanCapture; } } }
    private PendingCreation? pendingSession;
    // Source validation bounds this dictionary to one mic and one system operation.
    private readonly Dictionary<string, PendingCreation> pendingTracks = new(StringComparer.Ordinal);
    public Uri Origin { get; }
    public string? SessionId { get; private set; }
    public Guid ScopeGeneration { get { lock (stateGate) { return generation; } } }
    public void ClearSessionSelection()
    {
        lock (stateGate)
        {
            ResetCaptureGateSelectionLocked(); ClearExportLocked(); ClearContentLocked(); ClearManagementLocked(); CheckNotDisposed(); generation = Guid.NewGuid(); SessionId = null;
            pendingSession = null; pendingTracks.Clear(); selectedAccess = null;
            Interlocked.Exchange(ref sessions, SessionDirectory.Empty); directorySerial++;
        }
    }
    public ApiClient(string origin)
    {
        Origin = ValidateOrigin(origin);
        http = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false }) { BaseAddress = Origin, Timeout = TimeSpan.FromSeconds(15) };
    }
    public static Uri ValidateOrigin(string value)
    {
        var u = new Uri(value, UriKind.Absolute);
        if (u.Scheme != "https" && !(u.Scheme == "http" && u.IsLoopback)) throw new ArgumentException("HTTPS required except loopback");
        if (u.UserInfo.Length != 0 || u.Query.Length != 0 || u.Fragment.Length != 0 || u.AbsolutePath != "/") throw new ArgumentException("Enter an origin only; no credentials, path, query or fragment");
        return u;
    }
    // Synchronous invalidation retains only the bearer; old selections/keys can never cross tenants.
    public void InvalidateDirectory()
    {
        lock (stateGate) { CheckNotDisposed(); ResetDirectoryLocked(); }
    }
    private void ResetDirectoryLocked()
    {
        ResetCaptureGateSelectionLocked(); ClearExportLocked(); ClearContentLocked(); ClearManagementLocked();
        generation = Guid.NewGuid(); directorySerial++; directoryReady = false; selectingWorkspace = false;
        SessionId = null; selectedAccess = null; pendingSession = null; pendingTracks.Clear();
        Interlocked.Exchange(ref workspaces, WorkspaceView.Empty); Interlocked.Exchange(ref sessions, SessionDirectory.Empty);
    }
    private string RequireWorkspaceLocked()
    {
        CheckNotDisposed();
        if (bearer == null || !directoryReady || selectingWorkspace || workspaces.ActiveTenantId == null)
            throw new InvalidOperationException("Refresh workspaces and confirm active workspace first");
        return workspaces.ActiveTenantId;
    }
    public Task<WorkspaceView> ListWorkspacesAsync() => ReconcileWorkspacesAsync();
    public async Task<WorkspaceView> ReconcileWorkspacesAsync()
    {
        Guid ticket; string token;
        lock (stateGate)
        {
            CheckNotDisposed();
            if (selectingWorkspace) throw new InvalidOperationException("Workspace selection is still reconciling");
            token = bearer ?? throw new InvalidOperationException("Login required");
            ResetDirectoryLocked(); ticket = generation;
        }
        return await ReadWorkspacesAsync(ticket, token);
    }
    private async Task<WorkspaceView> ReadWorkspacesAsync(Guid ticket, string token)
    {
        try
        {
            var response = await SendAuthorizedAsync(HttpMethod.Get, "/v1/workspaces", null, true, null, ticket);
            var next = WorkspaceDirectory.ParseWorkspaces(response);
            lock (stateGate)
            {
                CheckGeneration(ticket);
                if (bearer != token) throw new OperationCanceledException("Credential changed");
                Interlocked.Exchange(ref workspaces, next); directoryReady = true; selectingWorkspace = false;
            }
            return next;
        }
        catch
        {
            lock (stateGate)
            {
                if (!disposed && generation == ticket && bearer == token)
                {
                    directoryReady = false; selectingWorkspace = false; SessionId = null; selectedAccess = null;
                    pendingSession = null; pendingTracks.Clear();
                    Interlocked.Exchange(ref workspaces, WorkspaceView.Empty); Interlocked.Exchange(ref sessions, SessionDirectory.Empty);
                }
            }
            throw;
        }
    }
    public async Task<WorkspaceView> SelectWorkspaceAsync(string tenantId)
    {
        if (!IsIdentifier(tenantId)) throw new ArgumentException("Invalid workspace id");
        Guid ticket; string token;
        lock (stateGate)
        {
            CheckNotDisposed();
            if (selectingWorkspace) throw new InvalidOperationException("Workspace selection is still reconciling");
            token = bearer ?? throw new InvalidOperationException("Login required");
            ResetDirectoryLocked(); selectingWorkspace = true; ticket = generation;
        }
        try
        {
            // Exactly one non-idempotent POST. Its body is never trusted as an active-tenant confirmation.
            await SendAuthorizedAsync(HttpMethod.Post, $"/v1/workspaces/{Uri.EscapeDataString(tenantId)}/select", new { }, true, null, ticket);
        }
        catch (ApiHttpException error) when (error.StatusCode == 401) { throw; }
        catch
        {
            // Success, known membership denial, and ambiguous transport/parse failure all require GET reconciliation.
            // A replaced login/401 must not reconcile or publish into the replacement credential.
            lock (stateGate) { CheckGeneration(ticket); if (bearer != token) throw new OperationCanceledException("Credential changed"); }
        }
        return await ReadWorkspacesAsync(ticket, token);
    }
    public async Task<SessionDirectory> ListSessionsAsync()
    {
        Guid ticket; long serial; string tenant;
        lock (stateGate)
        {
            tenant = RequireWorkspaceLocked(); ticket = generation; serial = ++directorySerial;
            Interlocked.Exchange(ref sessions, SessionDirectory.Empty);
        }
        var response = await SendAuthorizedAsync(HttpMethod.Get, "/v1/sessions", null, true, null, ticket);
        var next = WorkspaceDirectory.ParseSessions(response, tenant);
        lock (stateGate)
        {
            CheckGeneration(ticket);
            if (serial != directorySerial || RequireWorkspaceLocked() != tenant) throw new OperationCanceledException("Directory scope changed");
            Interlocked.Exchange(ref sessions, next);
        }
        return next;
    }
    public async Task<JsonElement> SelectSessionAsync(string sessionId)
    {
        if (!IsIdentifier(sessionId)) throw new ArgumentException("Invalid session id");
        Guid ticket; string tenant;
        lock (stateGate)
        {
            tenant = RequireWorkspaceLocked();
            ResetCaptureGateSelectionLocked(); ClearExportLocked(); ClearContentLocked(); ClearManagementLocked(); generation = Guid.NewGuid(); directorySerial++; ticket = generation;
            SessionId = null; selectedAccess = null; pendingSession = null; pendingTracks.Clear();
        }
        var snapshot = await SendAuthorizedAsync(HttpMethod.Get, $"/v1/sessions/{Uri.EscapeDataString(sessionId)}", null, true, null, ticket);
        var access = WorkspaceDirectory.ParseSelectedSession(snapshot, sessionId, tenant);
        new CaptionProjection().Accept(snapshot, sessionId);
        lock (stateGate)
        {
            CheckGeneration(ticket);
            if (RequireWorkspaceLocked() != tenant) throw new OperationCanceledException("Workspace changed");
            SessionId = sessionId; selectedAccess = access; RememberCaptureGateSnapshotLocked(snapshot);
        }
        return snapshot;
    }
    public async Task RefreshCapturePermissionAsync()
    {
        await SnapshotValidatedAsync();
        lock (stateGate)
        {
            RequireWorkspaceLocked();
            if (freshCaptureRequired || SessionId == null || selectedAccess?.Metadata.Id != SessionId || !selectedAccess.CanCapture)
                throw new InvalidOperationException("Current session does not authorize capture or is completed/expired");
        }
    }
    // Dedicated event GET: generic CreateRequest/SendCoreAsync remain query-free and unchanged.
    private sealed record CaptionEventScope(Guid Credential, Guid Generation, string Bearer, string Tenant, string Sid);
    private sealed record CaptionEventClearance(CaptionEventAuthorityException Error, CaptionEventScope Request, Guid ResultCredential, Guid ResultGeneration);
    private CaptionEventClearance? captionEventClearance;
    private void CheckCaptionEventCredentialLocked(CaptionEventScope scope)
    {
        if (disposed || credentialGeneration != scope.Credential || bearer != scope.Bearer)
            throw new OperationCanceledException("Caption event credential changed");
    }
    private void CheckCaptionEventScopeLocked(CaptionEventScope scope)
    {
        CheckCaptionEventCredentialLocked(scope); CheckGeneration(scope.Generation);
        if (!directoryReady || selectingWorkspace || SessionId != scope.Sid || workspaces.ActiveTenantId != scope.Tenant)
            throw new OperationCanceledException("Caption event resource changed");
    }
    private CaptionEventAuthorityException DenyCaptionEventLocked(CaptionEventScope scope, int status)
    {
        if (status == 401) ClearCredentialsLocked();
        else
        {
            // Self-invalidation cannot erase the typed parent resource denial.
            ResetCaptureGateSelectionLocked(); ClearContentLocked(); ClearExportLocked(); ClearManagementLocked();
            selectedAccess = null;
        }
        var error = new CaptionEventAuthorityException(status);
        captionEventClearance = new CaptionEventClearance(error, scope, credentialGeneration, generation);
        return error;
    }
    private void CheckCaptionEventResponse(CaptionEventScope scope, HttpResponseMessage response)
    {
        lock (stateGate)
        {
            // Credential first: current 401 outranks SID/Stop cancellation; a replacement login is protected.
            CheckCaptionEventCredentialLocked(scope);
            if (response.StatusCode == System.Net.HttpStatusCode.Unauthorized) throw DenyCaptionEventLocked(scope, 401);
            CheckCaptionEventScopeLocked(scope);
            // Full-resource authority precedes cancellation, parsing and render-serial checks. Never decode error bodies.
            if ((int)response.StatusCode is 403 or 404 or 410) throw DenyCaptionEventLocked(scope, (int)response.StatusCode);
            if (!response.IsSuccessStatusCode) throw new InvalidOperationException("Caption event read unavailable");
        }
    }
    internal bool TakeCaptionEventClearance(CaptionEventAuthorityException error, Guid credential, Guid resource, string? tenant, string sid)
    {
        lock (stateGate)
        {
            if (captionEventClearance is not { } proof || !ReferenceEquals(proof.Error, error) || disposed ||
                proof.Request.Credential != credential || proof.ResultCredential != credentialGeneration || proof.ResultGeneration != generation ||
                (error.StatusCode != 401 && (proof.Request.Generation != resource || proof.Request.Tenant != tenant || proof.Request.Sid != sid))) return false;
            captionEventClearance = null; return true;
        }
    }
    public async Task<CaptionEventPage> ReadCaptionEventsAsync(string after, CancellationToken token = default)
    {
        CaptionEventPage.ValidateCursor(after); CaptionEventScope scope;
        lock (stateGate)
        {
            var tenant = RequireWorkspaceLocked(); var sid = SessionId;
            if (sid == null || !IsIdentifier(sid) || selectedAccess?.Metadata.Id != sid || !selectedAccess.Metadata.Permissions.Read)
                throw new InvalidOperationException("Select an authorized caption session");
            scope = new CaptionEventScope(credentialGeneration, generation, bearer!, tenant, sid);
        }
        // The sole legitimate query is assembled internally from strict SID + canonical signed-64 cursor.
        var path = "/v1/sessions/" + scope.Sid + "/events?after=" + after + "&limit=100";
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(token); timeout.CancelAfter(TimeSpan.FromSeconds(15));
        using var request = new HttpRequestMessage(HttpMethod.Get, new Uri(Origin, path));
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", scope.Bearer);
        request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));
        request.Headers.AcceptEncoding.Add(new StringWithQualityHeaderValue("identity"));
        lock (stateGate) { CheckCaptionEventScopeLocked(scope); } timeout.Token.ThrowIfCancellationRequested();
        using var response = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, timeout.Token);
        CheckCaptionEventResponse(scope, response); timeout.Token.ThrowIfCancellationRequested();
        var length = CaptionEventPage.ValidateHeaders(response.Headers, response.Content.Headers);
        var buffer = new byte[8192]; using var memory = new MemoryStream(); byte[]? payload = null;
        try
        {
            using var stream = await response.Content.ReadAsStreamAsync(timeout.Token);
            while (true)
            {
                var count = await stream.ReadAsync(buffer.AsMemory(), timeout.Token);
                lock (stateGate) { CheckCaptionEventScopeLocked(scope); } timeout.Token.ThrowIfCancellationRequested();
                if (count == 0) break;
                if (memory.Length + count > CaptionEventPage.MaxBytes) throw new InvalidOperationException("Caption event response too large");
                memory.Write(buffer, 0, count);
            }
            if (length.HasValue && length.Value != memory.Length) throw new InvalidOperationException("Invalid caption event response length");
            payload = memory.ToArray(); CaptionEventPage.ValidatePayload(payload);
            using var document = JsonDocument.Parse(payload);
            var page = CaptionEventPage.Parse(document.RootElement, after, scope.Sid, embedded =>
            {
                lock (stateGate)
                {
                    CheckCaptionEventScopeLocked(scope);
                    if (TranscriptContent.KnownReadDenied(embedded, scope.Sid, scope.Tenant)) throw DenyCaptionEventLocked(scope, 403);
                }
                new CaptionProjection().Accept(embedded, scope.Sid);
                WorkspaceDirectory.ParseSelectedSession(embedded, scope.Sid, scope.Tenant);
                // No selectedAccess assignment, RememberCaptureGateSnapshotLocked or returned raw snapshot.
            });
            lock (stateGate) { CheckCaptionEventScopeLocked(scope); } timeout.Token.ThrowIfCancellationRequested();
            return page;
        }
        finally
        {
            Array.Clear(buffer); Array.Clear(memory.GetBuffer()); if (payload != null) Array.Clear(payload);
        }
    }
    // Dedicated capture gate: credential, resource, operation and opaque document are separate authorities.
    private sealed record CaptureGateScope(Guid Credential, Guid Generation, string Bearer, string Tenant, string Sid, long Nonce);
    private sealed class CaptureGateBaseline(CaptureGateScope scope, CaptureGateDocument document)
    {
        public CaptureGateScope Scope { get; } = scope;
        public CaptureGateDocument Document { get; } = document;
        public long LoadedAt { get; } = Stopwatch.GetTimestamp();
        public bool Consumed { get; set; }
    }
    private sealed record CaptureGateClearance(CaptureGateAuthorityException Error, CaptureGateScope Request, Guid ResultCredential, Guid ResultGeneration);
    private Guid credentialGeneration = Guid.NewGuid();
    private long captureGateNonce, captureGateAccessAt, captureCacheRevision;
    private bool captureGateExpiryKnown, captureGateAllEnded, freshCaptureRequired;
    private CaptureGateBaseline? captureGateBaseline;
    private CaptureGateClearance? captureGateClearance;
    private CancellationTokenSource? captureGateCancellation;
    public Guid CredentialGeneration { get { lock (stateGate) { return credentialGeneration; } } }
    public bool FreshCaptureRequired { get { lock (stateGate) { return freshCaptureRequired; } } }
    public bool CaptureGateAuthorityAvailable { get { lock (stateGate) { return CaptureGateSelectedLocked() && captureGateExpiryKnown && CaptureGate.ReadControl(selectedAccess) && CaptureGate.Unexpired(selectedAccess); } } }
    public bool CanReadCaptureGate { get { lock (stateGate) { return CaptureGateSelectedLocked() && CaptureGate.CanRead(selectedAccess, captureGateExpiryKnown, captureGateAccessAt); } } }
    public bool CanWriteCaptureGate { get { lock (stateGate) { return CaptureGateSelectedLocked() && CaptureGate.CanWrite(selectedAccess, captureGateExpiryKnown, captureGateAccessAt, captureGateAllEnded); } } }
    private bool CaptureGateSelectedLocked() => !disposed && bearer != null && directoryReady && !selectingWorkspace &&
        workspaces.ActiveTenantId != null && SessionId != null && selectedAccess?.Metadata.Id == SessionId;
    private void RememberCaptureGateSnapshotLocked(JsonElement snapshot)
    {
        // Only a real, validated selected-session response may release the capture cache barrier.
        captureGateAccessAt = Stopwatch.GetTimestamp(); captureGateExpiryKnown = snapshot.TryGetProperty("expires_at", out _);
        captureGateAllEnded = CaptureGate.AllTracksEnded(snapshot); freshCaptureRequired = false;
        if (!CaptureGate.ReadControl(selectedAccess) || !captureGateExpiryKnown || !CaptureGate.Unexpired(selectedAccess)) ClearCaptureGateLocked();
    }
    private void ResetCaptureGateSelectionLocked()
    {
        ClearCaptureGateLocked(); captureGateClearance = null; captureGateAccessAt = 0; captureGateExpiryKnown = false;
        captureGateAllEnded = false; freshCaptureRequired = true; captureCacheRevision++;
    }
    private void CancelCaptureGateOperationLocked()
    { captureGateNonce++; captureGateCancellation?.Cancel(); captureGateCancellation = null; }
    private void ClearCaptureGateLocked()
    { CancelCaptureGateOperationLocked(); captureGateBaseline = null; }
    public void CancelCaptureGate() { lock (stateGate) { ClearCaptureGateLocked(); } }
    private CaptureGateScope CaptureGateScopeLocked()
    {
        var tenant = RequireWorkspaceLocked(); var sid = SessionId;
        if (sid == null || !IsIdentifier(sid)) throw new CaptureGateException(CaptureGateStatus.Unavailable);
        return new CaptureGateScope(credentialGeneration, generation, bearer!, tenant, sid, captureGateNonce);
    }
    private void CheckCaptureGateCredentialLocked(CaptureGateScope scope)
    {
        if (disposed || credentialGeneration != scope.Credential || bearer != scope.Bearer)
            throw new OperationCanceledException("Capture gate credential changed");
    }
    private void CheckCaptureGateIdentityLocked(CaptureGateScope scope)
    {
        CheckCaptureGateCredentialLocked(scope); CheckGeneration(scope.Generation);
        if (!directoryReady || selectingWorkspace || SessionId != scope.Sid || workspaces.ActiveTenantId != scope.Tenant)
            throw new OperationCanceledException("Capture gate resource changed");
    }
    private void CheckCaptureGateOperationLocked(CaptureGateScope scope)
    {
        CheckCaptureGateIdentityLocked(scope);
        if (captureGateNonce != scope.Nonce) throw new OperationCanceledException("Capture gate operation changed");
    }
    private void RequireCaptureGateRightsLocked(CaptureGateScope scope, bool save)
    {
        CheckCaptureGateOperationLocked(scope);
        if (!CaptureGate.CanRead(selectedAccess, captureGateExpiryKnown, captureGateAccessAt))
            throw new CaptureGateException(CaptureGateStatus.ReloadRequired);
        if (save && !CaptureGate.CanWrite(selectedAccess, captureGateExpiryKnown, captureGateAccessAt, captureGateAllEnded))
            throw new CaptureGateException(CaptureGateStatus.Busy);
    }
    private CaptureGateBaseline CheckLoadedCaptureGateLocked(CaptureGateScope scope, CaptureGateDocument loaded)
    {
        CheckCaptureGateIdentityLocked(scope);
        var baseline = captureGateBaseline;
        if (baseline == null || baseline.Consumed || !ReferenceEquals(baseline.Document, loaded) || loaded.SessionId != scope.Sid ||
            baseline.Scope.Credential != scope.Credential || baseline.Scope.Generation != scope.Generation || baseline.Scope.Bearer != scope.Bearer ||
            baseline.Scope.Tenant != scope.Tenant || baseline.Scope.Sid != scope.Sid || !CaptureGate.Fresh(baseline.LoadedAt, 300))
            throw new CaptureGateException(CaptureGateStatus.ReloadRequired);
        return baseline;
    }
    private (CaptureGateScope Scope, CancellationTokenSource Cancellation) BeginCaptureGateLocked(CancellationToken token)
    {
        var scope = CaptureGateScopeLocked(); RequireCaptureGateRightsLocked(scope, false);
        CancelCaptureGateOperationLocked();
        var cancellation = CancellationTokenSource.CreateLinkedTokenSource(token); captureGateCancellation = cancellation;
        return (scope with { Nonce = captureGateNonce }, cancellation);
    }
    private void FinishCaptureGate(CancellationTokenSource cancellation)
    { lock (stateGate) { if (ReferenceEquals(captureGateCancellation, cancellation)) captureGateCancellation = null; } }
    private void CheckCaptureGateResponse(CaptureGateScope scope, HttpResponseMessage response)
    {
        lock (stateGate)
        {
            // Current credential 401 wins SID changes, own cancellation, nonce and body parsing. A newer login wins FIRST.
            CheckCaptureGateCredentialLocked(scope);
            if (response.StatusCode == System.Net.HttpStatusCode.Unauthorized)
            {
                ClearCredentialsLocked();
                var error = new CaptureGateAuthorityException(401);
                captureGateClearance = new CaptureGateClearance(error, scope, credentialGeneration, generation); throw error;
            }
            CheckCaptureGateIdentityLocked(scope);
            // A current full-resource denial remains authoritative after Cancel and producer self-invalidation.
            if ((int)response.StatusCode is 403 or 404 or 410)
            {
                ClearCaptureGateLocked(); ClearContentLocked(); ClearExportLocked(); ClearManagementLocked();
                selectedAccess = null; captureGateAccessAt = 0; freshCaptureRequired = true; captureCacheRevision++;
                var error = new CaptureGateAuthorityException((int)response.StatusCode);
                captureGateClearance = new CaptureGateClearance(error, scope, credentialGeneration, generation); throw error;
            }
            CheckCaptureGateOperationLocked(scope);
            if (response.StatusCode == System.Net.HttpStatusCode.Conflict) throw new CaptureGateException(CaptureGateStatus.Conflict);
            if (!response.IsSuccessStatusCode) throw new CaptureGateException(CaptureGateStatus.Unavailable);
        }
    }
    internal bool TakeCaptureGateClearance(CaptureGateAuthorityException error, Guid credential, Guid resource, string tenant, string sid)
    {
        lock (stateGate)
        {
            if (captureGateClearance is not { } proof || !ReferenceEquals(proof.Error, error) || disposed ||
                proof.Request.Credential != credential || proof.ResultCredential != credentialGeneration || proof.ResultGeneration != generation ||
                (error.StatusCode != 401 && (proof.Request.Generation != resource || proof.Request.Tenant != tenant || proof.Request.Sid != sid))) return false;
            captureGateClearance = null; return true;
        }
    }
    private async Task<CaptureGateDocument> BoundedCaptureGateSendAsync(CaptureGateScope scope, byte[]? body, CaptureGateDocument? loaded, bool paused, CancellationToken token)
    {
        if (!IsIdentifier(scope.Sid) || body?.Length > CaptureGate.MaxBodyBytes || (body == null) != (loaded == null))
            throw new CaptureGateException(CaptureGateStatus.InvalidRequest);
        // Fixed route ONLY: no owner/transcript preflight, query, provider readiness or creation retry key.
        var path = "/v1/sessions/" + scope.Sid + "/capture-gate";
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(token); timeout.CancelAfter(TimeSpan.FromSeconds(15));
        using var request = new HttpRequestMessage(body == null ? HttpMethod.Get : HttpMethod.Post, new Uri(Origin, path));
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", scope.Bearer);
        request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));
        request.Headers.AcceptEncoding.Add(new StringWithQualityHeaderValue("identity"));
        if (body != null) { request.Content = new ByteArrayContent(body); request.Content.Headers.ContentType = new MediaTypeHeaderValue("application/json") { CharSet = "utf-8" }; }
        lock (stateGate) { CheckCaptureGateOperationLocked(scope); } timeout.Token.ThrowIfCancellationRequested();
        using var response = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, timeout.Token);
        CheckCaptureGateResponse(scope, response); timeout.Token.ThrowIfCancellationRequested();
        var length = CaptureGate.ValidateHeaders(response.Headers, response.Content.Headers);
        var buffer = new byte[8192]; using var memory = new MemoryStream(); byte[]? payload = null;
        try
        {
            using var stream = await response.Content.ReadAsStreamAsync(timeout.Token);
            while (true)
            {
                var count = await stream.ReadAsync(buffer.AsMemory(), timeout.Token);
                lock (stateGate) { CheckCaptureGateOperationLocked(scope); } timeout.Token.ThrowIfCancellationRequested();
                if (count == 0) break;
                if (memory.Length + count > CaptureGate.MaxBytes) throw new CaptureGateException(CaptureGateStatus.Unavailable);
                memory.Write(buffer, 0, count);
            }
            if (length.HasValue && length.Value != memory.Length) throw new CaptureGateException(CaptureGateStatus.Unavailable);
            payload = memory.ToArray(); CaptureGate.ValidatePayload(payload);
            using var document = JsonDocument.Parse(payload);
            var next = loaded == null ? CaptureGate.Parse(document.RootElement, scope.Sid) : CaptureGate.ParseSaved(document.RootElement, loaded, paused);
            lock (stateGate) { CheckCaptureGateOperationLocked(scope); } timeout.Token.ThrowIfCancellationRequested();
            return next;
        }
        catch (JsonException) { throw new CaptureGateException(CaptureGateStatus.Unavailable); }
        finally
        {
            Array.Clear(buffer); if (payload != null) Array.Clear(payload);
            if (memory.TryGetBuffer(out var owned) && owned.Array != null) Array.Clear(owned.Array);
        }
    }
    public async Task<CaptureGateDocument> LoadCaptureGateAsync(CancellationToken token)
    {
        (CaptureGateScope Scope, CancellationTokenSource Cancellation) operation;
        lock (stateGate) { operation = BeginCaptureGateLocked(token); captureGateBaseline = null; }
        using var cancellation = operation.Cancellation; var scope = operation.Scope;
        try
        {
            var next = await BoundedCaptureGateSendAsync(scope, null, null, false, cancellation.Token);
            lock (stateGate)
            {
                RequireCaptureGateRightsLocked(scope, false); cancellation.Token.ThrowIfCancellationRequested();
                captureGateBaseline = new CaptureGateBaseline(scope, next);
            }
            return next;
        }
        finally { FinishCaptureGate(cancellation); }
    }
    public async Task<CaptureGateDocument> SaveCaptureGateAsync(CaptureGateDocument loaded, bool paused, bool confirmed, CancellationToken token)
    {
        // Reject old objects, wrong targets and overflow BEFORE nonce changes or clearing a newer baseline.
        lock (stateGate) { CheckLoadedCaptureGateLocked(CaptureGateScopeLocked(), loaded); }
        var body = CaptureGate.Serialize(loaded, paused, confirmed);
        try
        {
            (CaptureGateScope Scope, CancellationTokenSource Cancellation) operation;
            lock (stateGate)
            {
                var before = CaptureGateScopeLocked(); CheckLoadedCaptureGateLocked(before, loaded); RequireCaptureGateRightsLocked(before, true);
                operation = BeginCaptureGateLocked(token);
                CheckLoadedCaptureGateLocked(operation.Scope, loaded).Consumed = true; // Success, 409 and uncertain POST all require explicit Load.
                freshCaptureRequired = true; captureCacheRevision++; // Ambiguous writes also cannot retain stale capture authority.
            }
            using var cancellation = operation.Cancellation; var scope = operation.Scope;
            try
            {
                var saved = await BoundedCaptureGateSendAsync(scope, body, loaded, paused, cancellation.Token);
                lock (stateGate)
                {
                    CheckCaptureGateOperationLocked(scope); cancellation.Token.ThrowIfCancellationRequested();
                    // Keep read/control and the authorized selection. Resume never synthesizes Capture=true.
                    freshCaptureRequired = true; captureCacheRevision++;
                }
                return saved;
            }
            finally { FinishCaptureGate(cancellation); }
        }
        finally { Array.Clear(body); }
    }

    // Separate GET boundary: generic CreateRequest remains query-free and legacy 401 behavior is unchanged.
    private sealed record ExportScope(Guid Generation, string Bearer, string Sid, string Tenant, long Serial);
    private TranscriptExportReceipt? exportReceipt;
    private long exportOperation;
    private void ClearExportLocked() { exportOperation++; exportReceipt?.Dispose(); exportReceipt = null; }
    private ExportScope CaptureExportScopeLocked()
    {
        var tenant = RequireWorkspaceLocked();
        var sid = SessionId ?? throw new InvalidOperationException("Select a session");
        if (!IsIdentifier(sid)) throw new InvalidOperationException("Invalid selected session");
        return new ExportScope(generation, bearer!, sid, tenant, exportOperation);
    }
    private void CheckExportScopeLocked(ExportScope scope)
    {
        CheckGeneration(scope.Generation);
        if (scope.Serial != exportOperation || bearer != scope.Bearer || SessionId != scope.Sid || RequireWorkspaceLocked() != scope.Tenant)
            throw new OperationCanceledException("Export scope changed");
    }
    private void RequireExportRightsLocked(ExportScope scope)
    {
        CheckExportScopeLocked(scope);
        if (selectedAccess?.Metadata.Id != scope.Sid || !TranscriptExport.CanExport(selectedAccess))
            throw new InvalidOperationException("Current session does not authorize export");
        // Export needs Read AND Export, not Capture/Control/idle; completed sessions are eligible.
    }
    private void CheckExportResponse(ExportScope scope, HttpResponseMessage response)
    {
        lock (stateGate)
        {
            // Header-first identity authority precedes cancellation, body parsing and UI render serials.
            CheckGeneration(scope.Generation);
            if (bearer != scope.Bearer) throw new OperationCanceledException("Export credential changed");
            if (response.StatusCode == System.Net.HttpStatusCode.Unauthorized)
            {
                ClearCredentialsLocked();
                throw new ApiHttpException(401, "Login required; in-memory credentials cleared", generation, scope.Generation);
            }
            CheckExportScopeLocked(scope);
        }
        if (!response.IsSuccessStatusCode)
            throw new ApiHttpException((int)response.StatusCode, "Transcript request rejected", requestGeneration: scope.Generation);
    }
    public async Task FreshSnapshotAsync(CancellationToken cancellationToken)
    {
        ExportScope scope; lock (stateGate) { scope = CaptureExportScopeLocked(); }
        await FreshSnapshotAsync(scope, cancellationToken);
    }
    private async Task FreshSnapshotAsync(ExportScope scope, CancellationToken cancellationToken)
    {
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeout.CancelAfter(TimeSpan.FromSeconds(15));
        using var request = CreateRequest(HttpMethod.Get, $"/v1/sessions/{Uri.EscapeDataString(scope.Sid)}", null, true, scope.Bearer, null);
        lock (stateGate) { CheckExportScopeLocked(scope); }
        using var response = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, timeout.Token);
        CheckExportResponse(scope, response); timeout.Token.ThrowIfCancellationRequested();
        if (response.Content.Headers.ContentLength is < 0 or > TranscriptExport.MaxBytes) throw new InvalidOperationException("Snapshot too large");
        var buffer = new byte[32 * 1024]; using var body = new MemoryStream(); byte[]? payload = null;
        try
        {
            using var stream = await response.Content.ReadAsStreamAsync(timeout.Token);
            lock (stateGate) { CheckExportScopeLocked(scope); }
            while (true)
            {
                var count = await stream.ReadAsync(buffer.AsMemory(), timeout.Token);
                lock (stateGate) { CheckExportScopeLocked(scope); }
                timeout.Token.ThrowIfCancellationRequested();
                if (count == 0) break;
                if (body.Length + count > TranscriptExport.MaxBytes) throw new InvalidOperationException("Snapshot too large");
                body.Write(buffer, 0, count);
            }
            payload = body.ToArray(); TranscriptExport.ValidatePayload(payload);
            using var document = JsonDocument.Parse(payload);
            lock (stateGate)
            {
                CheckExportScopeLocked(scope); timeout.Token.ThrowIfCancellationRequested();
                if (!document.RootElement.TryGetProperty("expires_at", out _)) throw new InvalidOperationException("Export expiry is unknown");
                selectedAccess = WorkspaceDirectory.ParseSelectedSession(document.RootElement, scope.Sid, scope.Tenant);
                RequireExportRightsLocked(scope);
            }
        }
        finally
        {
            TranscriptExport.Wipe(buffer); TranscriptExport.Wipe(payload);
            if (body.TryGetBuffer(out var owned) && owned.Array != null) TranscriptExport.Wipe(owned.Array);
        }
    }
    public async Task<TranscriptExportReceipt> ExportTranscriptAsync(TranscriptFormat format, TranscriptEdition edition, CancellationToken cancellationToken)
    {
        // Enum switches reject arbitrary queries before any network operation.
        var formatName = TranscriptExport.FormatName(format); var editionName = TranscriptExport.EditionName(edition);
        ExportScope scope; lock (stateGate) { ClearExportLocked(); scope = CaptureExportScopeLocked(); }
        await FreshSnapshotAsync(scope, cancellationToken);
        lock (stateGate) { RequireExportRightsLocked(scope); }
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeout.CancelAfter(TimeSpan.FromSeconds(15));
        using var request = new HttpRequestMessage(HttpMethod.Get,
            $"/v1/sessions/{Uri.EscapeDataString(scope.Sid)}/transcript/export?format={formatName}&edition={editionName}");
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", scope.Bearer);
        using var response = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, timeout.Token);
        CheckExportResponse(scope, response); timeout.Token.ThrowIfCancellationRequested();
        var headers = TranscriptExport.ValidateHeaders(response.Headers, response.Content.Headers, format);
        var buffer = new byte[32 * 1024];
        using var body = new MemoryStream();
        byte[]? payload = null;
        try
        {
            using var stream = await response.Content.ReadAsStreamAsync(timeout.Token);
            lock (stateGate) { RequireExportRightsLocked(scope); }
            while (true)
            {
                var count = await stream.ReadAsync(buffer.AsMemory(), timeout.Token);
                lock (stateGate) { RequireExportRightsLocked(scope); }
                timeout.Token.ThrowIfCancellationRequested();
                if (count == 0) break;
                if (body.Length + count > TranscriptExport.MaxBytes) throw new InvalidOperationException("Transcript export too large");
                body.Write(buffer, 0, count);
            }
            if (headers.Length.HasValue && headers.Length.Value != body.Length) throw new InvalidOperationException("Transcript length mismatch");
            payload = body.ToArray(); TranscriptExport.ValidatePayload(payload);
            lock (stateGate)
            {
                RequireExportRightsLocked(scope); timeout.Token.ThrowIfCancellationRequested();
                var receipt = new TranscriptExportReceipt(scope, scope.Sid, scope.Tenant, format, edition, headers.Version, payload);
                exportReceipt?.Dispose(); exportReceipt = receipt; return receipt;
            }
        }
        finally
        {
            TranscriptExport.Wipe(buffer); TranscriptExport.Wipe(payload);
            if (body.TryGetBuffer(out var owned) && owned.Array != null) TranscriptExport.Wipe(owned.Array);
        }
    }
    public void RevalidateExportReceipt(TranscriptExportReceipt receipt)
    {
        lock (stateGate)
        {
            if (!ReferenceEquals(exportReceipt, receipt) || receipt.Authority is not ExportScope scope) throw new OperationCanceledException("Export discarded");
            RequireExportRightsLocked(scope);
        }
    }
    public async Task RevalidateExportReceiptAsync(TranscriptExportReceipt receipt, CancellationToken cancellationToken)
    {
        ExportScope scope;
        lock (stateGate)
        {
            RevalidateExportReceipt(receipt); scope = (ExportScope)receipt.Authority!;
        }
        await FreshSnapshotAsync(scope, cancellationToken);
        cancellationToken.ThrowIfCancellationRequested(); RevalidateExportReceipt(receipt);
    }
    public void SaveExportNewFile(TranscriptExportReceipt receipt, string path)
    {
        lock (stateGate)
        {
            RevalidateExportReceipt(receipt);
            receipt.WriteNewFile(path); // Same authority under lock, synchronous bounded write.
        }
    }
    public void DiscardExport() { lock (stateGate) { ClearExportLocked(); } }
    public void DiscardExport(TranscriptExportReceipt receipt)
    { lock (stateGate) { if (ReferenceEquals(exportReceipt, receipt)) ClearExportLocked(); } }
    // Independent content cancellation/nonce; never coupled to export or caption polling.
    private sealed record ContentScope(Guid IdentityGeneration, string Bearer, string Sid, string Tenant, long Nonce);
    private long contentNonce;
    private CancellationTokenSource? contentCancellation;
    private TranscriptHistory? contentHistory;
    private Guid contentHistoryGeneration;
    private string? contentHistoryTenant;
    private bool contentHistoryInvalid;
    private void CancelContentOperationLocked()
    { contentNonce++; contentCancellation?.Cancel(); contentCancellation = null; }
    private void ClearContentLocked()
    { CancelContentOperationLocked(); contentHistory = null; contentHistoryTenant = null; contentHistoryInvalid = false; }
    public void CancelContent() { lock (stateGate) { ClearContentLocked(); } }
    private (ContentScope Scope, CancellationTokenSource Cancellation) BeginContent(CancellationToken cancellationToken)
    {
        lock (stateGate)
        {
            var tenant = RequireWorkspaceLocked(); var sid = SessionId;
            if (sid == null || !IsIdentifier(sid)) throw new InvalidOperationException("Select an authorized content session");
            CancelContentOperationLocked();
            var cancellation = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
            contentCancellation = cancellation;
            return (new ContentScope(generation, bearer!, sid, tenant, contentNonce), cancellation);
        }
    }
    private void FinishContent(CancellationTokenSource cancellation)
    { lock (stateGate) { if (ReferenceEquals(contentCancellation, cancellation)) contentCancellation = null; } }
    private void CheckContentScopeLocked(ContentScope scope)
    {
        CheckGeneration(scope.IdentityGeneration);
        if (bearer != scope.Bearer || SessionId != scope.Sid || RequireWorkspaceLocked() != scope.Tenant || contentNonce != scope.Nonce)
            throw new OperationCanceledException("Content scope changed");
    }
    private void RequireContentRightsLocked(ContentScope scope, bool edit)
    {
        CheckContentScopeLocked(scope);
        if (selectedAccess?.Metadata.Id != scope.Sid || !(edit ? TranscriptContent.CanEdit(selectedAccess) : TranscriptContent.CanRead(selectedAccess)))
        {
            ClearContentLocked();
            throw new ApiHttpException(403, "Current session does not authorize transcript content", requestGeneration: scope.IdentityGeneration);
        }
    }
    private void CheckContentResponse(ContentScope scope, HttpResponseMessage response, bool history = false)
    {
        lock (stateGate)
        {
            // Replacement identity FIRST; current credential 401 wins cancellation and stale operation nonce.
            CheckGeneration(scope.IdentityGeneration);
            if (bearer != scope.Bearer) throw new OperationCanceledException("Content identity changed");
            if (response.StatusCode == System.Net.HttpStatusCode.Unauthorized)
            {
                ClearCredentialsLocked();
                throw new ApiHttpException(401, "Login required; in-memory credentials cleared", generation, scope.IdentityGeneration);
            }
            CheckContentScopeLocked(scope);
        }
        if (response.StatusCode == System.Net.HttpStatusCode.Conflict)
        {
            lock (stateGate) { CheckContentScopeLocked(scope); contentHistoryInvalid = true; }
            throw new TranscriptContentException(history ? TranscriptContentStatus.HistoryChanged : TranscriptContentStatus.EditConflict);
        }
        if (!response.IsSuccessStatusCode)
            throw new ApiHttpException((int)response.StatusCode, "Transcript content request rejected", requestGeneration: scope.IdentityGeneration);
    }
    private enum ContentRoute { Snapshot, History, Search, Save }
    private async Task<JsonElement> BoundedContentSendAsync(ContentScope scope, ContentRoute route, string? segment,
        string? query, int offset, object? body, CancellationToken cancellationToken, TranscriptHistoryPageRequest? pageRequest = null)
    {
        // Exact content endpoints and fixed query names only; generic API requests still reject queries.
        if (pageRequest != null && route != ContentRoute.History) throw new InvalidOperationException("Invalid history page route");
        if (!IsIdentifier(scope.Sid) || (segment != null && !IsIdentifier(segment))) throw new InvalidOperationException("Invalid content selection");
        var root = $"/v1/sessions/{scope.Sid}";
        string path; var method = HttpMethod.Get;
        switch (route)
        {
            case ContentRoute.Snapshot when segment == null && query == null && body == null: path = root; break;
            case ContentRoute.History when segment != null && query == null && body == null && pageRequest != null:
                TranscriptContent.ValidateHistoryPageRequest(pageRequest);
                path = root + $"/segments/{segment}/history?page_size=20&machine_after=" + Uri.EscapeDataString(pageRequest.MachineAfter) +
                    "&human_after=" + Uri.EscapeDataString(pageRequest.HumanAfter);
                if (pageRequest.HistoryVersion != null) path += "&history_version=" + Uri.EscapeDataString(pageRequest.HistoryVersion);
                break;
            case ContentRoute.Save when segment != null && query == null && body != null: path = root + $"/segments/{segment}/edits"; method = HttpMethod.Post; break;
            case ContentRoute.Search when segment == null && query != null && body == null:
                TranscriptContent.ValidateQuery(query); TranscriptContent.ValidateOffset(offset);
                path = root + "/search?q=" + Uri.EscapeDataString(query) + "&limit=50&offset=" + offset.ToString(System.Globalization.CultureInfo.InvariantCulture); break;
            default: throw new InvalidOperationException("Invalid content route");
        }
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeout.CancelAfter(TimeSpan.FromSeconds(15));
        var destination = new Uri(Origin, path);
        if (destination.Scheme != Origin.Scheme || destination.Authority != Origin.Authority || destination.Fragment.Length != 0)
            throw new InvalidOperationException("Invalid content origin");
        using var request = new HttpRequestMessage(method, destination);
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", scope.Bearer);
        if (body != null) request.Content = JsonContent.Create(body);
        lock (stateGate) { CheckContentScopeLocked(scope); }
        using var response = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, timeout.Token);
        CheckContentResponse(scope, response, route == ContentRoute.History); timeout.Token.ThrowIfCancellationRequested();
        if (response.Content.Headers.ContentLength is < 0 or > TranscriptContent.MaxBytes)
            throw new InvalidOperationException("Transcript content response too large");
        var buffer = new byte[32 * 1024]; using var memory = new MemoryStream(); byte[]? payload = null;
        try
        {
            using var stream = await response.Content.ReadAsStreamAsync(timeout.Token);
            while (true)
            {
                var count = await stream.ReadAsync(buffer.AsMemory(), timeout.Token);
                lock (stateGate) { CheckContentScopeLocked(scope); } timeout.Token.ThrowIfCancellationRequested();
                if (count == 0) break;
                if (memory.Length + count > TranscriptContent.MaxBytes) throw new InvalidOperationException("Transcript content response too large");
                memory.Write(buffer, 0, count);
            }
            payload = memory.ToArray(); TranscriptExport.ValidatePayload(payload);
            using var document = JsonDocument.Parse(payload);
            lock (stateGate) { CheckContentScopeLocked(scope); timeout.Token.ThrowIfCancellationRequested(); }
            return document.RootElement.Clone(); // Temporary wire value; public results retain only whitelisted typed fields.
        }
        catch (JsonException) { throw new InvalidOperationException("Invalid transcript content response"); }
        finally
        {
            TranscriptExport.Wipe(buffer); TranscriptExport.Wipe(payload);
            if (memory.TryGetBuffer(out var owned) && owned.Array != null) TranscriptExport.Wipe(owned.Array);
        }
    }
    private async Task FreshContentSnapshotAsync(ContentScope scope, bool edit, CancellationToken cancellationToken)
    {
        var snapshot = await BoundedContentSendAsync(scope, ContentRoute.Snapshot, null, null, 0, null, cancellationToken);
        if (!snapshot.TryGetProperty("expires_at", out _)) throw new InvalidOperationException("Content expiry is unknown");
        lock (stateGate)
        {
            CheckContentScopeLocked(scope);
            if (TranscriptContent.KnownReadDenied(snapshot, scope.Sid, scope.Tenant))
            {
                ClearContentLocked();
                throw new ApiHttpException(403, "Current session does not authorize transcript content", requestGeneration: scope.IdentityGeneration);
            }
        }
        var access = WorkspaceDirectory.ParseSelectedSession(snapshot, scope.Sid, scope.Tenant);
        lock (stateGate)
        {
            CheckContentScopeLocked(scope); cancellationToken.ThrowIfCancellationRequested();
            selectedAccess = access; RequireContentRightsLocked(scope, edit);
        }
        // Owner + Read, and Edit for Save. Capture, Control, provider readiness and completion are not gates.
    }
    public async Task<TranscriptHistory> GetTranscriptHistoryAsync(string segment, CancellationToken cancellationToken)
    {
        if (!IsIdentifier(segment)) throw new InvalidOperationException("Invalid segment id");
        var operation = BeginContent(cancellationToken); using var cancellation = operation.Cancellation; var scope = operation.Scope;
        try
        {
            lock (stateGate) { CheckContentScopeLocked(scope); contentHistory = null; contentHistoryInvalid = false; }
            await FreshContentSnapshotAsync(scope, false, cancellation.Token);
            var request = new TranscriptHistoryPageRequest("0", "0");
            var wire = await BoundedContentSendAsync(scope, ContentRoute.History, segment, null, 0, null, cancellation.Token, request);
            var next = TranscriptContent.ParseHistory(wire, scope.Sid, segment, request);
            lock (stateGate)
            {
                RequireContentRightsLocked(scope, false); cancellation.Token.ThrowIfCancellationRequested();
                contentHistory = next; contentHistoryGeneration = scope.IdentityGeneration; contentHistoryTenant = scope.Tenant;
            }
            return next;
        }
        finally { FinishContent(cancellation); }
    }
    public async Task<TranscriptHistory> GetTranscriptHistoryPageAsync(TranscriptHistory loadedHistory, string machineAfter, string humanAfter, CancellationToken cancellationToken)
    {
        var page = loadedHistory.Page ?? throw new InvalidOperationException("Reload for paged history");
        var request = new TranscriptHistoryPageRequest(machineAfter, humanAfter, TranscriptContent.ValidateHistoryVersion(page.Version));
        TranscriptContent.ValidateHistoryPageRequest(request);
        var machineChanged = machineAfter != page.MachineAfter; var humanChanged = humanAfter != page.HumanAfter;
        if (machineChanged == humanChanged || (machineChanged && machineAfter != page.MachineNext && machineAfter != page.MachinePrevious) ||
            (humanChanged && humanAfter != page.HumanNext && humanAfter != page.HumanPrevious)) throw new InvalidOperationException("Invalid history page navigation");
        var operation = BeginContent(cancellationToken); using var cancellation = operation.Cancellation; var scope = operation.Scope;
        try
        {
            lock (stateGate) { CheckLoadedContentLocked(scope, loadedHistory); }
            await FreshContentSnapshotAsync(scope, false, cancellation.Token);
            lock (stateGate) { CheckLoadedContentLocked(scope, loadedHistory); RequireContentRightsLocked(scope, false); }
            var wire = await BoundedContentSendAsync(scope, ContentRoute.History, loadedHistory.SegmentId, null, 0, null, cancellation.Token, request);
            var next = TranscriptContent.ParseHistory(wire, scope.Sid, loadedHistory.SegmentId, request);
            if (next.Machine != loadedHistory.Machine || next.EditVersion != loadedHistory.EditVersion || next.LatestHumanEdit != loadedHistory.LatestHumanEdit ||
                (!machineChanged && !next.History.SequenceEqual(loadedHistory.History)) || (!humanChanged && !next.HumanEdits.SequenceEqual(loadedHistory.HumanEdits)))
                throw new InvalidOperationException("History page baseline mismatch");
            lock (stateGate)
            {
                RequireContentRightsLocked(scope, false); CheckLoadedContentLocked(scope, loadedHistory); cancellation.Token.ThrowIfCancellationRequested();
                contentHistory = next;
            }
            return next;
        }
        finally { FinishContent(cancellation); }
    }
    public async Task<TranscriptSearchPage> SearchTranscriptAsync(string query, int offset, CancellationToken cancellationToken)
    {
        TranscriptContent.ValidateQuery(query); TranscriptContent.ValidateOffset(offset);
        var operation = BeginContent(cancellationToken); using var cancellation = operation.Cancellation; var scope = operation.Scope;
        try
        {
            await FreshContentSnapshotAsync(scope, false, cancellation.Token);
            var wire = await BoundedContentSendAsync(scope, ContentRoute.Search, null, query, offset, null, cancellation.Token);
            var next = TranscriptContent.ParseSearch(wire, scope.Sid, query, offset);
            lock (stateGate) { RequireContentRightsLocked(scope, false); cancellation.Token.ThrowIfCancellationRequested(); }
            return next;
        }
        finally { FinishContent(cancellation); }
    }
    public async Task<TranscriptHistory> SaveTranscriptEditAsync(string segment, TranscriptHistory loadedHistory,
        string draftSource, string draftTranslated, string reason, CancellationToken cancellationToken)
    {
        if (!IsIdentifier(segment) || loadedHistory.SegmentId != segment) throw new InvalidOperationException("Reload selected segment history first");
        var patch = TranscriptContent.BuildEditPatch(loadedHistory, draftSource, draftTranslated, reason);
        var operation = BeginContent(cancellationToken); using var cancellation = operation.Cancellation; var scope = operation.Scope;
        try
        {
            lock (stateGate) { CheckLoadedContentLocked(scope, loadedHistory); }
            await FreshContentSnapshotAsync(scope, true, cancellation.Token);
            lock (stateGate) { CheckLoadedContentLocked(scope, loadedHistory); RequireContentRightsLocked(scope, true); }
            var wire = await BoundedContentSendAsync(scope, ContentRoute.Save, segment, null, 0, patch, cancellation.Token);
            var saved = TranscriptContent.ParseSaved(wire, scope.Sid, segment, loadedHistory.EditVersion);
            if (loadedHistory.HumanEdits.Any(row => row.RowId == saved.RowId) ||
                (loadedHistory.LatestHumanEdit != null && saved.RowId <= loadedHistory.LatestHumanEdit.RowId))
                throw new InvalidOperationException("Invalid saved edit response");
            var next = new TranscriptHistory(scope.Sid, segment, loadedHistory.Machine, loadedHistory.History.ToArray(),
                loadedHistory.HumanEdits.ToArray(), saved.EditVersion, saved);
            lock (stateGate)
            {
                RequireContentRightsLocked(scope, true); CheckLoadedContentLocked(scope, loadedHistory); cancellation.Token.ThrowIfCancellationRequested();
                contentHistory = next; contentHistoryInvalid = true;
            }
            return next; // A successful mutation invalidates the history pin; only explicit Reload enables further operations.
        }
        finally { FinishContent(cancellation); }
    }
    private void CheckLoadedContentLocked(ContentScope scope, TranscriptHistory loaded)
    {
        CheckContentScopeLocked(scope);
        if (contentHistoryInvalid || !ReferenceEquals(contentHistory, loaded) || loaded.SessionId != scope.Sid ||
            contentHistoryGeneration != scope.IdentityGeneration || contentHistoryTenant != scope.Tenant)
            throw new InvalidOperationException("Reload selected segment history first");
    }
    // Login inventory owns account-only identity and operation fences, independent of resource cards.
    private sealed record LoginAccount(Guid Generation, string Bearer);
    private sealed record LoginOperation(LoginAccount Account, long Nonce);
    private sealed record LoginClearance(LoginRevocation Result, Guid RequestGeneration, Guid ClearedGeneration);
    private LoginPage? loginPage;
    private LoginAccount? loginPageAccount;
    private long loginNonce, loginLoadedAt;
    private bool loginPageConsumed;
    private LoginClearance? loginClearance;
    private void ClearLoginsLocked()
    { loginNonce++; loginPage = null; loginPageAccount = null; loginPageConsumed = true; }
    public void CancelLogins() { lock (stateGate) { ClearLoginsLocked(); } }
    private LoginAccount CaptureLoginAccountLocked()
    {
        CheckNotDisposed();
        return new LoginAccount(generation, bearer ?? throw new LoginInventoryException(LoginInventoryStatus.ReloadRequired));
    }
    private void CheckLoginAccountLocked(LoginAccount account)
    {
        CheckGeneration(account.Generation);
        if (bearer != account.Bearer) throw new OperationCanceledException("Login credential changed");
    }
    private void CheckLoginOperationLocked(LoginOperation operation)
    {
        CheckLoginAccountLocked(operation.Account);
        if (loginNonce != operation.Nonce) throw new OperationCanceledException("Login operation changed");
    }
    private void CheckLoadedLoginsLocked(LoginAccount account, LoginPage loaded, LoginCredential? selected = null)
    {
        CheckLoginAccountLocked(account);
        if (loginPageConsumed || !ReferenceEquals(loginPage, loaded) || loginPageAccount != account || !LoginInventory.IsFresh(loginLoadedAt) ||
            (selected != null && !loaded.Logins.Any(row => ReferenceEquals(row, selected))))
            throw new LoginInventoryException(LoginInventoryStatus.ReloadRequired);
    }
    private void CheckLoginResponse(LoginAccount account, HttpResponseMessage response)
    {
        lock (stateGate)
        {
            // Old account first; current credential 401 precedes nonce/cancellation/body work.
            CheckLoginAccountLocked(account);
            if (response.StatusCode == System.Net.HttpStatusCode.Unauthorized)
            {
                ClearCredentialsLocked();
                throw new ApiHttpException(401, "Login required; in-memory credentials cleared", generation, account.Generation);
            }
        }
        if (response.StatusCode == System.Net.HttpStatusCode.Forbidden) throw new LoginInventoryException(LoginInventoryStatus.WrongPassword);
        if (response.StatusCode == System.Net.HttpStatusCode.NotFound) throw new LoginInventoryException(LoginInventoryStatus.NotFound);
        if (response.StatusCode == System.Net.HttpStatusCode.Conflict) throw new LoginInventoryException(LoginInventoryStatus.Conflict);
        if ((int)response.StatusCode == 413) throw new LoginInventoryException(LoginInventoryStatus.TooLarge);
        if ((int)response.StatusCode != 200) throw new LoginInventoryException(LoginInventoryStatus.Failed);
    }
    private async Task<JsonElement> BoundedLoginSendAsync(LoginAccount account, string? after, byte[]? body)
    {
        if ((after != null && !LoginInventory.IsLoginId(after)) || body?.Length > LoginInventory.MaxBodyBytes || (body != null && after != null))
            throw new LoginInventoryException(LoginInventoryStatus.InvalidRequest);
        var path = body == null ? "/v1/auth/logins?limit=50" + (after == null ? "" : "&after=" + Uri.EscapeDataString(after)) : "/v1/auth/logins/revoke";
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        using var request = new HttpRequestMessage(body == null ? HttpMethod.Get : HttpMethod.Post, new Uri(Origin, path));
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", account.Bearer);
        request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));
        request.Headers.AcceptEncoding.Add(new StringWithQualityHeaderValue("identity"));
        if (body != null) { request.Content = new ByteArrayContent(body); request.Content.Headers.ContentType = new MediaTypeHeaderValue("application/json") { CharSet = "utf-8" }; }
        lock (stateGate) { CheckLoginAccountLocked(account); }
        // Once dispatched, local Cancel invalidates view ownership but does not suppress a self-revoke receipt.
        using var response = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, timeout.Token);
        CheckLoginResponse(account, response);
        var length = LoginInventory.ValidateHeaders(response.Headers, response.Content.Headers);
        var buffer = new byte[16 * 1024]; using var memory = new MemoryStream(); byte[]? payload = null;
        try
        {
            using var stream = await response.Content.ReadAsStreamAsync(timeout.Token);
            while (true)
            {
                var count = await stream.ReadAsync(buffer.AsMemory(), timeout.Token);
                lock (stateGate) { CheckLoginAccountLocked(account); }
                if (count == 0) break;
                if (memory.Length + count > LoginInventory.MaxBytes) throw new LoginInventoryException(LoginInventoryStatus.TooLarge);
                memory.Write(buffer, 0, count);
            }
            if (length.HasValue && length.Value != memory.Length) throw new LoginInventoryException(LoginInventoryStatus.InvalidResponse);
            payload = memory.ToArray(); LoginInventory.ValidatePayload(payload);
            using var document = JsonDocument.Parse(payload, new JsonDocumentOptions { MaxDepth = 16 });
            lock (stateGate) { CheckLoginAccountLocked(account); }
            return document.RootElement.Clone();
        }
        catch (JsonException) { throw new LoginInventoryException(LoginInventoryStatus.InvalidResponse); }
        finally
        {
            Array.Clear(buffer); if (payload != null) Array.Clear(payload);
            if (memory.TryGetBuffer(out var owned) && owned.Array != null) Array.Clear(owned.Array);
        }
    }
    public async Task<LoginPage> ListLoginsAsync(LoginPage? previous, bool next, CancellationToken cancellationToken)
    {
        LoginOperation operation; string? after = null;
        lock (stateGate)
        {
            var account = CaptureLoginAccountLocked();
            if (next)
            {
                if (previous == null) throw new LoginInventoryException(LoginInventoryStatus.InvalidRequest);
                CheckLoadedLoginsLocked(account, previous); after = previous.NextAfter ?? throw new LoginInventoryException(LoginInventoryStatus.InvalidRequest);
            }
            cancellationToken.ThrowIfCancellationRequested(); ClearLoginsLocked(); operation = new LoginOperation(account, loginNonce);
        }
        var wire = await BoundedLoginSendAsync(operation.Account, after, null); var page = LoginInventory.ParsePage(wire, after);
        lock (stateGate)
        {
            CheckLoginOperationLocked(operation); cancellationToken.ThrowIfCancellationRequested();
            loginPage = page; loginPageAccount = operation.Account; loginPageConsumed = false; loginLoadedAt = Stopwatch.GetTimestamp();
        }
        return page;
    }
    public Task<LoginRevocation> RevokeLoginAsync(LoginPage loaded, LoginCredential selected, string currentPassword, bool confirmed, CancellationToken cancellationToken)
    {
        // Serialize before async ownership: the password is never retained in operation metadata.
        var body = LoginInventory.RevokeBody(selected, currentPassword, confirmed);
        try
        {
            LoginOperation operation;
            lock (stateGate)
            {
                var account = CaptureLoginAccountLocked(); CheckLoadedLoginsLocked(account, loaded, selected);
                cancellationToken.ThrowIfCancellationRequested(); loginPageConsumed = true; operation = new LoginOperation(account, ++loginNonce);
            }
            return RevokeLoginCoreAsync(operation, selected, body, cancellationToken);
        }
        catch { Array.Clear(body); throw; }
    }
    private async Task<LoginRevocation> RevokeLoginCoreAsync(LoginOperation operation, LoginCredential selected, byte[] body, CancellationToken cancellationToken)
    {
        try
        {
            var wire = await BoundedLoginSendAsync(operation.Account, null, body);
            var result = LoginInventory.ParseRevocation(wire, selected);
            lock (stateGate)
            {
                CheckLoginAccountLocked(operation.Account);
                if (result.RequiresLogin)
                {
                    // Validated selected self-response wins ordinary Cancel/new-operation filtering.
                    ClearCredentialsLocked();
                    loginClearance = new LoginClearance(result, operation.Account.Generation, generation);
                    return result;
                }
                CheckLoginOperationLocked(operation); cancellationToken.ThrowIfCancellationRequested(); ClearLoginsLocked();
            }
            return result;
        }
        finally { Array.Clear(body); }
    }
    internal Guid? TakeLoginClearance(LoginRevocation result, Guid requestGeneration)
    {
        lock (stateGate)
        {
            // Public receipt fields alone grant no authority; consume the private producer-owned generation proof.
            if (loginClearance is not { } proof || !ReferenceEquals(proof.Result, result) || proof.RequestGeneration != requestGeneration ||
                proof.ClearedGeneration != generation || bearer != null || disposed) return null;
            loginClearance = null; return proof.ClearedGeneration;
        }
    }
    // Management owns its nonce and typed baselines independently of caption/content/export work.
    private sealed record ManagementScope(Guid IdentityGeneration, string Bearer, string Sid, string Tenant, long Nonce);
    private sealed class ManagementBaseline(ManagementScope scope, object document, long? loadedAt = null, double? contentExpiresAt = null)
    {
        public ManagementScope Scope { get; } = scope;
        public object Document { get; } = document;
        public long LoadedAt { get; } = loadedAt ?? Stopwatch.GetTimestamp();
        public double? ContentExpiresAt { get; } = contentExpiresAt;
        public bool Consumed { get; set; }
    }
    private readonly Dictionary<ManagementCard, ManagementBaseline> managementBaselines = new();
    private long managementNonce;
    private CancellationTokenSource? managementCancellation;
    private void CancelManagementOperationLocked()
    { managementNonce++; managementCancellation?.Cancel(); managementCancellation = null; }
    private void ClearManagementLocked()
    { CancelManagementOperationLocked(); managementBaselines.Clear(); }
    public void CancelManagement() { lock (stateGate) { ClearManagementLocked(); } }
    public void DiscardManagementCard(ManagementCard card) { lock (stateGate) { managementBaselines.Remove(card); } }
    private (ManagementScope Scope, CancellationTokenSource Cancellation) BeginManagement(CancellationToken token)
    {
        lock (stateGate)
        {
            var tenant = RequireWorkspaceLocked(); var sid = SessionId;
            if (sid == null || !IsIdentifier(sid)) throw new SessionManagementException(ManagementStatus.InvalidRequest);
            CancelManagementOperationLocked();
            var cancellation = CancellationTokenSource.CreateLinkedTokenSource(token); managementCancellation = cancellation;
            return (new ManagementScope(generation, bearer!, sid, tenant, managementNonce), cancellation);
        }
    }
    private void FinishManagement(CancellationTokenSource cancellation)
    { lock (stateGate) { if (ReferenceEquals(managementCancellation, cancellation)) managementCancellation = null; } }
    private void CheckManagementIdentityLocked(ManagementScope scope)
    {
        CheckGeneration(scope.IdentityGeneration);
        if (bearer != scope.Bearer || SessionId != scope.Sid || RequireWorkspaceLocked() != scope.Tenant)
            throw new OperationCanceledException("Management resource scope changed");
    }
    private void CheckManagementScopeLocked(ManagementScope scope)
    {
        CheckManagementIdentityLocked(scope);
        if (managementNonce != scope.Nonce) throw new OperationCanceledException("Management operation changed");
    }
    private SessionManagementResourceException DenyManagementLocked(ManagementScope scope, int status)
    {
        CheckManagementIdentityLocked(scope);
        ClearManagementLocked(); ClearContentLocked(); ClearExportLocked();
        return new SessionManagementResourceException(status, scope.IdentityGeneration, scope.Tenant, scope.Sid);
    }
    private void RequireManagementRightsLocked(ManagementScope scope, bool mutation, ManagementCard card)
    {
        CheckManagementScopeLocked(scope);
        if (selectedAccess?.Metadata.Id != scope.Sid || !SessionManagement.CanRead(selectedAccess)) throw DenyManagementLocked(scope, 403);
        if (mutation && !SessionManagement.CanWrite(selectedAccess, card)) throw new SessionManagementException(ManagementStatus.Busy);
    }
    private void CheckManagementResponse(ManagementScope scope, HttpResponseMessage response)
    {
        lock (stateGate)
        {
            // Old identity first. Current credential 401 precedes nonce, cancellation and all response-body work.
            CheckGeneration(scope.IdentityGeneration);
            if (bearer != scope.Bearer) throw new OperationCanceledException("Management identity changed");
            if (response.StatusCode == System.Net.HttpStatusCode.Unauthorized)
            {
                ClearCredentialsLocked();
                throw new ApiHttpException(401, "Login required; in-memory credentials cleared", generation, scope.IdentityGeneration);
            }
            CheckManagementIdentityLocked(scope);
            // A full current resource denial remains authoritative even when an older operation was cancelled.
            if ((int)response.StatusCode is 403 or 404 or 410) throw DenyManagementLocked(scope, (int)response.StatusCode);
            CheckManagementScopeLocked(scope);
            if (response.StatusCode == System.Net.HttpStatusCode.Conflict) throw new SessionManagementException(ManagementStatus.Conflict);
        }
        if (!response.IsSuccessStatusCode) throw new ApiHttpException((int)response.StatusCode, "Session management request rejected", requestGeneration: scope.IdentityGeneration);
    }
    private enum ManagementRoute { Authority, Roles, RolePage, Glossary, Retention }
    private async Task<JsonElement> BoundedManagementSendAsync(ManagementScope scope, ManagementRoute route, byte[]? body, CancellationToken token, RolePageQuery? rolePage = null)
    {
        // All paths are fixed, all bodies were bounded before ANY authority HTTP request.
        if (!IsIdentifier(scope.Sid) || body?.Length > SessionManagement.MaxBodyBytes || (route == ManagementRoute.Authority && body != null) ||
            (route == ManagementRoute.RolePage ? body != null || rolePage == null : rolePage != null))
            throw new SessionManagementException(ManagementStatus.InvalidRequest);
        if (rolePage != null) RolePages.CheckRequest(scope.Tenant, scope.Sid, rolePage.After, rolePage.Version);
        var suffix = route switch { ManagementRoute.Authority => "", ManagementRoute.Roles or ManagementRoute.RolePage => "/roles", ManagementRoute.Glossary => "/glossary",
            ManagementRoute.Retention => "/retention", _ => throw new SessionManagementException(ManagementStatus.InvalidRequest) };
        var path = "/v1/sessions/" + scope.Sid + suffix + (rolePage?.Query ?? "");
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(token); timeout.CancelAfter(TimeSpan.FromSeconds(15));
        using var request = new HttpRequestMessage(body == null ? HttpMethod.Get : HttpMethod.Post, new Uri(Origin, path));
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", scope.Bearer);
        request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));
        request.Headers.AcceptEncoding.Add(new StringWithQualityHeaderValue("identity"));
        if (body != null) { request.Content = new ByteArrayContent(body); request.Content.Headers.ContentType = new MediaTypeHeaderValue("application/json") { CharSet = "utf-8" }; }
        lock (stateGate) { CheckManagementScopeLocked(scope); } token.ThrowIfCancellationRequested();
        using var response = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, timeout.Token);
        CheckManagementResponse(scope, response); timeout.Token.ThrowIfCancellationRequested();
        var length = SessionManagement.ValidateHeaders(response.Headers, response.Content.Headers);
        var buffer = new byte[32 * 1024]; using var memory = new MemoryStream(); byte[]? payload = null;
        try
        {
            using var stream = await response.Content.ReadAsStreamAsync(timeout.Token);
            while (true)
            {
                var count = await stream.ReadAsync(buffer.AsMemory(), timeout.Token);
                lock (stateGate) { CheckManagementScopeLocked(scope); } timeout.Token.ThrowIfCancellationRequested();
                if (count == 0) break;
                if (memory.Length + count > SessionManagement.MaxBytes) throw new SessionManagementException(ManagementStatus.InvalidResponse);
                memory.Write(buffer, 0, count);
            }
            if (length.HasValue && length.Value != memory.Length) throw new SessionManagementException(ManagementStatus.InvalidResponse);
            payload = memory.ToArray(); SessionManagement.ValidatePayload(payload);
            using var document = JsonDocument.Parse(payload);
            lock (stateGate) { CheckManagementScopeLocked(scope); } timeout.Token.ThrowIfCancellationRequested();
            return document.RootElement.Clone();
        }
        catch (JsonException) { throw new SessionManagementException(ManagementStatus.InvalidResponse); }
        finally
        {
            TranscriptExport.Wipe(buffer); TranscriptExport.Wipe(payload);
            if (memory.TryGetBuffer(out var owned) && owned.Array != null) TranscriptExport.Wipe(owned.Array);
        }
    }
    private async Task FreshManagementAuthorityAsync(ManagementScope scope, bool mutation, ManagementCard card, CancellationToken token)
    {
        var snapshot = await BoundedManagementSendAsync(scope, ManagementRoute.Authority, null, token);
        SelectedSessionAccess access;
        try { access = SessionManagement.ParseAuthority(snapshot, scope.Sid, scope.Tenant, mutation, card); }
        catch (SessionManagementException error) when (error.Status == ManagementStatus.PermissionRequired)
        { lock (stateGate) { throw DenyManagementLocked(scope, 403); } }
        lock (stateGate)
        {
            CheckManagementScopeLocked(scope); token.ThrowIfCancellationRequested();
            selectedAccess = access; RequireManagementRightsLocked(scope, mutation, card);
        }
    }
    private ManagementBaseline CheckLoadedManagementLocked(ManagementScope scope, ManagementCard card, object loaded)
    {
        CheckManagementScopeLocked(scope);
        if (!managementBaselines.TryGetValue(card, out var baseline) || baseline.Consumed || !ReferenceEquals(baseline.Document, loaded) ||
            baseline.Scope.IdentityGeneration != scope.IdentityGeneration || baseline.Scope.Bearer != scope.Bearer ||
            baseline.Scope.Tenant != scope.Tenant || baseline.Scope.Sid != scope.Sid || Stopwatch.GetElapsedTime(baseline.LoadedAt) >= TimeSpan.FromSeconds(300))
            throw new SessionManagementException(ManagementStatus.ReloadRequired);
        if (card == ManagementCard.Roles) CheckRolePageDeadlineLocked(baseline.LoadedAt, baseline.ContentExpiresAt);
        return baseline;
    }
    private void CheckRolePageDeadlineLocked(long loadedAt, double? expiresAt)
    {
        if (Stopwatch.GetElapsedTime(loadedAt) >= TimeSpan.FromSeconds(300) ||
            (expiresAt.HasValue && SessionManagement.NowSeconds >= expiresAt.Value) || !SessionManagement.CanRead(selectedAccess))
            throw new SessionManagementException(ManagementStatus.ReloadRequired);
    }
    private static double? RolePageContentExpiry(double? carried, double? current) =>
        carried.HasValue && current.HasValue ? Math.Min(carried.Value, current.Value) : carried ?? current;
    public bool IsSessionRolePageUsable(SessionRoles loaded)
    {
        lock (stateGate)
        {
            try
            {
                var tenant = RequireWorkspaceLocked(); var sid = SessionId ?? "";
                CheckLoadedManagementLocked(new ManagementScope(generation, bearer!, sid, tenant, managementNonce), ManagementCard.Roles, loaded);
                return loaded.Page is { } page && page.TenantId == tenant && page.SessionId == sid;
            }
            catch (InvalidOperationException) { return false; }
            catch (OperationCanceledException) { return false; }
        }
    }
    private async Task<T> LoadManagementAsync<T>(ManagementCard card, ManagementRoute route, Func<JsonElement, T> parse, CancellationToken token) where T : class
    {
        var operation = BeginManagement(token); using var cancellation = operation.Cancellation; var scope = operation.Scope;
        try
        {
            lock (stateGate) { managementBaselines.Remove(card); }
            // Retention GET has independent identity authority and NEVER obtains a content snapshot.
            if (card != ManagementCard.Retention) await FreshManagementAuthorityAsync(scope, false, card, cancellation.Token);
            var wire = await BoundedManagementSendAsync(scope, route, null, cancellation.Token); var next = parse(wire);
            if (card != ManagementCard.Retention) await FreshManagementAuthorityAsync(scope, false, card, cancellation.Token);
            lock (stateGate)
            {
                CheckManagementScopeLocked(scope); cancellation.Token.ThrowIfCancellationRequested();
                if (card != ManagementCard.Retention) RequireManagementRightsLocked(scope, false, card);
                managementBaselines[card] = new ManagementBaseline(scope, next);
                if (next is SessionRetention policy && SessionManagement.IsExpired(policy))
                {
                    selectedAccess = null; ResetCaptureGateSelectionLocked(); ClearContentLocked(); ClearExportLocked();
                    managementBaselines.Remove(ManagementCard.Roles); managementBaselines.Remove(ManagementCard.Glossary);
                }
            }
            return next;
        }
        finally { FinishManagement(cancellation); }
    }
    public Task<SessionRoles> GetSessionRolesAsync(CancellationToken token) => LoadSessionRolePageAsync(null, null, token);
    public Task<SessionRoles> GetSessionRolePageAsync(SessionRoles loaded, RolePageDirection direction, CancellationToken token) =>
        LoadSessionRolePageAsync(loaded, direction, token);
    private async Task<SessionRoles> LoadSessionRolePageAsync(SessionRoles? loaded, RolePageDirection? direction, CancellationToken token)
    {
        ManagementBaseline? previous = null; RolePageQuery query; long loadedAt; double? expiresAt;
        (ManagementScope Scope, CancellationTokenSource Cancellation) operation;
        lock (stateGate)
        {
            token.ThrowIfCancellationRequested();
            var tenant = RequireWorkspaceLocked(); var sid = SessionId ?? "";
            var current = new ManagementScope(generation, bearer!, sid, tenant, managementNonce);
            if (loaded != null)
            {
                // Object identity, original deadline and advertised edge are checked before nonce/cancel/clear/HTTP.
                previous = CheckLoadedManagementLocked(current, ManagementCard.Roles, loaded);
                if (loaded.Page is not { } page || page.TenantId != tenant || page.SessionId != sid || direction == null)
                    throw new SessionManagementException(ManagementStatus.ReloadRequired);
                query = RolePageQuery.Continue(page, direction.Value);
            }
            else
            {
                if (direction != null) throw new SessionManagementException(ManagementStatus.InvalidRequest);
                query = RolePageQuery.Initial();
            }
            RolePages.CheckRequest(tenant, sid, query.After, query.Version);
            operation = BeginManagement(token);
            if (previous != null) previous.Consumed = true; // Accepted read consumes ONLY this old role page.
            else managementBaselines.Remove(ManagementCard.Roles);
            loadedAt = previous?.LoadedAt ?? Stopwatch.GetTimestamp();
            expiresAt = RolePageContentExpiry(previous?.ContentExpiresAt, selectedAccess?.ExpiresAt);
        }
        using var cancellation = operation.Cancellation; var scope = operation.Scope;
        try
        {
            await FreshManagementAuthorityAsync(scope, false, ManagementCard.Roles, cancellation.Token);
            lock (stateGate)
            {
                CheckManagementScopeLocked(scope); cancellation.Token.ThrowIfCancellationRequested();
                expiresAt = RolePageContentExpiry(expiresAt, selectedAccess?.ExpiresAt); CheckRolePageDeadlineLocked(loadedAt, expiresAt);
            }
            var wire = await BoundedManagementSendAsync(scope, ManagementRoute.RolePage, null, cancellation.Token, query);
            var next = SessionManagement.ParseRolePage(wire, scope.Tenant, scope.Sid, query.After, query.Version);
            await FreshManagementAuthorityAsync(scope, false, ManagementCard.Roles, cancellation.Token);
            lock (stateGate)
            {
                CheckManagementScopeLocked(scope); cancellation.Token.ThrowIfCancellationRequested();
                RequireManagementRightsLocked(scope, false, ManagementCard.Roles);
                if (previous != null && (!managementBaselines.TryGetValue(ManagementCard.Roles, out var owned) || !ReferenceEquals(owned, previous)))
                    throw new SessionManagementException(ManagementStatus.ReloadRequired);
                expiresAt = RolePageContentExpiry(expiresAt, selectedAccess?.ExpiresAt); CheckRolePageDeadlineLocked(loadedAt, expiresAt);
                managementBaselines[ManagementCard.Roles] = new ManagementBaseline(scope, next, loadedAt, expiresAt);
            }
            return next;
        }
        catch
        {
            lock (stateGate)
            {
                // A delayed failure/cancellation must neither erase a successor nor affect another card.
                if (!disposed && generation == scope.IdentityGeneration && bearer == scope.Bearer && SessionId == scope.Sid &&
                    workspaces.ActiveTenantId == scope.Tenant && managementNonce == scope.Nonce && previous != null &&
                    managementBaselines.TryGetValue(ManagementCard.Roles, out var owned) && ReferenceEquals(owned, previous)) owned.Consumed = true;
            }
            throw; // No GET after a 409, hidden retry or fallback to the legacy ParseRoles helper.
        }
        finally { FinishManagement(cancellation); }
    }
    public Task<SessionGlossary> GetSessionGlossaryAsync(CancellationToken token) =>
        LoadManagementAsync(ManagementCard.Glossary, ManagementRoute.Glossary, SessionManagement.ParseGlossary, token);
    public Task<SessionRetention> GetSessionRetentionAsync(CancellationToken token)
    {
        string sid; lock (stateGate) { RequireWorkspaceLocked(); sid = SessionId ?? throw new SessionManagementException(ManagementStatus.InvalidRequest); }
        return LoadManagementAsync(ManagementCard.Retention, ManagementRoute.Retention, wire => SessionManagement.ParseRetention(wire, sid), token);
    }
    private async Task<T> SaveManagementAsync<T>(ManagementCard card, ManagementRoute route, object loaded, byte[] body,
        Func<JsonElement, T> parse, CancellationToken token) where T : class
    {
        try
        {
            // Reject wrong-card or replaced objects BEFORE beginning an operation can disturb another baseline.
            lock (stateGate)
            {
                var tenant = RequireWorkspaceLocked(); var sid = SessionId ?? "";
                CheckLoadedManagementLocked(new ManagementScope(generation, bearer!, sid, tenant, managementNonce), card, loaded);
                if (loaded is SessionRetention policy && policy.SessionId != sid) throw new SessionManagementException(ManagementStatus.ReloadRequired);
            }
            var operation = BeginManagement(token); using var cancellation = operation.Cancellation; var scope = operation.Scope;
            try
            {
                lock (stateGate) { CheckLoadedManagementLocked(scope, card, loaded); }
                await FreshManagementAuthorityAsync(scope, true, card, cancellation.Token);
                lock (stateGate)
                {
                    RequireManagementRightsLocked(scope, true, card);
                    CheckLoadedManagementLocked(scope, card, loaded).Consumed = true; // Any dispatched/uncertain save requires explicit Reload.
                }
                var wire = await BoundedManagementSendAsync(scope, route, body, cancellation.Token); var saved = parse(wire);
                // A new real owner/read check after success, except a validated expired policy receipt.
                // Conflict/transport/parse failure above NEVER triggers an automatic reconciliation GET.
                if (saved is not SessionRetention retention || !SessionManagement.IsExpired(retention))
                    await FreshManagementAuthorityAsync(scope, false, card, cancellation.Token);
                lock (stateGate)
                {
                    CheckManagementScopeLocked(scope); cancellation.Token.ThrowIfCancellationRequested();
                    if (saved is SessionRetention policy && SessionManagement.IsExpired(policy))
                    {
                        selectedAccess = null; ResetCaptureGateSelectionLocked(); ClearContentLocked(); ClearExportLocked();
                        managementBaselines.Remove(ManagementCard.Roles); managementBaselines.Remove(ManagementCard.Glossary);
                    }
                    else RequireManagementRightsLocked(scope, false, card);
                }
                return saved; // Verified receipt after successful-route authority check; no reconciliation or mutation retry.
            }
            finally { FinishManagement(cancellation); }
        }
        finally { TranscriptExport.Wipe(body); }
    }
    public Task<SessionRoleRow> SaveSessionRoleAsync(SessionRoles loaded, SessionRoleRow? selected, string userId, string role, bool revoked, bool confirmed, CancellationToken token)
    {
        if (!confirmed) throw new SessionManagementException(ManagementStatus.InvalidRequest);
        var expected = SessionManagement.RoleExpected(loaded, selected, userId, role);
        var body = SessionManagement.SerializeBody(new { user_id = userId, role, revoked, expected_version = expected });
        return SaveManagementAsync(ManagementCard.Roles, ManagementRoute.Roles, loaded, body,
            wire => SessionManagement.ParseSavedRole(wire, userId, role, revoked, expected), token);
    }
    public Task<SessionGlossary> SaveSessionGlossaryAsync(SessionGlossary loaded, IReadOnlyList<GlossaryTerm>? entries, CancellationToken token)
    {
        SessionManagement.Expected(loaded.Version); var terms = entries == null ? null : SessionManagement.ValidateTerms(entries);
        var body = SessionManagement.SerializeBody(new { expected_version = loaded.Version, entries = terms?.Select(term => new { source = term.Source, target = term.Target }).ToArray(), allow_active = false });
        return SaveManagementAsync(ManagementCard.Glossary, ManagementRoute.Glossary, loaded, body,
            wire => SessionManagement.ParseSavedGlossary(wire, loaded.Version, terms), token);
    }
    public Task<SessionRetention> SaveSessionRetentionAsync(SessionRetention loaded, int days, CancellationToken token)
    {
        SessionManagement.Expected(loaded.Version);
        if (days is < 0 or > 365 || loaded.Version < 1 || SessionManagement.IsExpired(loaded)) throw new SessionManagementException(ManagementStatus.InvalidRequest);
        var body = SessionManagement.SerializeBody(new { retention_days = days, expected_version = loaded.Version });
        return SaveManagementAsync(ManagementCard.Retention, ManagementRoute.Retention, loaded, body,
            wire => SessionManagement.ParseSavedRetention(wire, loaded.SessionId, days, loaded.Version), token);
    }
    private static bool IsIdentifier(string value) => value.Length is >= 1 and <= 128 &&
        value.All(c => c is >= 'A' and <= 'Z' or >= 'a' and <= 'z' or >= '0' and <= '9' or '_' or '-');
    private static bool IsCreationPath(string path)
    {
        if (path == "/v1/sessions") return true;
        var parts = path.Split('/');
        return parts.Length == 5 && parts[0] == "" && parts[1] == "v1" && parts[2] == "sessions" &&
            IsIdentifier(parts[3]) && parts[4] == "tracks";
    }
    private static HttpRequestMessage CreateRequest(HttpMethod method, string path, object? body, bool authenticated, string? token, string? idempotencyKey)
    {
        if (!path.StartsWith("/v1/", StringComparison.Ordinal) || path.Contains('?') || path.Contains('#') || path.Contains('\\')) throw new ArgumentException("API path must remain same-origin without URL credentials");
        if (idempotencyKey != null)
        {
            if (method != HttpMethod.Post || !authenticated || body == null || !IsCreationPath(path))
                throw new ArgumentException("Idempotency-Key is only allowed on authenticated POST creation requests");
            if (idempotencyKey.Length is < 16 or > 128 || !idempotencyKey.All(c =>
                c is >= 'A' and <= 'Z' or >= 'a' and <= 'z' or >= '0' and <= '9' or '_' or '-'))
                throw new ArgumentException("Idempotency-Key must match [A-Za-z0-9_-]{16,128}");
        }
        if (authenticated && token == null) throw new InvalidOperationException("Login required");
        var request = new HttpRequestMessage(method, path);
        if (authenticated) request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
        if (idempotencyKey != null) request.Headers.Add("Idempotency-Key", idempotencyKey);
        if (body != null) request.Content = JsonContent.Create(body);
        return request;
    }
    // No automatic retries, including HTTP 4xx/409. Reinvoke the same create method explicitly.
    public Task<JsonElement> SendAsync(HttpMethod method, string path, object? body = null, bool authenticated = true, string? idempotencyKey = null) =>
        SendAuthorizedAsync(method, path, body, authenticated, idempotencyKey);
    private async Task<JsonElement> SendAuthorizedAsync(HttpMethod method, string path, object? body, bool authenticated, string? idempotencyKey, Guid? expectedGeneration = null)
    {
        try { return await SendCoreAsync(method, path, body, authenticated, idempotencyKey, expectedGeneration); }
        catch (InvalidOperationException error) when (error.Data["http_status"] is int code && code == 401)
        { throw new ApiHttpException(401, error.Message, (Guid)error.Data["cleared_generation"]!); }
    }
    private async Task<JsonElement> SendCoreAsync(HttpMethod method, string path, object? body, bool authenticated, string? idempotencyKey, Guid? expectedGeneration = null)
    {
        Guid ticket; string? token;
        lock (stateGate)
        {
            CheckNotDisposed();
            ticket = generation;
            if (expectedGeneration.HasValue && expectedGeneration.Value != ticket) throw new OperationCanceledException("API scope changed");
            token = bearer;
        }
        using var request = CreateRequest(method, path, body, authenticated, token, idempotencyKey);
        using var response = await http.SendAsync(request);
        lock (stateGate)
        {
            CheckGeneration(ticket);
            if (authenticated && response.StatusCode == System.Net.HttpStatusCode.Unauthorized)
            {
                // A late rejection must never clear a replacement login or its creation keys.
                if (bearer != token) throw new OperationCanceledException("API scope changed");
                ClearCredentialsLocked();
                throw new InvalidOperationException("Login required; in-memory credentials cleared")
                { Data = { ["http_status"] = 401, ["cleared_generation"] = generation } };
            }
        }
        if (!response.IsSuccessStatusCode) throw new ApiHttpException((int)response.StatusCode, $"API rejected request (HTTP {(int)response.StatusCode}); no response credentials logged", requestGeneration: ticket);
        using var doc = JsonDocument.Parse(await response.Content.ReadAsStreamAsync());
        lock (stateGate) { CheckGeneration(ticket); }
        return doc.RootElement.Clone();
    }
    private void CheckNotDisposed()
    {
        if (disposed) throw new ObjectDisposedException(nameof(ApiClient));
    }
    private void CheckGeneration(Guid ticket)
    {
        if (disposed || ticket != generation) throw new OperationCanceledException("API scope changed");
    }
    private void ClearCredentialsLocked()
    {
        ClearExportLocked(); ClearContentLocked(); ClearManagementLocked();
        credentialGeneration = Guid.NewGuid(); ClearLoginsLocked(); loginClearance = null; captionEventClearance = null; ResetCaptureGateSelectionLocked();
        generation = Guid.NewGuid(); bearer = null; SessionId = null;
        pendingSession = null; pendingTracks.Clear(); selectedAccess = null;
        directoryReady = false; selectingWorkspace = false; directorySerial++;
        Interlocked.Exchange(ref workspaces, WorkspaceView.Empty); Interlocked.Exchange(ref sessions, SessionDirectory.Empty);
    }
    public void ClearCredentials()
    {
        lock (stateGate) { ClearCredentialsLocked(); }
    }
    public async Task LoginAsync(string email, string password)
    {
        Guid ticket;
        lock (stateGate) { CheckNotDisposed(); ClearCredentialsLocked(); ticket = generation; }
        var result = await SendCoreAsync(HttpMethod.Post, "/v1/auth/client-login", new { email, password }, false, null, ticket);
        var token = result.GetProperty("access_token").GetString();
        if (string.IsNullOrEmpty(token)) throw new InvalidOperationException("Missing bearer");
        lock (stateGate) { CheckGeneration(ticket); bearer = token; }
    }
    public async Task LogoutAsync()
    {
        HttpRequestMessage? request;
        lock (stateGate)
        {
            CheckNotDisposed();
            request = bearer == null ? null : CreateRequest(HttpMethod.Post, "/v1/auth/logout", new { }, true, bearer, null);
            // Invalidate old responses before any await; logout must not clear a later login.
            ClearCredentialsLocked();
        }
        if (request == null) return;
        using (request)
        using (var response = await http.SendAsync(request))
            if (!response.IsSuccessStatusCode) throw new InvalidOperationException($"Logout rejected (HTTP {(int)response.StatusCode}); local credentials already cleared");
    }
    public async Task CreateSessionAsync()
    {
        PendingCreation operation; Guid ticket;
        lock (stateGate)
        {
            CheckNotDisposed();
            if (bearer == null) throw new InvalidOperationException("Login required");
            RequireWorkspaceLocked();
            if (pendingSession == null)
            {
                ResetCaptureGateSelectionLocked(); ClearExportLocked(); ClearContentLocked(); ClearManagementLocked(); generation = Guid.NewGuid(); SessionId = null; pendingTracks.Clear(); selectedAccess = null; directorySerial++;
                pendingSession = new PendingCreation("windows-session", new { title = "Windows dual-source session", scenario = "meeting", language_pair = "yue-zh-CN" });
            }
            operation = pendingSession; operation.CheckReplayWindow(); ticket = generation;
        }
        var result = await SendCoreAsync(HttpMethod.Post, "/v1/sessions", operation.Body, true, operation.Key, ticket);
        var id = result.TryGetProperty("id", out var directId) ? directId.GetString() : result.GetProperty("session").GetProperty("id").GetString();
        if (id == null || !IsIdentifier(id)) throw new InvalidOperationException("Missing or invalid session id");
        var snapshot = result.TryGetProperty("session", out var created) ? created : result;
        string tenant; lock (stateGate) { CheckGeneration(ticket); tenant = RequireWorkspaceLocked(); }
        var access = WorkspaceDirectory.ParseSelectedSession(snapshot, id, tenant);
        new CaptionProjection().Accept(snapshot, id);
        lock (stateGate)
        {
            CheckGeneration(ticket);
            if (!ReferenceEquals(pendingSession, operation)) throw new OperationCanceledException("Creation superseded");
            SessionId = id; pendingSession = null; pendingTracks.Clear(); selectedAccess = access;
        }
    }
    public Task<JsonElement> SnapshotAsync() => SnapshotValidatedAsync();
    private async Task<JsonElement> SnapshotValidatedAsync()
    {
        string sid; Guid ticket; long captureRevision;
        lock (stateGate)
        {
            CheckNotDisposed(); RequireWorkspaceLocked(); sid = SessionId ?? throw new InvalidOperationException("Select a session"); ticket = generation; captureRevision = captureCacheRevision;
        }
        JsonElement snapshot;
        try { snapshot = await SendCoreAsync(HttpMethod.Get, $"/v1/sessions/{Uri.EscapeDataString(sid)}", null, true, null, ticket); }
        catch (InvalidOperationException error) when (error.Data["http_status"] is int code && code == 401)
        {
            // Preserve the transport fixed error/source contract while exposing a typed snapshot rejection.
            throw new ApiHttpException(401, error.Message, (Guid)error.Data["cleared_generation"]!);
        }
        string tenant; lock (stateGate) { CheckGeneration(ticket); tenant = RequireWorkspaceLocked(); }
        if (TranscriptContent.KnownReadDenied(snapshot, sid, tenant))
        {
            lock (stateGate) { CheckGeneration(ticket); ClearCaptureGateLocked(); ClearContentLocked(); }
            throw new ApiHttpException(403, "Current session does not authorize reading", requestGeneration: ticket);
        }
        new CaptionProjection().Accept(snapshot, sid);
        var access = WorkspaceDirectory.ParseSelectedSession(snapshot, sid, tenant);
        lock (stateGate)
        {
            CheckGeneration(ticket);
            if (SessionId != sid || captureRevision != captureCacheRevision) throw new OperationCanceledException("API scope or capture authority changed");
            selectedAccess = access; RememberCaptureGateSnapshotLocked(snapshot);
        }
        return snapshot;
    }
    private static void ValidateTrackGrant(JsonElement result)
    {
        var track = result.GetProperty("track");
        var id = track.GetProperty("id").GetString();
        var token = result.GetProperty("stream_token").GetString();
        if (id == null || !IsIdentifier(id) || !track.GetProperty("epoch").TryGetUInt32(out _) ||
            track.GetProperty("sample_rate").GetInt32() != 16000 || string.IsNullOrWhiteSpace(token) || Encoding.UTF8.GetByteCount(token) > 1024 ||
            result.GetProperty("expires_in").GetInt32() is <= 0 or > 300 || result.GetProperty("ws_url").GetString() != "/v1/streams")
            throw new InvalidOperationException("Invalid track grant");
    }
    public async Task<JsonElement> CreateTrackAsync(string sourceType)
    {
        if (sourceType is not ("mic" or "system")) throw new ArgumentException("Invalid source type");
        PendingCreation operation; Guid ticket; string sessionId;
        lock (stateGate)
        {
            CheckNotDisposed();
            if (bearer == null) throw new InvalidOperationException("Login required");
            RequireWorkspaceLocked();
            sessionId = SessionId ?? throw new InvalidOperationException("Select a session");
            if (freshCaptureRequired || selectedAccess?.Metadata.Id != sessionId || !selectedAccess.CanCapture) throw new InvalidOperationException("Current snapshot does not authorize capture");
            if (!pendingTracks.TryGetValue(sourceType, out var pending) || pending.Tag != sessionId)
            {
                // The client_instance is created once per operation, not once per HTTP attempt.
                pending = new PendingCreation(sessionId, new { source_type = sourceType, client_instance = "windows-" + Guid.NewGuid().ToString("N") });
                pendingTracks[sourceType] = pending;
            }
            operation = pending; operation.CheckReplayWindow(); ticket = generation;
        }
        var result = await SendCoreAsync(HttpMethod.Post, $"/v1/sessions/{Uri.EscapeDataString(sessionId)}/tracks", operation.Body, true, operation.Key, ticket);
        ValidateTrackGrant(result);
        lock (stateGate)
        {
            CheckGeneration(ticket);
            if (SessionId != sessionId || !pendingTracks.TryGetValue(sourceType, out var current) || !ReferenceEquals(current, operation))
                throw new OperationCanceledException("Creation superseded");
            pendingTracks.Remove(sourceType);
        }
        return result;
    }
    public Task<JsonElement> RenewTrackAsync(string trackId) => SendAsync(HttpMethod.Post,
        $"/v1/sessions/{Uri.EscapeDataString(SessionId ?? throw new InvalidOperationException("Create a session"))}/tracks/{Uri.EscapeDataString(trackId)}/renew", new { });
    public void Dispose()
    {
        lock (stateGate) { ClearCredentialsLocked(); disposed = true; }
        http.Dispose();
    }
}
