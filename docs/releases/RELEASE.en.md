# v0.36.1 asset, usage and release guide

[简体中文](<RELEASE.md>) · [Release body (Chinese + English)](<v0.36.1.md>) · [Release records](<README.en.md>) · [Documentation hub](<../README.en.md>)

**Scope: source + static Web build + static Chrome extension package.** v0.36.1 targets a regular, non-prerelease GitHub Release. Keep it draft until assets are verified, then publish it as a regular Release. This guide and release body are ready; the release owner must record the actual tag OID, Actions result, upload and remote download verification. Command text does not establish completion.

## Choose and verify downloads

The sole destination is the [v0.36.1 Release](<https://github.com/copypasteltd/cantonese-realtime-translation/releases/tag/v0.36.1>) in [copypasteltd/cantonese-realtime-translation](<https://github.com/copypasteltd/cantonese-realtime-translation>). This is a navigation target and may not be publicly accessible while draft. Download the following six attachments from the same Release. GitHub’s automatic Source code links are not the manifest-bound source attachment described here.

| Asset | Contents and usage boundary |
| --- | --- |
| `canto-product-0.36.1-source.zip` | Canonical source at the exact Git snapshot; files directly at ZIP root, no enclosing project directory; requires an existing Node/Python environment |
| `canto-web-0.36.1.zip` | Root index.html + pages/ESM + shared; static files, not an independent API or deployed website |
| `canto-chrome-extension-0.36.1.zip` | Root manifest.json + modules + shared; Chrome 116+, MV3, version 0.36.1, for future Load unpacked |
| `release-manifest.json` | Version, fixed source commit, build scope and asset hashes; check source OID/version and four native not_built states |
| `SHA256SUMS` | Attachment byte-integrity checks, not signing |
| `RELEASE-NOTES.md` | Byte-identical to the repository’s [Chinese and English release body](<v0.36.1.md>) |

Each ZIP also contains RELEASE-INFO.json with the fixed source commit, tag, version and not_built/not_evaluated boundaries. Packages contain no models, secrets, user/account databases, raw recordings or installed environments. Windows/macOS/Android/iOS are all **not_built**: native source projects do not mean an EXE/DMG/APK/IPA was delivered. The extension is an unsigned unpacked directory, not a CRX, store publication or permissions acceptance.

Keep the six files in one new download directory. On Linux or a terminal with sha256sum, run there:

```sh
sha256sum -c SHA256SUMS
```

In Windows PowerShell, read the checksum table and calculate each corresponding file. Compare full hexadecimal values; letter case is irrelevant. Repeat for every file named in the table and stop using the download if any differ:

```powershell
Get-Content -LiteralPath ./SHA256SUMS
Get-FileHash -Algorithm SHA256 -LiteralPath ./canto-product-0.36.1-source.zip
Get-FileHash -Algorithm SHA256 -LiteralPath ./canto-web-0.36.1.zip
Get-FileHash -Algorithm SHA256 -LiteralPath ./canto-chrome-extension-0.36.1.zip
Get-FileHash -Algorithm SHA256 -LiteralPath ./release-manifest.json
Get-FileHash -Algorithm SHA256 -LiteralPath ./RELEASE-NOTES.md
```

Matching hashes establish that downloaded bytes match those checksums, not publisher identity, software safety, licensing or actual test execution. SHA256SUMS is not a self-authenticating trust root.

## Extract source and build static files locally

Create three separate new directories for extraction. The source ZIP **has no enclosing folder**: do not overwrite an existing checkout. Extract Web and extension into their own directories too. PowerShell example from the download directory:

```powershell
Expand-Archive -LiteralPath ./canto-product-0.36.1-source.zip -DestinationPath ./source-0.36.1
Expand-Archive -LiteralPath ./canto-web-0.36.1.zip -DestinationPath ./web-0.36.1
Expand-Archive -LiteralPath ./canto-chrome-extension-0.36.1.zip -DestinationPath ./extension-0.36.1
Set-Location ./source-0.36.1
node --version
python --version
node tooling/build.mjs
```

Use existing **Node.js ≥22 and Python ≥3.12**. The reviewed offline Python execution path currently supports only Windows amd64 / CPython 3.12. Frontend code has no third-party npm dependencies and needs no npm install. The coordinating [builder](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/build.mjs>) generates Web/extension dist trees and each tree’s shared modules independently; running only an App’s copier can omit shared modules. Static building starts no API, browser, model or audio.

If Python preparation is needed, inspect readonly exact-lock plans from the complete source root first:

```text
python -B tooling/bootstrap_environment.py --profile control
python -B tooling/bootstrap_environment.py --profile inference
```

Plans neither install nor download. Actual installation is a separately authorized future step governed by the [base lock](<../../requirements.lock>), [inference lock](<../../requirements-inference.lock>) and [offline-install contract](<../../contracts/offline-install-plan-v1.md>): correct platform, operator-reviewed local wheels, an independently supplied manifest SHA-256, per-file hashes, explicit --execute and CANTO_INSTALL_AUTHORIZED=1. The template remains pending; do not turn it into approval to bypass review. There is no arbitrary pip install or network fallback. Exact declarations do not prove ABI/model compatibility.

With an existing complete isolated Python test environment, the full source tree can run `node tooling/code-check.mjs`. This rebuilds static files and runs source/mock/no-listener checks. It does not replace actual platform/model validation, and documenting it does not mean it ran in this documentation task.

## Web and API: after explicit future authorization

The static Web package needs a same-origin API. Neither file:// nor an isolated static server can provide login, management and caption requests. Retain the complete extracted Web directory including shared. Once an operator has authorization for ordinary API execution and the exact dependencies are prepared, set the following **process environment** from the source root. This startup command is not evidence of execution during this task:

```powershell
$env:CANTO_RUNTIME_AUTHORIZED = "1"
$env:CANTO_API_INFERENCE_ENABLED = "0"
$env:CAV_WEBDIST = (Resolve-Path ../web-0.36.1).Path
python -B -m services.api
```

CAV_WEBDIST can instead point to the absolute Web dist path produced by the coordinating build. The API uses a single process on http://127.0.0.1:18930 by default, as constrained by its [module entry](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/__main__.py>) and [Settings](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/settings.py>). Captions and administration share one workbench. The ordinary API uses persistent SQLite by default, unlike the in-memory media demo factory. Production HTTPS/WSS, exact Origin/Host, Cookie Secure and deployment require separate configuration and verification; local HTTP does not establish production security.

Runtime permission, environment flags, ASR mode and model asset/purpose approval are independent. With inference disabled the provider is not_ready, refuses transcription and never fabricates captions. Enabling ASR/MT additionally requires separate startup authorization, two independently pinned policy documents, matching profile/purpose, unexpired approval and readonly asset checks. See [API](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/README.en.md>), [worker](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/inference-worker/README.en.md>) and [model gate](<../../contracts/model-asset-policy-v1.md>). The Release neither includes models nor approves them.

## Chrome extension: after the user permits loading

1. Check Chrome **116+**, retaining root manifest.json and shared in the extracted directory. Select neither the source src directory nor the ZIP itself.
2. After explicit user permission, open chrome://extensions, enable Developer mode, choose **Load unpacked** and select extension-0.36.1. Inspect the assigned ID; this step was not performed while writing the guide.
3. An operator must add the actual full chrome-extension:// ID to CAV_CLIENT_ORIGINS exactly, with no wildcard or invented ID. Configure an authorized HTTPS/WSS backend, explicitly “Authorize this address”, then log in and select the workspace/session.
4. Start only with a user gesture, current server read+capture permission and provider readiness. tabCapture takes the authorized current tab; microphone permission is independent. It does not capture all system sound or desktop meeting apps.
5. Click **Stop** when finished. Closing the sidepanel does not stop offscreen capture. Stop releases physical tracks before bounded drain. A shared collector ends its own tracks and does not complete another owner’s session.

This procedure is not evidence of loaded MV3 execution, Chrome permissions/echo, service-worker sleep recovery, store review or model acceptance. The [extension guide](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/chrome-extension/README.en.md>) defines permission/storage/save limits. Existing [media](<../media/README.en.md>) remain a UI harness with mocked Chrome messaging.

## Version behavior, privacy and remaining work

- **Architecture:** six Apps are independent; common modules live in packages, separate from the authorization API and private worker. Servers never open/enumerate sound devices or record a server mic. ToDesk is remote control only. See [architecture](<../architecture/README.en.md>).
- **Permissions/Stop:** viewer is readonly, collector read+capture, controller read+control without capture; org_admin cannot automatically read member content. Stop releases the source first, ACK means volatile admission only, and revocation clears old scope. Local cancellation does not guarantee rollback of dispatched writes.
- **0.36 fix and CAS:** Android/macOS recheck original/earlier content deadlines before role POST dispatch. Twenty-row role pages do not extend the deadline. Directory pins differ from row CAS; off-page 0 does not prove absence. A successful save, 409 or uncertain outcome needs explicit Reload. Machine history is readonly; human edits use append-only CAS.
- **Drafts/finals:** partials and revisable machine translations are separate volatile projections; draft translation defaults off and enters no history, human edits, search, exports or billing. Default Nano phrase ASR is not native streaming. Online needs explicit matching readiness. Actual Cantonese quality, stable spans and P95 are unverified.
- **Privacy:** authorized PCM traverses network/bounded buffers; raw recordings are not persisted by default. SQLite stores finals, revisions and metadata. Candidate retention defaults to 30 days and allows 0..365. Zero days still writes to disk, with a 60-second post-completion grace, not RAM-only. Logical deletion excludes WAL/backups/downloaded copies. Credentials never belong in URLs/logs/localStorage.

The existing local 3076 checks (2026-12-03T01:34:07.298Z, UTC) predate formal Release workflow changes and cover source/mocks/no-listener/native-source evidence, not native/framework compilation or production CI. New tag Actions Node 22 builds and JavaScript checks need separate verification. Regular Release status changes neither [accepted0 of 98 requirements](<../implementation-ledger.md>), [overall incomplete T01–T30](<../remediation-status.md>) nor the four native not_built states.

The project license is undecided; do not assume MIT/commercial permission. Dependencies, model weights and model purposes need independent licensing review and approval. Actual platforms, model quality/performance, complete organization governance/HA/recovery, supply-chain and signing remain unfinished.

Current integration passed **3098 checks** (2026-12-03T02:28:21.409Z UTC), including12 builder and10 publisher methods. The hosted workflow also runs both standard-library suites and878 Node logic checks without business Python dependencies; the complete local suite retains903 Node/wire checks. Neither compiles native apps or runs models.

## Maintainer build and publication sequence

This section is for the owner explicitly authorized to build/push the formal GitHub Release in this task. The documentation editor ran no Git, compilation, network, browser or services. Freeze and commit all intended release bytes first: the source ZIP uses a Git snapshot and excludes uncommitted files. Product declaration and extension manifest must be 0.36.1 with tag v0.36.1. Do not build from a drifting branch reference.

Frozen builder CLI, run from the complete canonical repository root:

```text
python -m tooling.build_release --ref HEAD --output artifacts/releases/v0.36.1 --node node
python -m tooling.build_release --verify --output artifacts/releases/v0.36.1
```

The first command takes the fixed HEAD Git snapshot and builds; --verify checks the specified output. See the [builder](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/build_release.py>). Verify archive-root layouts, each shared tree, metadata/versions, exact note bytes, asset set and SHA256SUMS. Assets exclude local environments, models, credentials and user data; all four native targets remain not_built.

1. Follow the [repository publication workflow](<../publishing/README.en.md>) to check main/projections and the sole remote, pushing fixed OIDs without force. Branch publication is not a Release/attachment receipt.
2. Create the version-matched v0.36.1 tag at the exact commit. The owner records tag creation, push and remote readback. Reconcile existing tags/Releases/assets first; stop on any OID/byte collision. Never force-push, delete the tag or replace old attachments.
3. The [tag workflow](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/.github/workflows/release.yml>) builds the exact tag commit with Node 22 and runs JavaScript tests, without npm/pip installation, models, audio, browser or native toolchains. A readonly build job precedes a publish job using contents:write on the built-in token.
4. Create a draft with title “v0.36.1 — Source, Web & Chrome Extension / 源码及Web与扩展构建”, the complete [Chinese and English body](<v0.36.1.md>) and prerelease=false. Upload exactly the six expected assets. Verify server-side names, sizes, actual downloaded SHA-256 and manifest. Keep it draft on failure and report the concrete gap.
5. Only after every asset check passes, set draft=false, keep prerelease=false and mark it latest as a regular Release. Read back the tag, Release status and all assets. The owner adds actual OID/check results; never claim CI or publication complete before verification.

Published tags and assets remain immutable. Future fixes use a new patch version and tag rather than replacing v0.36.1 files. No background synchronization or scheduled task is promised.
