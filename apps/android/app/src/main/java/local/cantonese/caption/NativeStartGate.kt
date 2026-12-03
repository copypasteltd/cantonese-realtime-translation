package local.cantonese.caption

/** Process-memory cancellation gate spans permission callbacks and delayed service/REST dispatch. */
object NativeStartGate {
    private var generation = 0L
    @Synchronized fun begin(): Long { generation += 1; return generation }
    @Synchronized fun cancel() { generation += 1 }
    @Synchronized fun valid(ticket: Long): Boolean = ticket == generation
}
