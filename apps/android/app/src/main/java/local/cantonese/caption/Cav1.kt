package local.cantonese.caption
import java.nio.ByteBuffer
import java.nio.ByteOrder
object Cav1 {
    fun encode(epoch: UInt, sequence: ULong, pts: ULong, pcm: ByteArray): ByteArray {
        require(pcm.isNotEmpty() && pcm.size % 2 == 0 && pcm.size <= 6400)
        return ByteBuffer.allocate(40 + pcm.size).order(ByteOrder.BIG_ENDIAN)
            .put(byteArrayOf(0x43, 0x41, 0x56, 0x31, 1, 0)).putShort(40)
            .putInt(epoch.toInt()).putLong(sequence.toLong()).putLong(pts.toLong())
            .putInt(pcm.size / 2).putInt(pcm.size).putInt(0).put(pcm).array()
    }
}
