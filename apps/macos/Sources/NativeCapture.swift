import Foundation
import Combine
import AudioToolbox
import AVFoundation
import ScreenCaptureKit
import CoreMedia
import CoreGraphics

struct PreparedNativeCapture {
    let sources: Set<NativeSource>
    let filter: SCContentFilter?
    let useSCKMicrophone: Bool
}

// Native callbacks stay off the UI actor. Each output has its own converter/outbox.
private final class NativeStreamRouter: NSObject, SCStreamOutput, SCStreamDelegate {
    private let lock = NSLock()
    private var pipelines: [NativeSource: NativePCMConverter] = [:]
    var onFailure: ((String) -> Void)?
    func install(_ value: [NativeSource: NativePCMConverter]) { lock.lock(); pipelines = value; lock.unlock() }
    func clear() { install([:]) }
    private func pipeline(_ source: NativeSource) -> NativePCMConverter? { lock.lock(); defer { lock.unlock() }; return pipelines[source] }
    func stream(_ stream: SCStream, didStopWithError error: Error) {
        onFailure?("ScreenCaptureKit source was interrupted. Capture stopped; source/permission state must be checked separately.")
    }
    func stream(_ stream: SCStream, didOutputSampleBuffer sampleBuffer: CMSampleBuffer, of type: SCStreamOutputType) {
        let source: NativeSource
        if type == .audio { source = .system }
        else if #available(macOS 15.0, *), type == .microphone { source = .mic }
        else { return } // No screen output is registered, stored, or sent.
        guard let target = pipeline(source) else { return }
        do {
            guard CMSampleBufferIsValid(sampleBuffer), CMSampleBufferDataIsReady(sampleBuffer),
                  let description = CMSampleBufferGetFormatDescription(sampleBuffer),
                  let asbd = CMAudioFormatDescriptionGetStreamBasicDescription(description),
                  asbd.pointee.mFormatID == kAudioFormatLinearPCM,
                  let format = AVAudioFormat(streamDescription: asbd) else { throw NativeFailure.interrupted("ScreenCaptureKit delivered invalid/non-PCM audio. Sources stopped.") }
            let count = CMSampleBufferGetNumSamples(sampleBuffer)
            guard count > 0, count <= 48000, (1...8).contains(Int(format.channelCount)),
                  format.sampleRate > 0, Double(count) / format.sampleRate <= 0.25,
                  let pcm = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(count)) else { throw NativeFailure.interrupted("ScreenCaptureKit audio exceeds bounded native buffer/format limits. Sources stopped.") }
            pcm.frameLength = AVAudioFrameCount(count)
            let maximumBuffers = Int(format.channelCount)
            let size = MemoryLayout<AudioBufferList>.size + (maximumBuffers - 1) * MemoryLayout<AudioBuffer>.size
            let memory = UnsafeMutableRawPointer.allocate(byteCount: size, alignment: MemoryLayout<AudioBufferList>.alignment)
            defer { memory.deallocate() }
            let list = memory.bindMemory(to: AudioBufferList.self, capacity: 1)
            var retained: CMBlockBuffer?
            let result = CMSampleBufferGetAudioBufferListWithRetainedBlockBuffer(sampleBuffer, bufferListSizeNeededOut: nil, bufferListOut: list, bufferListSize: size, blockBufferAllocator: kCFAllocatorDefault, blockBufferMemoryAllocator: kCFAllocatorDefault, flags: UInt32(kCMSampleBufferFlag_AudioBufferList_Assure16ByteAlignment), blockBufferOut: &retained)
            guard result == noErr else { throw NativeFailure.interrupted("ScreenCaptureKit audio-buffer extraction failed. Sources stopped.") }
            let original = UnsafeMutableAudioBufferListPointer(list)
            let destination = UnsafeMutableAudioBufferListPointer(pcm.mutableAudioBufferList)
            guard original.count == destination.count else { throw NativeFailure.interrupted("ScreenCaptureKit channel layout changed. Sources stopped.") }
            for index in 0..<original.count {
                guard original[index].mDataByteSize == destination[index].mDataByteSize,
                      let from = original[index].mData, let to = destination[index].mData else { throw NativeFailure.interrupted("ScreenCaptureKit PCM size mismatch. Sources stopped.") }
                to.copyMemory(from: from, byteCount: Int(original[index].mDataByteSize))
            }
            let time = CMTimeGetSeconds(CMSampleBufferGetPresentationTimeStamp(sampleBuffer))
            target.offer(pcm, sourceSeconds: time.isFinite ? time : nil)
        } catch { onFailure?(error.localizedDescription) }
    }
}

@MainActor final class NativeCapture: ObservableObject {
    @Published private(set) var microphonePermission = "not requested"
    @Published private(set) var systemPermission = "not requested"
    @Published private(set) var sourceStates: [NativeSource: String] = [.mic: "stopped", .system: "stopped"]
    @Published private(set) var peaks: [NativeSource: Double] = [:]
    @Published private(set) var sampleCounts: [NativeSource: UInt64] = [:]
    private var engine: AVAudioEngine? // Constructed ONLY by Start, never app init/view rendering.
    private var stream: SCStream?
    private var router: NativeStreamRouter?
    private var tapInstalled = false
    private var pipelines: [NativeSource: NativePCMConverter] = [:]
    private let systemQueue = DispatchQueue(label: "native.capture.system", qos: .userInitiated)
    private let microphoneQueue = DispatchQueue(label: "native.capture.microphone", qos: .userInitiated)
    private var releaseTask: Task<Void, Never>?
    @Published private(set) var releasePending = false
    private var generation = UUID()
    var onFailure: ((String) -> Void)?

    // Authorization is not capture state. Called only in the explicit Start action.
    func prepare(sources: Set<NativeSource>, preferSCKMicrophone: Bool) async throws -> PreparedNativeCapture {
        let ticket = generation
        if sources.contains(.mic) {
            let granted: Bool
            switch AVCaptureDevice.authorizationStatus(for: .audio) {
            case .authorized: granted = true
            case .notDetermined: microphonePermission = "requesting microphone permission"; granted = await AVCaptureDevice.requestAccess(for: .audio)
            case .denied, .restricted: granted = false
            @unknown default: granted = false
            }
            guard ticket == generation else { throw CancellationError() }
            microphonePermission = granted ? "authorized" : "denied/restricted · use System Settings manually"
            guard granted else { throw NativeFailure.interrupted("Microphone permission denied; no source started.") }
        }
        var sckMicrophone = false
        if #available(macOS 15.0, *) { sckMicrophone = sources.contains(.mic) && preferSCKMicrophone }
        var filter: SCContentFilter?
        if sources.contains(.system) || sckMicrophone {
            systemPermission = CGPreflightScreenCaptureAccess() ? "screen recording preflight authorized" : "screen recording permission required/requesting"
            do {
                let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
                guard ticket == generation else { throw CancellationError() }
                guard let display = content.displays.first else { throw NativeFailure.interrupted("No shareable display for system audio. No source started.") }
                filter = SCContentFilter(display: display, excludingApplications: [], exceptingWindows: [])
                systemPermission = "shareable content authorized (stream not started)"
            } catch {
                systemPermission = "screen recording denied/unavailable · not a stream status"
                throw NativeFailure.interrupted("System audio requires macOS Screen Recording authorization and a shareable display. No source started.")
            }
        }
        return PreparedNativeCapture(sources: sources, filter: filter, useSCKMicrophone: sckMicrophone)
    }
    func start(prepared: PreparedNativeCapture, outputs: [NativeSource: AudioOutbox]) async throws {
        guard engine == nil, stream == nil, pipelines.isEmpty, !releasePending else { throw NativeFailure.interrupted("Capture is already active or stopping.") }
        let ticket = generation
        for source in prepared.sources {
            guard let outbox = outputs[source] else { throw NativeFailure.protocolViolation("missing independent source track") }
            pipelines[source] = NativePCMConverter(output: outbox, onFailure: { [weak self] message in
                DispatchQueue.main.async { [weak self] in guard let self, self.generation == ticket else { return }; self.stopImmediately(); self.onFailure?(source.title + ": " + message) }
            }, onMeter: { [weak self] peak, samples in
                DispatchQueue.main.async { [weak self] in guard let self, self.generation == ticket else { return }; self.peaks[source] = peak; self.sampleCounts[source] = samples }
            })
            sampleCounts[source] = 0; peaks[source] = 0; sourceStates[source] = "starting native source"
        }
        do {
            if let filter = prepared.filter {
                let routing = NativeStreamRouter(); routing.install(pipelines)
                routing.onFailure = { [weak self] message in DispatchQueue.main.async { [weak self] in guard let self, self.generation == ticket else { return }; self.stopImmediately(); self.onFailure?(message) } }
                let configuration = SCStreamConfiguration()
                configuration.capturesAudio = prepared.sources.contains(.system)
                configuration.excludesCurrentProcessAudio = false // Do not disable/mute default system sound.
                configuration.sampleRate = 48000; configuration.channelCount = 2
                configuration.width = 2; configuration.height = 2
                configuration.minimumFrameInterval = CMTime(value: 1, timescale: 1)
                if #available(macOS 15.0, *) { configuration.captureMicrophone = prepared.useSCKMicrophone }
                let candidate = SCStream(filter: filter, configuration: configuration, delegate: routing)
                if prepared.sources.contains(.system) { try candidate.addStreamOutput(routing, type: .audio, sampleHandlerQueue: systemQueue) }
                if #available(macOS 15.0, *), prepared.useSCKMicrophone { try candidate.addStreamOutput(routing, type: .microphone, sampleHandlerQueue: microphoneQueue) }
                stream = candidate; router = routing
                try await candidate.startCapture()
                guard ticket == generation else { try? await candidate.stopCapture(); throw CancellationError() }
                if prepared.sources.contains(.system) { sourceStates[.system] = "capturing · SCK13+ system output" }
                if prepared.useSCKMicrophone { sourceStates[.mic] = "capturing · separate SCK15+ microphone output" }
            }
            if prepared.sources.contains(.mic), !prepared.useSCKMicrophone {
                // Independent AVAudioEngine on macOS13/14; also available as explicit 15+ choice.
                let candidate = AVAudioEngine(); engine = candidate
                let input = candidate.inputNode
                let format = input.outputFormat(forBus: 0)
                guard format.sampleRate > 0, format.channelCount > 0, let pipeline = pipelines[.mic] else { throw NativeFailure.interrupted("No usable microphone input.") }
                input.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, time in
                    let seconds = time.isSampleTimeValid && time.sampleRate > 0 ? Double(time.sampleTime) / time.sampleRate : nil
                    pipeline.offer(buffer, sourceSeconds: seconds)
                }
                tapInstalled = true; candidate.prepare(); try candidate.start()
                sourceStates[.mic] = "capturing · independent AVAudioEngine microphone"
            }
        } catch { stopImmediately(); throw error }
    }
    func stopImmediately() {
        generation = UUID()
        pipelines.values.forEach { $0.seal() } // Reject late/in-flight callbacks BEFORE any asynchronous drain.
        if let engine { engine.stop(); if tapInstalled { engine.inputNode.removeTap(onBus: 0) } }
        engine = nil; tapInstalled = false
        let old = stream; stream = nil
        let oldRouter = router; router = nil
        for source in pipelines.keys { sourceStates[source] = "source stop requested · audio gate sealed"; peaks[source] = 0 }
        if let old {
            releasePending = true
            releaseTask = Task { [weak self] in
                do { try await old.stopCapture(); self?.releasePending = false }
                catch { self?.onFailure?("SCK stop returned an error; audio gates are closed, but native device release is unverified. Restart the app before another capture.") }
                oldRouter?.clear()
            }
        }
    }
    func flushTail() async throws {
        // Gates were sealed synchronously; late native callbacks cannot reach the converters.
        // Do not let a stalled OS stop call indefinitely block bounded network tail/end drain.
        var firstError: Error?
        for (source, pipeline) in pipelines {
            do { try pipeline.finish(); sourceStates[source] = "source stopped · resampler/tail flushed" }
            catch { firstError = firstError ?? error; sourceStates[source] = "source stopped · tail unconfirmed" }
        }
        pipelines.removeAll()
        if let firstError { throw firstError }
    }
}
