import Foundation

struct StreamEvent: Decodable {
    let type: String
    let track_id: String?
    let session_id: String?
    let epoch: UInt32?
    let lease_generation: UInt64?
    let sample_rate: Int?
    let credit_ms: Double?
    let max_batch_ms: Int?
    let highest_contiguous_seq: String?
    let accepted_pts_end: String?
    let expires_in: Int?
}

/// Every sequence, credit, watermark, pending frame and send is owned by this track actor.
actor NativeTrack {
    enum StreamFailure: Error { case stopped, invalidEvent, interrupted }
    private struct Frame { let seq: UInt64; let start: UInt64; let end: UInt64; let pcm: Data; var samples: Int { pcm.count / 2 } }
    private let api: NativeAPI
    private let lease: TrackLease
    private var authToken: String?
    let ingress: PCMIngress
    private let onStatus: @Sendable (String) async -> Void
    private let onFailure: @Sendable () async -> Void
    private let onEnded: @Sendable () async -> Void
    private let redirects = NoRedirect()
    private var session: URLSession?
    private var socket: URLSessionWebSocketTask?
    private var receiveTask: Task<Void, Never>?
    private var heartbeat: Task<Void, Never>?
    private var renewal: Task<Void, Never>?
    private var readyDeadline: Task<Void, Never>?
    private var endDeadline: Task<Void, Never>?
    private var reauthDeadline: Task<Void, Never>?
    private var connectWaiter: CheckedContinuation<Void, Error>?
    private var ready = false
    private var ending = false
    private var endSent = false
    private var terminal = false
    private var pumping = false
    private var renewalPending = false
    private var sequence: UInt64 = 0
    private var pts: UInt64 = 0
    private var highestAck: UInt64?
    private var acceptedEnd: UInt64 = 0
    private var pending: [Frame] = []
    private var flight: [UInt64: Frame] = [:]
    private var creditSamples = 0
    private var maxBatchSamples = 1600

    init(api: NativeAPI, lease: TrackLease, ingress: PCMIngress,
         onStatus: @escaping @Sendable (String) async -> Void,
         onFailure: @escaping @Sendable () async -> Void, onEnded: @escaping @Sendable () async -> Void) {
        self.api = api; var publicLease = lease; publicLease.token = ""; self.lease = publicLease
        self.authToken = lease.token; self.ingress = ingress
        self.onStatus = onStatus; self.onFailure = onFailure; self.onEnded = onEnded
    }
    func connect() async throws {
        guard socket == nil, !terminal else { throw StreamFailure.stopped }
        ingress.bind { [weak self] data in await self?.enqueue(data) }
        let session = ephemeralTransport(delegate: redirects); self.session = session
        let task = session.webSocketTask(with: lease.url); task.maximumMessageSize = 1_048_576; self.socket = task
        task.resume()
        try await withCheckedThrowingContinuation { (waiter: CheckedContinuation<Void, Error>) in
            connectWaiter = waiter
            readyDeadline = Task { try? await Task.sleep(nanoseconds: 10_000_000_000); if !Task.isCancelled { await self.fail("READY_TIMEOUT") } }
            receiveTask = Task { await self.authenticateAndReceive() }
        }
    }
    private func authenticateAndReceive() async {
        do {
            guard let token = authToken else { throw StreamFailure.stopped }; authToken = nil
            try await sendJSON(["type": "authenticate", "token": token, "protocol": 1, "audio_profile": AudioOutputProfile.id])
            while !terminal {
                guard let socket else { throw StreamFailure.stopped }
                let message = try await socket.receive()
                guard case .string(let text) = message, let data = text.data(using: .utf8), data.count <= 1_048_576 else { throw StreamFailure.invalidEvent }
                // Remote error details are never logged/reflected (may carry secrets); any error stops source.
                guard let object = try JSONSerialization.jsonObject(with: data) as? [String: Any], object["error"] == nil else { throw StreamFailure.invalidEvent }
                if object["type"] as? String == "stream.ready" {
                    // Mandatory opt-in: validate before the ready event can release capture or start tasks.
                    try AudioOutputProfile.validateReady(object)
                }
                let value = try JSONDecoder().decode(StreamEvent.self, from: data)
                if value.type == "error" { await fail("SERVER_REJECTED"); return }
                try await event(value)
            }
        } catch AudioOutputProfile.ValidationFailure.audioProfileMismatch {
            if !terminal { await fail("audio_profile_mismatch") }
        } catch { if !terminal { await fail("NETWORK_OR_PROTOCOL_INTERRUPTED") } }
    }
    private func event(_ value: StreamEvent) async throws {
        switch value.type {
        case "stream.ready":
            guard !ready, value.epoch == lease.epoch, value.track_id == lease.trackID,
                  value.lease_generation == lease.generation, value.sample_rate == 16000,
                  let batch = value.max_batch_ms, (1...200).contains(batch) else { throw StreamFailure.invalidEvent }
            maxBatchSamples = min(1600, batch * 16); creditSamples = try credit(value)
            ready = true; readyDeadline?.cancel(); let waiter = connectWaiter; connectWaiter = nil; waiter?.resume()
            heartbeat = Task {
                while !Task.isCancelled {
                    do { try await Task.sleep(nanoseconds: 5_000_000_000); if Task.isCancelled { return }; try await self.sendJSON(["type": "ping"]) }
                    catch { if !Task.isCancelled { await self.fail("PING_FAILED") }; return }
                }
            }
            renewal = Task {
                while !Task.isCancelled {
                    do { try await Task.sleep(nanoseconds: 240_000_000_000); if Task.isCancelled { return }; try await self.renew() }
                    catch { if !Task.isCancelled { await self.fail("RENEW_FAILED") }; return }
                }
            }
            await onStatus("Ready · PCM16LE/16k/mono · phrase-based server model"); try await pump()
        case "audio.ack":
            guard ready, value.epoch == lease.epoch else { throw StreamFailure.invalidEvent }
            let ack = try decimal(value.highest_contiguous_seq); let end = try decimal(value.accepted_pts_end)
            guard ack < sequence, highestAck.map({ ack >= $0 }) ?? true else { throw StreamFailure.invalidEvent }
            if highestAck == ack { guard end == acceptedEnd else { throw StreamFailure.invalidEvent } }
            else {
                guard let frame = flight[ack], frame.end == end else { throw StreamFailure.invalidEvent }
                let keys = flight.keys.filter { $0 <= ack }; var released = 0
                for key in keys { released += flight.removeValue(forKey: key)!.samples }
                ingress.release(samples: released); highestAck = ack; acceptedEnd = end
            }
            // Server free credit is at highest_contiguous_seq, not extra credit per ACK.
            creditSamples = max(0, try credit(value) - flight.values.reduce(0) { $0 + $1.samples })
            try await pump(); await onStatus("ACK seq=\(ack) pts=\(end) · accepted, not ASR complete")
        case "flow", "flow.credit":
            guard value.epoch == lease.epoch else { throw StreamFailure.invalidEvent }
            if let mark = value.highest_contiguous_seq, let highestAck, try decimal(mark) == highestAck {
                creditSamples = max(0, try credit(value) - flight.values.reduce(0) { $0 + $1.samples }); try await pump()
            }
        case "stream.reauthenticated":
            guard renewalPending, value.track_id == lease.trackID, (value.expires_in ?? 0) > 0 else { throw StreamFailure.invalidEvent }
            renewalPending = false; reauthDeadline?.cancel()
        case "stream.ended":
            guard endSent, pending.isEmpty, flight.isEmpty, value.track_id == lease.trackID else { throw StreamFailure.invalidEvent }
            terminal = true; cleanup(success: true); await onStatus("Ended · mic released · server drain confirmed"); await onEnded()
        case "asr.final", "translation.final":
            guard value.session_id == lease.sessionID, value.track_id == lease.trackID else { throw StreamFailure.invalidEvent }
            // Revision-aware captions come from the authenticated 1s session snapshot.
            break
        case "warning": await onStatus("Server warning · see authenticated session snapshot")
        default: break
        }
    }
    private func decimal(_ value: String?) throws -> UInt64 {
        guard let value, !value.isEmpty, value == "0" || value.first != "0",
              value.utf8.allSatisfy({ $0 >= 48 && $0 <= 57 }), let number = UInt64(value) else { throw StreamFailure.invalidEvent }; return number
    }
    private func credit(_ value: StreamEvent) throws -> Int {
        guard let ms = value.credit_ms, ms.isFinite, (0...12000).contains(ms) else { throw StreamFailure.invalidEvent }; return Int(ms * 16)
    }
    private func sendJSON(_ value: [String: Any]) async throws {
        guard !terminal, let socket else { throw StreamFailure.stopped }
        let data = try JSONSerialization.data(withJSONObject: value)
        guard let text = String(data: data, encoding: .utf8) else { throw StreamFailure.invalidEvent }
        try await socket.send(.string(text))
    }
    private func enqueue(_ pcm: Data) async {
        guard !terminal, !ending else { return }
        do {
            var offset = 0
            while offset < pcm.count {
                let count = min(maxBatchSamples * 2, pcm.count - offset); let samples = count / 2
                guard sequence < UInt64.max, pts <= UInt64.max - UInt64(samples) else { throw StreamFailure.invalidEvent }
                let frame = Frame(seq: sequence, start: pts, end: pts + UInt64(samples), pcm: pcm.subdata(in: offset..<(offset + count)))
                pending.append(frame); sequence += 1; pts += UInt64(samples); offset += count
            }
            try await pump()
        } catch { await fail("SEND_FAILED") }
    }
    private func pump() async throws {
        guard ready, !terminal, !pumping else { return }; pumping = true; defer { pumping = false }
        while !pending.isEmpty, !terminal {
            let frame = pending[0]
            if creditSamples < frame.samples || flight.values.reduce(0, { $0 + $1.samples }) + frame.samples > 32000 { return }
            pending.removeFirst(); flight[frame.seq] = frame; creditSamples -= frame.samples
            let data = try Cav1.encode(epoch: lease.epoch, sequence: frame.seq, pts: frame.start, pcm: frame.pcm)
            guard let socket else { throw StreamFailure.stopped }; try await socket.send(.data(data))
        }
        if ending, !endSent, pending.isEmpty, flight.isEmpty, !terminal { endSent = true; try await sendJSON(["type": "end"]) }
    }
    /// Source release -> converter final partial -> ingress.finish barrier -> transport end.
    func endAfterSourceReleased() async {
        guard !terminal, !ending else { return }
        ending = true
        await onStatus("Microphone released · flushing then waiting for stream.ended")
        endDeadline = Task { try? await Task.sleep(nanoseconds: 180_000_000_000); if !Task.isCancelled { await self.fail("DRAIN_TIMEOUT_UNCONFIRMED_TAIL") } }
        do { try await pump() } catch { await fail("FLUSH_FAILED") }
    }
    private func renew() async throws {
        guard !terminal else { return }
        guard !renewalPending else { throw StreamFailure.invalidEvent }; renewalPending = true
        reauthDeadline = Task { try? await Task.sleep(nanoseconds: 25_000_000_000); if !Task.isCancelled { await self.fail("REAUTH_TIMEOUT") } }
        let token = try await api.renew(lease)
        if terminal || Task.isCancelled { return }
        try await sendJSON(["type": "reauthenticate", "token": token])
    }
    func abort() async { await fail("CLIENT_STOP_UNCONFIRMED_TAIL") }
    private func fail(_ code: String) async {
        guard !terminal else { return }; terminal = true
        ingress.abort(); let waiter = connectWaiter; connectWaiter = nil; waiter?.resume(throwing: StreamFailure.interrupted)
        cleanup(success: false)
        await onFailure() // MainActor releases tap/session immediately, no network wait.
        await onStatus("Stopped: " + code + " · tail unconfirmed; refresh snapshot")
    }
    private func cleanup(success: Bool) {
        authToken = nil; readyDeadline?.cancel(); endDeadline?.cancel(); reauthDeadline?.cancel(); heartbeat?.cancel(); renewal?.cancel()
        receiveTask?.cancel(); pending.removeAll(); flight.removeAll(); ingress.abort()
        socket?.cancel(with: success ? .normalClosure : .goingAway, reason: nil); socket = nil
        session?.invalidateAndCancel(); session = nil
    }
}
