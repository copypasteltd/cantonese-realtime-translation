using System.Runtime.InteropServices;
namespace CantoneseCaption.Windows.Native;

// No callbacks into the CLR from winmm: poll owned headers on the UI thread.
// PCM is only exposed to a caller that explicitly chooses to subscribe.
public sealed class WinMmMicrophone : IDisposable
{
    private IntPtr handle;
    private readonly List<(IntPtr header, IntPtr data)> buffers = new();
    public bool IsRunning => handle != IntPtr.Zero;
    public event Action<byte[], double>? Samples;
    [StructLayout(LayoutKind.Sequential, Pack = 2)]
    private struct WaveFormat { public ushort tag, channels; public uint rate, bytesPerSec; public ushort align, bits, extra; }
    [StructLayout(LayoutKind.Sequential)]
    private struct WaveHeader { public IntPtr data; public uint length, recorded; public UIntPtr user; public uint flags, loops; public IntPtr next; public UIntPtr reserved; }
    [DllImport("winmm.dll")] private static extern uint waveInOpen(out IntPtr h, uint device, ref WaveFormat f, IntPtr callback, IntPtr instance, uint flags);
    [DllImport("winmm.dll")] private static extern uint waveInPrepareHeader(IntPtr h, IntPtr header, uint size);
    [DllImport("winmm.dll")] private static extern uint waveInUnprepareHeader(IntPtr h, IntPtr header, uint size);
    [DllImport("winmm.dll")] private static extern uint waveInAddBuffer(IntPtr h, IntPtr header, uint size);
    [DllImport("winmm.dll")] private static extern uint waveInStart(IntPtr h);
    [DllImport("winmm.dll")] private static extern uint waveInStop(IntPtr h);
    [DllImport("winmm.dll")] private static extern uint waveInReset(IntPtr h);
    [DllImport("winmm.dll")] private static extern uint waveInClose(IntPtr h);
    private static uint HeaderSize => (uint)Marshal.SizeOf<WaveHeader>();
    private static void Check(uint code) { if (code != 0) throw new InvalidOperationException($"Microphone API error {code}. Check desktop microphone privacy permission and device availability."); }
    public void Start()
    {
        if (IsRunning) throw new InvalidOperationException("Already recording");
        var format = new WaveFormat { tag = 1, channels = 1, rate = 16000, bytesPerSec = 32000, align = 2, bits = 16 };
        Check(waveInOpen(out handle, 0xffffffff, ref format, IntPtr.Zero, IntPtr.Zero, 0));
        try {
            for (var i = 0; i < 6; i++) {
                var data = Marshal.AllocHGlobal(3200); // exactly 100 ms, real PCM16LE/mono/16k
                var header = Marshal.AllocHGlobal((int)HeaderSize);
                Marshal.StructureToPtr(new WaveHeader { data = data, length = 3200 }, header, false);
                var prepared = waveInPrepareHeader(handle, header, HeaderSize);
                if (prepared != 0) { Marshal.FreeHGlobal(data); Marshal.FreeHGlobal(header); Check(prepared); }
                buffers.Add((header, data));
                Check(waveInAddBuffer(handle, header, HeaderSize));
            }
            Check(waveInStart(handle));
        } catch { Stop(); throw; }
    }
    public void Poll()
    {
        if (!IsRunning) return;
        foreach (var buffer in buffers) {
            var h = Marshal.PtrToStructure<WaveHeader>(buffer.header);
            if ((h.flags & 1) == 0) continue; // WHDR_DONE
            var count = checked((int)h.recorded);
            if (count > 0) {
                if (count > 3200 || count % 2 != 0) throw new InvalidOperationException("Unexpected PCM buffer");
                var pcm = new byte[count]; Marshal.Copy(buffer.data, pcm, 0, count);
                var peak = 0;
                for (var i = 0; i < count; i += 2) peak = Math.Max(peak, Math.Abs((int)(short)(pcm[i] | pcm[i+1] << 8)));
                Samples?.Invoke(pcm, Math.Min(1, peak / 32768.0));
                if (!IsRunning) return; // A subscriber may stop immediately; never requeue freed headers.
            }
            h.recorded = 0; Marshal.StructureToPtr(h, buffer.header, false);
            Check(waveInAddBuffer(handle, buffer.header, HeaderSize));
        }
    }
    public void Stop()
    {
        if (!IsRunning) return;
        // Reset returns all queued buffers synchronously; free only after unprepare succeeds.
        waveInStop(handle);
        Check(waveInReset(handle));
        foreach (var b in buffers) Check(waveInUnprepareHeader(handle, b.header, HeaderSize));
        Check(waveInClose(handle)); handle = IntPtr.Zero;
        foreach (var b in buffers) { Marshal.FreeHGlobal(b.header); Marshal.FreeHGlobal(b.data); }
        buffers.Clear();
    }
    public void Dispose() => Stop();
}
