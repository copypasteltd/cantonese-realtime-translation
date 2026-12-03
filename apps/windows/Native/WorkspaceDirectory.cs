using System.Globalization;
using System.Text;
using System.Text.Json;
namespace CantoneseCaption.Windows.Native;

// Independently owned wire boundary. Directory caches contain typed metadata, never snapshots.
public sealed record WorkspaceEntry(string Id, string Name, string Role, long Version)
{
    public string Label => $"{Name} · {Role}";
}
public sealed class WorkspaceView
{
    public static WorkspaceView Empty { get; } = new(Array.Empty<WorkspaceEntry>(), null);
    public IReadOnlyList<WorkspaceEntry> Workspaces { get; }
    public string? ActiveTenantId { get; }
    internal WorkspaceView(WorkspaceEntry[] rows, string? active)
    { Workspaces = Array.AsReadOnly(rows); ActiveTenantId = active; }
}
public sealed record SessionPermissions(bool Read, bool Capture, bool Control, bool Edit, bool Export, bool Owner);
public sealed record SessionMetadata(string Id, string Title, string State, bool Completed, long Version, SessionPermissions Permissions, bool CapturePaused = false)
{
    // A list row is a hint only; selection and every upload start require a new authorized GET.
    public string Label => $"{Title} · {State}{(Completed ? " · completed" : "")} · {(CapturePaused ? "new tracks paused" : Permissions.Capture ? "capture hint" : "read only")}";
}
public sealed class SessionDirectory
{
    public static SessionDirectory Empty { get; } = new(Array.Empty<SessionMetadata>());
    public IReadOnlyList<SessionMetadata> Sessions { get; }
    internal SessionDirectory(SessionMetadata[] rows) { Sessions = Array.AsReadOnly(rows); }
}
public sealed record SelectedSessionAccess(SessionMetadata Metadata, double? ExpiresAt, string Quality)
{
    public bool CanCapture => !Metadata.CapturePaused && Metadata.Permissions.Read && Metadata.Permissions.Capture && !Metadata.Completed && Metadata.State != "draining" &&
        (!ExpiresAt.HasValue || DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000.0 < ExpiresAt.Value);
}
public static class WorkspaceDirectory
{
    // 20 owned organizations does not bound invited memberships. Both directories fail closed at 200.
    public const int MaxWorkspaces = 200, MaxSessions = 200;
    private const long MaxSafeInteger = 9007199254740991;
    public static WorkspaceView ParseWorkspaces(JsonElement root)
    {
        CheckObject(root);
        var rows = RequiredArray(root, "workspaces", MaxWorkspaces);
        var active = ReadIdentifier(root, "active_tenant_id");
        var ids = new HashSet<string>(StringComparer.Ordinal);
        var parsed = new List<WorkspaceEntry>();
        foreach (var row in rows.EnumerateArray())
        {
            CheckObject(row);
            var id = ReadIdentifier(row, "id");
            if (!ids.Add(id)) throw Invalid();
            var name = ReadText(row, "name", 100);
            var role = ReadString(row, "role");
            if (role is not ("org_admin" or "member")) throw Invalid();
            parsed.Add(new WorkspaceEntry(id, name, role, ReadInteger(row, "version")));
        }
        if (!ids.Contains(active)) throw Invalid();
        return new WorkspaceView(parsed.ToArray(), active);
    }
    public static SessionDirectory ParseSessions(JsonElement root, string expectedTenant)
    {
        CheckObject(root);
        if (!IsIdentifier(expectedTenant)) throw Invalid();
        var rows = RequiredArray(root, "sessions", MaxSessions);
        var ids = new HashSet<string>(StringComparer.Ordinal);
        var parsed = new List<SessionMetadata>();
        foreach (var row in rows.EnumerateArray())
        {
            var next = ParseSessionMetadata(row);
            if (row.TryGetProperty("tenant_id", out _) && ReadIdentifier(row, "tenant_id") != expectedTenant) throw Invalid();
            if (!ids.Add(next.Id)) throw Invalid();
            parsed.Add(next);
        }
        // Entire list validated before the caller's one atomic immutable publication.
        return new SessionDirectory(parsed.ToArray());
    }
    public static SessionMetadata ParseSessionMetadata(JsonElement row)
    {
        CheckObject(row);
        var id = ReadIdentifier(row, "id");
        var title = ReadText(row, "title", 160);
        var state = ReadString(row, "state");
        if (state is not ("idle" or "live" or "draining")) throw Invalid();
        var completed = ReadBoolean(row, "completed");
        var version = ReadInteger(row, "version");
        // Legacy omission is false; an explicit malformed hint rejects the whole projection.
        var capturePaused = row.TryGetProperty("capture_paused", out _) ? ReadBoolean(row, "capture_paused") : false;
        // Owner/tenant identifiers may be absent on the server's non-owner projection; never infer permissions.
        foreach (var field in new[] { "owner_id", "tenant_id" })
            if (row.TryGetProperty(field, out _)) ReadIdentifier(row, field);
        if (!row.TryGetProperty("permissions", out var permissions)) throw Invalid();
        CheckObject(permissions);
        var read = ReadBoolean(permissions, "read");
        if (!read) throw Invalid();
        var capture = ReadBoolean(permissions, "capture");
        var control = ReadBoolean(permissions, "control");
        var edit = ReadBoolean(permissions, "edit");
        var export = ReadBoolean(permissions, "export");
        var owner = ReadBoolean(permissions, "owner");
        return new SessionMetadata(id, title, state, completed, version,
            new SessionPermissions(read, capture, control, edit, export, owner), capturePaused);
    }
    public static SelectedSessionAccess ParseSelectedSession(JsonElement row, string expectedSid, string expectedTenant)
    {
        var metadata = ParseSessionMetadata(row);
        if (!IsIdentifier(expectedSid) || metadata.Id != expectedSid || !IsIdentifier(expectedTenant)) throw Invalid();
        if (row.TryGetProperty("tenant_id", out _) && ReadIdentifier(row, "tenant_id") != expectedTenant) throw Invalid();
        var expiryKnown = row.TryGetProperty("expires_at", out var expiry);
        double? expiresAt = null;
        if (expiryKnown && expiry.ValueKind != JsonValueKind.Null)
        {
            if (expiry.ValueKind != JsonValueKind.Number || !expiry.TryGetDouble(out var number) ||
                !double.IsFinite(number) || number <= 0 || number > MaxSafeInteger) throw Invalid();
            expiresAt = number;
        }
        var quality = "Server quality/configuration: unknown · not independently validated";
        if (row.TryGetProperty("capabilities", out var caps))
        {
            CheckObject(caps);
            if (caps.TryGetProperty("phase", out _)) quality = "Server quality/configuration (not independently validated): " + ReadText(caps, "phase", 100);
            if (caps.TryGetProperty("status", out _)) quality += " · " + ReadText(caps, "status", 40);
        }
        return new SelectedSessionAccess(metadata, expiresAt, quality);
    }
    public static bool IsIdentifier(string value) => value.Length is >= 1 and <= 128 &&
        value.All(c => c is >= 'A' and <= 'Z' or >= 'a' and <= 'z' or >= '0' and <= '9' or '_' or '-');
    private static string ReadIdentifier(JsonElement row, string field)
    { var value = ReadString(row, field); if (!IsIdentifier(value)) throw Invalid(); return value; }
    private static string ReadString(JsonElement row, string field)
    {
        if (!row.TryGetProperty(field, out var value) || value.ValueKind != JsonValueKind.String) throw Invalid();
        return value.GetString()!;
    }
    private static string ReadText(JsonElement row, string field, int maximum)
    {
        var text = ReadString(row, field);
        if (string.IsNullOrWhiteSpace(text)) throw Invalid();
        var count = 0;
        for (var offset = 0; offset < text.Length;)
        {
            if (!Rune.TryGetRuneAt(text, offset, out var rune) || ++count > maximum) throw Invalid();
            var category = Rune.GetUnicodeCategory(rune);
            if (category is UnicodeCategory.Control or UnicodeCategory.Surrogate or UnicodeCategory.Format) throw Invalid();
            offset += rune.Utf16SequenceLength;
        }
        return text;
    }
    private static long ReadInteger(JsonElement row, string field)
    {
        if (!row.TryGetProperty(field, out var value) || value.ValueKind != JsonValueKind.Number ||
            !value.TryGetInt64(out var number) || number < 1 || number > MaxSafeInteger) throw Invalid();
        return number;
    }
    private static bool ReadBoolean(JsonElement row, string field)
    {
        if (!row.TryGetProperty(field, out var value) || value.ValueKind is not (JsonValueKind.True or JsonValueKind.False)) throw Invalid();
        return value.ValueKind == JsonValueKind.True;
    }
    private static JsonElement RequiredArray(JsonElement row, string field, int maximum)
    {
        if (!row.TryGetProperty(field, out var value) || value.ValueKind != JsonValueKind.Array || value.GetArrayLength() > maximum) throw Invalid();
        return value;
    }
    private static void CheckObject(JsonElement row)
    {
        if (row.ValueKind != JsonValueKind.Object) throw Invalid();
        var names = new HashSet<string>(StringComparer.Ordinal);
        foreach (var property in row.EnumerateObject()) if (!names.Add(property.Name)) throw Invalid();
    }
    private static InvalidOperationException Invalid() => new("Invalid workspace/session directory or access metadata");
}
