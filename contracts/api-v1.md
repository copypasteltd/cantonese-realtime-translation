# Product code-build integration contract v0.11

**Current phase is CODE BUILD ONLY. No listener, model, browser, or tunnel may be started without a new explicit user request.** The endpoints below specify code contracts, not running services.

Future authorized loopback http://127.0.0.1:18930; no public listener by default. JSON errors `{error:{code,message,retryable}}`. No credentials in query strings.

## HTTP identity
- POST /v1/auth/register `{email,password,display_name}` → `{user,tenant,csrf}` + HttpOnly SameSite Strict cookie. Personal tenant is derived server-side.
- POST /v1/auth/login `{email,password}` → same. GET /v1/auth/me → same, POST logout with X-CSRF-Token. Password scrypt, no seeded credentials. Registration explicitly local-pilot only until email verification/abuse controls approved.
- POST /v1/auth/client-login `{email,password}` → `{access_token,expires_in,user,tenant}` for separately configured trusted client origins. Bearer only in memory/session storage.
- Cookie mutations require X-CSRF-Token + exact allowed Origin. Bearer mutations require exact allowed Origin when browser supplies one. Explicit native no-Origin allowed only bearer.

## Account-self security

POST /v1/auth/password `{current_password,new_password}` and POST /v1/auth/revoke-all `{current_password}` require current password plus normal authenticated Origin/CSRF rules; success returns `{ok:true,requires_login:true,revoked_credentials,revoked_viewing_invites}`. Atomic account epoch fencing prevents old in-flight verification from issuing credentials. All existing own credentials/track leases and owned-session viewer invites are revoked; peer collectors and content survive. Password/revoke-all/ordinary logout do not send stale Cookie deletion instructions. Full semantics and pending identity work: [account security contract](<account-security-v1.md>).

## Login credentials (not attested devices)

GET /v1/auth/logins?limit=50&after=<optional opaque ID> returns a bounded account-only keyset page of random login_id,kind,nullable created_at,expires_at,is_current plus next_after/scope/device_identity. POST /v1/auth/logins/revoke accepts exactly {login_id,current_password,confirmed:true}; verified success {ok:true,revoked_login_id,requires_login,revoked_tracks,scope:"selected_credential_only"} revokes only that credential and its tracks, preserving other logins/collectors/invitations. Password verification and commit fences, Cookie ordering, explicit six-client interfaces and unfinished identity governance are in the [login inventory contract](<login-inventory-v1.md>).

## Session resources
- GET /v1/capabilities → provider readiness/features (no fake streaming capability).
- POST /v1/sessions `{title,scenario:"conversation"|"meeting",language_pair:"yue-zh-CN"}` owner; GET /v1/sessions lists explicitly visible resources in the selected workspace, with whole-response credential/workspace/session reauthorization after all snapshot awaits.
- GET /v1/sessions/{id} → snapshot `{id,title,tenant_id,version,state,tracks,segments,partial_segments,usage,capabilities}`. Owner, active member with explicit session read scope, or independently authorized invite viewer grant. Non-owner projections omit billing, client identifiers and owner/tenant metadata, and include permissions.
- POST /v1/sessions/{id}/tracks `{source_type:"mic"|"tab"|"system",client_instance:"..."}` → `{track:{id,epoch,lease_generation,sample_rate:16000},stream_token,expires_in:300,ws_url:"/v1/streams"}`. Owner or active member with explicit capture scope; max2 live tracks per session.
- POST /v1/sessions/{id}/tracks/{track_id}/renew `{}` → `{stream_token,expires_in,track_id}`. Same original auth credential hash, active workspace/capture scope and Origin; issuing a pending token alone does not extend the active connection.
- POST /v1/sessions/{id}/complete `{expected_version}` owner/controller idempotent graceful drain; DELETE /v1/sessions/{id} only idle/not draining owner.
- GET /v1/sessions/{id}/export?format=txt|json owner only.
- POST /v1/sessions/{id}/invites `{ttl_seconds}` → `{invite_secret,viewer_path:"/view#invite=..."}`. Secret in fragment exchange not HTTP URL logs.
- POST /v1/invites/redeem `{invite_secret}` → `{viewer_token,session_id,expires_in}`; opaque hashed limited grant. Owner revoke via DELETE /v1/sessions/{id}/invites/{invite_id}.

## Stop-first new-track admission gate

GET/POST /v1/sessions/{sid}/capture-gate requires account read+control. Exact response {session_id,paused,version,scope:"new_tracks_only",requires_explicit_start:true,applies_after_all_tracks_ended:true}; POST {expected_version,paused,confirmed:true} uses an independent safe gate generation, not sessions.version. Mutations require incomplete idle/all-ended/unexpired state and do not extend duration or retention, force-stop sources or resume streams. Creation including idempotency replay rejects paused admission before health and in its insertion transaction. Final snapshots expose only actual Boolean capture_paused and mask capture permission; read/control remain. All six explicit control entries and four native read/start guards now have source implementations; [native controls](<native-capture-gate-controls-v1.md>) remain uncompiled, while live pause/handoff/platform acceptance are unfinished. [Full gate contract](<capture-admission-gate-v1.md>).

## Bounded creation recovery

Authenticated POST session/track creation supports a single optional Idempotency-Key header with24hour user/tenant/route/body binding. Sessions return current authorized resources; only original unconnected created track leases can recover their unchanged token/epoch with actual remaining TTL. Active/expired/ended leases reject409, matching deleted-resource tombstones reject410, foreign scopes remain denied. Clients retain fixed in-memory operations for explicit user retry, never auto-retry or rotate keys on ambiguous expiry. See [full creation contract](<creation-idempotency-v1.md>) for limits, HMAC reconstruction, deletion and process-restart caveats.

## Versioned audio output format

All six current product clients request authenticate.audio_profile="cav1-pcm16le-mono16k-v1". The server replies with an exact seven-field descriptor only for requested known profiles; old clients omitting it retain legacy ready. New clients reject a missing/mismatched descriptor before readiness/PCM upload, with no fallback. Unsupported IDs reject before stream side effects/provider open; post-reap authorization is repeated before superseding prior contexts. GET capabilities advertises format support independently of model readiness. This is output_format_only_not_capture_attestation, not DSP/denoise/VAD/hardware/quality proof. Exact fields and unfinished diagnosis: [output profile contract](<audio-output-profile-v1.md>).

## WSS framing
Binary header40bytes per PRD magicCAV1 v1 flags0 header40 epoch:u32 seq:u64 pts_samples:u64 sample_count:u32 payload_length:u32 reserved0; all header network-byte-order, PCM payload16LE mono16k. Max3200samples/200ms. seq/pts JSON strings. First seq=0 pts=0, exact continuity; dedup same content, conflict differing content. Legacy/default gaps reject; optional [same-lease in-band repair](<same-lease-audio-replay-v1.md>) can fill a bounded application-frame gap only after explicit two-way negotiation. Disconnect/new-epoch recovery remains unfinished.
- First client JSON `{type:"authenticate",token:stream_token,protocol:1}` within5s. Ready `{type:"stream.ready",track_id,epoch,lease_generation,sample_rate:16000,credit_ms:2000,max_batch_ms:100,expires_in:<actual positive seconds <=300>}`. Do not require exactly 300 seconds after network transit. An optional authenticate.audio_replay="same-lease-v1" request plus enabled CAV_AUDIO_GAP_REPLAY yields exact ready.audio_replay limits (100frames/32000samples/2000ms/3attempts); unnegotiated clients receive no added repair controls.
- Binary frames monotonic seq and pts. ACK `{type:"audio.ack",highest_contiguous_seq:"0",accepted_pts_end:"1600",epoch,credit_ms,durability:"volatile-realtime-buffer"}`; accepted is not ASR complete.
- Before expiry, client renews the same track via REST then sends `{type:"reauthenticate",token}` in-band. Server confirms `{type:"stream.reauthenticated",track_id,expires_in}`; epoch and generation remain unchanged. New pending tokens cannot resurrect expired or revoked grants. Renewal failures stop new capture/admission; stream-token expiry may drain accepted work, but security revocation discards queued/private results and closes the old writer.
- Client `{type:"ping"}` → pong, `{type:"end"}` flush/drain; server `{type:"stream.ended",track_id}` when audio accepted/processing final complete. Source stops immediately client-side before awaiting.
- Server events `{type:"asr.partial"|"asr.final"|"translation.final"|"warning"|"session.state",session_id,track_id,event_id,cursor,segment_id,revision,source_revision,start_ms,end_ms,source_text,translated_text,is_final,model_profile_version}`.
- Web and extension use authorized /events polling once per second, decimal-string cursors, limit100, initial/resync snapshots and15second/explicit mutation metadata refresh. Web viewer uses only its scoped grant. Full SSE/WS fanout, disconnect/cross-process audio recovery and runtime performance acceptance remain pending; default-off same-connection repair is separately specified. See [workspace/content contract](<content-workspaces-v1.md>).

Optional online draft MT is default-off behind CAV_ONLINE_DRAFT_TRANSLATION. It uses a separate ephemeral translation_drafts snapshot/events projection and browser-origin translation.partial WS event, no durable cursor/history/export/usage writes. Candidate source is heuristic observed-prefix or max-wait, not a model stable span. Final/revision/authorization invalidation wins; four independent [native draft displays](<native-translation-drafts-v1.md>) now have snapshot-only source with strict revision/prefix binding and separate revisable labels, still uncompiled/runtime-unverified. See [draft contract](<draft-translation-v1.md>) for budget, capacity, timeout and compatibility limits.

## Desktop event-triggered change detection

Windows/macOS now use the unchanged authorized events endpoint as a change trigger during automatic active/upload polling. The fixed read is bounded8MiB/100events/64partials and signed64decimal-string cursors. Quiet validated deltas can skip a full snapshot without refreshing capture authority; initial/resync/events/volatile/15second metadata require the existing actual session GET, accepted before committing the original page cursor. Failed reads do not jump cursors, and accepted-snapshot volatility is retained for a subsequent clear. Android/iOS now have separate [mobile event-change readers](<mobile-event-change-detection-v1.md>) with Stop/final-read ownership. Neither slice is native event-to-caption merging/sharedSDK, SSE/WS fanout or performance proof. [Exact scope and evidence](<desktop-event-change-detection-v1.md>).

## Inference worker contract

Enabled model startup additionally requires [independently pinned local asset/operator approval](<model-asset-policy-v1.md>) with exact purpose/profile and unexpired approval; private health adds sanitized model_policy metadata. Missing/invalid/expired admission keeps503 not_ready. This does not grant human runtime authorization or independently establish legal compliance.
Separate loopback service18931. GET /health returns selected private profile/readiness (Nano streaming=false; separately approved private online adapter may report true). POST /v1/transcribe?start_ms=&end_ms= raw PCM16LE16k → `{source_text,asr_ms,model_profile_version}`; POST /v1/translate JSON `{source_text,terminology?:{version,entries,content_hash}}` → `{translated_text,translation_ms,model_profile_version,terminology_version,terminology_hash}`; source≤2000 characters, terms≤50 and≤4000 combined characters, JSON≤32768bytes. No microphone capture. API authenticates with private X-Inference-Key env. No mock provider allowed in non-test runtime. Cloud API maintains bounded phrase segmentation; pipeline publishes ASR before translation. Default phrase remains explicit. [Public online forwarding](<public-online-pipeline-v1.md>) now connects [private online endpoints](<private-online-asr-v1.md>) only with CAV_ASR_MODE=online and exact positive worker capability. Partial is volatile projection, not history/export/cursor; final persists before final-only MT. Actual Cantonese online model approval, quality and latency acceptance remain pending.

## Opt-in member and role directory pages

The existing authorized members/roles GETs now support page_size<=20, canonical safe-integer after strings and a directory_version content pin. No-query response/mutation shape is unchanged. Paged authorization and rows/hash share one deferred read snapshot; changed directories require409and explicit Load, without retention backfill. The Web panel exposes explicit Previous/Next and invalidates page/row baselines after Save. This is not extension/native paging, organization governance or a large-directory performance guarantee. [Exact contract](<management-directory-pages-v1.md>).

The extension now has separate [session-role page source](<extension-role-pages-v1.md>): explicit20-row adjacent navigation with current loaded-token/pin checks and no original-capability lifetime extension. Native page entries and non-Web member governance remain incomplete; no server API or row CAS changes were needed in0.34.

The four native clients now also have [independent role-page source](<native-role-pages-v1.md>) over this unchanged endpoint: strict20row models, current-object/token advertised-edge checks before operation replacement, original deadline preservation and explicit native navigation. All six role-page entries have source, but member governance/native compilation/platform validation are not thereby complete.
