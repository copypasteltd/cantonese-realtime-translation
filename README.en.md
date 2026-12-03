# Documentation hub

[简体中文](<README.md>) · [Complete source and project home (main)](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main>)

![Product screenshot overview](<docs/media/previews/product-overview.png>)

*A composite of actual Web/admin pages and the extension sidepanel harness. This is a NON-MODEL demo with synthetic caption text, not model recognition output. The harness is not actual MV3 runtime.*

> **0.36.1 is public with 6 Release assets; the current source check records 3098 assertions.** Six clients have independent source, four native targets remain **not_built**, product acceptance is **0/98**, and overall T01–T30 remediation is incomplete. [Download Release](<https://github.com/copypasteltd/cantonese-realtime-translation/releases/tag/v0.36.1>) · [Publication verification](<docs/releases/v0.36.1-verification.json>).

## Start here

| Goal | Reading path |
| --- | --- |
| Understand clients, authorization and caption data flow | [Architecture](<docs/architecture/README.en.md>) |
| Check implementation, evidence and limitations | [Implementation status](<docs/implementation-status.md>), [98-requirement ledger](<docs/implementation-ledger.md>) |
| Continue unfinished work | [T01–T30 remediation ledger](<docs/remediation-status.md>), [evidence-bound handoff](<docs/remediation-handoff.md>) |
| Read requirements without mistaking plans for delivery | [PRD V0.1](<docs/requirements/PRD-V0.1.md>), [requirements inventory](<docs/requirements/requirements.json>) |
| Maintain safe one-repository/multi-branch publication | [Publishing and maintenance](<docs/publishing/README.en.md>) |
| Read media provenance and honest evidence labels | [Demo media index](<docs/media/README.en.md>) |
| Read version/publication evidence | [Release index](<docs/releases/README.en.md>), [0.36.1 release notes](<docs/releases/v0.36.1.md>), [initial-publication preparation history](<docs/releases/0.36.0-publication.en.md>) |

**Evidence order:** actual source and versioned contracts define behavior; implementation status, individual ledgers and the current check report define validation coverage; this hub and publication pages summarize it. Read earlier README/contract statements alongside later increments on the same topic. An old paragraph cannot alone disprove newer source, and newer source cannot alone establish platform acceptance. Detailed baseline ledgers linked above are currently Chinese; this English hub does not imply they have been translated.

## Six independently owned clients

| Client | Capture scope in source | Evidence boundary | Authoritative main documentation |
| --- | --- | --- | --- |
| Web | Explicit visitor microphone authorization; separate read-only viewer never captures | Independent static build and logic/mock-UI tests; separately attached current captures are NON-MODEL demos | [Web README](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/web/README.md>) |
| Chrome extension | User-selected browser tab plus separately authorized microphone, not desktop-meeting/system-wide capture | MV3 source/static package and mocks; a sidepanel harness is not actual MV3 runtime | [Extension README](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/chrome-extension/README.md>) |
| Windows | Selected WASAPI microphone/render-loopback tracks, not per-process isolation | C# source/reference assertions; no native build, signing or device validation | [Windows README](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/windows/README.md>) |
| macOS | AVAudioEngine microphone and ScreenCaptureKit system audio, subject to OS/permissions | Swift source/reference assertions; no native build, notarization or device validation | [macOS README](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/macos/README.md>) |
| Android | This app's microphone and a user-started foreground service, not universal call/cross-app capture | Kotlin source/static assertions; no SDK build, signing or device validation | [Android README](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/android/README.md>) |
| iOS | This app's microphone; no background-audio, call or system-wide capture | Swift source/static assertions; no Xcode build, signing or device validation | [iOS README](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/ios/README.md>) |

Clients do not import another app's private source, entry points, permissions or build output. Shared protocol, audio primitives, stream-client and state code belongs in [packages on main](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/packages>). Native adapters remain independent implementations; reference vectors do not mean they were compiled or executed.

## Services and contracts

- [API README](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/README.md>), [API Settings](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/settings.py>): single-process SQLite workspace pilot, identity, selected tenant, session/track authority, content and metering.
- [Inference-worker README](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/inference-worker/README.md>), [worker configuration](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/inference-worker/inference_worker/config.py>): private adapters and independent ASR/MT capacity; both default disabled. Not-ready rejects rather than fabricates. Servers never open/enumerate audio devices.
- [API/CAV1 contract](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/api-v1.md>), [output profile](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/audio-output-profile-v1.md>): 40-byte header, PCM16LE/mono/16 kHz, bound grants and strict ready validation.
- [Public online pipeline](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/public-online-pipeline-v1.md>), [translation drafts](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/draft-translation-v1.md>), [same-lease gap repair](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/same-lease-audio-replay-v1.md>): phrase by default; online requires explicit selection/matching readiness; drafts and replay default off.
- [Workspaces/content](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/content-workspaces-v1.md>), [history pages](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/transcript-history-pages-v1.md>): durable machine finals, human-edit CAS, literal search and controlled exports.
- [Management pages](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/management-directory-pages-v1.md>), [extension role pages](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/extension-role-pages-v1.md>), [native role pages/0.36 correction](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/native-role-pages-v1.md>): one 20-row current page, original deadline, current-row CAS and explicit reload.
- [Account security](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/account-security-v1.md>), [login inventory](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/login-inventory-v1.md>), [model asset approval](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/model-asset-policy-v1.md>): credentials are not attested physical devices; pinned technical admission is neither legal clearance nor runtime authorization.

## Build/check without services

Run from the **complete main source worktree root**, using existing Node 22+ and a Python environment meeting the [root project dependency requirements](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/README.md>). The docs branch is not a complete build workspace.

~~~text
node tooling/build.mjs
node tooling/check-workspace.mjs
node tooling/code-check.mjs
~~~

The [root builder](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/build.mjs>) builds only Web/extension and separately publishes shared modules; it does not compile native targets. The [unified checker](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/code-check.mjs>) runs static, mock and no-listener tests, forcing the runtime flag to 0 in test children. It is not real-browser, audio, TLS, model or native-build acceptance. Report missing tools/dependencies; do not auto-install them.

## Runtime gates

The default is **CODE BUILD ONLY**. API operation, microphone/tab/system audio, inference, native apps/compilers/SDKs, installations and public demo services require explicit authorization and the applicable gates. Docker/WSL/virtualization are forbidden. Non-model page demos are limited to temporary loopback services, in-memory databases and page-media capture; they grant none of those runtime permissions. Stop owned demo/recording processes and close unused task tabs afterwards without disturbing unrelated programs.

**CANTO_RUNTIME_AUTHORIZED=1 is only an accidental-start guard, not human permission.** Documentation, builds, captures and a public Release do not authorize real audio, models or native runtime.

## Interpreting media and counts

- Actual Web/admin captures must say “actual page, NON-MODEL demo.” Example captions must be labelled synthetic, never user speech recognition.
- An extension sidepanel harness must say “sidepanel-source test host, not actual MV3 runtime.” It does not prove real service-worker/offscreen/tabCapture/permission behavior.
- Native targets remain not_built; label source-rendered previews as non-runtime images. Do not invent runtime captures or validated native downloads. Architecture diagrams show source relationships, not deployed monitoring.
- The current retained source check records **3098** assertions at **2026-12-03T02:43:31.299Z (UTC)**, not requirement acceptance or a rerun for these documentation edits. The [0.36.1 publication verification](<docs/releases/v0.36.1-verification.json>) separately records the public Release, 6 assets and downloaded hashes. Media, model quality and production runtime require separate evidence.

## Maintenance

In this [GitHub repository](<https://github.com/copypasteltd/cantonese-realtime-translation>), main is the complete canonical source; docs is a documentation-content projection; client/service branches are generated projections. Cross-branch source links explicitly target main. Chinese/English pages, version records, changelog and media-source manifest are reviewed together. Updates are manual on an explicit request, not background synchronization or scheduled publication.

No repository license has been established. The author/repository owner retains that decision: public readability must not be labelled MIT, a commercial grant or model licensing. Clarify rights before contribution, redistribution or commercial-use decisions.


<details>
<summary>Branch maintenance and targeted checks</summary>

> Publication branch: **docs**. Canonical monorepo paths are retained; other apps/services are omitted. This is code-build-only, not a running/signed/accepted release. Root npm test, npm run build and check:all refer to the full main checkout and are NOT projection-wide validation commands. Use only targeted commands below; shared support/tests may still reference main-only targets.

```text
# Documentation projection: no runtime/build command.
```

</details>
