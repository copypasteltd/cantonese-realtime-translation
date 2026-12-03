# Content and workspaces integration contract v0.6

> CODE BUILD ONLY. These are implemented code interfaces tested in-process with fixtures; no live service or native integration acceptance is claimed. Existing auth, Origin, CSRF, tenant scope, body limits and model readiness rules still apply.

## Workspace and roles
- GET /v1/workspaces lists active memberships and selected tenant. POST /v1/workspaces `{name}` creates a team; creator org_admin. POST /v1/workspaces/{tenant_id}/select `{}` changes presenting auth credential scope, stops that credential’s existing writers and retires its unused track reservations.
- GET/POST /v1/workspaces/{tenant_id}/members requires org_admin; POST `{user_id,role:org_admin|member|removed,expected_version}` has optimistic CAS and protects the last active admin. IDs refer to existing accounts; full invited-user acceptance/verified onboarding is pending.
- Owner GET/POST /v1/sessions/{sid}/roles: POST `{user_id,role:viewer|collector|controller,expected_version,revoked:false}`. Membership required; admin is not implicit content access. Viewer=read, collector=read+capture, controller=read+control; owner manages roles/exports/deletion.
- GET /v1/sessions rechecks the presenting credential/workspace/membership and every collected session after all snapshot awaits, then reprojects current permissions/live partials in a short no-await transaction. Newly unreadable/expired rows are omitted; a changed credential scope fails rather than returning old-workspace rows.
- Snapshot returns permissions. Non-owner snapshot omits owner/tenant IDs, billing usage and client_instance; both source and translation remain visible. Registered viewer and invite bearer are distinct authentication paths.
- Collector can create/renew only a track bound to their original credential. Controller can complete but not upload. Member/role removal stops new reads/uploads. Logout stops that person’s existing writers, not another collector in the same team; other independent credentials remain valid for future login use.

## Stop-first capture-admission policy

Owner or explicit read+control controller can use the [separate versioned capture gate](<capture-admission-gate-v1.md>) after all tracks end. Pause only refuses NEW tracks; it does not stop peers or change the recording-state enum. Resume requires a new explicit Start and does not grant capture permission by itself. Snapshot capture_paused is public bounded metadata; gate version/audit require control. Existing content, retention and role scopes remain separate.

## Terminology
- GET/POST /v1/glossary: active members read, org_admin writes; POST `{expected_version,entries:[{source,target}]}`.
- Owner GET/POST /v1/sessions/{sid}/glossary: session entries=null inherits tenant, [] explicitly empty; POST `{expected_version,entries,allow_active:false}`. Active updates require allow_active:true and apply only to subsequently enqueued phrases.
- Limits: 50 entries, each source/target 1..80 characters, combined≤4000 characters; NFKC/casefold only for duplicate detection, never rewrite the stored source text.
- Effective context `{version:"tenant1/session2",entries,content_hash}` is fixed at phrase enqueue. Segment snapshot exposes term_profile_version/hash, not term contents to viewers. History remains immutable while parent exists; deleting session content removes session term history.
- Private translate body accepts `{source_text,terminology?:{version,entries,content_hash}}`; JSON request cap32768 bytes, source≤2000chars. Untrusted term data stays in user JSON, never system instructions. Response includes terminology_version/hash. Profile is the explicitly selected phrase or online adapter profile; MT itself remains non-streaming. Online context is fixed on first observed segment text, not partial translation.

## Transcript history and export
- Owner GET /v1/sessions/{sid}/segments/{seg}/history returns immutable machine snapshots and human edits. GET/POST /.../edits; POST `{expected_edit_version,source_text?,translated_text?,reason?}` append-only CAS, version conflict409. Machine source_text/translated_text never overwritten.
- Snapshot decorates reviewed_source_text/reviewed_translated_text/human_edit_version separately. Viewer projection omits human author/raw edit metadata. No meeting-wide permission to edit or download is implied by read scope.
- Owner GET /v1/sessions/{sid}/search?q=&limit=&offset uses literal bounded matching across machine and latest human fields (limit≤100).
- Owner GET /v1/sessions/{sid}/transcript/export?format=txt|json|srt|vtt&edition=machine|reviewed reads one DB snapshot, max10000 segments, X-Result-Version hash. Timecodes are segment boundaries, not word alignment; markup/newlines/arrows are escaped for subtitle formats. Old /export txt/json remains compatible.

Windows/macOS now have independent [explicit export/save-copy source](<desktop-transcript-export-v1.md>) using these eight combinations, bounded download validation and fresh permission checks after destination choice. This is uncompiled source, not native/network/filesystem acceptance; extension now also has [bounded worker/panel export source](<extension-transcript-export-v1.md>), while Android/iOS have [provider-copy export source](<mobile-transcript-export-v1.md>), all runtime-unverified. Windows/macOS now also have [owner history, human CAS and literal-search source](<desktop-transcript-content-v1.md>); Android/iOS have corresponding [mobile content source](<mobile-transcript-content-v1.md>); extension now has [corresponding content source](<extension-transcript-content-v1.md>); [version-bound history paging](<transcript-history-pages-v1.md>) is now source-integrated across six clients; runtime acceptance remains unfinished.

## Retention and deletion
- Owner GET/POST /v1/sessions/{sid}/retention; POST `{retention_days:0..365,expected_version}` only idle. Default30days is a local pilot candidate, not an approved commercial contract. Zero=completion-lifetime TTL +60s grace, not zero-disk or RAM-only transcripts.
- Expired content returns410 for all snapshot/events/history/search/export/glossary/track admission paths. Policy metadata remains owner-readable after expiry so the owner can delete content.
- DELETE /v1/sessions/{sid} or /content requires idle; returns finite-scope deletion receipt. GET /v1/deletions/{receipt_id} scoped owner/tenant. Deletes invitations, grants and local DB content cascade while aggregate usage ledger remains.
- Receipts attest local_sqlite_content logical deletion only; backups, WAL/free pages, external exports and future object storage remain needs_contract. No original recording storage or backup erasure is claimed.
- Sweep is bounded50 using the existing future maintenance path, no separately started daemon; expired live sessions block new admission and drain, then delete only after idle.

## Incremental authorized polling
- GET /v1/sessions/{sid}/events?after=decimal&limit≤100. Cursor canonical signed64-range decimal string.
- after=0/missing returns empty events + snapshot/current cursor; stale/unknown/over-window returns resync_required + snapshot. Exact resource authorization and expiry rechecked after snapshot await.
- Web and Chrome extension consume this contract through shared SessionEventFeed: first/resync snapshot, exact cursor order,100events/page,10000segments/client,15second metadata refresh plus explicit mutation refresh. Extensions retain bearer only in SW.
- Each snapshot/events response additionally carries replace-only partial_segments latest source per authorized live track. These rows are in-memory only, no durable cursor/history/search/edit/export/billing. Empty or missing clears prior projection; Web/extension keep them separate from durable segments and suppress known finals. See [public online contract](<public-online-pipeline-v1.md>).
- Per-session60second/1000-event window; persisted asr.final/translation.final/known warning and real state changes. This is not SSE/WS fanout, and pure transient failures may not be replayable. Repeat revision at snapshot boundary is possible; clients must merge idempotently.

## Session-owner management clients

Extension and four independent native clients now have explicit role/session-glossary/retention source controls, described in the [session-management contract](<session-management-v1.md>). They use card-loaded CAS versions, fresh owner authorization, bounded JSON and retained conflict drafts with no automatic writes/retries. Retention metadata GET remains readable after expiry and an immediately expired successful policy write keeps only a scoped read-only receipt. This does not add non-Web workspace members/admin UI, tenant glossary writing, directory pagination or deletion governance. Native build/browser/platform acceptance remains unverified.

## Evidence boundary
Mock/temporary SQLite and no-listener ASGI only. Team/content APIs have Web management UI, and extension plus all four independent native source clients have workspace/session selection; native compilation/decoder/device validation, extension real-browser content interaction and large-history/concurrent paging acceptance, managed backup/region contracts, verified signup, enterprise SSO, production HA and true streaming model are still incomplete.
