import Foundation

/// Lock covers a bounded audio-tap → actor mailbox and a shared 12s pending+in-flight budget.
/// At most one drain Task exists. No Task-per-buffer/unbounded AsyncStream on the realtime callback.
final class PCMIngress: @unchecked Sendable {
    private let lock = NSLock()
    private var open = true
    private var scheduled = false
    private var chunks: [Data] = []
    private var retainedSamples = 0
    private var consumer: (@Sendable (Data) async -> Void)?
    private var waiters: [CheckedContinuation<Void, Never>] = []
    func bind(_ consumer: @escaping @Sendable (Data) async -> Void) { lock.lock(); self.consumer = consumer; lock.unlock() }
    func offer(_ pcm: Data) -> Bool {
        guard !pcm.isEmpty, pcm.count % 2 == 0, pcm.count <= 3200 else { return false }
        lock.lock()
        guard open, retainedSamples + pcm.count / 2 <= 16000 * 12 else { lock.unlock(); return false }
        chunks.append(pcm); retainedSamples += pcm.count / 2
        let start = !scheduled; scheduled = true; lock.unlock()
        if start { Task { await drain() } }
        return true
    }
    private func next() -> (Data, @Sendable (Data) async -> Void)? {
        lock.lock()
        if !chunks.isEmpty, let consumer { let value = chunks.removeFirst(); lock.unlock(); return (value, consumer) }
        scheduled = false; let completed = waiters; waiters.removeAll(); lock.unlock()
        completed.forEach { $0.resume() }; return nil
    }
    private func drain() async { while let (value, consume) = next() { await consume(value) } }
    func release(samples: Int) { lock.lock(); retainedSamples = max(0, retainedSamples - samples); lock.unlock() }
    /// Must follow engine.stop/removeTap and the converter serial-queue flush.
    func finish() async {
        await withCheckedContinuation { c in
            lock.lock(); open = false
            if scheduled { waiters.append(c); lock.unlock() } else { lock.unlock(); c.resume() }
        }
    }
    func abort() {
        lock.lock(); open = false; chunks.removeAll(); retainedSamples = 0
        let completed = waiters; waiters.removeAll(); lock.unlock(); completed.forEach { $0.resume() }
    }
}
