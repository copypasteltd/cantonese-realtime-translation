using System.Globalization;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
namespace CantoneseCaption.Windows.Native;

public enum LoginInventoryStatus { InvalidRequest, InvalidResponse, WrongPassword, NotFound, Conflict, ReloadRequired, TooLarge, Timeout, Failed }
public sealed class LoginInventoryException(LoginInventoryStatus status) : InvalidOperationException("Login credential request failed; explicit Refresh may be required")
{ public LoginInventoryStatus Status { get; } = status; }
public sealed record LoginCredential(string LoginId, string Kind, double? CreatedAt, double ExpiresAt, bool IsCurrent)
{
    public string Label => LoginId + " · " + Kind + " · created " + LoginInventory.TimeLabel(CreatedAt) +
        " · expires " + LoginInventory.TimeLabel(ExpiresAt) + (IsCurrent ? " · current credential" : "");
}
public sealed class LoginPage
{
    public IReadOnlyList<LoginCredential> Logins { get; }
    public string? NextAfter { get; }
    internal LoginPage(IEnumerable<LoginCredential> rows, string? next) { Logins = Array.AsReadOnly(rows.ToArray()); NextAfter = next; }
}
public sealed class LoginRevocation
{
    public string RevokedLoginId { get; }
    public bool RequiresLogin { get; }
    public long RevokedTracks { get; }
    internal LoginRevocation(string id, bool requiresLogin, long tracks) { RevokedLoginId = id; RequiresLogin = requiresLogin; RevokedTracks = tracks; }
}
// Account credential metadata only: no physical device identity, bearer, hash or resource content.
public static class LoginInventory
{
    public const int PageLimit = 50, MaxBytes = 256 * 1024, MaxBodyBytes = 65536;
    public const long MaxInteger = 9007199254740991;
    public const double MaxTimestamp = 253402300799;
    private static readonly UTF8Encoding StrictUtf8 = new(false, true);
    public static bool IsLoginId(string value) => value.Length is >= 1 and <= 128 &&
        value.All(c => c is >= 'A' and <= 'Z' or >= 'a' and <= 'z' or >= '0' and <= '9' or '_' or '-');
    public static bool IsFresh(long loadedAt) => System.Diagnostics.Stopwatch.GetElapsedTime(loadedAt) < TimeSpan.FromSeconds(300);
    public static string TimeLabel(double? seconds) => seconds.HasValue
        ? DateTimeOffset.UnixEpoch.AddSeconds(seconds.Value).ToString("u", CultureInfo.InvariantCulture) : "unknown";
    public static LoginPage ParsePage(JsonElement root, string? after = null)
    {
        if (after != null && !IsLoginId(after)) throw RequestInvalid();
        Exact(root, "logins", "limit", "next_after", "scope", "device_identity");
        if (Integer(root, "limit", PageLimit, PageLimit) != PageLimit || Text(root, "scope") != "account_credentials" ||
            Text(root, "device_identity") != "not_attested") throw Invalid();
        var rows = Field(root, "logins"); if (rows.ValueKind != JsonValueKind.Array || rows.GetArrayLength() > PageLimit) throw Invalid();
        var result = new List<LoginCredential>(); var ids = new HashSet<string>(StringComparer.Ordinal); var current = 0; var previous = after;
        foreach (var row in rows.EnumerateArray())
        {
            Exact(row, "login_id", "kind", "created_at", "expires_at", "is_current");
            var id = Text(row, "login_id"); var kind = Text(row, "kind");
            if (!IsLoginId(id) || !ids.Add(id) || (previous != null && string.CompareOrdinal(id, previous) <= 0) || kind is not ("cookie" or "bearer")) throw Invalid();
            var expires = Timestamp(Field(row, "expires_at"), false); var createdValue = Field(row, "created_at");
            double? created = createdValue.ValueKind == JsonValueKind.Null ? null : Timestamp(createdValue, true);
            if (created.HasValue && created.Value > expires) throw Invalid();
            var isCurrent = Boolean(row, "is_current"); if (isCurrent && ++current > 1) throw Invalid();
            result.Add(new LoginCredential(id, kind, created, expires, isCurrent)); previous = id;
        }
        var cursor = Field(root, "next_after"); string? next = null;
        if (cursor.ValueKind != JsonValueKind.Null)
        {
            if (cursor.ValueKind != JsonValueKind.String || result.Count != PageLimit) throw Invalid();
            next = cursor.GetString(); if (next == null || !IsLoginId(next) || next != result[^1].LoginId) throw Invalid();
        }
        return new LoginPage(result, next);
    }
    public static LoginRevocation ParseRevocation(JsonElement root, LoginCredential selected)
    {
        Exact(root, "ok", "revoked_login_id", "requires_login", "revoked_tracks", "scope");
        if (!Boolean(root, "ok") || !IsLoginId(selected.LoginId) || Text(root, "revoked_login_id") != selected.LoginId ||
            Boolean(root, "requires_login") != selected.IsCurrent || Text(root, "scope") != "selected_credential_only") throw Invalid();
        return new LoginRevocation(selected.LoginId, selected.IsCurrent, Integer(root, "revoked_tracks", 0, MaxInteger));
    }
    internal static byte[] RevokeBody(LoginCredential selected, string password, bool confirmed)
    {
        if (!confirmed || !IsLoginId(selected.LoginId)) throw RequestInvalid(); ValidatePassword(password);
        var bytes = JsonSerializer.SerializeToUtf8Bytes(new { login_id = selected.LoginId, current_password = password, confirmed = true });
        if (bytes.Length > MaxBodyBytes) { Array.Clear(bytes); throw RequestInvalid(); } return bytes;
    }
    public static void ValidatePassword(string value)
    {
        if (string.IsNullOrWhiteSpace(value)) throw RequestInvalid(); var scalars = 0;
        for (var offset = 0; offset < value.Length;)
        {
            if (!Rune.TryGetRuneAt(value, offset, out var rune) || ++scalars > 1024 ||
                Rune.GetUnicodeCategory(rune) is UnicodeCategory.Control or UnicodeCategory.Surrogate) throw RequestInvalid();
            offset += rune.Utf16SequenceLength;
        }
        if (scalars == 0 || StrictUtf8.GetByteCount(value) > 4096) throw RequestInvalid();
    }
    internal static long? ValidateHeaders(HttpResponseHeaders headers, HttpContentHeaders content)
    {
        if (!content.TryGetValues("Content-Type", out var rawTypes)) throw Invalid(); var types = rawTypes.ToArray();
        if (types.Length != 1 || !MediaTypeHeaderValue.TryParse(types[0], out var mime) ||
            !string.Equals(mime.MediaType, "application/json", StringComparison.OrdinalIgnoreCase) ||
            mime.Parameters.Any(p => !string.Equals(p.Name, "charset", StringComparison.OrdinalIgnoreCase))) throw Invalid();
        var charsets = mime.Parameters.ToArray();
        if (charsets.Length > 1 || (charsets.Length == 1 && !string.Equals(charsets[0].Value?.Trim('"'), "utf-8", StringComparison.OrdinalIgnoreCase))) throw Invalid();
        if (content.TryGetValues("Content-Encoding", out var encodings))
        { var values = encodings.ToArray(); if (values.Length != 1 || !string.Equals(values[0], "identity", StringComparison.OrdinalIgnoreCase)) throw Invalid(); }
        if (headers.TryGetValues("Content-Encoding", out _) || headers.TryGetValues("Content-Length", out _)) throw Invalid();
        if (!content.TryGetValues("Content-Length", out var rawLengths)) return null;
        var lengths = rawLengths.ToArray(); if (lengths.Length != 1) throw Invalid(); var text = lengths[0];
        if (text.Length == 0 || (text.Length > 1 && text[0] == '0') || !text.All(c => c is >= '0' and <= '9') ||
            !long.TryParse(text, NumberStyles.None, CultureInfo.InvariantCulture, out var length)) throw Invalid();
        if (length > MaxBytes) throw new LoginInventoryException(LoginInventoryStatus.TooLarge); return length;
    }
    internal static void ValidatePayload(byte[] bytes)
    {
        if (bytes.Length > MaxBytes) throw new LoginInventoryException(LoginInventoryStatus.TooLarge);
        try { StrictUtf8.GetCharCount(bytes); } catch (DecoderFallbackException) { throw Invalid(); }
    }
    private static double Timestamp(JsonElement value, bool zeroAllowed)
    {
        if (value.ValueKind != JsonValueKind.Number || !value.TryGetDouble(out var number) || !double.IsFinite(number) ||
            number < 0 || (!zeroAllowed && number == 0) || number > MaxTimestamp) throw Invalid(); return number;
    }
    private static JsonElement Field(JsonElement root, string name) => root.TryGetProperty(name, out var value) ? value : throw Invalid();
    private static string Text(JsonElement root, string name) => Field(root, name).ValueKind == JsonValueKind.String ? Field(root, name).GetString()! : throw Invalid();
    private static bool Boolean(JsonElement root, string name)
    { var value = Field(root, name); if (value.ValueKind is not (JsonValueKind.True or JsonValueKind.False)) throw Invalid(); return value.ValueKind == JsonValueKind.True; }
    private static long Integer(JsonElement root, string name, long min, long max)
    { var value = Field(root, name); if (value.ValueKind != JsonValueKind.Number || !value.TryGetInt64(out var number) || number < min || number > max) throw Invalid(); return number; }
    private static void Exact(JsonElement root, params string[] fields)
    {
        if (root.ValueKind != JsonValueKind.Object) throw Invalid(); var names = new HashSet<string>(StringComparer.Ordinal);
        foreach (var property in root.EnumerateObject()) if (!names.Add(property.Name)) throw Invalid();
        if (!names.SetEquals(fields)) throw Invalid();
    }
    private static LoginInventoryException Invalid() => new(LoginInventoryStatus.InvalidResponse);
    private static LoginInventoryException RequestInvalid() => new(LoginInventoryStatus.InvalidRequest);
}
