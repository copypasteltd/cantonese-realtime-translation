import Foundation

// CAV1 header: 40 bytes BIG endian; signed PCM16 payload LITTLE endian/mono/16k.
enum Cav1 {
    static let sampleRate = 16000
    static let frameSamples = 320 // 20ms; the final tail may contain 1...319 samples.
    static let queueSamples = sampleRate * 12
    static func encode(epoch: UInt32, sequence: UInt64, pts: UInt64, pcm: Data) throws -> Data {
        guard !pcm.isEmpty, pcm.count % 2 == 0, pcm.count <= 6400 else { throw NativeFailure.protocolViolation("PCM must contain 1...3200 samples") }
        var result = Data([0x43, 0x41, 0x56, 0x31, 1, 0, 0, 40])
        func append<T: FixedWidthInteger>(_ x: T) { var value = x.bigEndian; withUnsafeBytes(of: &value) { result.append(contentsOf: $0) } }
        append(epoch); append(sequence); append(pts); append(UInt32(pcm.count / 2)); append(UInt32(pcm.count)); append(UInt32(0)); result.append(pcm); return result
    }
}

struct QueuedAudio {
    let seq: UInt64
    let pts: UInt64
    let samples: Int
    let packet: Data
    var sentAt: Date?
    var endPTS: UInt64 { pts + UInt64(samples) }
}

// Pure ledger, serialized by AudioOutbox's lock; pending PLUS unacked is limited to 12s.
struct Cav1Ledger {
    let epoch: UInt32
    private(set) var nextSeq: UInt64 = 0
    private(set) var nextPTS: UInt64 = 0
    private(set) var highestAck: UInt64?
    private(set) var ackPTS: UInt64 = 0
    private(set) var pending: [QueuedAudio] = []
    private(set) var inFlight: [QueuedAudio] = []
    private(set) var bufferedSamples = 0
    private var availableSamples = 0
    private var creditWatermark: UInt64?
    private var ready = false
    init(epoch: UInt32) { self.epoch = epoch }
    mutating func markReady(creditMS: Int) throws {
        guard !ready, (0...2000).contains(creditMS) else { throw NativeFailure.protocolViolation("duplicate ready or invalid credit") }
        availableSamples = creditMS * 16; ready = true
    }
    mutating func append(_ pcm: Data) throws {
        guard ready, !pcm.isEmpty, pcm.count % 2 == 0, pcm.count <= Cav1.frameSamples * 2 else { throw NativeFailure.protocolViolation("expected 20ms PCM16 frames or one short tail") }
        let count = pcm.count / 2
        guard bufferedSamples + count <= Cav1.queueSamples else { throw NativeFailure.interrupted("Audio backlog exceeded 12s; source stopped. Unconfirmed audio may be missing; no replay or silence was fabricated.") }
        guard nextSeq < UInt64.max, nextPTS <= UInt64.max - UInt64(count) else { throw NativeFailure.protocolViolation("sequence exhausted") }
        pending.append(QueuedAudio(seq: nextSeq, pts: nextPTS, samples: count, packet: try Cav1.encode(epoch: epoch, sequence: nextSeq, pts: nextPTS, pcm: pcm)))
        nextSeq += 1; nextPTS += UInt64(count); bufferedSamples += count
    }
    mutating func takeNext(now: Date) -> QueuedAudio? {
        guard let frame = pending.first, frame.samples <= availableSamples,
              inFlight.reduce(0, { $0 + $1.samples }) + frame.samples <= 32000 else { return nil }
        var sent = pending.removeFirst(); sent.sentAt = now
        inFlight.append(sent); availableSamples -= sent.samples; return sent
    }
    mutating func acknowledge(sequence: UInt64, pts: UInt64, epoch: UInt32, creditMS: Int) throws {
        guard self.epoch == epoch, let last = inFlight.last?.seq ?? highestAck, sequence <= last,
              highestAck == nil || sequence >= highestAck! else { throw NativeFailure.protocolViolation("ACK sequence or epoch") }
        let expected = sequence == highestAck ? ackPTS : inFlight.first(where: { $0.seq == sequence })?.endPTS
        guard expected == pts else { throw NativeFailure.protocolViolation("ACK PTS does not match sent audio") }
        highestAck = sequence; ackPTS = pts
        let retired = inFlight.filter { $0.seq <= sequence }; bufferedSamples -= retired.reduce(0, { $0 + $1.samples })
        inFlight.removeAll { $0.seq <= sequence }
        try updateCredit(creditMS, watermark: sequence, pts: pts)
    }
    mutating func updateCredit(_ creditMS: Int, watermark: UInt64?, pts: UInt64) throws {
        guard (0...2000).contains(creditMS) else { throw NativeFailure.protocolViolation("credit range") }
        if let acknowledged = highestAck, watermark == nil || watermark! < acknowledged { return }
        if let prior = creditWatermark, watermark == nil || watermark! < prior { return }
        if let watermark {
            guard let last = inFlight.last?.seq ?? highestAck, watermark <= last else { throw NativeFailure.protocolViolation("credit watermark beyond sent audio") }
            let expected = watermark == highestAck ? ackPTS : inFlight.first(where: { $0.seq == watermark })?.endPTS
            guard expected == pts else { throw NativeFailure.protocolViolation("credit PTS") }
        } else { guard highestAck == nil, pts == 0 else { throw NativeFailure.protocolViolation("initial credit watermark") } }
        if let prior = creditWatermark, watermark == nil || watermark! < prior { return } // Ignore older credit snapshots.
        creditWatermark = watermark
        let unseen = inFlight.filter { watermark == nil || $0.seq > watermark! }.reduce(0, { $0 + $1.samples })
        availableSamples = max(0, creditMS * 16 - unseen) // Credits are snapshots, never additive.
    }
    var isDrained: Bool { pending.isEmpty && inFlight.isEmpty }
    var oldestSent: Date? { inFlight.first?.sentAt }
}

final class AudioOutbox {
    private let lock = NSLock()
    private var ledger: Cav1Ledger
    private var closed = false
    init(epoch: UInt32) { ledger = Cav1Ledger(epoch: epoch) }
    func withLedger<T>(_ body: (inout Cav1Ledger) throws -> T) rethrows -> T {
        lock.lock(); defer { lock.unlock() }; return try body(&ledger)
    }
    func append(_ pcm: Data) throws {
        lock.lock(); defer { lock.unlock() }
        guard !closed else { throw NativeFailure.interrupted("Audio stream is closed; new samples rejected.") }; try ledger.append(pcm)
    }
    func close() { lock.lock(); closed = true; lock.unlock() }
}
