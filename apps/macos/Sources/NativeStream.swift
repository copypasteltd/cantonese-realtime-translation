import Foundation
import CoreFoundation

// Strict scalar readers: seq/PTS stay canonical decimal strings, never JSON doubles.
enum WireJSON {
    static func integer(_ object: [String: Any], _ key: String, range: ClosedRange<Int>) throws -> Int {
        guard let number = object[key] as? NSNumber, CFGetTypeID(number) != CFBooleanGetTypeID(),
              number.doubleValue.isFinite, number.doubleValue.rounded() == number.doubleValue,
              number.doubleValue >= Double(range.lowerBound), number.doubleValue <= Double(range.upperBound) else { throw NativeFailure.protocolViolation("invalid " + key) }
        return number.intValue
    }
    static func decimal(_ object: [String: Any], _ key: String) throws -> UInt64 {
        guard let value = object[key] as? String, value.range(of: "^(0|[1-9][0-9]{0,19})$", options: .regularExpression) != nil,
              let number = UInt64(value) else { throw NativeFailure.protocolViolation("invalid decimal " + key) }; return number
    }
    static func watermark(_ object: [String: Any]) throws -> UInt64? {
        if object["highest_contiguous_seq"] as? String == "-1" { return nil }
        return try decimal(object, "highest_contiguous_seq")
    }
}

@MainActor final class NativeStream {
    let source: NativeSource
    let trackID: String
    let outbox: AudioOutbox
    private let epoch: UInt32
    private let api: NativeAPI
    private let redirects = NoRedirectDelegate()
    private var session: URLSession?
    private var socket: URLSessionWebSocketTask?
    private var receiveTask: Task<Void, Never>?
    private var pumpTask: Task<Void, Never>?
    private var watchdogTask: Task<Void, Never>?
    private var authTimeout: Task<Void, Never>?
    private var renewTask: Task<Void, Never>?
    private var connectWaiter: CheckedContinuation<Void, Error>?
    private var endWaiter: CheckedContinuation<Void, Error>?
    private var reauthWaiter: CheckedContinuation<Void, Error>?
    private var ready = false
    private var ending = false
    private var endSent = false
    private var ended = false
    private var closed = false
    private var failure: Error?
    private var lastReceived = Date()
    private var lastPing = Date()
    private var lastProgress = Date()
    private var drainStarted: Date?
    private var expiresAt = Date.distantPast
    var onState: ((String) -> Void)?
    var onWarning: ((String) -> Void)?
    var onFailure: ((String) -> Void)?
    var onRenewalFailure: ((String) -> Void)?
    var onCaptionChange: (() -> Void)?

    init(source: NativeSource, grant: TrackGrant, api: NativeAPI) {
        self.source = source; trackID = grant.track.id; epoch = grant.track.epoch
        self.api = api; outbox = AudioOutbox(epoch: epoch)
    }
    func connect(grant: TrackGrant) async throws {
        guard socket == nil else { throw NativeFailure.protocolViolation("stream cannot reconnect") }
        let url = try api.origin.streamURL(path: grant.wsPath)
        let configuration = URLSessionConfiguration.ephemeral
        configuration.httpShouldSetCookies = false; configuration.httpCookieStorage = nil; configuration.urlCache = nil
        configuration.timeoutIntervalForRequest = 15
        configuration.timeoutIntervalForResource = 24 * 60 * 60 // Explicit I/O, ACK, expiry and drain deadlines below.
        let transport = URLSession(configuration: configuration, delegate: redirects, delegateQueue: nil)
        session = transport
        let connection = transport.webSocketTask(with: url); connection.maximumMessageSize = 65536; socket = connection
        onState?("connecting / authenticating"); connection.resume()
        try await withCheckedThrowingContinuation { (waiter: CheckedContinuation<Void, Error>) in
            connectWaiter = waiter
            authTimeout = Task { [weak self] in
                try? await Task.sleep(nanoseconds: 4_000_000_000)
                guard !Task.isCancelled, let self, !self.ready else { return }
                self.fail(NativeFailure.interrupted("Audio authentication/ready timed out (4s). Capture never started."))
            }
            receiveTask = Task { [weak self] in guard let self else { return }; await self.receiveLoop() }
            // This is the FIRST application message. The bearer is deliberately NOT a handshake header.
            Task { [weak self] in
                guard let self else { return }
                do { try await self.sendControl(["type": "authenticate", "token": grant.token, "protocol": 1, "audio_profile": AudioOutputProfile.requestedID]) }
                catch { self.fail(NativeFailure.interrupted("Audio authentication could not be sent. Capture never started.")) }
            }
        }
    }
    private func sendControl(_ object: [String: Any]) async throws {
        guard let socket, !closed else { throw NativeFailure.interrupted("Audio connection is closed.") }
        let data = try JSONSerialization.data(withJSONObject: object)
        guard data.count <= 2048, let text = String(data: data, encoding: .utf8) else { throw NativeFailure.protocolViolation("control size") }
        try await socket.send(.string(text))
    }
    private func receiveLoop() async {
        do {
            while !Task.isCancelled, !closed, let socket {
                let message = try await socket.receive()
                guard case let .string(text) = message, text.utf8.count <= 65536, let data = text.data(using: .utf8),
                      let event = try JSONSerialization.jsonObject(with: data) as? [String: Any], let type = event["type"] as? String else { throw NativeFailure.protocolViolation("expected server JSON event") }
                lastReceived = Date(); try handle(event, type: type)
            }
        } catch {
            if !closed, !ended { fail(error is NativeFailure ? error : NativeFailure.interrupted("Audio network disconnected. Sources stopped; unacknowledged audio/tail may be missing. No automatic replay.")) }
        }
    }
    private func handle(_ event: [String: Any], type: String) throws {
        if type == "error" {
            let raw = event["code"] as? String ?? (event["error"] as? [String: Any])?["code"] as? String ?? "stream_rejected"
            let code = raw.range(of: "^[A-Za-z0-9_]{1,64}$", options: .regularExpression) != nil ? raw : "stream_rejected"
            throw NativeFailure.protocolViolation(code)
        }
        if !ready {
            _ = try AudioOutputProfile.validateReady(event)
            guard type == "stream.ready", event["track_id"] as? String == trackID,
                  try WireJSON.integer(event, "epoch", range: 0...Int(UInt32.max)) == Int(epoch),
                  try WireJSON.integer(event, "sample_rate", range: 16000...16000) == 16000,
                  try WireJSON.integer(event, "lease_generation", range: 1...9_007_199_254_740_991) > 0,
                  try WireJSON.integer(event, "max_batch_ms", range: 20...200) >= 20,
                  try WireJSON.decimal(event, "next_seq") == 0, try WireJSON.decimal(event, "accepted_pts_end") == 0 else { throw NativeFailure.protocolViolation("ready identity, format, or fresh-track continuity") }
            let credit = try WireJSON.integer(event, "credit_ms", range: 0...2000)
            let ttl = try WireJSON.integer(event, "expires_in", range: 1...300)
            try outbox.withLedger { try $0.markReady(creditMS: credit) }
            ready = true; lastProgress = Date(); expiresAt = Date().addingTimeInterval(Double(ttl))
            authTimeout?.cancel(); authTimeout = nil
            connectWaiter?.resume(); connectWaiter = nil
            onState?("ready · 16k mono PCM16LE")
            pumpTask = Task { [weak self] in guard let self else { return }; await self.pumpLoop() }
            // Independent watchdog still runs while URLSession.send is suspended.
            watchdogTask = Task { [weak self] in guard let self else { return }; await self.watchdogLoop() }
            renewTask = Task { [weak self] in guard let self else { return }; await self.renewLoop() }
            return
        }
        switch type {
        case "stream.ready": throw NativeFailure.protocolViolation("duplicate ready")
        case "audio.ack":
            let seq = try WireJSON.decimal(event, "highest_contiguous_seq")
            let pts = try WireJSON.decimal(event, "accepted_pts_end")
            let receivedEpoch = try WireJSON.integer(event, "epoch", range: 0...Int(UInt32.max))
            let credit = try WireJSON.integer(event, "credit_ms", range: 0...2000)
            guard event["durability"] as? String == "volatile-realtime-buffer" else { throw NativeFailure.protocolViolation("unknown ACK durability") }
            try outbox.withLedger { try $0.acknowledge(sequence: seq, pts: pts, epoch: UInt32(receivedEpoch), creditMS: credit) }
            lastProgress = Date() // Receipt is NOT completed ASR/translation.
        case "flow.credit", "flow":
            guard event["track_id"] as? String == trackID, try WireJSON.integer(event, "epoch", range: 0...Int(UInt32.max)) == Int(epoch) else { throw NativeFailure.protocolViolation("credit track/epoch") }
            let mark = try WireJSON.watermark(event), pts = try WireJSON.decimal(event, "accepted_pts_end")
            let credit = try WireJSON.integer(event, "credit_ms", range: 0...2000)
            try outbox.withLedger { try $0.updateCredit(credit, watermark: mark, pts: pts) }; if credit > 0 { lastProgress = Date() }
        case "stream.reauthenticated":
            guard reauthWaiter != nil else { throw NativeFailure.protocolViolation("unsolicited renewal") }
            guard event["track_id"] as? String == trackID else { throw NativeFailure.protocolViolation("renewal track") }
            let ttl = try WireJSON.integer(event, "expires_in", range: 1...300)
            expiresAt = Date().addingTimeInterval(Double(ttl)); reauthWaiter?.resume(); reauthWaiter = nil
            onState?("stream authorization renewed · 5min bounded lease")
        case "stream.ended":
            guard ending, endSent, event["track_id"] as? String == trackID, outbox.withLedger({ $0.isDrained }) else { throw NativeFailure.protocolViolation("premature ended") }
            ended = true; onState?("ended · server drain confirmed"); endWaiter?.resume(); endWaiter = nil; cleanup()
        case "warning":
            let raw = event["code"] as? String ?? "server_warning"
            let code = raw.range(of: "^[A-Za-z0-9_]{1,64}$", options: .regularExpression) != nil ? raw : "server_warning"
            onWarning?("Server warning: " + code)
            if code.contains("draining") || code == "processing_failed" { throw NativeFailure.interrupted("Server stopped accepting audio (" + code + "). Sources stopped; some pending audio may be missing. Refresh the snapshot.") }
        case "asr.final", "translation.final", "session.state":
            // Display captions only through authenticated same-session snapshots.
            onCaptionChange?()
        case "pong": break
        default: throw NativeFailure.protocolViolation("unknown server event")
        }
    }
    private func watchdogLoop() async {
        while !Task.isCancelled, !closed {
            do {
                try await Task.sleep(nanoseconds: 1_000_000_000)
                guard !closed, !Task.isCancelled else { return }
                let now = Date()
                if now.timeIntervalSince(lastReceived) > 15 { throw NativeFailure.interrupted("No network response for 15s. Sources stopped; unconfirmed tail may be missing.") }
                if now >= expiresAt, !endSent { throw NativeFailure.interrupted("Five-minute stream authorization expired. Sources stopped; pending audio may be missing.") }
                if let oldest = outbox.withLedger({ $0.oldestSent }), now.timeIntervalSince(oldest) > 15 { throw NativeFailure.interrupted("Audio ACK/send timed out (15s). Sources stopped; unconfirmed audio may be missing.") }
                if outbox.withLedger({ $0.bufferedSamples > 0 }), now.timeIntervalSince(lastProgress) > 15 { throw NativeFailure.interrupted("Audio credit stalled for 15s. Sources stopped; pending audio may be missing.") }
                if let start = drainStarted, now.timeIntervalSince(start) > 180 { throw NativeFailure.interrupted("Sources stopped; server final drain exceeded 180s. Refresh snapshot; tail is unconfirmed.") }
            } catch { if !Task.isCancelled, !closed { fail(error) }; return }
        }
    }
    private func pumpLoop() async {
        do {
            while !Task.isCancelled, !closed {
                let now = Date()
                if now.timeIntervalSince(lastReceived) > 15 { throw NativeFailure.interrupted("No audio network response for 15s. Sources stopped; unconfirmed audio may be missing.") }
                if now >= expiresAt, !endSent { throw NativeFailure.interrupted("The five-minute stream authorization expired. Sources stopped; unconfirmed audio may be missing. Sign in/retry explicitly.") }
                if let oldest = outbox.withLedger({ $0.oldestSent }), now.timeIntervalSince(oldest) > 15 { throw NativeFailure.interrupted("Audio ACK timed out (15s). Sources stopped; accepted is not ASR complete and unconfirmed tail may be missing.") }
                if outbox.withLedger({ $0.bufferedSamples > 0 }), now.timeIntervalSince(lastProgress) > 15 { throw NativeFailure.interrupted("Audio credit made no progress for 15s. Sources stopped; pending audio may be missing.") }
                if let start = drainStarted, now.timeIntervalSince(start) > 180 { throw NativeFailure.interrupted("Sources are stopped but server drain exceeded 180s. Tail/final captions are unconfirmed; refresh the snapshot.") }
                if let frame = outbox.withLedger({ $0.takeNext(now: now) }), let socket {
                    try await socket.send(.data(frame.packet)) // Exactly one awaited audio send; no unbounded Tasks.
                } else {
                    if ending, !endSent, outbox.withLedger({ $0.isDrained }) {
                        endSent = true; try await sendControl(["type": "end"])
                        onState?("awaiting server final drain · ACK is not ASR completion")
                    }
                    try await Task.sleep(nanoseconds: 10_000_000)
                }
                if Date().timeIntervalSince(lastPing) >= 5 { lastPing = Date(); try await sendControl(["type": "ping"]) }
            }
        } catch { if !closed { fail(error is NativeFailure ? error : NativeFailure.interrupted("Audio send failed. Sources stopped; unconfirmed tail may be missing.")) } }
    }
    private func renewLoop() async {
        while !Task.isCancelled, !closed, !ending {
            do {
                try await Task.sleep(nanoseconds: 240_000_000_000)
                guard !Task.isCancelled, !closed, !ending else { return }
                let value = try await api.renewTrack(id: trackID)
                guard !closed, !ending else { return }
                let deadline = Task { [weak self] in
                    try? await Task.sleep(nanoseconds: 10_000_000_000)
                    guard !Task.isCancelled, let self, let waiter = self.reauthWaiter else { return }
                    self.reauthWaiter = nil; waiter.resume(throwing: NativeFailure.interrupted("Stream renewal acknowledgement timed out."))
                }
                defer { deadline.cancel() }
                try await withCheckedThrowingContinuation { (waiter: CheckedContinuation<Void, Error>) in
                    reauthWaiter = waiter
                    Task { [weak self] in
                        guard let self else { return }
                        do { try await self.sendControl(["type": "reauthenticate", "token": value.token]) }
                        catch { self.reauthWaiter?.resume(throwing: NativeFailure.interrupted("Stream renewal send failed.")); self.reauthWaiter = nil }
                    }
                }
            } catch {
                if !Task.isCancelled, !closed, !ending {
                    // Do not close immediately: stop sources FIRST, then attempt existing tail/ACK/end drain.
                    onRenewalFailure?("Stream renewal failed. Sources stopped; existing tail drain is attempted within the remaining lease. No indefinite-session guarantee.")
                }
                return
            }
        }
    }
    // Caller MUST already have synchronously closed capture gates and flushed converter/tail.
    func end() async throws {
        if ended { return }; if let failure { throw failure }
        guard ready, !closed, endWaiter == nil else { throw NativeFailure.interrupted("Stream cannot drain. Refresh the session; tail may be missing.") }
        ending = true; drainStarted = Date(); renewTask?.cancel()
        onState?("draining queued audio · sources already stopped")
        try await withCheckedThrowingContinuation { (waiter: CheckedContinuation<Void, Error>) in endWaiter = waiter }
    }
    func abort() {
        guard !closed else { return }
        fail(NativeFailure.interrupted("Client closed. Sources stopped; server tail/drain is not confirmed."), notify: false)
    }
    private func fail(_ error: Error, notify: Bool = true) {
        guard failure == nil, !ended else { return }; failure = error
        connectWaiter?.resume(throwing: error); connectWaiter = nil
        endWaiter?.resume(throwing: error); endWaiter = nil
        reauthWaiter?.resume(throwing: error); reauthWaiter = nil
        cleanup(); if notify { onFailure?(error.localizedDescription) }
    }
    private func cleanup() {
        reauthWaiter?.resume(throwing: CancellationError()); reauthWaiter = nil
        closed = true; outbox.close(); authTimeout?.cancel(); pumpTask?.cancel(); watchdogTask?.cancel(); receiveTask?.cancel(); renewTask?.cancel()
        socket?.cancel(with: ended ? .normalClosure : .goingAway, reason: nil); socket = nil
        session?.invalidateAndCancel(); session = nil
    }
}
