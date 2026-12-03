# Optional volatile draft translation｜v1 source contract

> CODE BUILD ONLY. This implements a bounded **heuristic candidate-translation path** for T03, not linguistic stability, a validated fast/quality model tier, a real-time SLO or final product acceptance. All execution evidence uses synthetic text, fake providers, in-process/no-socket ASGI and mocked DOM/extension objects. No model weights, microphone, browser, native app/compiler, listener, package install, Docker or WSL was run.

## Opt-in compatibility

Default remains phrase ASR and draft MT disabled. A future authorized operator may set CAV_ASR_MODE=online and CAV_ONLINE_DRAFT_TRANSLATION=1 only with an approved matching online worker/profile and existing MT readiness. A boolean draft flag in phrase mode is rejected. Capabilities draft_translation is true only for ready online plus the explicit flag; no healthy/quality status is invented when the provider is disabled or not ready. The flag is **configuration**, not permission to start services or approval of output quality.

The online ASR profile and existing terminology policy are unchanged; the added public draft strategy is separately described here rather than quietly relabelled as a different validated model. No private native stable spans are fabricated. Existing asr.partial rows remain source-only with translated_text:null and the same parser contract. An independent translation_drafts projection avoids mixing tentative translations into durable segments or native source-partial models.

Web owner connections receive a new translation.partial event; extension browser-client connections may receive it but render via authorized polling. Clients without browser-origin negotiation do **not** receive this additive WS event: an older native parser may reject unknown controls. The original browser-only increment allowed native snapshots to ignore this optional projection; four independent [native draft displays](<native-translation-drafts-v1.md>) now have snapshot-only source in0.32, uncompiled/runtime-unverified. Existing source-partial native support/limitations are unchanged.

## Bounded candidate-source heuristic

[DraftCandidateGate](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/draft_candidates.py>) is a pure caller-clock helper: no timer, I/O, model import or implicit clock. It accepts only bounded actual-type source partials from the already validated/authenticated online pipeline. It retains three observations, one current scope and at most four emitted attempts per segment. Candidates carry only session/track/segment IDs, current source_revision, start/end, candidate source_text and source_basis.

- **observed-prefix**: common prefix across3accepted revisions whose observation times span at least500ms. Prefer the last listed punctuation boundary; require≥8non-whitespace codepoints and, after an earlier candidate,≥4additional units. Waiting after a same-time burst does not create stability.
- **max-wait**: after1500ms from first observation or prior attempt, offer the full current source if≥8units and different from the prior candidate; rewrites may yield a new candidate.
- Attempts are at least1000ms apart, at most4per segment, including candidates discarded because capacity is busy. Short/unchanged text and exhausted budgets have no promise that a translation will appear.
- Raw source≤2000Unicode codepoints, actual safe IDs/integer revisions and≤2h timestamp bounds; reject unsafe format/surrogate/non-whitespace control text. The helper does not normalize, translate, infer words/speakers or claim semantic completeness.

Malformed/duplicate/regressive observations are rejected without state mutation. The scheduler clears visible optional text and stops its poller on rejection but **does not refund spent candidate attempts**. A later valid higher revision can continue within the same finite budget. Caller invalidate handles final/new segment/stop/revocation. A candidate result is eligible only while its entire source identity/revision/time range still matches current partial and its source text remains an exact prefix. A newer source revision discards the result even if some text prefix survives.

The repeated-prefix and max-wait labels are evidence of this heuristic, not asr.stable, immutable meaning, endpoint correctness or the approved quality of a partial sentence. Negation/numbers may be revised after an apparently repeated prefix; UI must retain the explicit draft warning.

## Scheduling, backpressure and final precedence

[DraftTranslation](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/draft_translation.py>) starts only for an eligible online track with the flag enabled. During a current partial, at most one250ms poller and one provider-call/send job exist per track. Exhaustion, end and invalidation stop polling. The candidate gate does not own background work, and no timer/model/service is started at import or ordinary API construction.

Drafts share the existing single global MT slot, not an unbounded extra thread/queue. They attempt admission only when the slot is idle, no final request is waiting, and all known final queues are empty. After task scheduling they recheck those facts and authorization. Busy attempts are skipped, never put into a deferred draft queue or refunded. Final waiters are counted before awaiting the shared slot and always decremented through finally.

An already running provider/native operation is **not preemptible**. If a final arrives during a draft, it may wait for that existing call. Draft responses taking more than2seconds are not published, but the call retains the API slot until the provider coroutine actually settles. A transport timeout can leave the independently bounded native worker busy/quarantined longer; later final calls may then be rejected by the private worker rather than creating overlapping native work. This does not guarantee a2second hard inference timeout, zero head-of-line delay, final SLO or fair scheduling across tenants. Such model/tier/capacity work remains open.

Once translation computation completes, the API MT slot is released **before** installing/sending the draft. A slow WebSocket/send_lock cannot hold that completed computation slot. A new draft job is not queued behind an in-progress send. Send-lock authorization, exact source revision, current projection revision and end/superseded state are rechecked after waiting; stale text is suppressed. This closes a source-review finding where slow sending would otherwise have held the global MT slot after the provider returned.

Provider failure, empty/invalid/oversized text, late result, cancellation or unavailable optional capacity do not mark a durable segment failed, invalidate ASR readiness, erase committed source, create billing or trigger automatic retries. Terminology is captured from the segment-fixed effective context; later glossary edits do not rewrite an in-flight candidate context.

## Volatile result schema

A public projection row has exact bounded fields:

```text
{session_id,track_id,segment_id,source_revision,revision,
 start_ms,end_ms,source_text,translated_text,is_final:false,
 kind:"translation-draft",source_basis:"observed-prefix"|"max-wait",
 model_profile_version}
```

The WS variant additionally has type:"translation.partial". There is no event_id, durable cursor, epoch, raw terminology, owner/client metadata, human revision or billing field. Both texts are nonblank UTF-8 strings≤2000codepoints; revisions are positive safe integers, IDs bounded ASCII. At most64rows/one per current track are exposed. Unknown fields and malformed rows are rejected before publication by the browser validator. Scope, exact current source revision/start/end/prefix and known track checks bind a draft to its source; a known durable final suppresses it.

Draft revision is a separate monotonic per-track publication counter, **not** the source revision or session result version. It does not advance a durable cursor, mutate session history or pretend to commit final text. Same-revision source candidates are optional replace-only state; intermediate candidates may be missed by polling and are not reconstructed.

Authorized snapshots and GET /events return independent translation_drafts only when the option is configured. Empty/omitted projection clears prior candidate state. Viewer/member reads retain their normal session authorization and are rechecked after awaits; the server projection selects only the current authorized writer’s matched draft. Revoked viewers lose the next authorized read; a viewer’s revocation does not stop another collector.

Final processing invalidates candidate state **before** durable source commit/send or MT enqueue. The actual source final is still committed first, with source_revision from ASR; the final translation later uses its successor revision. Durable final always wins over a late optional draft, whether delivered by WS, polling, resync or metadata refresh. Stop/end/disconnect closes draft scheduling while the existing accepted source/final drain semantics remain. Security revocation clears optional text before awaited cleanup.

## No history, export or billing side effects

The draft path never inserts/updates segments, transcript_history, session_events, human_edits, terminology history or usage. It has no persisted event or replay receipt. Versioned transcript TXT/JSON/SRT/VTT remains durable-only; legacy session JSON now explicitly excludes both partial_segments and translation_drafts. Browser history/search/human editing/export input continues to use durable segment collections only.

A draft is not confirmation that an audio frame was accepted, that speech was useful, that a final source has committed, or that a fee was charged. A later definitive translation may differ. No original audio or diagnostic cache is introduced.

## Browser presentation and races

The shared [event feed](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/packages/session-state/src/event-feed.mjs>) exposes strict translationDrafts separately from partialSegments and the durable reducer. It validates the entire envelope/snapshot atomically, clones accepted values, caps rows/types/Unicode/time bounds and filters detached/current-revision-mismatched/finalized candidates. A metadata projection serial prevents old responses restoring a candidate after a newer same-cursor poll clears it.

Web and extension render with textContent only under the fixed label **机器快译草稿·可修订** and fixed basis labels, never as a final translated row or an HTML fragment. The intact ASR partial stays visible and translated_text:null. New source revisions clear their prior draft. Final, logout, private scope reset and rejected unsafe responses clear candidates. The extension adapter returns a cloned render-only caption_translation_drafts projection without assigning translations to source/durable rows.

The Web owner also receives WS updates. Since a WS event does not itself advance the polling feed cursor, snapshot application reconciles same-key newer source/draft revisions before rendering; it cannot restore an older-revision candidate after a newer WS hypothesis. Explicit omitted/empty projections still clear rather than retaining private text indefinitely. These races are tested with a strict mocked DOM/fetch/deferred responses, not a browser or real network.

## Evidence and unfinished work

- [20candidate tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_draft_candidates.py>):synthetic prefix/time/rewrite/budget/invalid/scope cases, generated100revision bound and no I/O/background primitives.
- [18scheduler/API tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_draft_translation.py>):toy providers, injected time/events, memory SQLite and no-socket ASGI. Cover final precedence, slot/backpressure, late/revoked/new-segment results, term capture, native event compatibility, failed drafts, send-lock races, export exclusion and unchanged durable cursor/history/usage.
- [Shared draft projection](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/packages/session-state/test/translation-drafts.test.mjs>), [Web](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/web/draft-translation.test.mjs>) and [extension](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/extension/draft-translation.test.mjs>) tests cover strict validation, reset/empty/malformed/auth, stale metadata/WS ordering, inert text rendering and durable/history/export separation.

T03 is **partially code-remediated**, not closed: no actual model/translation was invoked, no truthful stable semantic spans/quality-model tier is established, native draft display source is now present, but native compilation/platform validation and dynamic runtime negotiation remain unfinished, and real latency, useful partial timing, translation faithfulness, throughput/fairness and long-running overload require authorized representative benchmarks. Default operation remains unchanged until explicit configuration. Product acceptance remains0 and the [full T01–T30 objective](<../docs/remediation-status.md>) remains incomplete.
