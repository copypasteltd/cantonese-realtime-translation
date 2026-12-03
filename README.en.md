> Publication branch: **macos**. Canonical monorepo paths are retained; other apps/services are omitted. This is code-build-only, not a running/signed/accepted release. Root npm test, npm run build and check:all refer to the full main checkout and are NOT projection-wide validation commands. Use only targeted commands below; shared support/tests may still reference main-only targets.

```text
# Native SDK/toolchain builds remain unverified; inspect the app README and capabilities.
```

# macOS | Cantonese live captions · 0.36.0 source baseline

[简体中文](<README.md>) · **English**

Independent SwiftUI microphone / system dual-track client. This directory owns its entry, permissions, capture, protocol adapter and build configuration; it imports no private implementation from another app.

> **not_built / runtime-unverified: source, not an accepted native application.** [Capabilities](<apps/macos/capabilities.json>) and [implementation status](<docs/implementation-status.md>) distinguish source checks from native compilation, JSON decoder/UI/device execution and Cantonese quality. 0.36.0 is the product source baseline, not a claim that all native bundle versions changed. **0 of 98 requirements are product-accepted.** The task's additional local NON-MODEL Web demo permission does not authorize this SDK/compiler/App, installation, audio or models. This documentation edit executed none of them.

## Repository, publication and media

[main](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main>) · [docs](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/docs/docs>) · [Web](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/web/apps/web>) · [Extension](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/extension/apps/chrome-extension>) · [Windows](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/windows/apps/windows>) · [macOS](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/macos/apps/macos>) · [Android](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/android/apps/android>) · [iOS](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/ios/apps/ios>) · [server](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/server/services>)

Target: `git@github.com:copypasteltd/cantonese-realtime-translation.git`. Component branches and local worktrees are generated from main by the [official publishing workflow](<docs/publishing/README.md>); **do not manually edit component-branch code**. The publisher rewrites links in root README render copies; this document links actual app-relative paths.

The [central media index](<docs/media/README.md>) is the screenshot/video evidence entry. **Native capture for this app is PENDING.** A Web demo or design image is not a running WPF/SwiftUI/Android screenshot. There is no verified **DMG / notarized .app**, nor a cross-platform accepted EXE/DMG/APK/IPA set.

## Architecture and audio boundary

Native SwiftUI, Swift actors and URLSessionWebSocketTask, without WebView or third-party runtime dependencies. The [workspace model](<apps/macos/Sources/WorkspaceModel.swift>) separately orchestrates permissions, sources and networking. System audio uses ScreenCaptureKit capturesAudio on macOS 13+; microphone capture uses independent AVAudioEngine on13/14, with an explicit separately routed SCK microphone option on15+ behind availability guards. Source checkboxes default to both selected, **but explicit Start is still required**. Login, creation and polling open no source; all selected tracks must pass strict ready before capture. The SCK filter needs Screen Recording permission but registers/retains/uploads no screen-image output. Default playback/device/mute settings are unchanged.

```text
SCK system / AVAudioEngine or explicit SCK15mic → per-source AVAudioConverter / mono /16k PCM16LE → separate CAV1/WSS
  → server account/tenant/session/track authorization → explicitly approved ASR/MT worker
  → durable finals / volatile source and drafts → authorized events + actual snapshot → native UI
```

[Native capture](<apps/macos/Sources/NativeCapture.swift>) and the [converter](<apps/macos/Sources/PCMConverter.swift>) retain one AVAudioConverter/tail per source, with 20 ms/320-sample frames and no Task per buffer. Inputs over 250 ms, nonfinite samples, format changes or source-time discontinuity over 50 ms fail closed. Pending+unacknowledged audio caps at 12 seconds per track, in-flight at 2 seconds; 4-second ready, 15-second independent watchdog and 180-second drain remain source rules only.

Audio always originates at the **authorized visitor client**. Servers never enumerate/open/record sound devices. ToDesk is remote control, not this product's source or transport backend. Even a local diagnostic requires separate future capture authorization; it discards PCM and allocates no network track. It is not playback, neural VAD or full diagnostics.

## Source entry points

| Module | Path |
|---|---|
| Native UI / API / track | [UI](<apps/macos/Sources/App.swift>) · [API](<apps/macos/Sources/NativeAPI.swift>) · [stream](<apps/macos/Sources/NativeStream.swift>) |
| Workspace/session | [Directory](<apps/macos/Sources/WorkspaceDirectory.swift>) |
| History, review, search, export | [Content](<apps/macos/Sources/TranscriptContent.swift>) · [Export](<apps/macos/Sources/TranscriptExport.swift>) |
| Roles, glossary, retention | [Values](<apps/macos/Sources/SessionManagement.swift>) · [Panel/model](<apps/macos/Sources/SessionManagementModel.swift>) · [20-row role pages](<apps/macos/Sources/RolePages.swift>) |
| Account/admission | [Login inventory](<apps/macos/Sources/LoginInventory.swift>) · [Capture gate](<apps/macos/Sources/CaptureGate.swift>) |
| Captions/sync | [Projection](<apps/macos/Sources/CaptionProjection.swift>) · [Volatile drafts](<apps/macos/Sources/TranslationDraft.swift>) · [Change feed](<apps/macos/Sources/CaptionChangeFeed.swift>) |

## User flow and permissions, only after separate authorization

1. Sign in to the approved API origin. Bearers remain in memory; passwords never enter URLs/logs/preferences. Production requires HTTPS/WSS, no redirects/cross-origin ws_url or TLS bypass. Only explicit loopback development HTTP/WS is allowed.
2. Explicitly Refresh/Pick/Select a workspace and existing session, or create an authorized session. Each metadata list caps at 200 rows, without automatic selection. Switching clears captions/drafts/pending keys and stops sources before one POST and real GET reconciliation. Uncertainty blocks session/track creation until explicit refresh. See the [directory contract](<contracts/desktop-workspace-directory-v1.md>).
3. viewer has read; collector has read+capture; **controller has read+control, not automatic capture** (a separate collector grant is separate). org_admin is not automatically session owner/content reader. Owner/read/edit/export rights are checked per request; UI availability is not authority.
4. Deployment requires macOS 13+, with OS microphone and Screen Recording authorization as applicable. Permission, source-release and network states are separate; TCC, sandbox and revocation behavior have not run on macOS hardware. Start performs fresh full-scope/read/capture/state/expiry/capture_paused/provider validation. No upload before negotiated output readiness. not_ready rejects, never substitutes fixture captions.
5. Stop synchronously seals input, stops the AVAudioEngine tap and requests SCK stopCapture, then flushes tails and awaits ACK/end/drain. SCK release is reported separately; unconfirmed release blocks another Start. Closing a window cannot promise final drain—Stop first. macOS retains a real final snapshot refresh through its single-flight wait, not a fabricated completion. ACK means volatile ingress acceptance, not completed ASR/MT; unconfirmed tails are reported. Renewal/reauthentication remains active during drain, not an unlimited-session or auto-reconnect guarantee.
6. Explicit Load precedes content/policy editing and confirmed Save; login/render/polling never automatically loads policy cards or saves drafts. Cancel cannot promise server rollback. Identity/workspace/session/Stop/relevant background/close hooks clear private scope before asynchronous cleanup. Old nonce/generation callbacks cannot affect a replacement account or unlock a successor. Current credential 401 precedes ordinary cancellation; 403/404/410 cleanup is current-resource-scoped, not a reason to erase a new login.

## Content, export and account management

- **History/review:** owner+read for explicit loads, additional edit for Save. Machine text stays read-only; human source/translation/reason are separate, changed-only CAS. Machine/human history each has 20-row independent cursors and a same-segment pin; latest_human_edit supplies an independent CAS baseline. Paging preserves drafts and replaces only one page.409/Save/uncertain or failed transitions freeze Save/navigation until Reload. Initial legacy unpaged≤200 row replies have no paging controls. Literal search replaces 50-row pages. Responses≤8 MiB and request JSON≤64 KiB are source limits, not native-decoder/large-history validation. See [content](<contracts/desktop-transcript-content-v1.md>) and [history paging](<contracts/transcript-history-pages-v1.md>).
- **Export:** Explicit TXT/JSON/SRT/VTT × machine/reviewed uses NSSavePanel followed by read+export/expiry revalidation. The target must be new, extension-matching, without alias/symlink ancestors and volumeIsLocal==true; file:// alone is not local-volume proof. Only user-selected-file sandbox access is added, not full-disk/download-folder access. Data.write(withoutOverwriting) refuses existing files; failure can leave an incomplete new file and separate sync software may copy it. Fresh read+export, explicit expiry, strict UTF8/MIME/length/X-Result-Version and a separate payloadSHA are required. Partial source, translation drafts and unsaved review text are excluded. Cancel/scope replacement invalidate old receipts, not copies already delivered. See the [export contract](<contracts/desktop-transcript-export-v1.md>).
- **Session management:** separate owner cards grant/revoke roles, edit inherited(null)/empty([]) session glossary, show effective/hash/future_segments, and CAS-save retention 0..365. Mutations require local/server idle and all tracks ended; completed sessions cannot change glossary. Polling preserves drafts/loaded versions. Management JSON≤1 MiB, 15-second requests and actual save JSON≤64 KiB. Retention metadata remains readable without a content GET after expiry; immediate-expiry success retains only a validated read-only policy receipt and clears content/export, rather than misreporting success as failure. See [session management](<contracts/session-management-v1.md>).
- **Login inventory:** explicit Load/Refresh/Next independent of SID,≤50 rows. Current-password confirmation revokes only the selected credential/its tracks, not other logins/collectors/viewing invitations. Random login IDs are not attested devices; legacy creation time can be unknown. Wrong-password403 does not log out the account; passwords/retry bodies are not retained. Password/revoke-all remains a separate [API/Web feature](<contracts/account-security-v1.md>), not native password recovery/SSO. See [login inventory](<contracts/login-inventory-v1.md>).
- **Admission gate:** independent read+control Load/confirmation/Save/Cancel, without owner/model-readiness prerequisites. Pause/resume is new_tracks_only for incomplete idle/all-ended sessions:128 KiB response, 4096-byte request, 15 seconds and its own≤300-second baseline. Dispatch and verified receipt invalidate old capture hints; an actual fresh session GET must authorize capture again. Resume never starts input. Success/conflict/uncertainty requires Reload. This is not live pause, force-stopping peers, handoff or lossless recovery. See [native gate controls](<contracts/native-capture-gate-controls-v1.md>).

## 20-row role pages, original deadline and CAS

The actual role card uses a fixed page_size=20 GET from after=0 and only advertised Previous/Next edges plus directory_version. Full scope,≤20 rows, actual integer GET revoked 0/1 (separate from POST Boolean), unique user+role keys, ordered cursors, pin and boundaries validate before publication. Legacy 200-row parsers are compatibility helpers, not a failed-page fallback or silent truncation.

Current loaded object/token, card/scope, original deadline and advertised edge validate before cancelling another owner, rotating a nonce or issuing HTTP. Paging retains typed user/role/grant-revoke and other-card drafts. Successful publication rebinds the same key to the new page row or explicit off-page expected_version=0 (**zero is not absence proof and can conflict**), then requires new confirmation. Directory hash is not row CAS. Failed/cancelled/conflicting/uncertain transitions and Save leave copyable fields but freeze Save/navigation until Reload. No hidden GET/retry/optimistic permission update.

Paging **never renews the original maximum 300 seconds**; earlier known content expiry only shortens it. macOS additionally clamps to its already known bearer expiry and captures earlier cached content expiry before fresh reads. A later longer expiry cannot erase that minimum. The0.36 correction rechecks immediately before role POST dispatch; crossing the cap during fresh authorization prevents POST and requires Reload. Server credential expiry/current 401 remains authoritative. A validly dispatched write can commit and return a read-only receipt late; retaining it neither restores the usable baseline nor implies rollback. Local Cancel/expiry cannot undo a committed server write. See [native role pages and 0.36 correction](<contracts/native-role-pages-v1.md>); source/finite-clock references are not real suspension/timing guarantees.

## Captions, events and transport limits

Whole native snapshots validate before atomic replacement. Durable/live projections are separate:≤100 tracks/10000 durable/64 partials, rendering the latest 200 finals plus labelled temporary source. Independent drafts cap at 64 rows/2000 codepoints per text with 13 required fields, exact current-source key/revision/time/literal-prefix binding and final precedence. Missing/Stop/completion/drain clears them. “Machine fast translation · draft · revisable” defaults off, is not model stability, and never enters history/search/export/cursor/usage.

Active polling first reads≤100 events/8 MiB; initial/resync/change/volatile projections/15-second metadata trigger a real GET. Only accepted snapshots commit the original event cursor; quiet pages renew no capture authority. This is change detection, not an incremental caption reducer, full SDK or SSE/WS fanout. Zero-head/live cases can still read full snapshots. See [change detection](<contracts/desktop-event-change-detection-v1.md>), [projection](<contracts/native-caption-projection-v1.md>) and [native drafts](<contracts/native-translation-drafts-v1.md>).

CAV1 uses a 40-byte big-endian header and mono16k PCM16LE payload, continuous zero-based seq/PTS. Authenticate requests cav1-pcm16le-mono16k-v1 and requires an exact ready descriptor before upload, without legacy fallback. ACK validates epoch/seq/PTS; credit subtracts samples in flight past its watermark. Ping is about 5 seconds with per-track renew/reauth; renewal is normally 240 seconds, still subject to actual server authorization. There is no cross-connection/epoch/lease repair; native clients do not negotiate browser same-lease-v1. Creation keeps a fixed in-memory key for explicit retries only, fails closed after 24 hours and cannot invent recovery after restart. See [output profile](<contracts/audio-output-profile-v1.md>) and [creation idempotency](<contracts/creation-idempotency-v1.md>).

## Privacy, storage and TTL

[privacy declarations](<apps/macos/Info.plist>) and [sandbox entitlements](<apps/macos/permissions.entitlements>) declare source/network boundaries; system audio settings are unchanged. Native bearers, private text/review drafts/role-page baselines stay out of preference files, URLs and logs. Best-effort memory clearing is not OS/JVM/Swift physical zeroization. Authorized PCM crosses the network and bounded worker buffers. No original-audio recording object is persisted, but finals/revisions/accounts/metadata use server SQLite. Candidate retention defaults to 30 days/configurable 0..365; **zero days still writes SQLite and retains completion plus 60 seconds, not RAM-only**. local_sqlite_content deletion excludes WAL/free pages, backups, object stores and saved/provider copies; regional/legal/physical-erasure guarantees remain unfinished. See [retention](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/retention.py>) and [remediation](<docs/remediation-status.md>).

## Build: future separate authorization, not run here

Requires already provisioned macOS and **Xcode 16+/macOS 15+ SDK**, while deployment remains13. The [SwiftPM manifest](<apps/macos/Package.swift>) uses tools 5.9/Swift 5 with no external packages. The [packager](<apps/macos/build.sh>) checks Darwin/SDK, assembles an .app, copies privacy plist/entitlements and performs only local ad-hoc codesign/verification; it does not launch. After separate authorization, from repository root:

```sh
cd apps/macos
swift test
swift build -c release
bash build.sh
```

The authored [Swift tests](<apps/macos/Tests/ProtocolTests.swift>) have not run. A SwiftPM executable is not a signed .app; ad-hoc packaging is not Developer ID signing, notarization, DMG or commercial distribution. Intel/Apple Silicon builds and actual OS behavior remain unverified.

## Source-only checks without native toolchains

Run below from the **complete main checkout root**. Component projections provide only targets actually retained there, not the cross-client unified suite. Commands were verified from source/configuration, **not executed for this documentation change** and not promoted from old results. Use existing Python and Node 22+ for Node entries; install nothing:

```sh
python -B apps/macos/check_static.py
python -X utf8 -B -m unittest discover -s tests/native -p "test_macos_*.py" -v
bash -n apps/macos/build.sh
```

Entry evidence: [check_static.py](<apps/macos/check_static.py>) · [role-page checks](<tests/native/test_macos_role_pages.py>) · [deadline checks](<tests/native/test_macos_role_deadlines.py>). These inspect text, synthetic JSON/PCM fixtures and independent Python oracles; **they do not execute C#/Swift/Kotlin, platform JSON libraries/UI, network, audio or models**. Consult the [implementation status](<docs/implementation-status.md>) for the historical integrated baseline, not a new rerun.

Component projections keep `services/api/content.py` solely as a read-only protocol/source-contract fixture used by existing Windows checks, together with shared finite test fixtures. It does not turn a native branch into a deployable server; the complete server source lives on main/server.

## Remaining implementation and validation

Native compilation/dependency ABI, signing/notarization/store distribution, actual permissions/devices/save providers/network, cancellation/background timing, keyboard/IME/accessibility/layout, long-run performance/power and real Cantonese quality/P95 remain unverified. Organization consent/invitations, non-Web tenant glossary writing, complete workspace/session paging/deletion governance, full event fanout/recovery, full diagnostics/neural VAD and fast/quality model tiers remain unfinished. Not all remaining work is merely blocked by runtime restrictions. **No verified DMG / notarized .app is delivered; all four native targets remain not_built.**
