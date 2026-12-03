using System.Globalization;
using System.Text.Json;
namespace CantoneseCaption.Windows.Native;

public enum RolePageDirection { Previous, Next }

// A detached, immutable consistency description, not authority or a row CAS version.
public sealed class RolePages
{
    public const int PageSize = 20;
    public string TenantId { get; }
    public string SessionId { get; }
    public string Version { get; }
    public string After { get; }
    public string? Next { get; }
    public string? Previous { get; }
    public IReadOnlyList<string> RowCursors { get; }
    private RolePages(string tenant, string sid, string version, string after, string? next, string? previous, string[] cursors)
    {
        TenantId = tenant; SessionId = sid; Version = version; After = after; Next = next; Previous = previous;
        RowCursors = Array.AsReadOnly(cursors.ToArray());
    }
    internal string Edge(RolePageDirection direction) => (direction switch
    {
        RolePageDirection.Previous => Previous, RolePageDirection.Next => Next,
        _ => throw new SessionManagementException(ManagementStatus.InvalidRequest)
    }) ?? throw new SessionManagementException(ManagementStatus.ReloadRequired);
    internal static long Cursor(string value)
    {
        if (value.Length == 0 || (value.Length > 1 && value[0] == '0') || !value.All(c => c is >= '0' and <= '9') ||
            !long.TryParse(value, NumberStyles.None, CultureInfo.InvariantCulture, out var number) || number > SessionManagement.MaxInteger) throw Invalid();
        return number;
    }
    internal static bool IsPin(string value) => value.Length == 64 && value.All(c => c is >= '0' and <= '9' or >= 'a' and <= 'f');
    internal static void CheckRequest(string tenant, string sid, string after, string? pin)
    {
        if (!WorkspaceDirectory.IsIdentifier(tenant) || !WorkspaceDirectory.IsIdentifier(sid) ||
            (pin != null && !IsPin(pin)) || (Cursor(after) != 0 && pin == null)) throw Invalid();
    }
    internal static RolePages Parse(JsonElement value, string tenant, string sid, string after, string? pin, int rowCount)
    {
        CheckRequest(tenant, sid, after, pin);
        if (value.ValueKind != JsonValueKind.Object || rowCount is < 0 or > PageSize) throw Invalid();
        var names = new HashSet<string>(StringComparer.Ordinal);
        foreach (var property in value.EnumerateObject()) if (!names.Add(property.Name)) throw Invalid();
        if (!names.SetEquals(new[] { "kind", "tenant_id", "session_id", "version", "page_size", "after", "next", "previous", "row_cursors" })) throw Invalid();
        var version = Text(value, "version");
        var size = Required(value, "page_size");
        if (Text(value, "kind") != "roles" || Text(value, "tenant_id") != tenant || Text(value, "session_id") != sid ||
            !IsPin(version) || (pin != null && version != pin) || size.ValueKind != JsonValueKind.Number ||
            !size.TryGetInt64(out var actualSize) || actualSize != PageSize || Text(value, "after") != after) throw Invalid();
        var next = NullableCursor(value, "next"); var previous = NullableCursor(value, "previous");
        var rowCursors = Required(value, "row_cursors");
        if (rowCursors.ValueKind != JsonValueKind.Array || rowCursors.GetArrayLength() != rowCount) throw Invalid();
        var cursors = new List<string>(); var last = Cursor(after);
        foreach (var item in rowCursors.EnumerateArray())
        {
            if (item.ValueKind != JsonValueKind.String) throw Invalid(); var text = item.GetString()!; var cursor = Cursor(text);
            if (cursor <= last) throw Invalid(); last = cursor; cursors.Add(text);
        }
        if ((after == "0" && previous != null) || (after != "0" && (previous == null || Cursor(previous) >= Cursor(after))) ||
            (next != null && (rowCount != PageSize || next != cursors[^1]))) throw Invalid();
        return new RolePages(tenant, sid, version, after, next, previous, cursors.ToArray());
    }
    private static JsonElement Required(JsonElement value, string name) => value.TryGetProperty(name, out var field) ? field : throw Invalid();
    private static string Text(JsonElement value, string name)
    { var field = Required(value, name); return field.ValueKind == JsonValueKind.String ? field.GetString()! : throw Invalid(); }
    private static string? NullableCursor(JsonElement value, string name)
    {
        var field = Required(value, name); if (field.ValueKind == JsonValueKind.Null) return null;
        if (field.ValueKind != JsonValueKind.String) throw Invalid(); var result = field.GetString()!; Cursor(result); return result;
    }
    private static SessionManagementException Invalid() => new(ManagementStatus.InvalidResponse);
}

// Only initial or an advertised edge can construct the fixed GET roles query. No arbitrary URL/query transport.
internal sealed class RolePageQuery
{
    internal string After { get; }
    internal string? Version { get; }
    private RolePageQuery(string after, string? version) { After = after; Version = version; }
    internal static RolePageQuery Initial() => new("0", null);
    internal static RolePageQuery Continue(RolePages page, RolePageDirection direction) => new(page.Edge(direction), page.Version);
    internal string Query => "?page_size=20&after=" + After + (Version == null ? "" : "&directory_version=" + Version);
}
