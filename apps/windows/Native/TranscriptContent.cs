using System.Globalization;
using System.Text;
using System.Text.Json;
namespace CantoneseCaption.Windows.Native;

// Whitelisted immutable text models only. Unknown wire metadata (including credentials/leases)
// is never retained. History has a numeric database row ID, NOT the segment identifier.
public sealed record TranscriptMachineSegment(string SegmentId, string TrackId, long StartMs, long EndMs,
    string SourceText, string? TranslatedText, long Revision, long SourceRevision, bool IsFinal,
    string ModelProfileVersion, string TranslationState)
{
    public override string ToString() => SegmentId;
}
public sealed record TranscriptMachineHistory(long RowId, TranscriptMachineSegment Machine);
public sealed record TranscriptHumanEdit(long RowId, string SegmentId, int EditVersion,
    long MachineRevision, long SourceRevision, string? SourceText, string? TranslatedText, string? Reason);
public sealed record TranscriptHistoryPage(string Version, int PageSize, string MachineAfter, string HumanAfter,
    string? MachineNext, string? HumanNext, string? MachinePrevious, string? HumanPrevious);
public sealed record TranscriptHistoryPageRequest(string MachineAfter, string HumanAfter, string? HistoryVersion = null);
public sealed class TranscriptHistory
{
    public string SessionId { get; }
    public string SegmentId { get; }
    public TranscriptMachineSegment Machine { get; }
    public IReadOnlyList<TranscriptMachineHistory> History { get; }
    public IReadOnlyList<TranscriptHumanEdit> HumanEdits { get; }
    public int EditVersion { get; }
    public TranscriptHumanEdit? LatestHumanEdit { get; }
    public TranscriptHistoryPage? Page { get; }
    public string EffectiveSource => LatestHumanEdit?.SourceText ?? Machine.SourceText;
    public string EffectiveTranslation => LatestHumanEdit?.TranslatedText ?? Machine.TranslatedText ?? "";
    internal TranscriptHistory(string sid, string seg, TranscriptMachineSegment machine,
        TranscriptMachineHistory[] history, TranscriptHumanEdit[] edits, int version,
        TranscriptHumanEdit? latestHumanEdit = null, TranscriptHistoryPage? page = null)
    {
        SessionId = sid; SegmentId = seg; Machine = machine;
        History = Array.AsReadOnly(history); HumanEdits = Array.AsReadOnly(edits); EditVersion = version;
        LatestHumanEdit = latestHumanEdit ?? edits.LastOrDefault(); Page = page;
    }
}
public sealed class TranscriptSearchPage
{
    public string Query { get; }
    public int Offset { get; }
    public IReadOnlyList<TranscriptMachineSegment> Segments { get; }
    // The last legal offset may have a partial page; a full page does not prove more results exist.
    public bool CanNext => Segments.Count == TranscriptContent.SearchLimit && Offset < TranscriptContent.MaxOffset;
    public int NextOffset => Math.Min(TranscriptContent.MaxOffset, Offset + TranscriptContent.SearchLimit);
    internal TranscriptSearchPage(string query, int offset, TranscriptMachineSegment[] segments)
    { Query = query; Offset = offset; Segments = Array.AsReadOnly(segments); }
}
public enum TranscriptContentStatus { EditConflict, HistoryChanged }
public sealed class TranscriptContentException(TranscriptContentStatus status) : InvalidOperationException("Edit conflict; draft retained. Explicit Reload required")
{
    public TranscriptContentStatus Status { get; } = status;
}
public static class TranscriptContent
{
    // Legacy complete responses remain bounded; paged responses retain only the current page and latest edit.
    public const int HistoryPageSize = 20;
    public const int MaxHistory = 200, MaxEdits = 200, SearchLimit = 50, MaxOffset = 1000000;
    public const int MaxBytes = 8 * 1024 * 1024, MaxText = 20000, MaxReason = 1000, MaxQuery = 500;
    public const int MaxExpectedVersion = 2147483646;
    private const long MaxInteger = 9007199254740991, MaxTimestampMs = 359999999;
    internal static bool KnownReadDenied(JsonElement snapshot, string sid, string tenant)
    {
        Object(snapshot);
        if (Identifier(snapshot, "id") != sid || (snapshot.TryGetProperty("tenant_id", out _) && Identifier(snapshot, "tenant_id") != tenant)) throw Invalid();
        var permissions = Required(snapshot, "permissions"); Object(permissions);
        foreach (var field in new[] { "read", "capture", "control", "edit", "export", "owner" })
            if (Required(permissions, field).ValueKind is not (JsonValueKind.True or JsonValueKind.False)) throw Invalid();
        return Required(permissions, "read").ValueKind == JsonValueKind.False;
    }
    internal static bool CanRead(SelectedSessionAccess? access) => access != null &&
        access.Metadata.Permissions.Read && access.Metadata.Permissions.Owner &&
        (!access.ExpiresAt.HasValue || DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000.0 < access.ExpiresAt.Value);
    internal static bool CanEdit(SelectedSessionAccess? access) => CanRead(access) && access!.Metadata.Permissions.Edit;
    public static string ValidateQuery(string query)
    {
        ValidateUnicode(query, MaxQuery, false);
        if (string.IsNullOrWhiteSpace(query)) throw Invalid();
        return query; // Literal: no trimming, normalization, SQL escaping or dropping characters.
    }
    public static void ValidateOffset(int offset) { if (offset is < 0 or > MaxOffset) throw Invalid(); }
    public static Dictionary<string, object> BuildEditPatch(TranscriptHistory history, string draftSource, string draftTranslated, string reason)
    {
        if (history.EditVersion > MaxExpectedVersion) throw Invalid();
        var patch = new Dictionary<string, object> { ["expected_edit_version"] = history.EditVersion };
        if (!string.Equals(draftSource, history.EffectiveSource, StringComparison.Ordinal))
            patch["source_text"] = ValidateHumanText(draftSource, MaxText);
        if (!string.Equals(draftTranslated, history.EffectiveTranslation, StringComparison.Ordinal))
            patch["translated_text"] = ValidateHumanText(draftTranslated, MaxText);
        if (patch.Count == 1) throw new InvalidOperationException("Change at least one human text field before Save");
        if (reason != "") patch["reason"] = ValidateHumanText(reason, MaxReason);
        return patch; // Untouched machine-following fields must remain absent, not locked as overrides.
    }
    public static string ValidateHumanText(string text, int maximum)
    {
        ValidateUnicode(text, maximum, true);
        var meaningful = false;
        foreach (var rune in text.EnumerateRunes())
        {
            var category = Rune.GetUnicodeCategory(rune);
            if (!Rune.IsWhiteSpace(rune) && category is not (UnicodeCategory.Control or UnicodeCategory.Format or
                UnicodeCategory.Surrogate or UnicodeCategory.PrivateUse or UnicodeCategory.OtherNotAssigned or
                UnicodeCategory.SpaceSeparator or UnicodeCategory.LineSeparator or UnicodeCategory.ParagraphSeparator)) meaningful = true;
        }
        if (!meaningful) throw Invalid();
        return text;
    }
    private static string ValidateUnicode(string text, int maximum, bool restrictControls)
    {
        if (text == null) throw Invalid();
        var count = 0;
        for (var offset = 0; offset < text.Length;)
        {
            if (!Rune.TryGetRuneAt(text, offset, out var rune) || ++count > maximum) throw Invalid();
            if (restrictControls && Rune.GetUnicodeCategory(rune) == UnicodeCategory.Control && rune.Value is not (9 or 10 or 13)) throw Invalid();
            offset += rune.Utf16SequenceLength;
        }
        return text; // Cf is allowed by the server; never strip it. Invalid surrogates fail strict scalar validation.
    }
    public static string ValidateHistoryVersion(string value)
    {
        if (value == null || value.Length != 64 || !value.All(c => c is >= '0' and <= '9' or >= 'a' and <= 'f')) throw Invalid();
        return value;
    }
    public static long ValidateCursor(string value)
    {
        if (value == null || value.Length is < 1 or > 16 || (value.Length > 1 && value[0] == '0') ||
            !value.All(c => c is >= '0' and <= '9') || !long.TryParse(value, NumberStyles.None, CultureInfo.InvariantCulture, out var cursor) ||
            cursor > MaxInteger) throw Invalid();
        return cursor;
    }
    public static void ValidateHistoryPageRequest(TranscriptHistoryPageRequest request)
    {
        var machine = ValidateCursor(request.MachineAfter); var human = ValidateCursor(request.HumanAfter);
        if (request.HistoryVersion != null) ValidateHistoryVersion(request.HistoryVersion);
        else if (machine != 0 || human != 0) throw Invalid();
    }
    private static string? OptionalCursor(JsonElement row, string name)
    { var value = Required(row, name); if (value.ValueKind == JsonValueKind.Null) return null; var cursor = String(row, name); ValidateCursor(cursor); return cursor; }
    private static TranscriptHistoryPage ReadHistoryPage(JsonElement root, TranscriptHistoryPageRequest request)
    {
        var row = Required(root, "history_page"); Object(row);
        var names = new[] { "version", "page_size", "machine_after", "human_after", "machine_next", "human_next", "machine_previous", "human_previous" };
        if (row.EnumerateObject().Count() != names.Length || row.EnumerateObject().Any(p => !names.Contains(p.Name))) throw Invalid();
        var version = ValidateHistoryVersion(String(row, "version"));
        if (request.HistoryVersion != null && version != request.HistoryVersion) throw Invalid();
        if (Integer(row, "page_size", HistoryPageSize, HistoryPageSize) != HistoryPageSize ||
            String(row, "machine_after") != request.MachineAfter || String(row, "human_after") != request.HumanAfter) throw Invalid();
        return new TranscriptHistoryPage(version, HistoryPageSize, request.MachineAfter, request.HumanAfter,
            OptionalCursor(row, "machine_next"), OptionalCursor(row, "human_next"), OptionalCursor(row, "machine_previous"), OptionalCursor(row, "human_previous"));
    }
    private static void ValidatePageCursors(string after, string? next, string? previous, int count, long lastId)
    {
        var cursor = ValidateCursor(after);
        if (next != null && (count != HistoryPageSize || ValidateCursor(next) != lastId || lastId <= cursor)) throw Invalid();
        if (cursor == 0 ? previous != null : previous == null || ValidateCursor(previous) >= cursor) throw Invalid();
    }
    public static TranscriptHistory ParseHistory(JsonElement root, string sid, string seg, TranscriptHistoryPageRequest? request = null)
    {
        Envelope(root, sid, seg); request ??= new TranscriptHistoryPageRequest("0", "0"); ValidateHistoryPageRequest(request);
        var page = root.TryGetProperty("history_page", out _) ? ReadHistoryPage(root, request) : null;
        if (page == null && (request.HistoryVersion != null || request.MachineAfter != "0" || request.HumanAfter != "0" || root.TryGetProperty("latest_human_edit", out _))) throw Invalid();
        var machine = ReadMachine(Required(root, "machine"), sid, seg);
        var history = new List<TranscriptMachineHistory>(); long previousId = page == null ? 0 : ValidateCursor(page.MachineAfter);
        foreach (var row in Array(root, "history", page == null ? MaxHistory : HistoryPageSize).EnumerateArray())
        {
            Object(row); var rowId = Integer(row, "id", 1, MaxInteger);
            if (rowId <= previousId || Identifier(row, "segment_id") != seg) throw Invalid();
            var item = ReadMachine(row, sid, seg, historyRow: true);
            if (item.Revision > machine.Revision || item.SourceRevision > machine.SourceRevision) throw Invalid();
            previousId = rowId; history.Add(new TranscriptMachineHistory(rowId, item));
        }
        var edits = new List<TranscriptHumanEdit>(); var previousVersion = 0;
        long previousHumanId = page == null ? 0 : ValidateCursor(page.HumanAfter);
        foreach (var row in Array(root, "human_edits", page == null ? MaxEdits : HistoryPageSize).EnumerateArray())
        {
            var edit = ReadEdit(row, sid, seg);
            if (edit.RowId <= previousHumanId || edit.EditVersion <= previousVersion ||
                (previousVersion != 0 && edit.EditVersion != previousVersion + 1) ||
                (edits.Count == 0 && (page == null || page.HumanAfter == "0") && edit.EditVersion != 1) ||
                edit.MachineRevision > machine.Revision || edit.SourceRevision > machine.SourceRevision) throw Invalid();
            previousHumanId = edit.RowId; previousVersion = edit.EditVersion; edits.Add(edit);
        }
        var version = (int)Integer(root, "edit_version", 0, int.MaxValue);
        TranscriptHumanEdit? latest = edits.LastOrDefault();
        if (page == null) { if (version != previousVersion) throw Invalid(); }
        else
        {
            var wireLatest = Required(root, "latest_human_edit"); latest = wireLatest.ValueKind == JsonValueKind.Null ? null : ReadEdit(wireLatest, sid, seg);
            if ((latest?.EditVersion ?? 0) != version || (latest == null && page.HumanAfter != "0") || (latest != null &&
                (latest.MachineRevision > machine.Revision || latest.SourceRevision > machine.SourceRevision || latest.RowId < ValidateCursor(page.HumanAfter)))) throw Invalid();
            foreach (var edit in edits)
                if (latest == null || edit.RowId > latest.RowId || edit.EditVersion > version ||
                    (edit.RowId == latest.RowId && edit != latest) || (edit.EditVersion == version && edit != latest)) throw Invalid();
            if (page.HumanNext == null && (edits.Count > 0 ? edits[^1] != latest : latest != null && latest.RowId != ValidateCursor(page.HumanAfter))) throw Invalid();
            if (page.HumanNext != null && (latest == null || previousHumanId >= latest.RowId || previousVersion >= version)) throw Invalid();
            ValidatePageCursors(page.MachineAfter, page.MachineNext, page.MachinePrevious, history.Count, previousId);
            ValidatePageCursors(page.HumanAfter, page.HumanNext, page.HumanPrevious, edits.Count, previousHumanId);
        }
        return new TranscriptHistory(sid, seg, machine, history.ToArray(), edits.ToArray(), version, latest, page);
    }
    public static TranscriptSearchPage ParseSearch(JsonElement root, string sid, string query, int offset)
    {
        Object(root); MatchSession(root, sid, true); ValidateQuery(query); ValidateOffset(offset);
        if (String(root, "q") != query || Integer(root, "limit", SearchLimit, SearchLimit) != SearchLimit ||
            Integer(root, "offset", 0, MaxOffset) != offset) throw Invalid();
        var ids = new HashSet<string>(StringComparer.Ordinal); var rows = new List<TranscriptMachineSegment>();
        foreach (var row in Array(root, "segments", SearchLimit).EnumerateArray())
        {
            var machine = ReadMachine(row, sid);
            if (!ids.Add(machine.SegmentId)) throw Invalid();
            rows.Add(machine);
        }
        return new TranscriptSearchPage(query, offset, rows.ToArray());
    }
    public static TranscriptHumanEdit ParseSaved(JsonElement root, string sid, string seg, int expectedVersion)
    {
        Envelope(root, sid, seg);
        if (expectedVersion is < 0 or > MaxExpectedVersion) throw Invalid();
        var version = Integer(root, "edit_version", 1, int.MaxValue);
        var saved = ReadEdit(Required(root, "human_edit"), sid, seg);
        if (version != expectedVersion + 1 || saved.EditVersion != version) throw Invalid();
        return saved; // Install verified server fields only, never assume the submitted text was saved.
    }
    private static TranscriptMachineSegment ReadMachine(JsonElement row, string sid, string? expectedSeg = null, bool historyRow = false)
    {
        Object(row); MatchSession(row, sid, false);
        var seg = Identifier(row, historyRow ? "segment_id" : "id");
        if (expectedSeg != null && seg != expectedSeg) throw Invalid();
        if (!historyRow && row.TryGetProperty("segment_id", out _) && Identifier(row, "segment_id") != seg) throw Invalid();
        var start = Integer(row, "start_ms", 0, MaxTimestampMs); var end = Integer(row, "end_ms", 0, MaxTimestampMs);
        var revision = Integer(row, "revision", 1, MaxInteger); var sourceRevision = Integer(row, "source_revision", 1, MaxInteger);
        if (end < start || sourceRevision > revision || Required(row, "is_final").ValueKind != JsonValueKind.True) throw Invalid();
        var profile = String(row, "model_profile_version"); var state = String(row, "translation_state");
        if (profile.Length is < 1 or > 128 || !profile.All(c => char.IsAsciiLetterOrDigit(c) || c is '_' or '-' or '.' or ':') ||
            state.Length is < 1 or > 64 || !state.All(c => char.IsAsciiLetterOrDigit(c) || c is '_' or '-')) throw Invalid();
        return new TranscriptMachineSegment(seg, Identifier(row, "track_id"), start, end,
            ValidateUnicode(String(row, "source_text"), MaxText, true), NullableText(row, "translated_text", MaxText),
            revision, sourceRevision, true, profile, state);
    }
    private static TranscriptHumanEdit ReadEdit(JsonElement row, string sid, string seg)
    {
        Object(row); MatchSession(row, sid, false);
        if (Identifier(row, "segment_id") != seg) throw Invalid();
        var machineRevision = Integer(row, "machine_revision", 1, MaxInteger);
        var sourceRevision = Integer(row, "source_revision", 1, machineRevision);
        var source = NullableText(row, "source_text", MaxText); var translated = NullableText(row, "translated_text", MaxText);
        if (source == null && translated == null) throw Invalid();
        if (source != null) ValidateHumanText(source, MaxText);
        if (translated != null) ValidateHumanText(translated, MaxText);
        var reason = NullableText(row, "reason", MaxReason);
        if (reason != null) ValidateHumanText(reason, MaxReason);
        return new TranscriptHumanEdit(Integer(row, "id", 1, MaxInteger), seg,
            (int)Integer(row, "edit_version", 1, int.MaxValue), machineRevision, sourceRevision, source, translated, reason);
    }
    private static void Envelope(JsonElement root, string sid, string seg)
    { Object(root); MatchSession(root, sid, true); if (!WorkspaceDirectory.IsIdentifier(seg) || Identifier(root, "segment_id") != seg) throw Invalid(); }
    private static void MatchSession(JsonElement row, string sid, bool required)
    {
        if (!WorkspaceDirectory.IsIdentifier(sid)) throw Invalid();
        if (row.TryGetProperty("session_id", out _)) { if (Identifier(row, "session_id") != sid) throw Invalid(); }
        else if (required) throw Invalid();
    }
    private static string Identifier(JsonElement row, string name)
    { var value = String(row, name); if (!WorkspaceDirectory.IsIdentifier(value)) throw Invalid(); return value; }
    private static string? NullableText(JsonElement row, string name, int maximum)
    { var value = Required(row, name); return value.ValueKind == JsonValueKind.Null ? null : ValidateUnicode(String(row, name), maximum, true); }
    private static string String(JsonElement row, string name)
    { var value = Required(row, name); if (value.ValueKind != JsonValueKind.String) throw Invalid(); return value.GetString()!; }
    private static long Integer(JsonElement row, string name, long minimum, long maximum)
    {
        var value = Required(row, name);
        if (value.ValueKind != JsonValueKind.Number || !value.TryGetInt64(out var number) || number < minimum || number > maximum) throw Invalid();
        return number;
    }
    private static JsonElement Array(JsonElement row, string name, int maximum)
    { var value = Required(row, name); if (value.ValueKind != JsonValueKind.Array || value.GetArrayLength() > maximum) throw Invalid(); return value; }
    private static JsonElement Required(JsonElement row, string name)
    { if (!row.TryGetProperty(name, out var value)) throw Invalid(); return value; }
    private static void Object(JsonElement row)
    {
        if (row.ValueKind != JsonValueKind.Object) throw Invalid();
        var names = new HashSet<string>(StringComparer.Ordinal);
        foreach (var property in row.EnumerateObject()) if (!names.Add(property.Name)) throw Invalid();
    }
    private static InvalidOperationException Invalid() => new("Invalid or oversized transcript content; nothing applied");
}
