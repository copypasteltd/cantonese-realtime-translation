# Cantonese Real-time Captions & Translation

**A six-client caption workspace for visitor-owned audio · Cantonese → Simplified Chinese · Source baseline 0.36.0**

[简体中文](<README.md>) | **English**

[Clients & branches](#clients--branches) · [Architecture](#architecture--audio-boundary) · [Source quickstart](#source-quickstart-no-service-start) · [Demo & media](#demo--media) · [Changelog](<CHANGELOG.en.md>) · [Implementation status](<docs/implementation-status.md>)

> **Reviewable product source, not an accepted finished product.** The historical 0.36.0 code check recorded **3052 passing test assertions**; that is not a new result after these documentation/publication changes. **0 of 98 requirements have product acceptance.** Windows, macOS, Android and iOS are all **NOT BUILT / `not_built`**. No validated EXE, DMG, APK or IPA is delivered.
>
> The default remains **CODE BUILD ONLY**. The exception for this repository-publication task permits only a temporary loopback Web/API page demo with an in-memory database and **models disabled**, plus page media capture. It does not permit microphone, tab or system-audio capture, models, native App execution, SDK/compiler installation, native compilation, Docker or WSL. An environment flag is neither human permission nor model-asset/purpose approval.

## What this project does

An **authorized visitor client** can submit its own audio to a scoped session, with Cantonese source captions and Chinese translations projected into a workspace. Capture, authorization, transport, recognition, translation, human review and retention have separate boundaries. An existing endpoint, passing mock test or caption visible on a page is not real speech-quality evidence.

| Direction | Source implemented | What it does not establish |
| --- | --- | --- |
| Six independent clients | Web, Chrome extension, Windows, macOS, Android and iOS own their entry points, permissions, capture and build configuration | Six installed/compiled or device-accepted apps |
| Sessions & management | Personal/team workspaces, membership, session roles, login revocation, terminology, retention, history, human-edit CAS, search and export | Complete enterprise identity, organization governance, payments or production administration |
| Bounded audio path | CAV1, ACK credit, short-lease renewal, capacity and revocation checks | ACK as completed recognition, durable audio or lossless recovery |
| Phrase / online foundation | Default Nano phrase mode; explicit online adapter, volatile source partials and optional draft translation | An approved and validated Cantonese online model, stable meaning or a P95 guarantee |
| Traceable delivery | Contracts, a 98-requirement ledger, T01–T30 remediation, offline evaluation and provenance tools | A comprehensive compliance audit, signed release or model/software license certification |

**Administration is part of the same Web workbench.** Account, team/session, roles, terminology, retention and transcript panels use the same API. There is no separate completed production Admin App.

## Clients & branches

Single target repository: [copypasteltd/cantonese-realtime-translation](<https://github.com/copypasteltd/cantonese-realtime-translation>). `main` is the complete canonical source; the other branches are rebuilt documentation/component projections, not nine independently evolving products. Branch links below are navigation targets, **not proof of a successful remote push**. Actual OIDs must come from explicit post-push `verify`.

| Branch | Canonical path / purpose | Evidence boundary |
| --- | --- | --- |
| [main](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main>) | [Complete project](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main>) | Source integration baseline |
| [docs](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/docs>) | [docs](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/docs>), [contracts](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/contracts>) | Requirements, contracts, architecture and evidence |
| [web](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/web>) | [apps/web](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/apps/web>) | Static build; real source/model acceptance unfinished |
| [extension](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/extension>) | [apps/chrome-extension](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/apps/chrome-extension>) | MV3 source/static package; a page harness is not an actual Chrome extension |
| [windows](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/windows>) | [apps/windows](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/apps/windows>) | WPF / NAudio source; **NOT BUILT** |
| [macos](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/macos>) | [apps/macos](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/apps/macos>) | SwiftUI / ScreenCaptureKit / AVAudioEngine source; **NOT BUILT** |
| [android](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/android>) | [apps/android](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/apps/android>) | Kotlin / AudioRecord / foreground-service source; **NOT BUILT** |
| [ios](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/ios>) | [apps/ios](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/apps/ios>) | SwiftUI / AVAudioSession / AVAudioEngine source; **NOT BUILT** |
| [server](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/server>) | [services/api](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/services/api>), [services/inference-worker](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/services/inference-worker>) | Single-process SQLite API and private worker; inference disabled by default |

Projections retain canonical paths such as `apps/<app>` and `services/*`; local worktrees use `.worktrees/<branch>`. Use the documented component-specific commands on a component branch: it may not contain other clients or support all-repository checks. Apps never import another app’s private source. Shared JavaScript comes only from [packages](<packages/>); native protocol adapters are independent implementations with source/reference checks.

## Architecture & audio boundary

```mermaid
flowchart LR
  Visitor["Authorized visitor / explicit Start"] --> Client["Web · extension · four native source clients"]
  Client --> PCM["Client conversion<br/>PCM16LE / mono / 16 kHz"]
  PCM -->|CAV1 / WS or WSS / scoped grant| API["API<br/>Identity · tenant · session · track · credit"]
  Workbench["One Web workbench<br/>Captions + administration"] -->|Authorized REST / event polling| API
  API --> DB[("SQLite<br/>Finals / history / policies / unique sample metering")]
  API -->|Private loopback / X-Inference-Key| Worker["Inference worker<br/>Disabled by default"]
  Worker --> ASR["Explicitly approved ASR<br/>Phrase or opt-in online"]
  Worker --> MT["Explicitly approved loopback MT service<br/>Separate startup and gate"]
  API -->|Finals + independent volatile projections| Workbench
```

Detailed diagrams and maintainable diagram sources live in the [architecture documentation](<docs/architecture/README.en.md>). Exact interfaces are defined by the [API contract](<contracts/api-v1.md>), [public online pipeline](<contracts/public-online-pipeline-v1.md>) and [model-asset gate](<contracts/model-asset-policy-v1.md>).

- **Audio originates only at the visitor client.** Servers never open or enumerate sound devices, capture a server microphone, or pass off ToDesk/remote-desktop server audio as visitor audio. Native capture is source-only at present, not exercised capability evidence.
- CAV1 uses a **40-byte header** with PCM16LE, mono, 16 kHz; at most 3200 samples/frame and 6440 bytes for a complete binary message. JSON sequence/PTS values are decimal strings. The first frame starts at 0 with strict continuity and byte-level deduplication.
- A client obtains a session/track grant, then authenticates inside WS/WSS. Production HTTPS/WSS, certificates and deployment remain unfinished; a local HTTP/WS demo does not prove TLS. Credentials do not belong in query URLs, logs or localStorage.
- ACK reports an **absolute remaining credit** of at most **32000 samples / 2 seconds**, not additive tokens. It confirms volatile ingress admission only, not completed recognition or recovery after a process crash.
- Stream tokens default to **300 seconds**. The shared client schedules renewal at 80% of the actual TTL: about **240 seconds** for a full 300-second grant. REST first issues a pending token, then the same connection confirms it. Issuance alone does not extend the connection or revive expired/revoked authority. Session wall time and each track’s audio timeline are capped at **7200 seconds**.
- Stop stops the local source first, then sends end and performs bounded draining. Security revocation instead clears queues, invalidates the old writer and suppresses late private output. The admission pause rejects **new tracks** only after every track ends; resuming still requires an explicit new track, not live pause or capture handoff.
- [Optional short-gap replay](<contracts/same-lease-audio-replay-v1.md>) is off by default and requires two-way negotiation within the same connection, lease and epoch: at most **2 seconds / 100 frames / 32000 samples**, three attempts/connection. **It is not disconnect/reconnect recovery, cross-process recovery or a lossless guarantee.**

## Captions, permissions & data

### Recognition and translation

The default is Nano **offline phrase-based CPU ASR**, not native streaming recognition; its energy gate is not neural VAD. Online mode requires an explicit matching approved worker/profile and positive readiness. Disabled configuration never fabricates captions, partials or readiness. Actual source finals commit before final translation; failed translation preserves source.

[Draft translation](<contracts/draft-translation-v1.md>) is a separate opt-in, disabled by default. Repeated-prefix/max-wait selection is a **candidate heuristic**, not a model-guaranteed stable span or a validated fast/quality two-model tier. Drafts carry the fixed “机器快译草稿·可修订” (machine draft, revisable) label. Source partials and translation drafts remain separate from finals, clear on Stop/final/rewrite/revocation, and **never enter history, search, human editions, exports or billing**. Real Cantonese quality, end-to-end latency/P95 and sustained throughput are not guaranteed.

### Permissions and workflow

The selected tenant and active membership are required; an organization administrator does not implicitly read members’ session content. Session owners manage content, roles and exports. Viewer is read-only, collector has read+capture, and **controller has read+control, not capture**. Invite-viewer grants cannot upload, export, edit, renew or control tracks. Clients clear scoped private state on account/workspace/session changes or revocation; server authorization remains authoritative.

- Machine history is immutable; human edits are append-only CAS. Literal search and explicit machine/reviewed TXT, JSON, SRT and VTT exports are implemented. Timecodes describe segment boundaries, not word alignment.
- Six clients have source for [version-bound history pages](<contracts/transcript-history-pages-v1.md>) and session-role pages; roles use **20 rows/page**. Directory pins and row CAS are distinct, and paging does not refresh the original loaded deadline. **409**, uncertain saves and successful saves all require explicit **Reload/Load**, not automatic overwrite/retry. Keeping a draft does not preserve write authority. Version 0.36 corrects original-deadline checks immediately before Android/macOS role POST dispatch.
- Terminology supports tenant inheritance/session overrides, up to 50 entries/4000 combined characters, fixed for subsequent segment context rather than rewriting committed history. Non-Web organization-member editing, tenant-term writing, full workspace/session directory paging and organization governance remain incomplete.

### Retention is not “zero disk”

The default 30 days is a pilot candidate; policy can be 0..365 days. **Zero days means a 60-second grace after session completion, not RAM-only transcripts, immediate disk erasure or no SQLite writes.** Expiry denies content/events/history/search/export/audio admission; an owner can still read limited retention-policy metadata. Deletion receipts cover `local_sqlite_content` logical deletion only, not WAL/free pages, backups, saved files, object storage or provider copies. Original recordings are not persisted by default.

Unique accepted samples feed a pseudonymous daily aggregate meter that survives session deletion. It is neither anonymization, a payment invoice nor a completed account-erasure policy. Participant consent, region/provider governance, training opt-in, backup deletion, full audit, SSO/password recovery/account deletion and formal payments remain unfinished.

## Source quickstart (no service start)

Requires **Node.js ≥22 and Python ≥3.12**. Run these from the complete `main` source root. These commands do not authorize installation, models or audio. Web/extension have no third-party frontend dependencies or remote runtime scripts; Python checks still require an already provisioned compatible environment.

```text
git clone git@github.com:copypasteltd/cantonese-realtime-translation.git
cd cantonese-realtime-translation
node --version
python --version

# Read-only by default: exact-lock plans; no environment creation or pip
python -B tooling/bootstrap_environment.py --profile control
python -B tooling/bootstrap_environment.py --profile inference

# With an existing isolated Python test environment: static build + no-listener tests
node tooling/code-check.mjs
```

The unified checker defaults to an existing `.venv/Scripts/python.exe` on Windows or `.venv/bin/python` elsewhere; `CANTO_PYTHON` can select an existing interpreter. It generates local static builds/check output, but starts no API, browser, model or sound device. Individual steps are also available:

```text
node tooling/build.mjs
node tooling/check-workspace.mjs
python -B tooling/run_python_tests.py
```

Dependency evidence: [base lock](<requirements.lock>), [inference lock](<requirements-inference.lock>) and [offline-install contract](<contracts/offline-install-plan-v1.md>). **No unreviewed `pip install` shortcut is supplied.** Real installation needs separate explicit consent, operator-reviewed local wheels for Windows amd64 / CPython 3.12, an independent manifest digest and per-file hashes. Templates remain pending, not approval. Exact pins/interface inspection do not establish ABI compatibility, CVE/license review or real-model compatibility.

Current publication integration: **3098 checks passed** (903 Node + 2179 Python + 9 Windows source + 7 macOS source), generated **2026-12-03T02:28:21.409Z**. This includes 16 publisher and 8 non-model demo boundary methods; no model, audio or native build ran. See the [current summary](<artifacts/code-check/summary.json>).

## Formal Release

[Download v0.36.1](<https://github.com/copypasteltd/cantonese-realtime-translation/releases/tag/v0.36.1>) for source, static Web, unpacked Chrome extension and SHA-256 assets. See the [release guide](<docs/releases/RELEASE.en.md>) for asset scope, installation and verification. Compiled Windows/macOS/Android/iOS installers, models and runtime credentials are not bundled. The Release page and actual Actions run establish publication status. **Publication verified:** Actions succeeded and all six downloaded assets match the local build; see the [release receipt](<docs/releases/v0.36.1-verification.json>).

## Demo & media

Screenshots, recordings and provenance are collected in the [media index](<docs/media/README.en.md>). Unfinished/unverified items must remain pending, not invented images, recordings or commit IDs. Web and administration are views of the same real workbench page. If an extension sidepanel uses a harness, label it **mock Chrome / not an actual MV3 extension**. There are no native runtime images; design mockups must not be presented as App screenshots. All example captions are explicitly synthetic demo text, not recognition, translation or quality evidence.

**Actual-page previews: 4× speed, synthetic local demo, not model results.**

![Actual Web administration recording GIF](<docs/media/gifs/web-admin-demo.gif>)

![Extension UI harness, not actual MV3 execution](<docs/media/gifs/extension-harness-demo.gif>)


The [dedicated demo tool](<tooling/demo_site.py>) uses an in-memory database, a hard-disabled provider and loopback port 18780 only. Both Web and extension static distributions must already exist; it never builds them. The coordinator confirmed this actual entry:

```text
# This task’s explicitly authorized non-model demo only; first set CANTO_DEMO_AUTHORIZED=1 in the process environment
python -X utf8 -B -m tooling.demo_site --authorized-demo --host 127.0.0.1 --port 18780
```

This is not the ordinary product runtime/model entry. The dual gate prevents accidental startup, not broader permission. Do not click Start to capture audio or automatically start real models. Stop the owned demo/recording and close unused task tabs when finished. Command text does not prove recorded/accepted media; the media index is authoritative.

Real API/worker operation is separate: it needs a new explicit runtime request and the `CANTO_RUNTIME_AUTHORIZED=1` accidental-start guard. Selecting `phrase`/`online` is configuration, not permission or asset approval. Defaults must stay disabled/`not_ready` and reject transcription. Models additionally need two independently pinned documents, matching profile/purpose, unexpired approval and read-only asset verification; see the [API](<services/api/README.en.md>) and [worker](<services/inference-worker/README.en.md>). This non-model page demo does not authorize those steps.

## Evidence & open work

The historical 0.36.0 report was generated at **2026-12-02T22:10:29.137Z**: Node 903 + Python 2133 + Windows source 9 + macOS source 7 = **3052**. See the [historical summary](<artifacts/code-check/summary.json>) and [implementation status](<docs/implementation-status.md>). Native tests inspect source/reference oracles; ASGI uses no-listener fixtures. They are not native compilation, user microphone, TLS, real model, browser-layout or store evidence. **Record checks after this documentation/media/publication change separately; do not reuse the historical count as a new result.**

The [98-requirement ledger](<docs/implementation-ledger.md>) retains product accepted **0** and [T01–T30 remediation](<docs/remediation-status.md>) remains incomplete overall. Remaining work is not just waiting for runtime permission: it includes stable semantics/model tiers, DSP/layered diagnostics, disconnect/cross-process recovery, full event distribution, organization governance, supply-chain/key policies, HA/alerts, identity recovery/erasure, quality measurement and signed distribution. Offline evaluation analyzes explicitly supplied JSON and never automatically passes product or release gates.

## Manual updates & single-remote publication

1. Change canonical source only on `main`; update Chinese/English READMEs, the [Chinese changelog](<CHANGELOG.md>)/[English changelog](<CHANGELOG.en.md>), applicable contracts and the [media provenance manifest](<docs/media/publication-manifest.json>) together. Check media origin, hashes and public/no-personal-data declarations.
2. Run applicable checks on the complete canonical tree, record actual results/limits, generate and review the publication plan, sensitive-file exclusions and all nine projections. Do not let component branches drift through manual independent edits.
3. Explicit apply rebuilds local projections/worktrees with author `carzygod <carzyg@outlook.com>`. Pushing still requires explicit task authorization; the current user request names only this single remote repository.
4. Explicit push is followed by verify of all nine remote OIDs. Never force, rewrite unrelated branches or treat a local commit as remote success. Future updates remain manual and explicitly triggered; **no future background synchronization is promised**.

[Publisher](<tooling/publish_repository.py>) workflow (CLI confirmed by its owner; execution results require separate verification):

```text
python tooling/publish_repository.py plan --output .publication/plan.json
python tooling/publish_repository.py apply --message "docs: prepare bilingual repository publication" --plan .publication/plan.json --author-name carzygod --author-email carzyg@outlook.com
python tooling/publish_repository.py push
python tooling/publish_repository.py verify
```

Default remote: `git@github.com:copypasteltd/cantonese-realtime-translation.git`. `--root`/`--remote` are global options before the subcommand. Add `--include-media` before the subcommand in applicable invocations only when reviewed media and provenance are complete. `plan` changes no source or Git refs (`--output` only writes the local plan), `apply` is local, `push` atomically pushes nine branches without force, and `verify` compares remote OIDs. Command text or a pending plan is not a push receipt.

## License & commercial-use boundary

**The maintainer has not selected a project license; do not assume MIT, Apache or another open-source grant.** Code, dependencies, model weights and model purpose have separate licensing questions. Visible source, dependency hashes and technical gates do not grant commercial model rights. Review exact artifacts, attribution obligations and purpose, then obtain approval from an authorized decision-maker.
