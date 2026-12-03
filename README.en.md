> Publication branch: **web**. Canonical monorepo paths are retained; other apps/services are omitted. This is code-build-only, not a running/signed/accepted release. Root npm test, npm run build and check:all refer to the full main checkout and are NOT projection-wide validation commands. Use only targeted commands below; shared support/tests may still reference main-only targets.

```text
node tooling/build.mjs --app web
node --test tests/web/*.test.mjs
```

# Web workbench | Cantonese live captions · 0.36.0 source baseline

[简体中文](<README.md>) · **English**

A native HTML/CSS/ESM workbench combines browser microphone capture, authorized caption viewing and session management. **Management lives inside the workbench; there is no separate standalone admin app.** It imports no private code from another app and loads no remote frontend scripts.

> **Delivery boundary: source and static builds, not a production deployment or quality acceptance.** The [implementation status](<docs/implementation-status.md>) records baseline 0.36.0 and **0 of 98 requirements product-accepted**. Existing Node/mock-DOM/no-listener tests are not real speech, browser-layout or model evidence. This publication task additionally permits only a temporary loopback, in-memory, NON-MODEL page demo/media capture—not microphone/tab/system audio, inference, native apps/SDKs/compilation or installation. This documentation edit ran no demo.

## Repository and navigation

[main](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main>) · [docs](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/docs/docs>) · [Web](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/web/apps/web>) · [Extension](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/extension/apps/chrome-extension>) · [Windows](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/windows/apps/windows>) · [macOS](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/macos/apps/macos>) · [Android](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/android/apps/android>) · [iOS](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/ios/apps/ios>) · [server](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/server/services>)

The publication target is `git@github.com:copypasteltd/cantonese-realtime-translation.git`. Component branches and local worktrees are generated from main through the [official publishing workflow](<docs/publishing/README.md>); **do not manually edit code on component branches**. The publisher rebases links in branch-root README render copies; links here are relative to this app directory.

The [central media index](<docs/media/README.md>) records screenshots/videos and their evidence boundaries. Undocumented captures remain **PENDING**. Synthetic text in a page demo is not recognition or quality evidence.

## Actual data flow and authority

```text
Explicit visitor Start → browser microphone → AudioWorklet / mono 16 kHz PCM16LE
  → CAV1 + WSS → API account/tenant/session/track authorization → explicitly configured ASR/MT worker
  → durable finals + volatile source/draft projections → authorized snapshots/events → workbench or viewer
```

Audio originates at the **authorized visitor client**. Servers never open or enumerate sound devices. ToDesk is only a remote-control tool, not an audio source, transport or capture backend. Web currently captures the microphone, not desktop-wide meeting audio; browser-tab capture belongs to the independent extension and desktop loopback to native clients.

| Role | Session capabilities, still checked server-side on each request |
|---|---|
| owner | Session-owner rights; content, editing and export still use their specific checks |
| viewer | read only |
| collector | read + capture for its authorized tracks |
| controller | read + control, **no capture by itself**; a separate collector grant is evaluated separately |
| org_admin | Workspace administration, not automatic transcript/capture/owner access |

Account login uses a same-origin HttpOnly cookie and in-memory CSRF. The read-only `/view` entry clears the invitation fragment before exchanging it for an in-memory grant; it removes capture/management controls and does not load workspaces or export. Invitations are not sent in request URLs or logs. The default server mode remains phrase-based; online partials/drafts require genuinely approved ready configuration. not_ready rejects capture instead of generating demo captions.

## Source map

| Path | Responsibility |
|---|---|
| [Workbench](<apps/web/src/app.mjs>), [HTML](<apps/web/src/index.html>), [styles](<apps/web/src/styles.css>) | Account/view/session entry, capture orchestration and embedded managers |
| [Capture state machine](<apps/web/src/core.mjs>), [track preparation](<apps/web/src/capture-stream.mjs>) | Synchronous source stop, scope fences, SID/TID-bound renewal and bounded drain |
| [API](<apps/web/src/api.mjs>) | Same-origin /v1, CSRF, viewer grant, 15-second timeout and external cancellation |
| [Management client](<apps/web/src/management-client.mjs>), [panel](<apps/web/src/management-panel.mjs>), [directory pages](<apps/web/src/management-directory-pages.mjs>) | Workspaces, members/roles, glossary and retention with explicit loads and CAS |
| [Transcript manager](<apps/web/src/transcript-manager.mjs>), [history model](<apps/web/src/history-page.mjs>) | Read-only machine content, human drafts, history paging, literal search and exports |
| [Account security](<apps/web/src/account-security.mjs>), [login inventory](<apps/web/src/login-inventory.mjs>), [admission gate](<apps/web/src/capture-gate.mjs>) | Password/revoke-all, selected credential revocation and stop-first new-track control |
| [Shared audio](<packages/audio/README.md>), [stream client](<packages/stream-client/src/stream-client.mjs>), [session state](<packages/session-state/README.md>) | Shared contracts copied independently into each app, not cross-app imports |

## User flow, only after separate runtime authorization

1. Sign in through an authorized same-origin HTTPS Web/API deployment. Workspace, existing-session and creation actions remain server-authorized; opening an HTML file is not a working deployment.
2. Explicitly select a workspace/session. Switching first stops local input and clears old captions/drafts, then reconciles the server-selected workspace. Uncertain reconciliation blocks creation/capture.
3. Only with read + capture, unexpired content, open admission and a ready provider, explicitly press Start and handle the browser microphone permission. Physical preparation can precede stream.ready, but **PCM upload cannot precede successful format negotiation**.
4. Inspect actual authorized finals, labelled temporary source/drafts and post-conversion numeric input observations. A level is not speech, successful permission or recognition-quality evidence.
5. **Stop releases the physical source first**, then flushes, awaits sent-audio ACKs, end/stream.ended and bounded drain (default 180 seconds). ACK means volatile ingress acceptance, not finished ASR/MT. Check server state after failure; no lossless-tail promise.
6. Management/history/search/export require explicit buttons. Load/Reload, edit, then confirm Save. A409, uncertain outcome or consumed baseline requires explicit Reload, without automatic retries or overwrites. Cancel stops further client work; **it does not roll back a server write already submitted**.
7. Logout, identity/session changes, pagehide or revocation clear old private state and stop owned sources.403/404/410 are not an offline permission to keep content; ordinary network errors may retain a stale display, never revive expired rights.

## Implemented content and management source

- **Workspaces/members/roles:** workspace creation/switching and membership by existing user ID are present, not a verified invitation/consent workflow. Member and session-role pages contain 20 rows with explicit Previous/Next and a directory pin. Whole pages replace atomically, preserve typed inputs and use row CAS—not the directory hash.409 requires Load, without mixed pages or background reconciliation. See the [directory contract](<contracts/management-directory-pages-v1.md>).
- **History/human edits:** machine and human histories each have 20-row independent cursors and a same-segment pin; latest_human_edit supplies a separate edit baseline. Paging preserves source/translation/reason drafts. Save sends changed fields only, never overwrites machine content. Literal search replaces 50-row pages. Initial legacy unpaged responses ≤200 rows have no paging controls; continuing revisions can repeatedly require Reload. See [history paging](<contracts/transcript-history-pages-v1.md>).
- **Glossary/retention:** tenant terms are readable/admin-writable, session terms owner-writable; ≤50 pairs, ≤80 characters per field, ≤4000 total. null inherits; [] is an empty override. Changes affect future segments, not history. Retention 0..365 days uses its loaded CAS version and requires idle/all tracks ended. Web active-session glossary edits additionally require explicit allow_active.
- **Export:** TXT/JSON/SRT/VTT × machine/reviewed uses an authorized consistent snapshot and X-Result-Version. Unsaved human drafts, partial source and machine translation drafts are excluded. Saved copies are not recalled by server TTL.
- **Account/admission:** password change, revoke-all and selected-login revocation need current-password confirmation. Login pages replace up to 50 rows; random login IDs are not attested devices. read + control users can explicitly load/confirm pause/resume of **new-track admission** while idle/all-ended. This is not live pause, force-stop or lossless continuation. Success/conflict/uncertainty requires Load; Resume does not start capture. See [account security](<contracts/account-security-v1.md>), [login inventory](<contracts/login-inventory-v1.md>) and [capture gate](<contracts/capture-admission-gate-v1.md>).

## Synchronization, drafts and recovery limits

After the initial snapshot, a one-second loop reads ≤100 authorized events; the 60-second/1000-event window falls back to explicit snapshot resync. Metadata refreshes every 15 seconds and after explicit mutations. State caps at 10000 segments; this is not SSE/WS fanout. Temporary source and “machine fast translation · draft · revisable” remain independent volatile projections. Finals win; drafts never enter history/edit/export/usage. Fast drafts default off; heuristic common prefixes are not model-confirmed semantic stability, and actual Cantonese quality/P95 is unaccepted.

Output negotiation is fixed to cav1-pcm16le-mono16k-v1; 16 kHz describes output, not hardware sampling proof. Numeric diagnostics hold at most 4 seconds/64000 samples/256 scalar records, retain no diagnostic PCM and provide no original-audio playback. same-lease-v1 repair defaults off and requires negotiated same connection/track/epoch/lease: ≤2 seconds/100 frames, 3 repairs per connection. It is not disconnect/cross-process/30-second lossless recovery. Session/track creation retries only on another explicit click using the same in-memory key; the 24-hour deadline fails closed, page reload loses the key and there is no crash-durable exactly-once guarantee. See [diagnostics](<contracts/numeric-input-diagnostics-v1.md>), [drafts](<contracts/draft-translation-v1.md>), [audio profile](<contracts/audio-output-profile-v1.md>), [repair](<contracts/same-lease-audio-replay-v1.md>) and [creation idempotency](<contracts/creation-idempotency-v1.md>).

## Privacy, storage and TTL

Transcript text, human drafts, invitation grants and CSRF are not stored in localStorage. Identity/workspace/session generations, request serials and cancellation fence stale results. Original audio is not persisted as a recording object, but authorized PCM crosses the network and bounded server processing buffers—this is not “audio never leaves the device.” Durable captions, human history, account data and metadata use server SQLite. Candidate retention defaults to 30 days, configurable 0..365; **zero days still writes SQLite and keeps completion plus 60 seconds, not RAM-only or immediate physical erasure**. local_sqlite_content deletion does not cover WAL/free pages, backups, object stores or downloaded copies. Regional/legal/provider and full deletion governance remain unfinished; see [retention](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/retention.py>) and [remediation](<docs/remediation-status.md>).

## Build and source checks: source-verified commands, not run here

Use an already available **Node.js 22+**. The [root configuration](<package.json>) is stricter than the older Node 20 declaration in the [app package](<apps/web/package.json>). Run from the repository root; these do not start services or browsers:

```sh
node tooling/build.mjs --app web
node --test tests/web/*.test.mjs
node tooling/code-check.mjs
```

The [coordinator](<tooling/build.mjs>) calls the [app builder](<apps/web/build.mjs>) and separately publishes shared modules into `apps/web/dist`. The local copier alone cannot populate shared on a clean build. Run the unified command only in the complete main checkout, not a component projection. It rebuilds static files and runs broader source/mock suites; Python portions need the project's already provisioned dependencies, not installation here. Commands were **verified by reading source**, not rerun or promoted to new test results for this README edit.

Real use later needs separate authorization, API-served same-origin pages, HTTPS/WSS, strict origins and an approved actual provider. No replacement static server or file:// shortcut is prescribed. The temporary NON-MODEL demo allowance does not authorize recording, inference, native builds or production deployment.

## Remaining work and non-claims

Actual browser layout, 375 px/keyboard/screen-reader/download behavior, real input/acoustics, Cantonese ASR/MT quality and long-running performance remain unverified. Neural VAD/full diagnostics/playback, complete organization consent/enterprise identity, account/backup deletion, subscription fanout, complete recovery and commercial deployment remain unfinished. A source archive is not a deployed site or installer; the four native clients still have no verified EXE/DMG/APK/IPA. Follow the [implementation status](<docs/implementation-status.md>) and [98-requirement ledger](<docs/implementation-ledger.md>), not “source exists, therefore accepted.”
