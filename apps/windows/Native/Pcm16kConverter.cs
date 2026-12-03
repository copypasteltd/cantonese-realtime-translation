using System.Buffers.Binary;
using NAudio.Wave;
namespace CantoneseCaption.Windows.Native;

// One instance per capture/track. No callback-boundary resampler reset or per-buffer rounding.
// Windowed-sinc low-pass with 16 source frames of lookahead; bounded history.
public sealed class Pcm16kConverter
{
    private const int Rate = 16000, Radius = 16, BatchBytes = 3200;
    private readonly WaveFormat format;
    private readonly bool floating;
    private readonly int bytesPerSample;
    private readonly List<double> history = new();
    private readonly byte[] batch = new byte[BatchBytes];
    private long firstFrame, inputFrames, outputFrames;
    private int batchCount;
    private bool finished;
    public Pcm16kConverter(WaveFormat source)
    {
        format = source;
        var encoding = source.Encoding;
        if (source is WaveFormatExtensible ext) {
            if (ext.SubFormat == new Guid("00000003-0000-0010-8000-00aa00389b71")) encoding = WaveFormatEncoding.IeeeFloat;
            else if (ext.SubFormat == new Guid("00000001-0000-0010-8000-00aa00389b71")) encoding = WaveFormatEncoding.Pcm;
            else throw new NotSupportedException("Unsupported WASAPI subformat; source will not be replaced");
        }
        floating = encoding == WaveFormatEncoding.IeeeFloat;
        bytesPerSample = source.BitsPerSample / 8;
        if (source.SampleRate < 8000 || source.SampleRate > 192000 || source.Channels < 1 || source.Channels > 32 ||
            (floating ? source.BitsPerSample != 32 : encoding != WaveFormatEncoding.Pcm || source.BitsPerSample is not (16 or 24 or 32)) ||
            source.BlockAlign != bytesPerSample * source.Channels)
            throw new NotSupportedException("Unsupported source mix format; source will not be replaced");
    }
    public void Push(byte[] data, int length, Action<byte[], double> emit)
    {
        if (finished) throw new InvalidOperationException("Converter already drained");
        if (length < 0 || length > data.Length || length % format.BlockAlign != 0) throw new IOException("Unaligned capture buffer");
        for (var offset = 0; offset < length; offset += format.BlockAlign) {
            double mono = 0;
            for (var c = 0; c < format.Channels; c++) {
                var s = data.AsSpan(offset + c * bytesPerSample, bytesPerSample);
                double value;
                if (floating) value = BitConverter.Int32BitsToSingle(BinaryPrimitives.ReadInt32LittleEndian(s));
                else if (bytesPerSample == 2) value = BinaryPrimitives.ReadInt16LittleEndian(s) / 32768.0;
                else if (bytesPerSample == 3) { var n = s[0] | s[1] << 8 | s[2] << 16; value = ((n << 8) >> 8) / 8388608.0; }
                else value = BinaryPrimitives.ReadInt32LittleEndian(s) / 2147483648.0;
                if (!double.IsFinite(value)) throw new IOException("Non-finite captured sample");
                mono += Math.Clamp(value, -1, 1) / format.Channels;
            }
            history.Add(mono); inputFrames++;
        }
        Produce(false, emit);
    }
    public void Finish(Action<byte[], double> emit)
    {
        if (finished) return;
        finished = true; Produce(true, emit);
        if (batchCount > 0) Emit(emit);
        history.Clear();
    }
    private void Produce(bool tail, Action<byte[], double> emit)
    {
        var cutoff = Math.Min(1.0, (double)Rate / format.SampleRate) * 0.94;
        while (outputFrames * (long)format.SampleRate < inputFrames * Rate) {
            var t = outputFrames * (double)format.SampleRate / Rate;
            var center = (long)Math.Floor(t);
            if (!tail && center + Radius >= inputFrames) break;
            double value = 0, weightSum = 0;
            for (var i = center - Radius + 1; i <= center + Radius; i++) {
                var d = t - i;
                if (Math.Abs(d) >= Radius) continue;
                var x = Math.PI * cutoff * d;
                var sinc = Math.Abs(x) < 1e-12 ? 1 : Math.Sin(x) / x;
                var weight = cutoff * sinc * (0.5 + 0.5 * Math.Cos(Math.PI * d / Radius));
                weightSum += weight;
                // Boundary zero extension is filter math, not an inserted timeline/gap.
                if (i >= 0 && i < inputFrames) value += history[checked((int)(i - firstFrame))] * weight;
            }
            var sample = (short)Math.Clamp((int)Math.Round(value / weightSum * 32768.0), short.MinValue, short.MaxValue);
            BinaryPrimitives.WriteInt16LittleEndian(batch.AsSpan(batchCount), sample);
            batchCount += 2; outputFrames++;
            if (batchCount == BatchBytes) Emit(emit);
        }
        var keepFrom = Math.Max(0, (long)Math.Floor(outputFrames * (double)format.SampleRate / Rate) - Radius);
        var remove = (int)Math.Min(history.Count, Math.Max(0, keepFrom - firstFrame));
        if (remove > 0) { history.RemoveRange(0, remove); firstFrame += remove; }
    }
    private void Emit(Action<byte[], double> emit)
    {
        var pcm = batch.AsSpan(0, batchCount).ToArray(); batchCount = 0;
        var peak = 0;
        for (var i = 0; i < pcm.Length; i += 2) peak = Math.Max(peak, Math.Abs((int)BinaryPrimitives.ReadInt16LittleEndian(pcm.AsSpan(i))));
        emit(pcm, Math.Min(1, peak / 32768.0));
    }
}
