using NAudio.CoreAudioApi;
using NAudio.Wave;
namespace CantoneseCaption.Windows.Native;

public sealed record CaptureEndpoint(string Id, string Name) { public override string ToString() => Name; }

// No audio object/device enumeration is created by the window constructor or login/session actions.
// Refresh/select/start are separate explicit user actions; selection is a concrete endpoint ID.
public sealed class WasapiSource : IAsyncDisposable
{
    private readonly object gate = new();
    private MMDevice? device;
    private WasapiCapture? capture;
    private Pcm16kConverter? converter;
    private readonly TaskCompletionSource stopped = new(TaskCreationOptions.RunContinuationsAsynchronously);
    private bool stopping, faulted, started;
    private string formatKey = "";
    private Task? faultStop;
    public string SourceType { get; }
    public string EndpointId { get; }
    public event Action<byte[], double>? Samples;
    public event Action<string>? Failed;
    public WasapiSource(string sourceType, string endpointId)
    {
        if (sourceType is not ("mic" or "system") || string.IsNullOrWhiteSpace(endpointId)) throw new ArgumentException("Choose a source endpoint");
        SourceType = sourceType; EndpointId = endpointId;
    }
    public static IReadOnlyList<CaptureEndpoint> ListEndpoints(string sourceType)
    {
        if (sourceType is not ("mic" or "system")) throw new ArgumentException("Source type");
        using var enumerator = new MMDeviceEnumerator();
        var result = new List<CaptureEndpoint>();
        foreach (var endpoint in enumerator.EnumerateAudioEndPoints(sourceType == "system" ? DataFlow.Render : DataFlow.Capture, DeviceState.Active))
            using (endpoint) result.Add(new CaptureEndpoint(endpoint.ID, endpoint.FriendlyName));
        return result; // No default selection / fallback.
    }
    public void Start()
    {
        if (started || capture != null) throw new InvalidOperationException("One capture per track");
        using var enumerator = new MMDeviceEnumerator();
        device = enumerator.GetDevice(EndpointId);
        try {
            if (device.State != DeviceState.Active || device.DataFlow != (SourceType == "system" ? DataFlow.Render : DataFlow.Capture)) throw new IOException("Selected endpoint unavailable or wrong source type");
            // WasapiLoopbackCapture uses AUDCLNT_STREAMFLAGS_LOOPBACK on the selected RENDER
            // endpoint, in shared mode. Never open a microphone as a substitute for loopback.
            capture = SourceType == "system" ? new WasapiLoopbackCapture(device) : new WasapiCapture(device);
            capture.ShareMode = AudioClientShareMode.Shared;
            formatKey = FormatKey(capture.WaveFormat);
            converter = new Pcm16kConverter(capture.WaveFormat);
            capture.DataAvailable += OnData;
            capture.RecordingStopped += OnStopped;
            started = true; capture.StartRecording();
        } catch { capture?.Dispose(); capture = null; device.Dispose(); device = null; throw; }
    }
    // UI timer checks only an already-selected endpoint, never selects a new default.
    public void CheckEndpoint()
    {
        lock (gate) { if (!started || stopping || faulted) return; }
        try {
            using var enumerator = new MMDeviceEnumerator();
            using var current = enumerator.GetDevice(EndpointId);
            if (current.State != DeviceState.Active || FormatKey(current.AudioClient.MixFormat) != formatKey) Fail("Selected audio endpoint changed/disconnected. Capture stopped; choose again explicitly.");
        } catch { Fail("Selected audio endpoint unavailable. Capture stopped; no replacement device selected."); }
    }
    private static string FormatKey(WaveFormat f)
    {
        var encoding = f.Encoding;
        if (f is WaveFormatExtensible e) {
            if (e.SubFormat == new Guid("00000003-0000-0010-8000-00aa00389b71")) encoding = WaveFormatEncoding.IeeeFloat;
            else if (e.SubFormat == new Guid("00000001-0000-0010-8000-00aa00389b71")) encoding = WaveFormatEncoding.Pcm;
            else return $"unsupported/{e.SubFormat}";
        }
        return $"{f.SampleRate}/{f.Channels}/{f.BitsPerSample}/{encoding}/{f.BlockAlign}";
    }
    private void OnData(object? sender, WaveInEventArgs e)
    {
        try { lock (gate) { if (faulted) return; converter!.Push(e.Buffer, e.BytesRecorded, (pcm, peak) => Samples?.Invoke(pcm, peak)); } }
        catch { Fail("Capture/conversion/queue failure. Source stopped; no silent drops or automatic fallback."); }
    }
    private void OnStopped(object? sender, StoppedEventArgs e)
    {
        bool expected; lock (gate) expected = stopping;
        if (e.Exception != null || !expected) Fail("Audio engine stopped/device invalidated. Source stopped; restart requires explicit selection.");
        stopped.TrySetResult();
    }
    public void RequestStopForFailure(string message) => Fail(message);
    private void Fail(string message)
    {
        lock (gate) { if (faulted) return; faulted = true; }
        // Never join/dispose a WASAPI capture thread from its DataAvailable callback.
        lock (gate) faultStop = Task.Run(() => { try { capture?.StopRecording(); } catch { stopped.TrySetResult(); } });
        Failed?.Invoke(message);
    }
    public async Task StopAsync()
    {
        WasapiCapture? old;
        lock (gate) { stopping = true; old = capture; }
        if (old == null) return;
        // Stop physical acquisition first; RecordingStopped runs after final data callback.
        if (faultStop != null) await faultStop.ConfigureAwait(false);
        else old.StopRecording();
        await stopped.Task.WaitAsync(TimeSpan.FromSeconds(5)).ConfigureAwait(false);
        lock (gate) { if (!faulted) converter?.Finish((pcm, peak) => Samples?.Invoke(pcm, peak)); }
    }
    public async ValueTask DisposeAsync()
    {
        try { await StopAsync().ConfigureAwait(false); }
        finally {
            // NAudio Dispose joins the recording thread before releasing its IAudioClient.
            capture?.Dispose(); capture = null;
            device?.Dispose(); device = null; converter = null;
        }
    }
}
