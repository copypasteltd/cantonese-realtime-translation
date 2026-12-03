using System.Globalization;
using System.Text;
using System.Text.Json;
namespace CantoneseCaption.Windows.Native;

// Render-only, full-snapshot value. Never a CaptionRow, durable revision or provider request.
public sealed record TranslationDraft(string SessionId, string TrackId, string SegmentId,
    long SourceRevision, long Revision, long StartMs, long EndMs, string SourceText,
    string TranslatedText, bool IsFinal, string Kind, string SourceBasis,
    string ModelProfileVersion, string? Type = null)
{
    public const int MaximumCount = 64, MaximumTextPoints = 2000;
    private const long MaximumMilliseconds = 7200000, MaxSafeInteger = 9007199254740991;
    private static readonly HashSet<string> RequiredFields = new(StringComparer.Ordinal)
    {
        "session_id", "track_id", "segment_id", "source_revision", "revision",
        "start_ms", "end_ms", "source_text", "translated_text", "is_final",
        "kind", "source_basis", "model_profile_version"
    };
    public string Key => TrackId + ":" + SegmentId;

    internal static TranslationDraft Parse(JsonElement row, string expectedSid, HashSet<string> knownTracks)
    {
        ClosedObject(row);
        var sid = Identifier(row, "session_id");
        var track = Identifier(row, "track_id");
        var segment = Identifier(row, "segment_id");
        var profile = Identifier(row, "model_profile_version");
        if (sid != expectedSid || !knownTracks.Contains(track)) throw Invalid();
        // These independent counters must not be compared or interpreted as a durable version.
        var sourceRevision = Integer(row, "source_revision", 1, MaxSafeInteger);
        var revision = Integer(row, "revision", 1, MaxSafeInteger);
        var start = Integer(row, "start_ms", 0, MaximumMilliseconds);
        var end = Integer(row, "end_ms", 0, MaximumMilliseconds);
        if (end < start || !row.TryGetProperty("is_final", out var final) || final.ValueKind != JsonValueKind.False) throw Invalid();
        var kind = String(row, "kind");
        var basis = String(row, "source_basis");
        if (kind != "translation-draft" || basis is not ("observed-prefix" or "max-wait")) throw Invalid();
        string? type = null;
        if (row.TryGetProperty("type", out _))
        {
            type = String(row, "type");
            if (type != "translation.partial") throw Invalid();
        }
        var source = Text(row, "source_text");
        var translated = Text(row, "translated_text");
        return new TranslationDraft(sid, track, segment, sourceRevision, revision, start, end,
            source, translated, false, kind, basis, profile, type);
    }

    // Both rows were validated against this same snapshot session, never another HTTP response.
    internal bool Matches(CaptionRow source, string expectedSid) => SessionId == expectedSid &&
        !source.IsFinal && source.TrackId == TrackId && source.Id == SegmentId &&
        source.SourceRevision == SourceRevision && source.StartMs == StartMs && source.EndMs == EndMs &&
        source.SourceText.StartsWith(SourceText, StringComparison.Ordinal);

    private static void ClosedObject(JsonElement row)
    {
        if (row.ValueKind != JsonValueKind.Object) throw Invalid();
        var names = new HashSet<string>(StringComparer.Ordinal);
        foreach (var property in row.EnumerateObject())
            if (!names.Add(property.Name) || (!RequiredFields.Contains(property.Name) && property.Name != "type")) throw Invalid();
        if (!RequiredFields.IsSubsetOf(names)) throw Invalid();
    }
    private static string Identifier(JsonElement row, string name)
    {
        var value = String(row, name);
        if (value.Length is < 1 or > 128 || !value.All(c =>
            c is >= 'A' and <= 'Z' or >= 'a' and <= 'z' or >= '0' and <= '9' or '_' or '-')) throw Invalid();
        return value;
    }
    private static long Integer(JsonElement row, string name, long minimum, long maximum)
    {
        if (!row.TryGetProperty(name, out var value) || value.ValueKind != JsonValueKind.Number) throw Invalid();
        var raw = value.GetRawText();
        if (raw.Length is < 1 or > 16 || (raw.Length > 1 && raw[0] == '0') ||
            !raw.All(c => c is >= '0' and <= '9') || !value.TryGetInt64(out var number) ||
            number < minimum || number > maximum) throw Invalid();
        return number;
    }
    private static string String(JsonElement row, string name)
    {
        if (!row.TryGetProperty(name, out var value) || value.ValueKind != JsonValueKind.String) throw Invalid();
        ValidateRawUnicode(value);
        return value.GetString()!;
    }
    private static string Text(JsonElement row, string name)
    {
        var text = String(row, name); var count = 0; var nonblank = false;
        for (var offset = 0; offset < text.Length;)
        {
            if (!Rune.TryGetRuneAt(text, offset, out var rune) || ++count > MaximumTextPoints) throw Invalid();
            var category = Rune.GetUnicodeCategory(rune);
            var whitespace = IsWhitespace(rune);
            if (category is UnicodeCategory.Format or UnicodeCategory.Surrogate ||
                (category == UnicodeCategory.Control && !whitespace)) throw Invalid();
            if (!whitespace) nonblank = true;
            offset += rune.Utf16SequenceLength;
        }
        if (!nonblank) throw Invalid();
        return text; // Literal preservation: no trimming, normalization or markup interpretation.
    }

    // Fixed Unicode White_Space; excludes Python's extra U+001C..U+001F separators.
    private static bool IsWhitespace(Rune rune) => rune.Value is >= 0x0009 and <= 0x000d or
        0x0020 or 0x0085 or 0x00a0 or 0x1680 or >= 0x2000 and <= 0x200a or
        0x2028 or 0x2029 or 0x202f or 0x205f or 0x3000;

    // JsonElement can expose replacement characters for lone escaped surrogates. Reject the
    // original invalid escape before GetString, while preserving genuine U+FFFD and astral pairs.
    // This local string-token guard does not change any other JSON parser or capture lifecycle.
    private static void ValidateRawUnicode(JsonElement value)
    {
        var raw = value.GetRawText();
        for (var offset = 1; offset < raw.Length - 1; offset++)
        {
            if (raw[offset] != '\\') continue;
            offset++;
            if (raw[offset] != 'u') continue; // Includes escaped backslashes, not surrogate escapes.
            var unit = HexUnit(raw, offset + 1); offset += 4;
            if (unit is >= 0xd800 and <= 0xdbff)
            {
                if (offset + 6 >= raw.Length - 1 || raw[offset + 1] != '\\' || raw[offset + 2] != 'u') throw Invalid();
                var low = HexUnit(raw, offset + 3);
                if (low is < 0xdc00 or > 0xdfff) throw Invalid();
                offset += 6;
            }
            else if (unit is >= 0xdc00 and <= 0xdfff) throw Invalid();
        }
    }
    private static int HexUnit(string raw, int offset)
    {
        if (offset + 4 > raw.Length - 1) throw Invalid();
        var result = 0;
        for (var index = offset; index < offset + 4; index++)
        {
            var digit = raw[index] switch
            {
                >= '0' and <= '9' => raw[index] - '0',
                >= 'a' and <= 'f' => raw[index] - 'a' + 10,
                >= 'A' and <= 'F' => raw[index] - 'A' + 10,
                _ => throw Invalid()
            };
            result = (result << 4) | digit;
        }
        return result;
    }
    private static InvalidOperationException Invalid() => new("Invalid translation draft snapshot; no caption rows applied");
}
