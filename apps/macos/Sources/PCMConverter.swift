import Foundation
import AVFoundation

// One stateful converter and one framing tail PER source; no mic/system mixing.
// Called synchronously from native callback queues. No async producer Tasks or unbounded mailbox.
final class NativePCMConverter {
    private let lock = NSLock()
    private let output: AudioOutbox
    private let onFailure: (String) -> Void
    private let onMeter: (Double, UInt64) -> Void
    private var converter: AVAudioConverter?
    private var inputRate: Double?
    private var sealed = false
    private var finished = false
    private var failed = false
    private var tail = Data()
    private var outputSamples: UInt64 = 0
    private var lastMeter = Date.distantPast
    private var lastTime: Double?
    private var lastDuration: Double = 0

    init(output: AudioOutbox, onFailure: @escaping (String) -> Void, onMeter: @escaping (Double, UInt64) -> Void) {
        self.output = output; self.onFailure = onFailure; self.onMeter = onMeter
    }
    func seal() { lock.lock(); sealed = true; lock.unlock() }
    func offer(_ input: AVAudioPCMBuffer, sourceSeconds: Double? = nil) {
        lock.lock(); defer { lock.unlock() }
        guard !sealed, !finished, !failed else { return }
        do {
            let frames = Int(input.frameLength), channels = Int(input.format.channelCount), rate = input.format.sampleRate
            guard (1...8).contains(channels), rate.isFinite, (8000...192000).contains(rate), frames > 0, Double(frames) / rate <= 0.25 else { throw NativeFailure.interrupted("Native audio format/buffer is unsupported; capture stopped instead of dropping or inventing samples.") }
            if let time = sourceSeconds, time.isFinite {
                if let lastTime, abs(time - lastTime - lastDuration) > 0.05 { throw NativeFailure.interrupted("Native source timestamp discontinuity (>50ms). Capture stopped; no gap-fill audio was invented.") }
                lastTime = time; lastDuration = Double(frames) / rate
            }
            guard inputRate == nil || inputRate == rate else { throw NativeFailure.interrupted("Native input sample rate changed. Capture stopped; explicitly start a new track.") }
            guard let monoFormat = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: rate, channels: 1, interleaved: false),
                  let mono = AVAudioPCMBuffer(pcmFormat: monoFormat, frameCapacity: input.frameLength), let destination = mono.floatChannelData?[0] else { throw NativeFailure.interrupted("Could not allocate bounded audio conversion buffer.") }
            mono.frameLength = input.frameLength
            for frame in 0..<frames {
                var sum: Double = 0
                for channel in 0..<channels {
                    let pointer = input.format.isInterleaved ? 0 : channel
                    let index = input.format.isInterleaved ? frame * channels + channel : frame
                    let sample: Double
                    switch input.format.commonFormat {
                    case .pcmFormatFloat32: guard let data = input.floatChannelData else { throw NativeFailure.interrupted("Native Float32 audio unavailable.") }; sample = Double(data[pointer][index])
                    case .pcmFormatInt16: guard let data = input.int16ChannelData else { throw NativeFailure.interrupted("Native Int16 audio unavailable.") }; sample = Double(data[pointer][index]) / 32768
                    case .pcmFormatInt32: guard let data = input.int32ChannelData else { throw NativeFailure.interrupted("Native Int32 audio unavailable.") }; sample = Double(data[pointer][index]) / 2147483648
                    default: throw NativeFailure.interrupted("Unsupported native PCM type. Capture stopped.")
                    }
                    guard sample.isFinite else { throw NativeFailure.interrupted("Nonfinite native sample. Capture stopped, not replaced with fabricated audio.") }; sum += sample
                }
                destination[frame] = Float(max(-1, min(1, sum / Double(channels))))
            }
            if converter == nil {
                guard let target = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 16000, channels: 1, interleaved: false),
                      let candidate = AVAudioConverter(from: monoFormat, to: target) else { throw NativeFailure.interrupted("Native resampler unavailable.") }
                candidate.primeMethod = .normal; converter = candidate; inputRate = rate
            }
            try convert(input: mono, final: false)
        } catch { failed = true; sealed = true; onFailure(error.localizedDescription) }
    }
    func finish() throws {
        lock.lock(); defer { lock.unlock() }
        guard !finished else { return }; sealed = true; finished = true
        guard !failed else { throw NativeFailure.interrupted("Conversion failed; some source samples/tail are unconfirmed.") }
        do {
            if converter != nil { try convert(input: nil, final: true) } // End-of-stream drains resampler history.
            if !tail.isEmpty { try output.append(tail); tail.removeAll(keepingCapacity: false) }
        } catch { failed = true; throw error }
    }
    private func convert(input: AVAudioPCMBuffer?, final: Bool) throws {
        guard let converter else { return }
        var supplied = false
        // One native buffer <=250ms. Bounded loops fail closed if converter stops making progress.
        for _ in 0..<64 {
            guard let converted = AVAudioPCMBuffer(pcmFormat: converter.outputFormat, frameCapacity: 4096) else { throw NativeFailure.interrupted("Audio output allocation failed.") }
            var error: NSError?
            let state = converter.convert(to: converted, error: &error) { _, status in
                if let input, !supplied { supplied = true; status.pointee = .haveData; return input }
                status.pointee = final ? .endOfStream : .noDataNow; return nil
            }
            guard error == nil, state != .error else { throw NativeFailure.interrupted("Native resampling failed; no audio continuity claim.") }
            try accept(converted)
            if state == .endOfStream || (!final && state == .inputRanDry) { return }
            if !final, converted.frameLength == 0 { return }
        }
        throw NativeFailure.interrupted("Native resampler exceeded its bounded drain. Tail is unconfirmed.")
    }
    private func accept(_ buffer: AVAudioPCMBuffer) throws {
        guard let samples = buffer.floatChannelData?[0] else { throw NativeFailure.interrupted("Converted PCM missing.") }
        var peak: Double = 0
        for index in 0..<Int(buffer.frameLength) {
            let value = Double(samples[index])
            guard value.isFinite else { throw NativeFailure.interrupted("Resampler produced nonfinite audio.") }
            let clipped = max(-1, min(1, value)); peak = max(peak, abs(clipped))
            let integer = Int16(clamping: Int((clipped < 0 ? clipped * 32768 : clipped * 32767).rounded()))
            let bits = UInt16(bitPattern: integer)
            tail.append(UInt8(truncatingIfNeeded: bits)); tail.append(UInt8(truncatingIfNeeded: bits >> 8))
            outputSamples += 1
            if tail.count == Cav1.frameSamples * 2 { try output.append(tail); tail.removeAll(keepingCapacity: true) }
        }
        if Date().timeIntervalSince(lastMeter) >= 0.25 { lastMeter = Date(); onMeter(peak, outputSamples) }
    }
}
