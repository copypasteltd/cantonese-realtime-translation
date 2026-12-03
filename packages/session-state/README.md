# Scoped captions and authorized incremental polling

These shared pure modules start no listener, browser, device or timer. Root builds publish the same bytes into each client’s own dist/shared directory.

- [session-state.mjs](<src/session-state.mjs>) merges machine revisions by session/track/segment identity; newer source invalidates obsolete translation. Human editions use a separate edit-version clock and are not model source aliases.
- [event-feed.mjs](<src/event-feed.mjs>) exposes SessionEventFeed with reset({sessionId,scope}), poll(request), refreshSnapshot(request), destroy(). The caller owns cadence and authorization.

## Incremental contract

`poll(request)` issues one scoped `/v1/sessions/{sid}/events?after=<decimal>&limit=100`. Calls are single-flight. Cursors remain strings with BigInt comparisons within signed64 range, never JS Number. First/over-window pages require a snapshot; a snapshot cannot mix a returned event batch. Pages validate atomically before cursor/value commit, enforce scope/order/row/segment limits and reject skipped unreturned cursor ranges. State is bounded to10000segments and100events/page.

The server may include a revision in a snapshot before its conservative cursor. Repeated model revisions merge idempotently. This is **bounded incremental polling, not SSE/WS fanout or audio replay**. Expired60second/1000-event windows cause explicit snapshot resync, not invented event recovery. Pure transient warnings may lack a persisted event.

`refreshSnapshot` replaces metadata/permissions while keeping the accepted event cursor; it merges newer model/human revisions already seen during its await and cannot undo a newer session-state version. Web/extension schedule metadata checks every15seconds and after explicit mutations. Metadata not represented by events can therefore lag until that refresh; server authorization still protects every read and capture admission.

Changing account/workspace/session scope aborts old pending read and makes its late result/error inert even if cancellation is ignored. 401/403/404/410 resets content before invoking onInvalidate/onError. Ordinary network/malformed pages keep previously accepted state and never advance cursor. Local cancellation cannot revoke bytes already delivered or undo committed server mutations.

## Volatile partial projection

Snapshots and each events envelope may include partial_segments (≤64unique tracks). It is a replace-only current projection stored separately from durable segments; it never advances cursor or consumes the durable history budget. Missing/empty clears, known finals suppress stale partials, and validation is atomic with the page. A separate projectionSerial prevents old metadata from restoring a partial after a newer same-cursor poll or clear. Web/extension combine copies only for rendering; partials do not enter history/edit/export. Scope/reset/authorization invalidation clears both domains. See [public online contract](<../../contracts/public-online-pipeline-v1.md>) for limits and mock-only evidence.

## Tests

```text
node --test packages/session-state/test/*.test.mjs
```

Fixtures cover cursor precision, ordering, replay/resync, scope abort, atomic rejection, bounded rows, metadata races, source/human clocks and deterministic generated page sequences against latest-revision invariants. No added PBT dependency, model, server or browser was used. These tests are not runtime throughput or reliability evidence.
