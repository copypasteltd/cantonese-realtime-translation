> Publication branch: **extension**. Canonical monorepo paths are retained; other apps/services are omitted. This is code-build-only, not a running/signed/accepted release. Root npm test, npm run build and check:all refer to the full main checkout and are NOT projection-wide validation commands. Use only targeted commands below; shared support/tests may still reference main-only targets.

```text
node tooling/build.mjs --app chrome-extension
node --test tests/extension/*.test.mjs
```

# Chrome extension | Cantonese live captions · 0.36.0 source baseline

[简体中文](<README.md>) · **English**

An independent Chrome 116+ Manifest V3 client: native side panel, module service worker and USER_MEDIA offscreen document. The explicitly authorized active browser tab and/or microphone upload as separate tracks. **This is not an injected Web-workbench script and cannot capture desktop Zoom/Teams/WeChat meetings or all system audio.**

> **Source/static package, not a loaded or published extension.** The [implementation status](<docs/implementation-status.md>) records source baseline 0.36.0 and 0 of 98 product requirements accepted. The existing0.11.0 in the [manifest](<apps/chrome-extension/src/manifest.json>) is the extension package version, not a published 0.36 release. Chrome/DOM mocks are not actual permission, worker-sleep, sound or model evidence. This task permits only a local in-memory NON-MODEL Web demo, not loading a real extension, capturing audio, inference, native SDK/App/compilation or installation. This README edit performed none of those actions.

## Repository, branches and media

[main](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main>) · [docs](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/docs/docs>) · [Web](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/web/apps/web>) · [Extension](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/extension/apps/chrome-extension>) · [Windows](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/windows/apps/windows>) · [macOS](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/macos/apps/macos>) · [Android](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/android/apps/android>) · [iOS](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/ios/apps/ios>) · [server](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/server/services>)

Publication target: `git@github.com:copypasteltd/cantonese-realtime-translation.git`. Component branches/local worktrees are generated from main through the [official publisher](<docs/publishing/README.md>); **do not manually edit component-branch code**. Root README copies have their relative links rebased by the publisher, preserving canonical app source paths.

The [central media index](<docs/media/README.md>) records screenshots/recordings and disclosure boundaries. **Real extension loading/native media is PENDING**; a Web demo screenshot is not proof of loaded MV3 or a running native app. No Chrome Web Store release/signature/review or accepted installer is claimed.

## Architecture and actual data flow

```text
Explicit toolbar gesture selects tab / separate visible-panel mic permission
  → offscreen prepares streams and tab playback → Worker fresh rights / track allocation
  → each offscreen track ready → AudioWorklet → mono16k PCM16LE → CAV1/WSS
  → API account/tenant/session/track checks → explicitly approved ASR/MT worker
  → authorized snapshots/events → fixed Worker messages → panel finals/source/drafts
```

The Worker owns REST account authority. Offscreen directly owns its allocated stream tokens, packaged audio/stream client, WSS and independent expiry/stop logic; **the Worker does not proxy raw audio to the server**. The panel holds no account bearer and exposes no arbitrary URL/API proxy. All executable code is packaged, with no CDN scripts; shared modules are copied per app, not imported across apps.

Audio comes only from the **authorized visitor client**; servers never enumerate/open/record sound devices. ToDesk is remote control, not an audio source or transport backend. At most one tab and one mic source become separate tracks, not a mixed source. Tab playback is restored; **microphone audio is never self-monitored**. Desktop system audio belongs to native clients; tabCapture is not a universal meeting SDK.

## Source entry points

| Path | Responsibility |
|---|---|
| [Manifest](<apps/chrome-extension/src/manifest.json>), [service-worker entry](<apps/chrome-extension/src/service-worker.mjs>), [Worker core](<apps/chrome-extension/src/worker-core.mjs>) | MV3 authority, account/directory/fixed API and scoped stop orchestration |
| [Message boundary](<apps/chrome-extension/src/messages.mjs>), [configuration](<apps/chrome-extension/src/config.mjs>) | Exact sender/field/ID/cursor allowlists and origin/stream URL rules |
| [Panel](<apps/chrome-extension/src/sidepanel.mjs>), [HTML](<apps/chrome-extension/src/sidepanel.html>), [CSS](<apps/chrome-extension/src/sidepanel.css>) | Explicit permission/Start/Stop, selection, captions and embedded managers |
| [Offscreen entry](<apps/chrome-extension/src/offscreen.mjs>), [audio/transport core](<apps/chrome-extension/src/offscreen-core.mjs>) | prepare/attach, streams, tab playback, worklet, WSS/renewal/drain |
| [Caption feed](<apps/chrome-extension/src/caption-feed.mjs>), [projection](<apps/chrome-extension/src/caption-state.mjs>) | Authorized polling, durable/volatile separation and stale-scope fences |
| [Content Worker](<apps/chrome-extension/src/transcript-content.mjs>), [content panel](<apps/chrome-extension/src/content-panel.mjs>) | History, human CAS and literal search |
| [Export Worker](<apps/chrome-extension/src/transcript-export.mjs>), [export panel](<apps/chrome-extension/src/export-panel.mjs>) | Bounded receipt/chunks and explicit save |
| [Session management](<apps/chrome-extension/src/session-management.mjs>), [management panel](<apps/chrome-extension/src/management-panel.mjs>), [role pages](<apps/chrome-extension/src/role-pages.mjs>) | Roles, session glossary, retention and 20-row pinned pages |
| [Login inventory](<apps/chrome-extension/src/login-inventory.mjs>), [admission gate](<apps/chrome-extension/src/capture-gate.mjs>) | Selected credential revoke and stop-first new_tracks_only |

## Permissions, account and storage

- Default manifest permissions are only tabCapture/offscreen/storage/sidePanel. No content script, debugger, default host_permissions or external-message entry. Optional HTTP(S) wildcards **are not already-granted access to every site**. “Authorize this address” requests the entered host pattern; the app further binds scheme/host/port.
- Production requires HTTPS/WSS and rejects URL credentials/query/cross-origin streams. After a separately authorized future load, the operator must allowlist Chrome's actual full extension origin/ID in CAV_CLIENT_ORIGINS, never a wildcard. No real ID has been loaded/configured here.
- Only the Worker uses the bearer, retained in TRUSTED_CONTEXTS chrome.storage.session. It never reaches the panel/offscreen, URLs/logs/storage.local. Only non-sensitive backend configuration persists in storage.local. RUN track/status metadata is not stored audio/transcript text.
- viewer=read, collector=read+capture, **controller=read+control without capture by itself**. org_admin is not automatic session-content/owner authority. Effective combined roles come from server checks, not panel-supplied permissions.
- The explicit Web link is token-free/noopener/noreferrer. Web uses a separate cookie login and embeds management in its workbench, not a standalone admin site. The extension has session-management/content source, but non-Web organization-member and tenant glossary writing remain incomplete.

## User flow, after separate extension/capture authorization

1. Build a complete static package with existing Node 22+. Only after separate authorization, load the corresponding dist unpacked in Chrome 116+ developer mode. This README does not claim it was loaded. Inspect the actual assigned ID and configure exact server origins; no automatic installation/store release.
2. Enter/authorize the HTTPS backend and sign in to an existing account. Refresh/Pick/Select workspace/session or create with authority. Scope changes stop local sources and clear old captions/title drafts before GET reconciliation of the server-selected workspace. Do not guess-create after uncertainty.
3. Only a toolbar gesture enables tabCapture.getMediaStreamId, and the tab must remain active. Mic permission needs a separate visible-panel gesture; the temporary probe stream stops immediately. Login/selection does not secretly start capture.
4. Fresh GET rechecks read/capture/expiry/state/provider and capture_paused before per-source allocation. offscreen.prepare may hold streams/restore tab playback but starts no worklet; attach generates/uploads PCM only after each strict ready and exact cav1-pcm16le-mono16k-v1 negotiation. Hardware rate/platform AEC/NS/AGC results remain unknown; 16k output is not hardware proof.
5. Inspect authorized captions/labelled drafts and per-track numeric observations. not_ready rejects without demo captions. Diagnostics hold at most4 seconds/64000 samples/256 scalars, retain/upload no diagnostic PCM and provide no speech/permission/hardware-fault diagnosis or automatic restart.
6. **Stop synchronously releases physical tracks**, flushes and waits for genuine bounded end/drain (default180 seconds), then closes sockets/offscreen. Late grants/connections cannot restore capturing. A shared collector ends only its own tracks, never another owner's session. Auto-complete is limited to owned sessions created by this extension run after confirmed drain. Failed drain/uncertain creation stays pending, not falsely complete.
7. **Closing the panel does not stop offscreen. Press Stop.** Tab closure, source interruption, permission revocation, upload failure or login expiry stops input. After SW restart, runtime contexts/session/track/source must match a capturing source to continue; orphan/prepared/expired contexts release without hidden recapture. Offscreen expiry timers do not depend on an open panel.
8. Load content/policy, edit, then confirm Save. Cancel/close/scope changes stop further local work but **cannot guarantee server POST rollback or recall delivered files**. Current401 clears only its matching credential; 403/404/410 clear the current private resource, not replacement logins.409/uncertainty requires explicit Reload, never background retry.

## Content, roles and policy

- **History/review/search:** fresh owner+read before/after reads, additional edit for Save. Machine/human histories each use20-row independent cursors, same-segment pin and latest_human_edit baseline. Paging preserves source/translation/reason drafts; Save sends changed fields, never overwrites machine content. Changed-history409 locks Save/paging until Reload. Initial legacy unpaged≤200 row responses are compatible without navigation, not a universal200-row history limit. Search pages contain 50 rows. Content JSON≤8 MiB/12 seconds, save JSON≤64 KiB and memory-only load tokens≤5 minutes. Text/drafts/tokens never enter status/storage/offscreen/logs. See [content](<contracts/extension-transcript-content-v1.md>) and [history pages](<contracts/transcript-history-pages-v1.md>).
- **Session management:** explicit owner-only roles/glossary/retention cards, JSON≤1 MiB/12 seconds and save≤64 KiB. Mutations require local/server idle and all tracks ended. Session terms: null=inherited, []=empty override,≤50 pairs/80 characters per field/4000 total. Effective/hash is read-only; future_segments does not rewrite history. Retention0..365 uses its own loaded CAS. Expired policy metadata needs no content GET; immediate-expiry success retains a read-only receipt and clears captions/content/export without a follow-up content GET misreporting failure. See [session management](<contracts/session-management-v1.md>).
- **20-row roles:** validate full scope/pin/integer GET revoked/ordered cursors. Previous/Next accepts only adjacent edges advertised by the current load token. Success rotates the token without extending the original 300-second/auth/content minimum deadline. Paging preserves user/role/action/other drafts and rebinds row CAS; off-page expected_version=0 can still conflict, not prove absence. New-page success resets confirmation; failure/Save freezes navigation/Save until Reload. Old token/cancel/timer cannot clear successors; polling never loads policy. New panel replies require valid paging metadata, not legacy 200-row fallback. See [extension role pages](<contracts/extension-role-pages-v1.md>).
- **Login credentials:** explicit SID-independent 50-row Load/Refresh/Next. Current-password confirmation revokes only the selected credential/tracks, not other logins/collectors/invitations. Random login ID is not device attestation. Passwords never enter state/retry/storage/logs; temporary encoded memory is not physical zeroization. Wrong-password403 preserves the account; success/conflict/uncertainty requires Refresh. See [login inventory](<contracts/login-inventory-v1.md>).
- **Admission:** read+control, not only owners, explicitly Load/confirm Pause/Resume. Only incomplete idle/all-ended sessions qualify. Independent gate CAS requires Reload after success/409/uncertainty. It changes neither duration nor retention, automatically starts nothing and does not force-stop existing sources or implement live pause/handoff. See [capture gate](<contracts/capture-admission-gate-v1.md>).

## Export and explicit save

TXT/JSON/SRT/VTT × machine/reviewed requires fresh read+export, explicit expiry and full account/tenant/SID binding. The Worker retains one≤8 MiB/60-second memory receipt, permits≤5 seconds and ordered32 KiB base64 chunks. Full UTF8/MIME/length/version/SHA validation precedes final fresh-authorized commit, which destroys the receipt. No body in storage/status/offscreen, no new downloads/clipboard permissions.

Where available, Save synchronously opens showSaveFilePicker in the gesture stack, then writes after final authorization. Otherwise an explicitly warned BlobURL/anchor path leaves directory/naming/overwrite/gesture blocking to the browser. Cancel best-effort aborts writers/revokes BlobURLs, not bytes already accepted by a provider. No local-only/atomic-new-file/universal no-overwrite guarantee. Unsaved review, partials and drafts are excluded. See [extension export](<contracts/extension-transcript-export-v1.md>); real browser save, worker sleep/messages and provider behavior remain unverified.

## Synchronization, recovery and privacy limits

One-second authorized polling reads≤100 events, with explicit snapshot resync outside the 60-second/1000-event window. Metadata refreshes every 15 seconds/explicit mutation. State≤10000 segments; the panel renders the latest 100. This is not SSE/WS fanout. Temporary source and “machine fast translation · draft · revisable” are render-only, final-preferred, cleared on empty projections and separate from durable state/cursor/history/usage. Drafts default off; heuristic common prefixes are not model stability. Actual Cantonese quality/P95 remains unverified.

The shared CAV1/ACK/credit/renewal/drain implementation treats ACK as volatile acceptance, not completed ASR/MT. same-lease-v1 defaults off: after negotiation it repairs only the same connection/track/epoch/lease,≤2 seconds/100 frames/3 repairs. It does not provide disconnect/30-second/cross-process lossless recovery. Creation retries require explicit clicks with the same in-memory key and fail closed after 24 hours. Uncertain creation persists only a RUN marker, not key/body/token; SW restart loses the key and reports creation_recovery_required. Stop must not complete an uncertain session; reconcile server resources first. See [repair](<contracts/same-lease-audio-replay-v1.md>), [idempotency](<contracts/creation-idempotency-v1.md>), [diagnostics](<contracts/numeric-input-diagnostics-v1.md>), [drafts](<contracts/draft-translation-v1.md>) and [output profile](<contracts/audio-output-profile-v1.md>).

Authorized PCM crosses the network/bounded worker buffers; this is not device-only offline processing. No original-audio recording object is persisted, but SQLite stores finals/revisions/accounts/metadata. Candidate retention defaults 30 days/configurable 0..365; **zero days still writes SQLite and retains completion plus 60 seconds, not RAM-only**. local_sqlite_content deletion excludes WAL/free pages/backups/object stores/download/provider copies. Regional/legal/full deletion governance remains incomplete; see [retention](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/retention.py>) and [remediation](<docs/remediation-status.md>).

## Build and pure source checks: source-verified, not run here

Use existing Node 22+; no npm-install/remote-script step. From repository root:

```sh
node tooling/build.mjs --app chrome-extension
node --test tests/extension/*.test.mjs
```

The [coordinator](<tooling/build.mjs>) invokes the [app builder](<apps/chrome-extension/build.mjs>) to copy src into `apps/chrome-extension/dist`, then separately publishes shared audio/protocol/stream/session-state modules. The app copier alone cannot fill shared in a clean build. A manifest is not a separate package.json. No CDN code is used; missing shared dependencies refuse capture.

Only the complete main checkout can run the unified source check; component projections do not retain every other client and cannot promise check-all:

```sh
node tooling/code-check.mjs
```

[Extension tests](<tests/extension>) use mock Chrome/MediaStream/WebAudio/strict DOM. Their evidence is source logic/fixtures, not an actually loaded extension. These commands were not executed during this documentation edit; historical counts/remaining work are in the [implementation status](<docs/implementation-status.md>). Loading/running later needs separate approval. The NON-MODEL Web-demo allowance does not expand into tab/mic capture.

## Known gaps

Actual Chrome permissions/playback/echo, worker-sleep recovery, keyboard/IME/screen-reader/responsive layout, file providers/downloads, real networking and Cantonese ASR/MT/long-run quality remain unverified. Complete organization consent/invitations, tenant glossary writing, full workspace/session pagination, deletion governance, neural VAD/playback/full layered diagnostics, full event fanout/cross-connection recovery and store distribution remain unfinished. The four native apps remain not_built with no verified EXE/DMG/APK/IPA. A static extension ZIP is not end-to-end product acceptance.
