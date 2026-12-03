using System.Diagnostics;
using System.Globalization;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
namespace CantoneseCaption.Windows.Native;

public enum CaptureGateStatus { InvalidRequest, Unavailable, Busy, Conflict, ReloadRequired, Forbidden, Expired, LoginRequired }
public sealed class CaptureGateException(CaptureGateStatus status) : InvalidOperationException("Capture gate unavailable or explicit reload required")
{ public CaptureGateStatus Status { get; } = status; }
// Created only by this producer; the parent consumes a private reference proof after self-cleanup.
public sealed class CaptureGateAuthorityException : InvalidOperationException
{
    public int StatusCode { get; }
    internal CaptureGateAuthorityException(int status) : base("Capture gate authority unavailable") { StatusCode = status; }
}
public sealed class CaptureGateDocument
{
    public string SessionId { get; }
    public bool Paused { get; }
    public long Version { get; }
    public string Scope => "new_tracks_only";
    public bool RequiresExplicitStart => true;
    public bool AppliesAfterAllTracksEnded => true;
    internal CaptureGateDocument(string sid, bool paused, long version) { SessionId = sid; Paused = paused; Version = version; }
}
// Gate-only wire policy. It neither parses transcripts nor opens a source or a provider.
public static class CaptureGate
{
    public const int MaxBytes = 128 * 1024, MaxBodyBytes = 4096;
    public const long MaxInteger = 9007199254740991, MaxExpectedVersion = MaxInteger - 1;
    private static readonly UTF8Encoding StrictUtf8 = new(false, true);
    private static readonly string[] Fields = { "session_id", "paused", "version", "scope", "requires_explicit_start", "applies_after_all_tracks_ended" };
    public static double NowSeconds => DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000.0;
    public static bool Fresh(long at, int seconds) => at != 0 && Stopwatch.GetElapsedTime(at) < TimeSpan.FromSeconds(seconds);
    public static bool ReadControl(SelectedSessionAccess? access) => access != null && access.Metadata.Permissions.Read && access.Metadata.Permissions.Control;
    public static bool Unexpired(SelectedSessionAccess? access) => access != null && (!access.ExpiresAt.HasValue || NowSeconds < access.ExpiresAt.Value);
    public static bool CanRead(SelectedSessionAccess? access, bool expiryKnown, long at) => ReadControl(access) && expiryKnown && Unexpired(access) && Fresh(at, 15);
    public static bool CanWrite(SelectedSessionAccess? access, bool expiryKnown, long at, bool allEnded) => CanRead(access, expiryKnown, at) &&
        !access!.Metadata.Completed && access.Metadata.State == "idle" && allEnded;
    public static bool AllTracksEnded(JsonElement root)
    {
        if (!root.TryGetProperty("tracks", out var tracks) || tracks.ValueKind != JsonValueKind.Array) return false;
        var ids = new HashSet<string>(StringComparer.Ordinal);
        foreach (var track in tracks.EnumerateArray())
        {
            if (track.ValueKind != JsonValueKind.Object || !track.TryGetProperty("id", out var id) || id.ValueKind != JsonValueKind.String ||
                !WorkspaceDirectory.IsIdentifier(id.GetString()!) || !ids.Add(id.GetString()!) || !track.TryGetProperty("state", out var state) ||
                state.ValueKind != JsonValueKind.String || state.GetString() != "ended") return false;
        }
        return true;
    }
    public static CaptureGateDocument Parse(JsonElement root, string expectedSid)
    {
        if (!WorkspaceDirectory.IsIdentifier(expectedSid) || root.ValueKind != JsonValueKind.Object) throw Invalid();
        var names = new HashSet<string>(StringComparer.Ordinal);
        foreach (var property in root.EnumerateObject()) if (!names.Add(property.Name)) throw Invalid();
        if (!names.SetEquals(Fields)) throw Invalid();
        var sid = String(root, "session_id");
        if (!WorkspaceDirectory.IsIdentifier(sid) || sid != expectedSid || String(root, "scope") != "new_tracks_only" ||
            !Boolean(root, "requires_explicit_start") || !Boolean(root, "applies_after_all_tracks_ended")) throw Invalid();
        var version = root.GetProperty("version");
        if (version.ValueKind != JsonValueKind.Number) throw Invalid();
        var number = CanonicalInteger(version.GetRawText(), MaxInteger);
        return new CaptureGateDocument(sid, Boolean(root, "paused"), number);
    }
    public static CaptureGateDocument ParseSaved(JsonElement root, CaptureGateDocument loaded, bool paused)
    {
        var saved = Parse(root, loaded.SessionId);
        if (loaded.Version > MaxExpectedVersion || saved.Version != loaded.Version + 1 || saved.Paused != paused) throw Invalid();
        return saved;
    }
    public static byte[] Serialize(CaptureGateDocument loaded, bool paused, bool confirmed)
    {
        if (!confirmed || loaded.Paused == paused || loaded.Version < 0 || loaded.Version > MaxExpectedVersion) throw new CaptureGateException(CaptureGateStatus.InvalidRequest);
        var body = JsonSerializer.SerializeToUtf8Bytes(new { expected_version = loaded.Version, paused, confirmed = true });
        if (body.Length > MaxBodyBytes) { Array.Clear(body); throw new CaptureGateException(CaptureGateStatus.InvalidRequest); }
        return body;
    }
    internal static long? ValidateHeaders(HttpResponseHeaders headers, HttpContentHeaders content)
    {
        if (!content.TryGetValues("Content-Type", out var rawTypes)) throw Invalid(); var types = rawTypes.ToArray();
        if (types.Length != 1 || !MediaTypeHeaderValue.TryParse(types[0], out var mime) ||
            !string.Equals(mime.MediaType, "application/json", StringComparison.OrdinalIgnoreCase)) throw Invalid();
        var charsets = mime.Parameters.Where(p => string.Equals(p.Name, "charset", StringComparison.OrdinalIgnoreCase)).ToArray();
        if (mime.Parameters.Count != charsets.Length || charsets.Length > 1 || (charsets.Length == 1 && !string.Equals(charsets[0].Value?.Trim('"'), "utf-8", StringComparison.OrdinalIgnoreCase))) throw Invalid();
        if (content.TryGetValues("Content-Encoding", out var encodings))
        { var values = encodings.ToArray(); if (values.Length != 1 || !string.Equals(values[0], "identity", StringComparison.OrdinalIgnoreCase)) throw Invalid(); }
        if (headers.TryGetValues("Content-Encoding", out _) || headers.TryGetValues("Content-Length", out _)) throw Invalid();
        if (!content.TryGetValues("Content-Length", out var lengths)) return null;
        var raw = lengths.ToArray(); if (raw.Length != 1) throw Invalid();
        return CanonicalInteger(raw[0], MaxBytes);
    }
    internal static void ValidatePayload(byte[] payload)
    {
        if (payload.Length == 0 || payload.Length > MaxBytes) throw Invalid();
        try { StrictUtf8.GetCharCount(payload); } catch (DecoderFallbackException) { throw Invalid(); }
    }
    private static long CanonicalInteger(string text, long maximum)
    {
        if (text.Length == 0 || (text.Length > 1 && text[0] == '0') || !text.All(c => c is >= '0' and <= '9') ||
            !long.TryParse(text, NumberStyles.None, CultureInfo.InvariantCulture, out var number) || number < 0 || number > maximum) throw Invalid();
        return number;
    }
    private static string String(JsonElement root, string key)
    { var value = root.GetProperty(key); return value.ValueKind == JsonValueKind.String ? value.GetString()! : throw Invalid(); }
    private static bool Boolean(JsonElement root, string key)
    { var value = root.GetProperty(key); if (value.ValueKind is not (JsonValueKind.True or JsonValueKind.False)) throw Invalid(); return value.ValueKind == JsonValueKind.True; }
    private static CaptureGateException Invalid() => new(CaptureGateStatus.Unavailable);
}
