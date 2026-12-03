using System.Globalization;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
namespace CantoneseCaption.Windows.Native;

public enum ManagementCard { Roles, Glossary, Retention }
public enum ManagementStatus { InvalidRequest, InvalidResponse, Conflict, ReloadRequired, PermissionRequired, Busy }
public sealed class SessionManagementException(ManagementStatus status) : InvalidOperationException("Session management validation or reload required")
{ public ManagementStatus Status { get; } = status; }
public sealed class SessionManagementResourceException(int statusCode, Guid requestGeneration, string tenant, string sid) : InvalidOperationException("Session management resource unavailable")
{
    public int StatusCode { get; } = statusCode;
    public Guid RequestGeneration { get; } = requestGeneration;
    public string Tenant { get; } = tenant;
    public string Sid { get; } = sid;
}
public sealed record SessionRoleRow(string UserId, string Role, bool Revoked, long Version)
{ public string Label => UserId + " · " + Role + " · " + (Revoked ? "revoked" : "granted") + " · v" + Version; }
public sealed class SessionRoles
{
    public IReadOnlyList<SessionRoleRow> Roles { get; }
    public RolePages? Page { get; }
    internal SessionRoles(IEnumerable<SessionRoleRow> rows, RolePages? page = null) { Roles = Array.AsReadOnly(rows.ToArray()); Page = page; }
}
public sealed record GlossaryTerm(string Source, string Target);
public sealed class SessionGlossary
{
    public long Version { get; }
    public IReadOnlyList<GlossaryTerm>? Entries { get; }
    public string ContentHash { get; }
    public bool Override { get; }
    public string EffectiveVersion { get; }
    public IReadOnlyList<GlossaryTerm> EffectiveEntries { get; }
    public string EffectiveHash { get; }
    public string AppliesTo { get; }
    internal SessionGlossary(long version, GlossaryTerm[]? entries, string hash, bool overridden,
        string effectiveVersion, GlossaryTerm[] effectiveEntries, string effectiveHash, string appliesTo)
    {
        Version = version; Entries = entries == null ? null : Array.AsReadOnly(entries); ContentHash = hash; Override = overridden;
        EffectiveVersion = effectiveVersion; EffectiveEntries = Array.AsReadOnly(effectiveEntries); EffectiveHash = effectiveHash; AppliesTo = appliesTo;
    }
}
public sealed record SessionRetention(string SessionId, int RetentionDays, double? ExpiresAt, long Version,
    bool Completed, bool Exists, bool Expired, bool Blocked, bool Accessible);

// Owned typed values only; hashes are syntax checked, not a cryptographic authenticity assertion.
public static class SessionManagement
{
    public const int MaxBytes = 1024 * 1024, MaxBodyBytes = 65536, MaxRoles = 200, MaxTerms = 50, MaxTermScalars = 80, MaxTotalScalars = 4000;
    public const long MaxInteger = 9007199254740991, MaxExpectedVersion = MaxInteger - 1;
    private static readonly UTF8Encoding StrictUtf8 = new(false, true);
    private static readonly string[] NeedsContract = { "database_backups", "exported_files", "object_storage", "physical_sqlite_erasure" };
    public static double NowSeconds => DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000.0;
    public static bool CanRead(SelectedSessionAccess? access) => access != null && access.Metadata.Permissions.Owner && access.Metadata.Permissions.Read &&
        (!access.ExpiresAt.HasValue || NowSeconds < access.ExpiresAt.Value);
    public static bool CanWrite(SelectedSessionAccess? access, ManagementCard card) => CanRead(access) && access!.Metadata.State == "idle" &&
        (card != ManagementCard.Glossary || !access.Metadata.Completed);
    public static bool IsExpired(SessionRetention policy) => policy.Expired || policy.Blocked || !policy.Accessible ||
        (policy.ExpiresAt.HasValue && NowSeconds >= policy.ExpiresAt.Value);
    public static SessionRoles ParseRoles(JsonElement root)
    {
        CheckObject(root); var rows = RequiredArray(root, "roles", MaxRoles); var keys = new HashSet<(string, string)>(); var result = new List<SessionRoleRow>();
        foreach (var row in rows.EnumerateArray())
        {
            var parsed = ParseRole(row, saved: false);
            if (!keys.Add((parsed.UserId, parsed.Role))) throw Invalid();
            result.Add(parsed);
        }
        return new SessionRoles(result);
    }
    public static SessionRoles ParseRolePage(JsonElement root, string tenant, string sid, string after = "0", string? pin = null)
    {
        CheckObject(root); RolePages.CheckRequest(tenant, sid, after, pin);
        var rows = RequiredArray(root, "roles", RolePages.PageSize); var keys = new HashSet<(string, string)>(); var result = new List<SessionRoleRow>();
        foreach (var row in rows.EnumerateArray())
        {
            var parsed = ParseRole(row, saved: false);
            if (!keys.Add((parsed.UserId, parsed.Role))) throw Invalid();
            result.Add(parsed); // Public typed fields only, never arbitrary private row fields.
        }
        var page = RolePages.Parse(Property(root, "directory_page"), tenant, sid, after, pin, result.Count);
        return new SessionRoles(result, page); // No partially validated page can be published.
    }
    private static SessionRoleRow ParseRole(JsonElement row, bool saved)
    {
        CheckObject(row); var user = Identifier(row, "user_id"); var role = ValidateRole(String(row, "role"));
        // SQLite list rows are integer 0/1; set_role deliberately returns an actual JSON Boolean.
        var revoked = saved ? Boolean(row, "revoked") : Integer(row, "revoked", 0, 1) == 1;
        return new SessionRoleRow(user, role, revoked, Integer(row, "version", 1, MaxInteger));
    }
    public static SessionRoleRow ParseSavedRole(JsonElement root, string user, string role, bool revoked, long expected)
    {
        CheckObject(root); var saved = ParseRole(Property(root, "role"), saved: true);
        if (saved.UserId != user || saved.Role != role || saved.Revoked != revoked || saved.Version != expected + 1) throw Invalid();
        return saved;
    }
    public static string ValidateRole(string role) => role is "viewer" or "collector" or "controller" ? role : throw RequestInvalid();
    public static long RoleExpected(SessionRoles loaded, SessionRoleRow? selected, string user, string role)
    {
        if (!WorkspaceDirectory.IsIdentifier(user)) throw RequestInvalid(); ValidateRole(role);
        var existing = loaded.Roles.SingleOrDefault(row => row.UserId == user && row.Role == role);
        if (selected != null && (!ReferenceEquals(existing, selected) || selected.UserId != user || selected.Role != role)) throw RequestInvalid();
        if (selected == null && existing != null) throw RequestInvalid();
        var version = selected?.Version ?? 0; Expected(version); return version;
    }
    public static SessionGlossary ParseGlossary(JsonElement root)
    {
        CheckObject(root); var version = Integer(root, "version", 0, MaxInteger); var value = Property(root, "entries");
        var entries = value.ValueKind == JsonValueKind.Null ? null : ReadTerms(value); var hash = Hash(root, "content_hash");
        var overridden = Boolean(root, "override"); if (overridden != (entries != null)) throw Invalid();
        var effective = Property(root, "effective"); CheckObject(effective);
        var effectiveVersion = String(effective, "version"); ValidateEffectiveVersion(effectiveVersion, version);
        var effectiveEntries = ReadTerms(Property(effective, "entries")); var effectiveHash = Hash(effective, "content_hash");
        var appliesTo = String(root, "applies_to"); if (appliesTo != "future_segments") throw Invalid();
        if (overridden && (!entries!.SequenceEqual(effectiveEntries) || hash != effectiveHash)) throw Invalid();
        return new SessionGlossary(version, entries, hash, overridden, effectiveVersion, effectiveEntries, effectiveHash, appliesTo);
    }
    public static SessionGlossary ParseSavedGlossary(JsonElement root, long expected, IReadOnlyList<GlossaryTerm>? entries)
    {
        var saved = ParseGlossary(root);
        if (saved.Version != expected + 1 || (saved.Entries == null) != (entries == null) ||
            (entries != null && !entries.SequenceEqual(saved.Entries!))) throw Invalid();
        return saved;
    }
    private static void ValidateEffectiveVersion(string value, long version)
    {
        var parts = value.Split('/');
        if (parts.Length != 2 || !parts[0].StartsWith("tenant", StringComparison.Ordinal) || !parts[1].StartsWith("session", StringComparison.Ordinal)) throw Invalid();
        CanonicalInteger(parts[0][6..], MaxInteger);
        if (CanonicalInteger(parts[1][7..], MaxInteger) != version) throw Invalid();
    }
    private static GlossaryTerm[] ReadTerms(JsonElement value)
    {
        if (value.ValueKind != JsonValueKind.Array || value.GetArrayLength() > MaxTerms) throw Invalid();
        var terms = new List<GlossaryTerm>();
        foreach (var row in value.EnumerateArray()) { CheckObject(row); terms.Add(new GlossaryTerm(String(row, "source"), String(row, "target"))); }
        return ValidateTerms(terms);
    }
    public static GlossaryTerm[] ValidateTerms(IEnumerable<GlossaryTerm> values)
    {
        var result = new List<GlossaryTerm>(); var keys = new HashSet<string>(StringComparer.Ordinal); var total = 0;
        foreach (var term in values)
        {
            if (result.Count >= MaxTerms) throw RequestInvalid();
            total += ValidateTerm(term.Source) + ValidateTerm(term.Target); if (total > MaxTotalScalars) throw RequestInvalid();
            var normalized = term.Source.Normalize(NormalizationForm.FormKC).Trim();
            // Conservative ASCII collisions only. Native casing is NOT Python Unicode casefold certification;
            // the server remains the authority for all Unicode normalized/casefold collisions.
            if (normalized.All(c => c <= 127) && !keys.Add(normalized.ToUpperInvariant())) throw RequestInvalid();
            result.Add(term); // Preserve original spelling; normalization is validation only.
        }
        return result.ToArray();
    }
    private static int ValidateTerm(string text)
    {
        var count = ScalarCount(text); var normalized = text.Normalize(NormalizationForm.FormKC);
        if (string.IsNullOrWhiteSpace(normalized) || ScalarCount(normalized) > MaxTermScalars) throw RequestInvalid();
        return count;
    }
    private static int ScalarCount(string text)
    {
        var count = 0;
        for (var offset = 0; offset < text.Length;)
        {
            if (!Rune.TryGetRuneAt(text, offset, out var rune) || ++count > MaxTermScalars) throw RequestInvalid();
            if (Rune.GetUnicodeCategory(rune) is UnicodeCategory.Control or UnicodeCategory.Format or UnicodeCategory.Surrogate or
                UnicodeCategory.LineSeparator or UnicodeCategory.ParagraphSeparator) throw RequestInvalid();
            offset += rune.Utf16SequenceLength;
        }
        if (count == 0) throw RequestInvalid(); return count;
    }
    public static GlossaryTerm[] ParseGlossaryText(string text)
    {
        if (text == "") return Array.Empty<GlossaryTerm>();
        var lines = text.Split('\n'); var result = new List<GlossaryTerm>();
        for (var i = 0; i < lines.Length; i++)
        {
            var line = lines[i].EndsWith('\r') ? lines[i][..^1] : lines[i];
            if (i == lines.Length - 1 && line == "") break;
            var tab = line.IndexOf('\t'); if (tab < 0 || tab != line.LastIndexOf('\t')) throw RequestInvalid();
            result.Add(new GlossaryTerm(line[..tab], line[(tab + 1)..]));
        }
        return ValidateTerms(result);
    }
    public static string FormatGlossaryText(IReadOnlyList<GlossaryTerm> terms) => string.Join("\r\n", terms.Select(term => term.Source + "\t" + term.Target));
    public static SessionRetention ParseRetention(JsonElement root, string sid)
    {
        CheckObject(root); if (!WorkspaceDirectory.IsIdentifier(sid) || Identifier(root, "session_id") != sid) throw Invalid();
        var days = (int)Integer(root, "retention_days", 0, 365); var version = Integer(root, "version", 1, MaxInteger);
        var expiry = Property(root, "expires_at"); double? expiresAt = null;
        if (expiry.ValueKind != JsonValueKind.Null)
        { if (expiry.ValueKind != JsonValueKind.Number || !expiry.TryGetDouble(out var number) || !double.IsFinite(number)) throw Invalid(); expiresAt = number; }
        var completed = Boolean(root, "completed"); var exists = Boolean(root, "exists"); var expired = Boolean(root, "expired");
        var blocked = Boolean(root, "blocked"); var accessible = Boolean(root, "accessible");
        if (!exists || accessible != !(expired || blocked) || (expired && !expiresAt.HasValue) || Boolean(root, "original_audio_stored") ||
            String(root, "deletion_scope") != "local_sqlite_content") throw Invalid();
        var contracts = RequiredArray(root, "needs_contract", NeedsContract.Length); var names = new HashSet<string>(StringComparer.Ordinal);
        foreach (var item in contracts.EnumerateArray())
            if (item.ValueKind != JsonValueKind.String || !names.Add(item.GetString()!)) throw Invalid();
        if (!names.SetEquals(NeedsContract)) throw Invalid();
        return new SessionRetention(sid, days, expiresAt, version, completed, exists, expired, blocked, accessible);
    }
    public static SessionRetention ParseSavedRetention(JsonElement root, string sid, int days, long expected)
    {
        var saved = ParseRetention(root, sid);
        if (saved.RetentionDays != days || saved.Version != expected + 1) throw Invalid(); return saved;
    }
    public static int ParseRetentionDays(string text) => (int)CanonicalInteger(text, 365);
    private static long CanonicalInteger(string text, long maximum)
    {
        if (text.Length == 0 || (text.Length > 1 && text[0] == '0') || !text.All(c => c is >= '0' and <= '9') ||
            !long.TryParse(text, NumberStyles.None, CultureInfo.InvariantCulture, out var number) || number > maximum) throw RequestInvalid();
        return number;
    }
    public static void Expected(long version) { if (version < 0 || version > MaxExpectedVersion) throw RequestInvalid(); }
    internal static SelectedSessionAccess ParseAuthority(JsonElement root, string sid, string tenant, bool mutation, ManagementCard card)
    {
        CheckObject(root);
        if (Identifier(root, "id") != sid || Identifier(root, "tenant_id") != tenant) throw Invalid();
        var permissions = Property(root, "permissions"); CheckObject(permissions);
        var read = Boolean(permissions, "read"); var owner = Boolean(permissions, "owner");
        var expiry = Property(root, "expires_at");
        if (!read || !owner) throw new SessionManagementException(ManagementStatus.PermissionRequired);
        if (expiry.ValueKind != JsonValueKind.Null && (expiry.ValueKind != JsonValueKind.Number || !expiry.TryGetDouble(out var time) ||
            !double.IsFinite(time))) throw Invalid();
        var access = WorkspaceDirectory.ParseSelectedSession(root, sid, tenant);
        if (!CanRead(access)) throw new SessionManagementException(ManagementStatus.PermissionRequired);
        if (mutation)
        {
            if (!CanWrite(access, card)) throw new SessionManagementException(ManagementStatus.Busy);
            var tracks = Property(root, "tracks"); if (tracks.ValueKind != JsonValueKind.Array) throw Invalid();
            var ids = new HashSet<string>(StringComparer.Ordinal);
            foreach (var track in tracks.EnumerateArray())
            {
                CheckObject(track); if (!ids.Add(Identifier(track, "id"))) throw Invalid();
                if (String(track, "state") != "ended") throw new SessionManagementException(ManagementStatus.Busy);
            }
        }
        return access;
    }
    internal static long? ValidateHeaders(HttpResponseHeaders headers, HttpContentHeaders content)
    {
        if (!content.TryGetValues("Content-Type", out var rawTypes)) throw Invalid(); var types = rawTypes.ToArray();
        if (types.Length != 1 || !MediaTypeHeaderValue.TryParse(types[0], out var mime) ||
            !string.Equals(mime.MediaType, "application/json", StringComparison.OrdinalIgnoreCase)) throw Invalid();
        var charsets = mime.Parameters.Where(p => string.Equals(p.Name, "charset", StringComparison.OrdinalIgnoreCase)).ToArray();
        if (charsets.Length > 1 || (charsets.Length == 1 && !string.Equals(charsets[0].Value?.Trim('"'), "utf-8", StringComparison.OrdinalIgnoreCase))) throw Invalid();
        if (content.TryGetValues("Content-Encoding", out var encodings))
        { var values = encodings.ToArray(); if (values.Length != 1 || !string.Equals(values[0], "identity", StringComparison.OrdinalIgnoreCase)) throw Invalid(); }
        if (headers.TryGetValues("Content-Encoding", out _)) throw Invalid();
        if (!content.TryGetValues("Content-Length", out var lengths)) return null;
        var raw = lengths.ToArray(); if (raw.Length != 1) throw Invalid();
        return CanonicalInteger(raw[0], MaxBytes);
    }
    internal static byte[] SerializeBody(object body)
    {
        var bytes = JsonSerializer.SerializeToUtf8Bytes(body);
        if (bytes.Length > MaxBodyBytes) { TranscriptExport.Wipe(bytes); throw RequestInvalid(); }
        return bytes;
    }
    internal static void ValidatePayload(byte[] bytes)
    {
        if (bytes.Length > MaxBytes) throw Invalid();
        try { StrictUtf8.GetCharCount(bytes); } catch (DecoderFallbackException) { throw Invalid(); }
    }
    private static string Hash(JsonElement row, string field)
    { var value = String(row, field); if (value.Length != 64 || !value.All(c => c is >= '0' and <= '9' or >= 'a' and <= 'f')) throw Invalid(); return value; }
    private static JsonElement Property(JsonElement row, string field) => row.TryGetProperty(field, out var value) ? value : throw Invalid();
    private static string String(JsonElement row, string field)
    { var value = Property(row, field); return value.ValueKind == JsonValueKind.String ? value.GetString()! : throw Invalid(); }
    private static string Identifier(JsonElement row, string field)
    { var value = String(row, field); return WorkspaceDirectory.IsIdentifier(value) ? value : throw Invalid(); }
    private static bool Boolean(JsonElement row, string field)
    { var value = Property(row, field); if (value.ValueKind is not (JsonValueKind.True or JsonValueKind.False)) throw Invalid(); return value.ValueKind == JsonValueKind.True; }
    private static long Integer(JsonElement row, string field, long minimum, long maximum)
    { var value = Property(row, field); if (value.ValueKind != JsonValueKind.Number || !value.TryGetInt64(out var number) || number < minimum || number > maximum) throw Invalid(); return number; }
    private static JsonElement RequiredArray(JsonElement row, string field, int maximum)
    { var value = Property(row, field); if (value.ValueKind != JsonValueKind.Array || value.GetArrayLength() > maximum) throw Invalid(); return value; }
    private static void CheckObject(JsonElement value)
    {
        if (value.ValueKind != JsonValueKind.Object) throw Invalid(); var names = new HashSet<string>(StringComparer.Ordinal);
        foreach (var property in value.EnumerateObject()) if (!names.Add(property.Name)) throw Invalid();
    }
    private static SessionManagementException Invalid() => new(ManagementStatus.InvalidResponse);
    private static SessionManagementException RequestInvalid() => new(ManagementStatus.InvalidRequest);
}
