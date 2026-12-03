using System.Globalization;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
namespace CantoneseCaption.Windows.Native;

// Status-only parent handoff. ApiClient owns the unforgeable, one-use clearance.
public sealed class CaptionEventAuthorityException(int statusCode) : InvalidOperationException(
    "Caption event read authorization unavailable; no response body retained")
{
    public int StatusCode { get; } = statusCode;
}

// Pure two-phase detector, not a caption reducer or an authorization cache. Caller supplies monotonic time.
public sealed class CaptionChangeFeed
{
    public static readonly TimeSpan MetadataInterval = TimeSpan.FromSeconds(15);
    private readonly object owner = new();
    private Guid generation = Guid.NewGuid();
    private string cursor = "0";
    private bool initialized, hadVolatile;
    private TimeSpan? metadataRefreshedAt, lastClock;
    private Proposal? pending;
    public string Cursor => cursor;

    // Copies/constructed lookalikes cannot commit: both opaque owner and exact pending reference must match.
    public sealed record Proposal
    {
        internal object Owner { get; }
        internal Guid Generation { get; }
        public string After { get; }
        public string Cursor { get; }
        public int EventCount { get; }
        public bool Resync { get; }
        public bool HasVolatile { get; }
        public bool RequiresRefresh { get; }
        internal Proposal(object owner, Guid generation, string after, CaptionEventPage page, bool requiresRefresh)
        {
            Owner = owner; Generation = generation; After = after; Cursor = page.Cursor;
            EventCount = page.EventCount; Resync = page.Resync; HasVolatile = page.HasVolatile; RequiresRefresh = requiresRefresh;
        }
    }

    public void Reset()
    {
        generation = Guid.NewGuid(); cursor = "0"; initialized = false; hadVolatile = false;
        pending = null; metadataRefreshedAt = null; lastClock = null;
    }
    public bool MetadataDue(TimeSpan now) => now < TimeSpan.Zero || !metadataRefreshedAt.HasValue ||
        now < metadataRefreshedAt.Value || now - metadataRefreshedAt.Value >= MetadataInterval;
    public Proposal Prepare(string after, CaptionEventPage page, TimeSpan now)
    {
        CaptionEventPage.ValidateCursor(after);
        if (now < TimeSpan.Zero || lastClock.HasValue && now < lastClock.Value) throw new ArgumentOutOfRangeException(nameof(now));
        if (pending != null || after != cursor || page.After != after) throw new InvalidOperationException("Caption event proposal is stale");
        var refresh = !initialized || page.HasSnapshot || page.Resync || page.EventCount > 0 ||
            page.HasVolatile || hadVolatile || MetadataDue(now);
        lastClock = now; pending = new Proposal(owner, generation, after, page, refresh);
        return pending;
    }
    public bool Commit(Proposal proposal, bool fullSnapshotAccepted, TimeSpan now, bool acceptedSnapshotHasVolatile = false)
    {
        if (!ReferenceEquals(pending, proposal) || !ReferenceEquals(proposal.Owner, owner) ||
            proposal.Generation != generation || proposal.After != cursor ||
            (proposal.RequiresRefresh && !fullSnapshotAccepted) || now < TimeSpan.Zero ||
            lastClock.HasValue && now < lastClock.Value) return false;
        // Commit the page cursor, NEVER the later full snapshot's cursor. Repetition is safe; skipping is not.
        cursor = proposal.Cursor; initialized = true; pending = null; lastClock = now;
        if (fullSnapshotAccepted) RememberFullSnapshot(now, acceptedSnapshotHasVolatile);
        hadVolatile = proposal.HasVolatile || (fullSnapshotAccepted && acceptedSnapshotHasVolatile);
        return true;
    }
    public void Abandon(Proposal? proposal)
    { if (ReferenceEquals(pending, proposal)) pending = null; }
    public void RememberFullSnapshot(TimeSpan now, bool acceptedSnapshotHasVolatile)
    {
        if (now < TimeSpan.Zero || lastClock.HasValue && now < lastClock.Value) throw new ArgumentOutOfRangeException(nameof(now));
        lastClock = now; metadataRefreshedAt = now; hadVolatile = acceptedSnapshotHasVolatile;
    }
}

// One fully validated wire page collapses to public counts/flags and signed-64 canonical strings only.
// No raw event/snapshot/partial/draft objects survive Parse. Unknown bounded fields are ignored, not copied.
public sealed class CaptionEventPage
{
    public const int MaxBytes = 8 * 1024 * 1024, MaxEvents = 100, MaxPartials = 64;
    private const long MaxSafeInteger = 9007199254740991;
    private static readonly UTF8Encoding StrictUtf8 = new(false, true);
    public string After { get; }
    public string Cursor { get; }
    public int EventCount { get; }
    public bool Resync { get; }
    public bool HasSnapshot { get; }
    public bool HasVolatile { get; }
    private CaptionEventPage(string after, string cursor, int eventCount, bool resync, bool hasSnapshot, bool hasVolatile)
    { After = after; Cursor = cursor; EventCount = eventCount; Resync = resync; HasSnapshot = hasSnapshot; HasVolatile = hasVolatile; }

    public static void ValidateCursor(string text) => CursorNumber(text);
    private static long CursorNumber(string text)
    {
        if (text.Length is < 1 or > 19 || (text.Length > 1 && text[0] == '0') ||
            !text.All(c => c is >= '0' and <= '9') ||
            !long.TryParse(text, NumberStyles.None, CultureInfo.InvariantCulture, out var number) || number < 0) throw Invalid();
        return number; // long.TryParse enforces 9223372036854775807 without double or exponent coercion.
    }
    public static CaptionEventPage Parse(JsonElement root, string after, string sid, Action<JsonElement> validateEmbedded)
    {
        var requested = CursorNumber(after); if (!WorkspaceDirectory.IsIdentifier(sid)) throw Invalid();
        Object(root); var next = String(root, "cursor"); var nextNumber = CursorNumber(next);
        var resync = Boolean(root, "resync_required"); var events = Array(root, "events", MaxEvents);
        var hasSnapshot = root.TryGetProperty("snapshot", out var embedded);
        if ((after == "0" || resync) && !hasSnapshot || hasSnapshot && events.GetArrayLength() != 0) throw Invalid();
        if (!hasSnapshot && nextNumber < requested || hasSnapshot && !resync && nextNumber < requested) throw Invalid();
        var previous = requested;
        foreach (var row in events.EnumerateArray())
        {
            Object(row); var eventCursor = String(row, "cursor"); var value = CursorNumber(eventCursor);
            if (value <= previous || value > nextNumber || Identifier(row, "event_id") != "evt_" + eventCursor ||
                Identifier(row, "session_id") != sid) throw Invalid();
            Timestamp(row, "created");
            switch (String(row, "type"))
            {
                case "asr.final": case "translation.final": Segment(row, sid, false); break;
                case "warning":
                    Segment(row, sid, false);
                    if (String(row, "code") is not ("translation_failed" or "translation_queue_full") || !Boolean(row, "retryable")) throw Invalid();
                    break;
                case "session.state":
                    if (String(row, "state") is not ("idle" or "live" or "draining")) throw Invalid();
                    Integer(row, "version", 1); Boolean(row, "completed"); break;
                default: throw Invalid();
            }
            previous = value;
        }
        if (!hasSnapshot && (events.GetArrayLength() > 0 ? previous != nextNumber : nextNumber != requested)) throw Invalid();
        var hasVolatile = false; var partialTracks = new HashSet<string>(StringComparer.Ordinal);
        if (root.TryGetProperty("partial_segments", out _))
        {
            var partials = Array(root, "partial_segments", MaxPartials);
            foreach (var row in partials.EnumerateArray())
            {
                // No old track inventory: a newly created track can precede the next metadata refresh.
                var track = Segment(row, sid, true); if (!partialTracks.Add(track)) throw Invalid();
            }
            hasVolatile = partials.GetArrayLength() > 0;
        }
        if (root.TryGetProperty("translation_drafts", out _))
            hasVolatile |= Array(root, "translation_drafts", MaxPartials).GetArrayLength() > 0;
        // Embedded rows are validated privately; normal GET still owns display + capture permission freshness.
        if (hasSnapshot) validateEmbedded(embedded);
        return new CaptionEventPage(after, next, events.GetArrayLength(), resync, hasSnapshot, hasVolatile);
    }
    private static string Segment(JsonElement row, string sid, bool partial)
    {
        Object(row); Identifier(row, "segment_id"); var track = Identifier(row, "track_id");
        if (Identifier(row, "session_id") != sid) throw Invalid();
        if (row.TryGetProperty("id", out _) && Identifier(row, "id") != Identifier(row, "segment_id")) throw Invalid();
        var revision = Integer(row, "revision", 1); var sourceRevision = Integer(row, "source_revision", 1);
        if (sourceRevision > revision || Integer(row, "end_ms", 0) < Integer(row, "start_ms", 0) ||
            Boolean(row, "is_final") == partial || string.IsNullOrWhiteSpace(Text(row, "source_text", 2000))) throw Invalid();
        if (!row.TryGetProperty("translated_text", out var translated)) { if (!partial) throw Invalid(); }
        else if (translated.ValueKind != JsonValueKind.Null)
        { if (partial) throw Invalid(); Text(row, "translated_text", 4000); }
        if (!partial || row.TryGetProperty("model_profile_version", out _)) Profile(row, "model_profile_version");
        if (!partial) Identifier(row, "translation_state");
        else
        {
            if (sourceRevision != revision || row.TryGetProperty("cursor", out _) || row.TryGetProperty("event_id", out _)) throw Invalid();
            if (row.TryGetProperty("type", out _) && String(row, "type") != "asr.partial") throw Invalid();
            if (row.TryGetProperty("epoch", out _) && Integer(row, "epoch", 0) > uint.MaxValue) throw Invalid();
        }
        return track;
    }
    // Small app-owned JsonElement checks copied from the existing strict caption boundary; not a generic parser.
    private static void Object(JsonElement value)
    {
        if (value.ValueKind != JsonValueKind.Object) throw Invalid();
        var names = new HashSet<string>(StringComparer.Ordinal);
        foreach (var property in value.EnumerateObject()) if (!names.Add(property.Name)) throw Invalid();
    }
    private static JsonElement Array(JsonElement root, string key, int maximum)
    {
        if (!root.TryGetProperty(key, out var value) || value.ValueKind != JsonValueKind.Array || value.GetArrayLength() > maximum) throw Invalid();
        return value;
    }
    private static string String(JsonElement root, string key)
    {
        if (!root.TryGetProperty(key, out var value) || value.ValueKind != JsonValueKind.String) throw Invalid();
        return value.GetString()!;
    }
    private static string Identifier(JsonElement root, string key)
    { var value = String(root, key); if (!WorkspaceDirectory.IsIdentifier(value)) throw Invalid(); return value; }
    private static void Profile(JsonElement root, string key)
    {
        var value = String(root, key);
        if (value.Length is < 1 or > 128 || !value.All(c =>
            c is >= 'A' and <= 'Z' or >= 'a' and <= 'z' or >= '0' and <= '9' or '_' or '-' or '.' or ':')) throw Invalid();
    }
    private static bool Boolean(JsonElement root, string key)
    {
        if (!root.TryGetProperty(key, out var value) || value.ValueKind is not (JsonValueKind.True or JsonValueKind.False)) throw Invalid();
        return value.ValueKind == JsonValueKind.True;
    }
    private static long Integer(JsonElement root, string key, long minimum)
    {
        if (!root.TryGetProperty(key, out var value) || value.ValueKind != JsonValueKind.Number ||
            !value.TryGetInt64(out var number) || number < minimum || number > MaxSafeInteger) throw Invalid();
        return number;
    }
    private static void Timestamp(JsonElement root, string key)
    {
        if (!root.TryGetProperty(key, out var value) || value.ValueKind != JsonValueKind.Number ||
            !value.TryGetDouble(out var number) || !double.IsFinite(number) || number < 0 || number > 253402300799) throw Invalid();
    }
    private static string Text(JsonElement root, string key, int maximum)
    {
        var text = String(root, key); var count = 0;
        for (var offset = 0; offset < text.Length;)
        {
            if (!Rune.TryGetRuneAt(text, offset, out var rune) || ++count > maximum ||
                Rune.GetUnicodeCategory(rune) is UnicodeCategory.Control or UnicodeCategory.Format or UnicodeCategory.Surrogate) throw Invalid();
            offset += rune.Utf16SequenceLength;
        }
        return text;
    }
    internal static long? ValidateHeaders(HttpResponseHeaders headers, HttpContentHeaders content)
    {
        if (!content.TryGetValues("Content-Type", out var rawTypes)) throw Invalid(); var types = rawTypes.ToArray();
        if (types.Length != 1 || !MediaTypeHeaderValue.TryParse(types[0], out var mime) ||
            !string.Equals(mime.MediaType, "application/json", StringComparison.OrdinalIgnoreCase)) throw Invalid();
        var charsets = mime.Parameters.Where(p => string.Equals(p.Name, "charset", StringComparison.OrdinalIgnoreCase)).ToArray();
        if (mime.Parameters.Count != charsets.Length || charsets.Length > 1 ||
            (charsets.Length == 1 && !string.Equals(charsets[0].Value?.Trim('"'), "utf-8", StringComparison.OrdinalIgnoreCase))) throw Invalid();
        if (content.TryGetValues("Content-Encoding", out var encodings))
        { var values = encodings.ToArray(); if (values.Length != 1 || !string.Equals(values[0], "identity", StringComparison.OrdinalIgnoreCase)) throw Invalid(); }
        if (headers.TryGetValues("Content-Encoding", out _) || headers.TryGetValues("Content-Length", out _)) throw Invalid();
        if (!content.TryGetValues("Content-Length", out var lengths)) return null;
        var raw = lengths.ToArray(); if (raw.Length != 1) throw Invalid();
        var length = CursorNumber(raw[0]); if (length > MaxBytes) throw Invalid(); return length;
    }
    internal static void ValidatePayload(byte[] payload)
    {
        if (payload.Length == 0 || payload.Length > MaxBytes) throw Invalid();
        try { StrictUtf8.GetCharCount(payload); } catch (DecoderFallbackException) { throw Invalid(); }
    }
    private static InvalidOperationException Invalid() => new("Invalid caption event response; no page applied");
}
