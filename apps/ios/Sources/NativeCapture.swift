import Foundation
import Combine
import AVFoundation

/// Conversion runs synchronously on the audio tap (no network/Task-per-buffer or raw PCM backlog).
/// The lock serializes converter state with the final flush after engine/tap release.
private final class PCM16Converter: @unchecked Sendable {
    private let lock = NSLock()
    private let converter: AVAudioConverter
    private let target: AVAudioFormat
    private let ingress: PCMIngress?
    private let onFailure: @Sendable () -> Void
    private var accepting = true
    private var carry = Data()
    private var samples: UInt64 = 0
    private var peak: Double = 0
    init(input: AVAudioFormat, ingress: PCMIngress?, onFailure: @escaping @Sendable () -> Void) throws {
        guard let target = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16000, channels: 1, interleaved: false),
              let converter = AVAudioConverter(from: input, to: target) else { throw NativeCapture.CaptureError.conversionUnavailable }
        self.target = target; self.converter = converter; self.ingress = ingress; self.onFailure = onFailure
        converter.primeMethod = .none; converter.downmix = true
    }
    func process(_ input: AVAudioPCMBuffer) {
        lock.lock()
        guard accepting else { lock.unlock(); return }
        var failed = false
        do {
            let size = Int(ceil(Double(input.frameLength) * 16000 / input.format.sampleRate)) + 64
            guard size > 0, size <= 16384, let output = AVAudioPCMBuffer(pcmFormat: target, frameCapacity: AVAudioFrameCount(size)) else { throw NativeCapture.CaptureError.conversionUnavailable }
            var supplied = false; var error: NSError?
            let status = converter.convert(to: output, error: &error) { _, state in
                if supplied { state.pointee = .noDataNow; return nil }
                supplied = true; state.pointee = .haveData; return input
            }
            guard status != .error, error == nil else { throw NativeCapture.CaptureError.conversionUnavailable }
            try append(output)
        } catch { accepting = false; failed = true }
        lock.unlock()
        if failed { onFailure() }
    }
    private func append(_ output: AVAudioPCMBuffer) throws {
        guard output.frameLength > 0 else { return }
        guard let pcm = output.int16ChannelData?[0] else { throw NativeCapture.CaptureError.conversionUnavailable }
        var blockPeak = 0
        for i in 0..<Int(output.frameLength) {
            let value = Int(pcm[i]); blockPeak = max(blockPeak, abs(value))
            // Explicit LE payload even though CAV1 header uses network byte order.
            carry.append(UInt8(truncatingIfNeeded: value)); carry.append(UInt8(truncatingIfNeeded: value >> 8))
            if carry.count == 3200 { try emit() }
        }
        samples += UInt64(output.frameLength); peak = Double(blockPeak) / 32768
    }
    private func emit() throws {
        if carry.isEmpty { return }; let chunk = carry; carry.removeAll(keepingCapacity: true)
        if let ingress, !ingress.offer(chunk) { throw NativeCapture.CaptureError.queueLimit }
        // nil ingress is deliberately local-only diagnostic; PCM is discarded here.
    }
    func finish(flush: Bool) -> Bool {
        lock.lock(); defer { lock.unlock() }; accepting = false; peak = 0
        guard flush else { carry.removeAll(); return true }
        do {
            // Drain the sample-rate converter's delayed samples; microphone has already been released.
            for _ in 0..<16 {
                guard let output = AVAudioPCMBuffer(pcmFormat: target, frameCapacity: 3200) else { throw NativeCapture.CaptureError.conversionUnavailable }
                var error: NSError?
                let status = converter.convert(to: output, error: &error) { _, state in state.pointee = .endOfStream; return nil }
                guard status != .error, error == nil else { throw NativeCapture.CaptureError.conversionUnavailable }
                try append(output)
                if status == .endOfStream || output.frameLength == 0 { try emit(); return true }
            }
            throw NativeCapture.CaptureError.conversionUnavailable
        } catch { carry.removeAll(); return false }
    }
    func progress() -> (Double, UInt64) { lock.lock(); defer { lock.unlock() }; return (peak, samples) }
}

@MainActor final class NativeCapture: ObservableObject {
    enum CaptureError: Error { case permissionDenied, noDevice, conversionUnavailable, queueLimit }
    @Published private(set) var peak: Double = 0
    @Published private(set) var sampleCount: UInt64 = 0
    private let engine = AVAudioEngine()
    private var converter: PCM16Converter?
    private var tapped = false
    private var observers: [NSObjectProtocol] = []
    var onInterruption: (() -> Void)?
    init() {
        for name in [AVAudioSession.interruptionNotification] {
            observers.append(NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                Task { @MainActor in self?.onInterruption?() }
            })
        }
    }
    func permission() async -> Bool {
        await withCheckedContinuation { c in AVAudioSession.sharedInstance().requestRecordPermission { c.resume(returning: $0) } }
    }
    func start(ingress: PCMIngress?, onFailure: @escaping @Sendable () -> Void) throws {
        guard !tapped else { return }
        guard AVAudioSession.sharedInstance().recordPermission == .granted else { throw CaptureError.permissionDenied }
        do {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.record, mode: .measurement, options: [])
            try session.setPreferredSampleRate(16000); try session.setActive(true)
            let node = engine.inputNode; let format = node.outputFormat(forBus: 0)
            guard format.sampleRate > 0, format.channelCount > 0 else { throw CaptureError.noDevice }
            let context = try PCM16Converter(input: format, ingress: ingress, onFailure: onFailure); converter = context
            peak = 0; sampleCount = 0
            node.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in context.process(buffer) }
            tapped = true; engine.prepare(); try engine.start()
        } catch { _ = stop(flush: false); throw error }
    }
    func updateMeter() { if let value = converter?.progress() { peak = min(1, value.0); sampleCount = value.1 } }
    /// Never await a server while mic/session is active. Flush goes to bounded ingress only AFTER release.
    @discardableResult func stop(flush: Bool = true) -> Bool {
        engine.stop()
        if tapped { engine.inputNode.removeTap(onBus: 0); tapped = false }
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        let old = converter; converter = nil
        let result = old?.finish(flush: flush) ?? true
        if let value = old?.progress() { sampleCount = value.1 }; peak = 0
        return result
    }
    deinit { observers.forEach { NotificationCenter.default.removeObserver($0) } }
}
