using System.Buffers.Binary;
namespace CantoneseCaption.Windows.Native;
public static class Cav1
{
    public static byte[] Encode(uint epoch, ulong sequence, ulong ptsSamples, ReadOnlySpan<byte> pcm)
    {
        if (pcm.Length == 0 || pcm.Length % 2 != 0 || pcm.Length > 6400) throw new ArgumentException("PCM must be 1..3200 samples");
        var frame = new byte[40 + pcm.Length];
        "CAV1"u8.CopyTo(frame); frame[4] = 1; frame[5] = 0;
        BinaryPrimitives.WriteUInt16BigEndian(frame.AsSpan(6), 40);
        BinaryPrimitives.WriteUInt32BigEndian(frame.AsSpan(8), epoch);
        BinaryPrimitives.WriteUInt64BigEndian(frame.AsSpan(12), sequence);
        BinaryPrimitives.WriteUInt64BigEndian(frame.AsSpan(20), ptsSamples);
        BinaryPrimitives.WriteUInt32BigEndian(frame.AsSpan(28), (uint)pcm.Length / 2);
        BinaryPrimitives.WriteUInt32BigEndian(frame.AsSpan(32), (uint)pcm.Length);
        BinaryPrimitives.WriteUInt32BigEndian(frame.AsSpan(36), 0);
        pcm.CopyTo(frame.AsSpan(40)); return frame;
    }
}
