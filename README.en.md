# Cantonese Real-time Captions & Translation

Show Cantonese source text and Simplified Chinese translations side by side, with session management, human review and subtitle export in one workbench.

[简体中文](<README.md>) · **English** · **v0.36.1** · [Download Release](<https://github.com/copypasteltd/cantonese-realtime-translation/releases/tag/v0.36.1>) · [Quickstart](#quickstart) · [Documentation](<docs/README.md>)

![Composite of actual Web workbench, built-in administration and extension management screenshots](<docs/media/previews/product-overview.png>)

*Composed from actual page screenshots: the Web and administration views use local synthetic data; the extension is a UI harness, not loaded in Chrome. Click the image for full resolution. [Original screenshots and recordings](<docs/media/README.en.md>)*

Source, a static Web build and an unpacked Chrome extension are available to download. Windows, macOS, Android and iOS have independent source trees and UI studies; compiled, signed native installers are not yet available.

## See the actual interface

### Caption workbench

Cantonese source text and Chinese translations appear in separate columns, with a time range for each segment. Human editions and machine records are kept separately. The text shown is preset synthetic demo content, not evidence of model recognition quality.

![Actual Web caption workbench with bilingual captions and a separate human edition](<docs/media/screenshots/web-workbench.png>)

### Sign-in, administration and review

| Sign-in | Session role management |
| --- | --- |
| ![Actual Web sign-in page](<docs/media/screenshots/web-login.png>) | ![Actual Web session role management page](<docs/media/screenshots/admin-role-page-1.png>) |
| Sign in to enter the workbench; capture begins only through a separate explicit action. | Workspace membership and session permissions are separate. Role pages show up to 20 rows; version conflicts require a reload. |

| Terminology and retention settings | Segment history and human review |
| --- | --- |
| ![Actual Web terminology and retention settings page](<docs/media/screenshots/admin-overview.png>) | ![Actual Web segment history loading and machine transcript](<docs/media/screenshots/web-transcript-history.png>) |
| Inherit workspace terminology or override it per session, and explicitly configure content retention. | Read-only machine results and human revisions are managed separately, with versioned viewing and export. |

**Administration is built into the same Web workbench; no separate Admin App is needed.**

### Workflow demo

![Actual Web administration recording showing role loading and paging at 4× speed](<docs/media/gifs/web-admin-demo.gif>)

*Load roles → view the first page → select Next. This is an actual silent screen recording; the preview runs at 4× speed. [Original-speed MP4](<docs/media/recordings/web-admin-demo-raw.mp4>) · [Short MP4](<docs/media/recordings/web-admin-demo.mp4>)*

### Chrome extension management panel

![Chrome extension management UI harness with the actual modules and simulated Chrome messages](<docs/media/screenshots/extension-harness-role-page.png>)

![Extension management modules connecting and loading roles in a recording at 4× speed](<docs/media/gifs/extension-harness-demo.gif>)

*The actual panel and management modules connect to a local API; the harness simulates Chrome messages. This is a page demo; it does not verify loading in Chrome, MV3/offscreen execution or audio capture. [Extension guide](<apps/chrome-extension/README.md>) · [Original-speed MP4](<docs/media/recordings/extension-harness-demo-raw.mp4>)*

## Downloads and clients

| What you need | Download / entry point | Current deliverable |
| --- | --- | --- |
| Complete project and server | [Source ZIP](<https://github.com/copypasteltd/cantonese-realtime-translation/releases/download/v0.36.1/canto-product-0.36.1-source.zip>) · [API guide](<services/api/README.en.md>) | Source, shared modules, documentation and verification tools |
| Web captions and built-in administration | [Web ZIP](<https://github.com/copypasteltd/cantonese-realtime-translation/releases/download/v0.36.1/canto-web-0.36.1.zip>) · [Web guide](<apps/web/README.md>) | Static build requiring a same-origin API service |
| Browser tab / microphone | [Extension ZIP](<https://github.com/copypasteltd/cantonese-realtime-translation/releases/download/v0.36.1/canto-chrome-extension-0.36.1.zip>) · [Extension guide](<apps/chrome-extension/README.md>) | Unpacked package for Chrome 116+; no signed CRX or store release |

After downloading, verify byte integrity against [SHA256SUMS](<https://github.com/copypasteltd/cantonese-realtime-translation/releases/download/v0.36.1/SHA256SUMS>), then follow the [installation and runtime guide](<docs/releases/RELEASE.en.md>). The [publication and actual-download verification](<docs/releases/v0.36.1-verification.json>) records that all six assets match the local build.

## Native UI studies for four platforms

![SOURCE UI STUDY: Windows, macOS, Android and iOS source-based UI illustrations; NOT BUILT / NOT RUNNING](<docs/media/previews/native-previews.png>)

**SOURCE UI STUDY — these illustrations follow the current UI source. They show UI structure, not device captures or native runtime screenshots. All four platforms remain NOT BUILT / NOT RUNNING.** Individual images and source entry points are below.

| Client | Intended capture scope | UI study / source |
| --- | --- | --- |
| Windows | Dual tracks: WASAPI microphone and system audio from a selected output endpoint | ![Windows SOURCE UI STUDY; NOT BUILT / NOT RUNNING](<docs/media/previews/windows-ui-preview.png>) · [WPF guide](<apps/windows/README.md>) |
| macOS | AVAudioEngine microphone and ScreenCaptureKit system audio | ![macOS SOURCE UI STUDY; NOT BUILT / NOT RUNNING](<docs/media/previews/macos-ui-preview.png>) · [SwiftUI guide](<apps/macos/README.md>) |
| Android | This app's microphone, through a user-started foreground service | ![Android SOURCE UI STUDY; NOT BUILT / NOT RUNNING](<docs/media/previews/android-ui-preview.png>) · [Kotlin guide](<apps/android/README.md>) |
| iOS | This app's microphone; no cross-app or call system-audio recording | ![iOS SOURCE UI STUDY; NOT BUILT / NOT RUNNING](<docs/media/previews/ios-ui-preview.png>) · [SwiftUI guide](<apps/ios/README.md>) |

## Quickstart

Choose a [prebuilt package](#downloads-and-clients), or build from source in an existing Node.js ≥22 environment:

```sh
git clone git@github.com:copypasteltd/cantonese-realtime-translation.git
cd cantonese-realtime-translation
node tooling/build.mjs
node tooling/check-workspace.mjs
```

Web and extension builds require no npm installation. The coordinated build generates each client's static directory and shared modules separately. The full source check also requires an already provisioned Python ≥3.12 environment:

```sh
node tooling/code-check.mjs
```

The Web package needs a same-origin API; opening the HTML file directly does not replace the backend. For unpacked extension loading, backend addresses and permissions, see the [release guide](<docs/releases/RELEASE.en.md>). Service entry points, exact dependencies and runtime gates are in the [API guide](<services/api/README.en.md>) and [worker guide](<services/inference-worker/README.en.md>). Models default to disabled / `not_ready`; release packages contain neither model weights nor approvals.

## A session from start to finish

1. Sign in and choose a workspace and session. A manager can grant independent session roles as needed.
2. In the appropriate client, explicitly select an audio source, grant system permissions and choose Start. Signing in does not start capture.
3. View source text and translations separately. Volatile source partials and revisable draft translations remain separate from persistent finals.
4. Stop releases the local audio source first, then waits for bounded draining. After capture stops, review the human edition, search and export TXT / JSON / SRT / VTT.

A viewer is read-only; a collector has read+capture; a controller has read+control and **does not automatically have capture permission**. Organization administrators do not automatically gain access to session content. Servers never open or enumerate sound devices; ToDesk is for remote operation only. Each client's guide explains permissions, CAS / Reload, audio-source scope and retention rules.

## Architecture and documentation

```mermaid
flowchart LR
  Client["Explicitly authorized visitor client"] -->|"CAV1 / PCM / WSS"| API["API: sessions and permissions"]
  API --> Store["SQLite: finals and human editions"]
  API --> Worker["Separately approved ASR / MT"]
  API --> UI["Caption workbench and built-in administration"]
```

| What you want to understand | Documentation |
| --- | --- |
| Data flow, clients and the private inference boundary | [Architecture](<docs/architecture/README.en.md>) · [API contract](<contracts/api-v1.md>) |
| Actual screenshots, UI studies and recording sources | [Media gallery](<docs/media/README.en.md>) · [Provenance and digests](<docs/media/publication-manifest.json>) |
| Current implementation and unfinished work | [Implementation status](<docs/implementation-status.md>) · [Requirements ledger](<docs/implementation-ledger.md>) · [T01–T30](<docs/remediation-status.md>) |
| Versions, assets and reproducible builds | [Release index](<docs/releases/README.md>) · [Bilingual release notes](<docs/releases/v0.36.1.md>) · [Changelog](<CHANGELOG.en.md>) |
| Changes and synchronization across branches | [Maintenance and publication workflow](<docs/publishing/README.md>) |

<details>
<summary>Verification scope, privacy and licensing</summary>

The full local check records **3098 checks**. The hosted release ran **878 dependency-independent Node tests and 22 publication-tool tests**. See the [current check](<artifacts/code-check/summary.json>) and [release receipt](<docs/releases/v0.36.1-verification.json>). Source / simulated tests, page demos and a formal Release do not establish native compilation, real Cantonese quality or production acceptance; the requirements ledger still records product accepted 0/98.

Original audio is not persisted by default; authorized PCM still passes through the network and bounded buffers. Finals, human editions and metadata are written to SQLite. Zero-day retention still writes to disk and allows a 60-second grace period after completion. Logical deletion does not cover WAL, backups or exported copies. See the [full data guide](<services/api/README.en.md>).

A project license has not yet been established. Publicly visible source does not automatically grant MIT, commercial-use or model rights. Model assets, intended uses and dependency licenses each need their own review.

</details>

## Repository branches

[main](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main>) is the canonical source. [docs](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/docs>), [web](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/web>), [extension](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/extension>), [windows](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/windows>), [macos](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/macos>), [android](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/android>), [ios](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/ios>) and [server](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/server>) are generated from it. Each local branch uses a separate worktree. Future updates must synchronize bilingual documentation and media provenance in the same batch, use non-force pushes and verify by reading back remote state.
