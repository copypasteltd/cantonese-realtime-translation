# same-lease-v1 audio gap replay | code-stage contract

> Partial T04 only. This is in-band repair of deliberately omitted application frames while the SAME WebSocket, track, epoch, lease generation and live ASR/segmenter remain intact. It is NOT disconnect resume,30second recovery, cross-process/epoch handoff or lossless audio delivery. WebSocket/TCP is normally ordered and reliable; these tests inject application-level omissions rather than prove a real-network packet-loss benefit. No listener, browser, model, microphone, native app/compiler/SDK, install, Docker or WSL was run.

## Safe defaults and compatibility

Settings.audio_gap_replay is an actual boolean, defaultfalse; CAV_AUDIO_GAP_REPLAY=0 in the example. Web microphone creation and extension offscreen creation request support through the shared stream client, but neither starts repair unless the server explicitly enables and negotiates it. The class constructor enableGapReplay remainsfalse by default. Native clients are unchanged and do not negotiate or receive the new controls. API capability audio_gap_replay describes configuration, not measured recovery readiness or product acceptance.

The ordinary authentication object remains {type:authenticate,protocol:1,token}. An opting-in client adds audio_replay:same-lease-v1. Unknown capability/auth fields reject. Only when BOTH requested and enabled does stream.ready add audio_replay:{protocol:same-lease-v1,max_frames:100,max_samples:32000,timeout_ms:2000,max_attempts:3}. Track, epoch, positive safe-integer lease generation and ordinary frame0/PTS0 are still checked. The online nonzero timeline authentication rejection is unchanged; a fresh recognizer cannot replace lost state. No automatic new WebSocket, token, track, permission prompt or reconnect loop is added.

## Request, begin and complete

The [metadata-only gate](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/same_lease_replay.py>) is scoped to one Connection, without PCM/frame references, database access, transport or background work. A future fresh frame is first subject to existing authentication, role/retention/token/lease/epoch and checksum rules. If its sequence and PTS are strictly ahead and the proposed repair fits100frames/32000samples, it is not committed, queued, ACKed or billed. Instead the server sends exact fields:

```text
{type:audio.replay_request,track_id,epoch,lease_generation,repair_id,
 expected_seq,expected_pts,observed_seq,observed_pts,credit_ms,
 max_frames:100,max_samples:32000,timeout_ms:2000,attempt}
```

Sequences/PTS are canonical unsigned-u64 decimal strings, never coerced JSON numbers; epoch is u32, generation is a positive JavaScript-safe integer. repair_id is safe ASCII and unique within a connection. Credit is current queue free space0..2000ms. At most3episodes are allowed over the connection lifetime. Waiting, renewal, cancellation/clear and successful completion never refund attempts or extend the original2second monotonic deadline.

Frames already in transport may follow the observed gap. During waiting they are decoded and scope checked but discarded without admission/queue/billing or another repair request. Already-admitted duplicate frames still use the existing checksum rule. No future-frame reorder queue or new raw-audio cache is introduced. Out-of-bounds metadata, wrong scope or expiry is terminal.

The client validates exact fields and negotiated limits and requires byte-identical contiguous unacknowledged cache entries from expected_seq through its frozen highestSent. First/observed PTS must match cached metadata. Missing or already-ACKed required audio, wrong lease/epoch, reused IDs, nonsequential attempts, over100frames/32000samples or expiry fails closed and invokes the existing capture-stop callback. It sends:

```text
{type:audio.replay_begin,repair_id,through_seq,through_pts_end}
```

The server validates exact keys/ID, declared target at least as far as the observed frame, within the finite repair window and current authority/epoch/lease. The active episode only accepts normal contiguous expected sequence/PTS. Observed-frame metadata and final target endPTS are validated BEFORE the DB transaction commits. Existing checksum dedup remains; unique admitted samples are billed once, duplicate replay is not sent to the recognizer twice. No ASR/segmenter/provider context is recreated.

After the target frame commits, the server first sends its ordinary audio.ack and then:

```text
{type:audio.replay_complete,track_id,epoch,lease_generation,repair_id,
 next_seq,accepted_pts_end}
```

Complete must exactly match the frozen target and scope, and the client must already have ordinary ACK coverage through through_seq. Only then may pending ordinary frames or EOF resume. A repair completion is ingress acceptance, NOT final recognition, durable audio, translation success or product-quality proof.

## Credit, cache and termination

The [shared client](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/packages/stream-client/src/stream-client.mjs>) reuses original cached ArrayBuffer objects; it does not re-encode, advance seq/PTS/highestSent or double-count cached samples while replaying. Ordinary pending pump/end is paused during repair. Existing12second total pending/unacked cache and2second in-flight bounds remain, with no extra capture buffer or on-disk audio.

Repair credit subtracts only actually resent entries in the frozen range above the server watermark, not all retained originals. Otherwise a full retained cache could prevent the first repair frame and deadlock. Ordinary ACK releases each cache entry once. Existing socket bufferedAmount and pump timer handle backpressure; no timer-per-frame or unbounded retry queue is added.

The client keeps a fixed2second monotonic repair deadline plus normal grant lifetime; renewal cannot reset it. Server checks its original deadline in the receive loop and before control/admission, including duplicates. A transaction validated before deadline may complete afterward; postcommit bookkeeping deliberately has no new timeout rejection after samples were committed. Client still refuses a late complete. Runtime stalls or native work are not preempted, and this is not a measured2second hard realtime guarantee.

Replay request/complete waiting for the send lock rechecks current identity/lease/content authority and gate deadline before transmission. A revoked or retired sender cannot use a lock wait to emit fresh repair metadata. A slow network send already in progress cannot be atomically recalled.

End during active repair is audio_replay_incomplete, not false successful drain. The honest client waits for repair completion, even if End was requested during repair. Close, source stop, drain, security revocation or processing failure clears the episode and existing pipeline rules stop/discard or drain appropriate work. Error/budget/cache/timeout failures close the transport and clear local queued frames; no hidden reconnect is attempted. Ended/superseded lease predicates still prevent an old writer from ending a new lease.

## Evidence and limits

- [20gate tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_same_lease_replay.py>): stdlib-only fake clock, strict numeric/control/ID bounds,100frame/32000sample edges,3episode budget, precommit metadata and postcommit bookkeeping, no retained PCM/frame objects.
- [18integration tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_gap_replay_integration.py>): memory SQLite/toy provider/no-socket loop; default/negotiation, deferred nonbilling, dedup/conflict/lease/epoch/revocation, target mismatch before commit, preserved online handle, ACK-before-complete, unnegotiated compatibility, End refusal, duplicate deadline and send-lock authority recheck.
- [20JS tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/packages/stream-client/test/gap-replay.test.mjs>): deterministic fake socket/clock, original byte object replay, canonical controls, full-cache credit, backpressure, deadlines/renewal, cache absence, ACK/end/completion and close/failure cleanup.
- [2cross-language tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/boundaries/gap-replay-wire.test.mjs>) drive actual JS cached bytes through the [synthetic Python admission fixture](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/boundaries/gap_replay_wire_fixture.py>) and feed Python ACK/complete back into JS. No actual socket, model or captured sound is involved.

These60new methods and the focused read-only review do not prove complete protocol security, native support or real-network recovery. Ordinary WebSocket/TCP delivery does not normally omit an application frame; deployment utility, event-loop/native timing, slow links, queue fairness and real audio/model behavior remain unmeasured. ACK durability remains volatile-realtime-buffer. Server restart can retain a dedup receipt without retaining the audio or recognizer, and this feature does not repair that mismatch.

T04 remains PARTIAL: default-off same-connection/same-lease repair source exists for Web/extension. Disconnect resume,30second recovery window, cross-process/epoch/lease handoff, native support, persistent recovery/consent policy, real fault/quality/latency measurements and any lossless guarantee remain unfinished. Four native targets remain not_built. The [T01–T30 objective](<../docs/remediation-status.md>) remains incomplete and product acceptance stays0.
