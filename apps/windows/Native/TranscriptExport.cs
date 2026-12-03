using System.Globalization;
using System.IO;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text;
namespace CantoneseCaption.Windows.Native;

public enum TranscriptFormat { Txt, Json, Srt, Vtt }
public enum TranscriptEdition { Machine, Reviewed }
public static class TranscriptExport
{
    public const int MaxBytes = 8 * 1024 * 1024;
    private static readonly UTF8Encoding StrictUtf8 = new(false, true);
    public static string FormatName(TranscriptFormat format) => format switch
    { TranscriptFormat.Txt => "txt", TranscriptFormat.Json => "json", TranscriptFormat.Srt => "srt", TranscriptFormat.Vtt => "vtt", _ => throw Invalid() };
    public static string EditionName(TranscriptEdition edition) => edition switch
    { TranscriptEdition.Machine => "machine", TranscriptEdition.Reviewed => "reviewed", _ => throw Invalid() };
    public static string Mime(TranscriptFormat format) => format switch
    { TranscriptFormat.Txt => "text/plain", TranscriptFormat.Json => "application/json", TranscriptFormat.Srt => "application/x-subrip", TranscriptFormat.Vtt => "text/vtt", _ => throw Invalid() };
    // Content-Disposition/title are deliberately never read. Only a safe selected SID enters the basename.
    public static string DefaultFileName(string sid, TranscriptFormat format, TranscriptEdition edition)
    {
        if (!WorkspaceDirectory.IsIdentifier(sid)) throw Invalid();
        return "transcript-" + sid + "-" + EditionName(edition) + "." + FormatName(format);
    }
    internal static (string Version, long? Length) ValidateHeaders(HttpResponseHeaders headers, HttpContentHeaders content, TranscriptFormat format)
    {
        if (!content.TryGetValues("Content-Type", out var types)) throw Invalid();
        var rawTypes = types.ToArray();
        if (rawTypes.Length != 1 || !MediaTypeHeaderValue.TryParse(rawTypes[0], out var type) ||
            !string.Equals(type.MediaType, Mime(format), StringComparison.OrdinalIgnoreCase)) throw Invalid();
        var charsets = type.Parameters.Where(p => string.Equals(p.Name, "charset", StringComparison.OrdinalIgnoreCase)).ToArray();
        if (charsets.Length > 1 || (charsets.Length == 1 && !string.Equals(charsets[0].Value?.Trim('"'), "utf-8", StringComparison.OrdinalIgnoreCase))) throw Invalid();
        if (!headers.TryGetValues("X-Result-Version", out var versions)) throw Invalid();
        var values = versions.ToArray();
        if (values.Length != 1 || values[0].Length != 64 || !values[0].All(c => c is >= '0' and <= '9' or >= 'a' and <= 'f')) throw Invalid();
        long? length = null;
        if (content.TryGetValues("Content-Length", out var lengths))
        {
            var raw = lengths.ToArray();
            if (raw.Length != 1 || raw[0].Length == 0 || !raw[0].All(c => c is >= '0' and <= '9') ||
                !long.TryParse(raw[0], NumberStyles.None, CultureInfo.InvariantCulture, out var parsed) || parsed > MaxBytes) throw Invalid();
            length = parsed;
        }
        return (values[0], length);
    }
    internal static bool CanExport(SelectedSessionAccess? access) => access != null && access.Metadata.Permissions.Read && access.Metadata.Permissions.Export &&
        (!access.ExpiresAt.HasValue || DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000.0 < access.ExpiresAt.Value);
    internal static void ValidatePayload(byte[] bytes)
    {
        if (bytes.Length > MaxBytes || Array.IndexOf(bytes, (byte)0) >= 0) throw Invalid();
        try { StrictUtf8.GetCharCount(bytes); } // Validation only: no raw text preview or retained string.
        catch (DecoderFallbackException) { throw Invalid(); }
    }
    internal static void Wipe(byte[]? bytes)
    {
        // Best effort for owned buffers only; managed/runtime/OS copies cannot be guaranteed zeroed.
        if (bytes != null) CryptographicOperations.ZeroMemory(bytes);
    }
    private static InvalidOperationException Invalid() => new("Invalid transcript export response or option");
}

// Metadata is immutable; disposal destroys the private payload copy, not a permanent cache.
public sealed class TranscriptExportReceipt : IDisposable
{
    private byte[]? bytes;
    internal object? Authority { get; private set; }
    public string SessionId { get; }
    public string TenantId { get; }
    public TranscriptFormat Format { get; }
    public TranscriptEdition Edition { get; }
    public string ResultVersion { get; }
    // Server result-version commits a canonical snapshot, NOT these format-specific bytes.
    public string PayloadSha256 { get; }
    public int Length { get; }
    public string DefaultFileName => TranscriptExport.DefaultFileName(SessionId, Format, Edition);
    internal TranscriptExportReceipt(object authority, string sid, string tenant, TranscriptFormat format, TranscriptEdition edition, string version, byte[] payload)
    {
        TranscriptExport.ValidatePayload(payload);
        Authority = authority; SessionId = sid; TenantId = tenant; Format = format; Edition = edition; ResultVersion = version;
        bytes = (byte[])payload.Clone(); Length = bytes.Length;
        PayloadSha256 = Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
    }
    internal void WriteNewFile(string path)
    {
        var payload = bytes ?? throw new OperationCanceledException("Export discarded");
        path = ValidateLocalNewPath(path, Format);
        // This is a bounded synchronous commit. No await/dispatcher yield may interleave identity changes.
        FileStream? output = null;
        try
        {
            output = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None);
            output.Write(payload, 0, payload.Length); output.Flush(true);
        }
        catch
        {
            // Only a successful CreateNew owns cleanup. Existing-file refusal never deletes anything.
            if (output != null)
            {
                output.Dispose(); output = null;
                try { File.Delete(path); } catch { /* Leave a partial new file if cleanup is refused. */ }
            }
            throw new IOException("Export save failed; no existing file was overwritten");
        }
        finally { output?.Dispose(); }
    }
    private static string ValidateLocalNewPath(string path, TranscriptFormat format)
    {
        if (string.IsNullOrWhiteSpace(path) || path.Any(char.IsControl)) throw new IOException("Choose a local new file");
        path = path.Replace('/', '\\');
        if (path.Length < 4 || !char.IsAsciiLetter(path[0]) || path[1] != ':' || path[2] != '\\' || path[3..].Contains(':')) throw new IOException("Choose a local absolute file");
        var full = Path.GetFullPath(path);
        if (!string.Equals(path, full, StringComparison.OrdinalIgnoreCase) ||
            !string.Equals(Path.GetExtension(full), "." + TranscriptExport.FormatName(format), StringComparison.OrdinalIgnoreCase)) throw new IOException("Export extension must match format");
        foreach (var component in full[3..].Split('\\'))
        {
            var stem = component.Split('.')[0].ToUpperInvariant();
            if (component.Length == 0 || component.EndsWith(' ') || component.EndsWith('.') || component.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 ||
                stem is "CON" or "PRN" or "AUX" or "NUL" ||
                (stem.Length == 4 && (stem.StartsWith("COM", StringComparison.Ordinal) || stem.StartsWith("LPT", StringComparison.Ordinal)) && stem[3] is >= '1' and <= '9'))
                throw new IOException("Choose a normal local filename");
        }
        var root = Path.GetPathRoot(full)!;
        if (new DriveInfo(root).DriveType is DriveType.Network or DriveType.Unknown or DriveType.NoRootDirectory) throw new IOException("Choose a local drive");
        if (File.Exists(full) || Directory.Exists(full)) throw new IOException("Choose a new file; overwrite is not allowed");
        var parent = new DirectoryInfo(Path.GetDirectoryName(full)!);
        if (!parent.Exists) throw new IOException("Choose an existing parent folder");
        for (DirectoryInfo? ancestor = parent; ancestor != null; ancestor = ancestor.Parent)
            if (!ancestor.Exists || (ancestor.Attributes & FileAttributes.ReparsePoint) != 0 || ancestor.LinkTarget != null) throw new IOException("Linked folders are not allowed");
        // Source-level preflight cannot eliminate filesystem races, hard links or privileged OS changes.
        // Cleanup is limited to the new path opened above; it too is subject to native filesystem races.
        return full;
    }
    public void Dispose() { var owned = bytes; bytes = null; Authority = null; TranscriptExport.Wipe(owned); }
}
