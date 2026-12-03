import Foundation
// CAV1 adapter; wire header is network order, payload PCM16LE/mono/16k.
// Source implementation; native build and device upload validation remain unperformed.
enum Cav1 {
    static func encode(epoch: UInt32, sequence: UInt64, pts: UInt64, pcm: Data) throws -> Data {
        guard !pcm.isEmpty, pcm.count % 2 == 0, pcm.count <= 6400 else { throw CodecError.invalidPCM }
        var result = Data([0x43, 0x41, 0x56, 0x31, 1, 0, 0, 40])
        func append<T: FixedWidthInteger>(_ x: T) { var value = x.bigEndian; withUnsafeBytes(of: &value) { result.append(contentsOf: $0) } }
        append(epoch); append(sequence); append(pts); append(UInt32(pcm.count / 2)); append(UInt32(pcm.count)); append(UInt32(0)); result.append(pcm); return result
    }
    enum CodecError: Error { case invalidPCM }
}
