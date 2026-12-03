using System.Globalization;
using System.Net.WebSockets;
using System.Text.Json;
using System.Threading.Channels;
namespace CantoneseCaption.Windows.Native;

// One socket/track/epoch; never reconnect/replay or substitute a source.
public sealed class AudioStream : IAsyncDisposable
{
    private readonly ClientWebSocket socket = new();
    private readonly CancellationTokenSource cancel = new(), maintenanceCancel = new();
    private readonly SemaphoreSlim sendGate = new(1, 1);
    private readonly Channel<byte[]> queue = Channel.CreateBounded<byte[]>(new BoundedChannelOptions(20) { SingleReader = true, SingleWriter = true, FullMode = BoundedChannelFullMode.Wait });
    private readonly TaskCompletionSource<JsonElement> ready = new(TaskCreationOptions.RunContinuationsAsynchronously);
    private readonly TaskCompletionSource ended = new(TaskCreationOptions.RunContinuationsAsynchronously);
    private TaskCompletionSource<int>? reauthenticated;
    private readonly object gate = new();
    private readonly Dictionary<ulong, ulong> outstanding = new();
    private Task? receiveTask, sendTask, maintenanceTask;
    private uint epoch;
    private ulong seq, pts, accepted;
    private int creditSamples, accepting, failed, ending, profileValidated;
    private string trackId = "";
    public event Action<string>? Status;
    public event Action<string>? Failed;
    private void RequireReady()
    {
        if (Volatile.Read(ref profileValidated) != 1 || Volatile.Read(ref failed) != 0) throw new IOException(AudioOutputProfile.MismatchCode);
    }
    public bool TryEnqueue(byte[] pcm) => Volatile.Read(ref profileValidated) == 1 && Volatile.Read(ref accepting) == 1 && pcm.Length is > 0 and <= 3200 && pcm.Length % 2 == 0 && queue.Writer.TryWrite(pcm);
    public async Task ConnectAsync(ApiClient api, JsonElement track)
    {
        if (track.GetProperty("ws_url").GetString() != "/v1/streams") throw new IOException("Unexpected stream endpoint");
        trackId = track.GetProperty("track").GetProperty("id").GetString() ?? throw new IOException("Missing track id");
        var uri = new UriBuilder(api.Origin) { Scheme = api.Origin.Scheme == "https" ? "wss" : "ws", Path = "/v1/streams", Query = "", Fragment = "" }.Uri;
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        await socket.ConnectAsync(uri, timeout.Token);
        await SendControlAsync(new { type = "authenticate", token = track.GetProperty("stream_token").GetString(), protocol = 1, audio_profile = AudioOutputProfile.Id }, timeout.Token);
        receiveTask = ReceiveAsync();
        var message = await ready.Task.WaitAsync(TimeSpan.FromSeconds(5));
        AudioOutputProfile.RequireReady(message);
        epoch = message.GetProperty("epoch").GetUInt32();
        if (message.GetProperty("sample_rate").GetInt32() != 16000 || message.GetProperty("max_batch_ms").GetInt32() < 100 ||
            message.GetProperty("track_id").GetString() != trackId || track.GetProperty("track").GetProperty("epoch").GetUInt32() != epoch ||
            ReadU64(message, "next_seq") != 0 || ReadU64(message, "accepted_pts_end") != 0) throw new IOException("New track/format/epoch mismatch");
        // Explicitly require the renewal contract. Older servers must not appear long-session capable.
        var remainingLifetime = ReadLifetime(message);
        lock (gate) creditSamples = ReadCredit(message);
        if (Volatile.Read(ref failed) != 0) throw new IOException("Stream failed before capture");
        Volatile.Write(ref profileValidated, 1); RequireReady();
        Volatile.Write(ref accepting, 1);
        sendTask = SendAsync(); maintenanceTask = MaintainAsync(api, remainingLifetime);
    }
    private static ulong ReadU64(JsonElement m, string name)
    {
        var s = m.GetProperty(name).GetString();
        if (s == null || s.Length == 0 || (s.Length > 1 && s[0] == '0') || s.Any(c => c < '0' || c > '9') || !ulong.TryParse(s, NumberStyles.None, CultureInfo.InvariantCulture, out var n)) throw new IOException("Invalid decimal watermark");
        return n;
    }
    private static int ReadLifetime(JsonElement m)
    {
        if (!m.TryGetProperty("expires_in", out var value) || !value.TryGetInt32(out var seconds) || seconds <= 0 || seconds > 300) throw new IOException("Invalid remaining stream lifetime");
        return seconds; // A freshly issued 300s token commonly has 299s remaining at ready.
    }
    private static double RenewalDelay(int remainingSeconds) => Math.Min(240.0, remainingSeconds * 0.8);
    private static int ReadCredit(JsonElement m)
    {
        var ms = m.GetProperty("credit_ms").GetInt32();
        if (ms < 0 || ms > 2000) throw new IOException("Invalid flow credit");
        return checked(ms * 16);
    }
    private async Task ReceiveAsync()
    {
        try {
            var buffer = new byte[8192];
            while (!cancel.IsCancellationRequested) {
                using var message = new MemoryStream(); WebSocketReceiveResult r;
                do {
                    r = await socket.ReceiveAsync(new ArraySegment<byte>(buffer), cancel.Token);
                    if (r.MessageType != WebSocketMessageType.Text) throw new IOException("Stream closed/unexpected binary");
                    message.Write(buffer, 0, r.Count); if (message.Length > 65536) throw new IOException("Event too large");
                } while (!r.EndOfMessage);
                using var doc = JsonDocument.Parse(message.ToArray()); var m = doc.RootElement;
                switch (m.GetProperty("type").GetString()) {
                    case "stream.ready":
                        AudioOutputProfile.RequireReady(m);
                        if (!ready.TrySetResult(m.Clone())) throw new IOException("Duplicate ready"); break;
                    case "audio.ack":
                    case "flow.credit":
                        lock (gate) {
                            if (m.GetProperty("epoch").GetUInt32() != epoch || (m.TryGetProperty("track_id", out var id) && id.GetString() != trackId)) throw new IOException("ACK track/epoch mismatch");
                            var end = ReadU64(m, "accepted_pts_end");
                            if (end < accepted || end > pts) throw new IOException("ACK PTS mismatch");
                            if (end > accepted) {
                                var ackSeq = ReadU64(m, "highest_contiguous_seq");
                                if (!outstanding.TryGetValue(ackSeq, out var expected) || expected != end) throw new IOException("ACK sequence mismatch");
                                foreach (var key in outstanding.Keys.Where(k => k <= ackSeq).ToArray()) outstanding.Remove(key);
                            }
                            accepted = end; creditSamples = ReadCredit(m);
                        }
                        break;
                    case "stream.reauthenticated":
                        var remaining = ReadLifetime(m);
                        if (m.TryGetProperty("track_id", out var renewedId) && renewedId.GetString() != trackId) throw new IOException("Reauthentication track mismatch");
                        TaskCompletionSource<int>? ack; lock (gate) ack = reauthenticated;
                        if (ack == null) throw new IOException("Unsolicited reauthentication");
                        ack.TrySetResult(remaining); break;
                    case "stream.ended":
                        if (Volatile.Read(ref ending) == 0) throw new IOException("Unexpected stream end");
                        lock (gate) if (accepted != pts) throw new IOException("End without complete audio ACK");
                        ended.TrySetResult(); return;
                    case "error": throw new IOException("Server rejected stream");
                    case "warning": Status?.Invoke("Server warning received · captions may be degraded; capture continues until stream end/close"); break;
                    case "asr.final": case "translation.final": Status?.Invoke("Server caption event received · refresh authenticated snapshot"); break;
                    case "pong": break;
                }
            }
        } catch (Exception e) { if (!cancel.IsCancellationRequested) Fail(e); }
    }
    private async Task SendControlAsync(object control, CancellationToken token)
    {
        await sendGate.WaitAsync(token).ConfigureAwait(false);
        try { await socket.SendAsync(new ArraySegment<byte>(JsonSerializer.SerializeToUtf8Bytes(control)), WebSocketMessageType.Text, true, token).ConfigureAwait(false); }
        finally { sendGate.Release(); }
    }
    private async Task SendAsync()
    {
        try {
            RequireReady();
            await foreach (var pcm in queue.Reader.ReadAllAsync(cancel.Token)) {
                var count = (ulong)pcm.Length / 2;
                while (true) { bool allowed; lock (gate) allowed = checked(pts + count) <= checked(accepted + (ulong)creditSamples); if (allowed) break; await Task.Delay(20, cancel.Token); }
                await sendGate.WaitAsync(cancel.Token);
                try {
                    byte[] frame;
                    lock (gate) { frame = Cav1.Encode(epoch, seq, pts, pcm); pts = checked(pts + count); outstanding.Add(seq, pts); seq = checked(seq + 1); }
                    await socket.SendAsync(new ArraySegment<byte>(frame), WebSocketMessageType.Binary, true, cancel.Token);
                } finally { sendGate.Release(); }
            }
            // Queue completion means all frames were sent, not that the server accepted them.
            // Wait without holding sendGate so pings/reauth and the receive loop can progress.
            while (true) { bool allAccepted; lock (gate) allAccepted = accepted == pts; if (allAccepted) break; await Task.Delay(20, cancel.Token); }
            await SendControlAsync(new { type = "end" }, cancel.Token);
        } catch (Exception e) { if (!cancel.IsCancellationRequested) Fail(e); throw; }
    }
    private async Task MaintainAsync(ApiClient api, int initialLifetime)
    {
        RequireReady();
        using var linked = CancellationTokenSource.CreateLinkedTokenSource(cancel.Token, maintenanceCancel.Token);
        var token = linked.Token; var sinceRenew = System.Diagnostics.Stopwatch.StartNew();
        var renewAfter = RenewalDelay(initialLifetime);
        try {
            while (true) {
                // Wake at the TTL-derived renewal point, even when it is less than one ping interval.
                var waitSeconds = Volatile.Read(ref ending) == 0 ? Math.Min(5.0, Math.Max(0.001, renewAfter - sinceRenew.Elapsed.TotalSeconds)) : 5.0;
                await Task.Delay(TimeSpan.FromSeconds(waitSeconds), token);
                if (sinceRenew.Elapsed.TotalSeconds >= renewAfter && Volatile.Read(ref ending) == 0) {
                    try {
                        var renewal = await api.RenewTrackAsync(trackId).WaitAsync(token);
                        var issuedLifetime = ReadLifetime(renewal);
                        if (renewal.GetProperty("track_id").GetString() != trackId) throw new IOException("Renewal mismatch");
                        var ack = new TaskCompletionSource<int>(TaskCreationOptions.RunContinuationsAsynchronously);
                        lock (gate) reauthenticated = ack;
                        await SendControlAsync(new { type = "reauthenticate", token = renewal.GetProperty("stream_token").GetString() }, token);
                        var actualRemaining = await ack.Task.WaitAsync(TimeSpan.FromSeconds(Math.Min(5.0, issuedLifetime * 0.8)), token);
                        lock (gate) reauthenticated = null;
                        renewAfter = RenewalDelay(actualRemaining);
                        sinceRenew.Restart();
                    } catch (OperationCanceledException) when (token.IsCancellationRequested) { return; }
                    catch {
                        Volatile.Write(ref accepting, 0);
                        Failed?.Invoke("Renewal failed · source must stop now · existing queue may drain; no long-session claim");
                        return;
                    }
                }
                await SendControlAsync(new { type = "ping" }, token);
            }
        } catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (Exception e) { Fail(e); }
    }
    private void Fail(Exception e)
    {
        if (Interlocked.Exchange(ref failed, 1) != 0) return;
        Volatile.Write(ref profileValidated, 0);
        Volatile.Write(ref accepting, 0); ready.TrySetException(e); ended.TrySetException(e);
        queue.Writer.TryComplete(e); cancel.Cancel(); socket.Abort();
        Failed?.Invoke("Transport failed · capture stopped · drain unconfirmed · no automatic reconnect");
    }
    public async Task EndAsync()
    {
        Volatile.Write(ref accepting, 0); Interlocked.Exchange(ref ending, 1); queue.Writer.TryComplete();
        if (sendTask != null) await sendTask.WaitAsync(TimeSpan.FromSeconds(10));
        await ended.Task.WaitAsync(TimeSpan.FromSeconds(30));
    }
    public async ValueTask DisposeAsync()
    {
        Volatile.Write(ref profileValidated, 0);
        Volatile.Write(ref accepting, 0); queue.Writer.TryComplete(); maintenanceCancel.Cancel(); cancel.Cancel(); socket.Abort();
        foreach (var task in new[] { sendTask, receiveTask, maintenanceTask }) if (task != null) try { await task; } catch { }
        while (queue.Reader.TryRead(out var abandoned)) Array.Clear(abandoned);
        socket.Dispose(); sendGate.Dispose(); cancel.Dispose(); maintenanceCancel.Dispose();
    }
}
