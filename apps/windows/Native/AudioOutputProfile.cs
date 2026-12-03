using System.Globalization;
using System.Text.Json;
using System.Text.Json.Serialization;
namespace CantoneseCaption.Windows.Native;

// Output-format negotiation only. This model is not capture/device attestation.
public sealed record AudioOutputDescriptor(
    [property: JsonPropertyName("id")] string Id,
    [property: JsonPropertyName("schema_version")] int SchemaVersion,
    [property: JsonPropertyName("sample_rate")] int SampleRate,
    [property: JsonPropertyName("channels")] int Channels,
    [property: JsonPropertyName("sample_format")] string SampleFormat,
    [property: JsonPropertyName("max_frame_samples")] int MaxFrameSamples,
    [property: JsonPropertyName("scope")] string Scope);

public static class AudioOutputProfile
{
    public const string Id = "cav1-pcm16le-mono16k-v1";
    public const string Scope = "output_format_only_not_capture_attestation";
    public const string MismatchCode = "audio_profile_mismatch";
    public const string ProcessingSummary =
        "Output format only: PCM16LE, mono, 16000 Hz output (not device sampling rate); " +
        "cav1-pcm16le-mono16k-v1, CAV1 ceiling 3200 samples / 200 ms; current client batches at most 1600 samples / 100 ms. " +
        "Local processing: WASAPI shared selected endpoint (mic or system render loopback); " +
        "arithmetic_mean channels -> windowed_sinc_radius16_v1 -> PCM16LE. " +
        "Platform enhancement unspecified; no explicit app AEC/NS/AGC, VAD or denoise. " +
        "Source only / not_built: not runtime verified, no hardware proof or capture/quality attestation.";

    public static AudioOutputDescriptor Descriptor() => new(Id, 1, 16000, 1, "s16le", 3200, Scope);

    public static AudioOutputDescriptor RequireReady(JsonElement ready)
    {
        if (ready.ValueKind != JsonValueKind.Object) throw Mismatch();
        JsonElement descriptor = default; var profileCount = 0;
        // JsonElement retains duplicate properties: never let TryGetProperty select the last profile.
        foreach (var property in ready.EnumerateObject())
            if (property.NameEquals("audio_profile")) { profileCount++; descriptor = property.Value; }
        if (profileCount != 1 || descriptor.ValueKind != JsonValueKind.Object) throw Mismatch();
        var names = new HashSet<string>(StringComparer.Ordinal); var count = 0;
        foreach (var property in descriptor.EnumerateObject())
        {
            count++;
            if (!names.Add(property.Name)) throw Mismatch();
            var valid = property.Name switch
            {
                "id" => IsString(property.Value, Id),
                "schema_version" => IsInteger(property.Value, 1),
                "sample_rate" => IsInteger(property.Value, 16000),
                "channels" => IsInteger(property.Value, 1),
                "sample_format" => IsString(property.Value, "s16le"),
                "max_frame_samples" => IsInteger(property.Value, 3200),
                "scope" => IsString(property.Value, Scope),
                _ => false
            };
            if (!valid) throw Mismatch();
        }
        if (count != 7) throw Mismatch();
        return Descriptor(); // Fresh typed constants, never retain untrusted message data.
    }

    private static bool IsString(JsonElement value, string expected) =>
        value.ValueKind == JsonValueKind.String && string.Equals(value.GetString(), expected, StringComparison.Ordinal);
    private static bool IsInteger(JsonElement value, int expected) =>
        value.ValueKind == JsonValueKind.Number && value.GetRawText() == expected.ToString(CultureInfo.InvariantCulture);
    private static IOException Mismatch() => new(MismatchCode);
}
