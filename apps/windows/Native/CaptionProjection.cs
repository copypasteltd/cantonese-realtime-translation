using System.Globalization;
using System.Text;
using System.Text.Json;
namespace CantoneseCaption.Windows.Native;

// Explicit display fields only: no retained JsonElement, human metadata, cursor or history cache.
public sealed record CaptionRow(string Id, string TrackId, long Revision, long SourceRevision,
    long StartMs, long EndMs, string SourceText, string? TranslatedText, bool IsFinal)
{
    public string Key => TrackId + ":" + Id;
}

public sealed class CaptionView
{
    public static CaptionView Empty { get; } = new(Array.Empty<CaptionRow>(), Array.Empty<CaptionRow>());
    public IReadOnlyList<CaptionRow> Durable { get; }
    public IReadOnlyList<CaptionRow> Partials { get; }
    public IReadOnlyList<TranslationDraft> Drafts { get; }
    internal CaptionView(CaptionRow[] durable, CaptionRow[] partials, TranslationDraft[]? drafts = null)
    {
        Durable = Array.AsReadOnly(durable); Partials = Array.AsReadOnly(partials);
        Drafts = Array.AsReadOnly(drafts ?? Array.Empty<TranslationDraft>());
    }
    public string Render()
    {
        var lines = new List<string>();
        foreach (var row in Durable.TakeLast(CaptionProjection.MaxRenderedDurable))
        {
            lines.Add($"[{row.TrackId}] 原文 · {row.SourceText}");
            if (!string.IsNullOrEmpty(row.TranslatedText)) lines.Add(row.TranslatedText);
        }
        foreach (var row in Partials) lines.Add($"[{row.TrackId}] 识别中·临时原文/未翻译 · {row.SourceText}");
        foreach (var draft in Drafts)
        {
            var basis = draft.SourceBasis == "observed-prefix" ? "观察前缀候选" : "最大等待候选";
            lines.Add($"[{draft.TrackId}] 机器快译 · 草稿 · 可修订 · {basis} · 仅启发式候选，非稳定语义或质量保证；数字及否定含义仍可能改变");
            lines.Add(draft.TranslatedText);
        }
        return string.Join(Environment.NewLine, lines);
    }
}

public sealed class CaptionProjection
{
    public const int MaxDurableSegments = 10000, MaxPartialSegments = 64, MaxRenderedDurable = 200;
    private const long MaxSafeInteger = 9007199254740991;
    private CaptionView current = CaptionView.Empty;
    public CaptionView Current => Volatile.Read(ref current);

    // Validate every row before a single immutable publication; each success replaces the full snapshot.
    public CaptionView Accept(JsonElement snapshot, string expectedSid)
    {
        CheckObject(snapshot);
        if (!IsIdentifier(expectedSid) || ReadString(snapshot, "id") != expectedSid) throw Invalid();
        var tracks = RequiredArray(snapshot, "tracks", 100);
        var knownTracks = new HashSet<string>(StringComparer.Ordinal);
        foreach (var track in tracks.EnumerateArray())
        {
            CheckObject(track); var id = ReadIdentifier(track, "id");
            if (!knownTracks.Add(id)) throw Invalid();
            CheckSession(track, expectedSid, false);
        }
        var durable = new List<CaptionRow>();
        var finalKeys = new HashSet<string>(StringComparer.Ordinal);
        foreach (var row in RequiredArray(snapshot, "segments", MaxDurableSegments).EnumerateArray())
        {
            var parsed = ReadRow(row, expectedSid, knownTracks, false);
            if (!finalKeys.Add(parsed.Key)) throw Invalid();
            durable.Add(parsed);
        }
        var partials = new List<CaptionRow>();
        var partialKeys = new HashSet<string>(StringComparer.Ordinal);
        var partialTracks = new HashSet<string>(StringComparer.Ordinal);
        if (snapshot.TryGetProperty("partial_segments", out var live))
        {
            if (live.ValueKind != JsonValueKind.Array || live.GetArrayLength() > MaxPartialSegments) throw Invalid();
            foreach (var row in live.EnumerateArray())
            {
                var parsed = ReadRow(row, expectedSid, knownTracks, true);
                if (!partialKeys.Add(parsed.Key) || !partialTracks.Add(parsed.TrackId)) throw Invalid();
                // Even a higher-revision stale partial cannot resurrect a finalized track:id.
                if (!finalKeys.Contains(parsed.Key)) partials.Add(parsed);
            }
        }
        var candidates = new List<TranslationDraft>();
        var draftTracks = new HashSet<string>(StringComparer.Ordinal);
        if (snapshot.TryGetProperty("translation_drafts", out var draftRows))
        {
            if (draftRows.ValueKind != JsonValueKind.Array || draftRows.GetArrayLength() > TranslationDraft.MaximumCount) throw Invalid();
            foreach (var row in draftRows.EnumerateArray())
            {
                var parsed = TranslationDraft.Parse(row, expectedSid, knownTracks);
                if (!draftTracks.Add(parsed.TrackId)) throw Invalid();
                candidates.Add(parsed);
            }
        }
        // Whole-array validation precedes binding/filtering, including detached/duplicate rows.
        // finalKeys contains ALL durable rows, not just the rendered tail. Omission replaces with empty.
        var draftsAllowed = true;
        if (snapshot.TryGetProperty("completed", out var completed))
        {
            if (completed.ValueKind is not (JsonValueKind.True or JsonValueKind.False)) throw Invalid();
            draftsAllowed = completed.ValueKind != JsonValueKind.True;
        }
        if (snapshot.TryGetProperty("state", out var state))
        {
            if (state.ValueKind != JsonValueKind.String) throw Invalid();
            draftsAllowed &= state.GetString() is "idle" or "live";
        }
        var sources = partials.ToDictionary(row => row.Key, StringComparer.Ordinal);
        var drafts = candidates.Where(candidate => draftsAllowed && !finalKeys.Contains(candidate.Key) &&
            sources.TryGetValue(candidate.Key, out var source) && candidate.Matches(source, expectedSid));
        var next = new CaptionView(durable.ToArray(), partials.ToArray(), drafts.ToArray());
        Interlocked.Exchange(ref current, next);
        return next;
    }
    public void Clear() => Interlocked.Exchange(ref current, CaptionView.Empty);
    public void DropPartials()
    {
        var previous = Current;
        Interlocked.Exchange(ref current, new CaptionView(previous.Durable.ToArray(), Array.Empty<CaptionRow>(), Array.Empty<TranslationDraft>()));
    }
    private static CaptionRow ReadRow(JsonElement row, string expectedSid, HashSet<string> tracks, bool partial)
    {
        CheckObject(row);
        var id = ReadIdentifier(row, partial ? "segment_id" : "id");
        if (row.TryGetProperty(partial ? "id" : "segment_id", out var alias) &&
            (alias.ValueKind != JsonValueKind.String || alias.GetString() != id)) throw Invalid();
        var track = ReadIdentifier(row, "track_id");
        if (!tracks.Contains(track)) throw Invalid();
        CheckSession(row, expectedSid, partial);
        var revision = ReadInteger(row, "revision", 1);
        var sourceRevision = ReadInteger(row, "source_revision", 1);
        if (sourceRevision > revision) throw Invalid();
        var start = ReadInteger(row, "start_ms", 0); var end = ReadInteger(row, "end_ms", 0);
        if (end < start || !row.TryGetProperty("is_final", out var final) ||
            final.ValueKind != (partial ? JsonValueKind.False : JsonValueKind.True)) throw Invalid();
        var source = ReadText(row, "source_text", 2000);
        if (string.IsNullOrWhiteSpace(source)) throw Invalid();
        string? translated = null;
        if (row.TryGetProperty("translated_text", out var translation) && translation.ValueKind != JsonValueKind.Null)
        {
            if (partial) throw Invalid();
            translated = ReadText(row, "translated_text", 4000);
        }
        if (row.TryGetProperty("model_profile_version", out _))
        {
            var profile = ReadString(row, "model_profile_version");
            if (profile.Length is < 1 or > 128 || !profile.All(c =>
                c is >= 'A' and <= 'Z' or >= 'a' and <= 'z' or >= '0' and <= '9' or '_' or '-' or '.' or ':')) throw Invalid();
        }
        if (partial)
        {
            if (sourceRevision != revision || string.IsNullOrWhiteSpace(source) ||
                row.TryGetProperty("cursor", out _) || row.TryGetProperty("event_id", out _)) throw Invalid();
            if (row.TryGetProperty("type", out var kind) &&
                (kind.ValueKind != JsonValueKind.String || kind.GetString() != "asr.partial")) throw Invalid();
            if (row.TryGetProperty("epoch", out _) && ReadInteger(row, "epoch", 0) > uint.MaxValue) throw Invalid();
        }
        return new CaptionRow(id, track, revision, sourceRevision, start, end, source, translated, !partial);
    }
    private static void CheckObject(JsonElement value)
    {
        if (value.ValueKind != JsonValueKind.Object) throw Invalid();
        var names = new HashSet<string>(StringComparer.Ordinal);
        foreach (var property in value.EnumerateObject()) if (!names.Add(property.Name)) throw Invalid();
    }
    private static JsonElement RequiredArray(JsonElement value, string name, int maximum)
    {
        if (!value.TryGetProperty(name, out var array) || array.ValueKind != JsonValueKind.Array || array.GetArrayLength() > maximum) throw Invalid();
        return array;
    }
    private static void CheckSession(JsonElement row, string expectedSid, bool required)
    {
        if (row.TryGetProperty("session_id", out var sid))
        {
            if (sid.ValueKind != JsonValueKind.String || sid.GetString() != expectedSid) throw Invalid();
        }
        else if (required) throw Invalid();
    }
    private static string ReadString(JsonElement row, string name)
    {
        if (!row.TryGetProperty(name, out var value) || value.ValueKind != JsonValueKind.String) throw Invalid();
        return value.GetString()!;
    }
    private static bool IsIdentifier(string value) => value.Length is >= 1 and <= 128 &&
        value.All(c => c is >= 'A' and <= 'Z' or >= 'a' and <= 'z' or >= '0' and <= '9' or '_' or '-');
    private static string ReadIdentifier(JsonElement row, string name)
    {
        var value = ReadString(row, name); if (!IsIdentifier(value)) throw Invalid(); return value;
    }
    private static long ReadInteger(JsonElement row, string name, long minimum)
    {
        if (!row.TryGetProperty(name, out var value) || value.ValueKind != JsonValueKind.Number ||
            !value.TryGetInt64(out var number) || number < minimum || number > MaxSafeInteger) throw Invalid();
        return number;
    }
    private static string ReadText(JsonElement row, string name, int maximum)
    {
        var text = ReadString(row, name); var count = 0;
        for (var offset = 0; offset < text.Length;)
        {
            if (!Rune.TryGetRuneAt(text, offset, out var rune) || ++count > maximum ||
                Rune.GetUnicodeCategory(rune) is UnicodeCategory.Control or UnicodeCategory.Format or UnicodeCategory.Surrogate) throw Invalid();
            offset += rune.Utf16SequenceLength;
        }
        return text;
    }
    private static InvalidOperationException Invalid() => new("Invalid subtitle snapshot; no caption rows applied");
}
