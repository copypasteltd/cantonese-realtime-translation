# Product gallery and interface previews

[简体中文](<README.md>) · [Project home](<../../README.en.md>) · [All media sources and SHA-256](<publication-manifest.json>)

![Actual Web workbench, administration and extension-module screenshot overview](<previews/product-overview.png>)

This gallery shows **actual page screenshots, recordings, screenshot compositions and source-informed interface studies**, each with its origin. Demo text is synthetic; no audio was captured and no model was invoked.

## Actual Web pages

![Bilingual caption workbench](<screenshots/web-workbench.png>)

*Original Web capture: Cantonese source, Chinese translation and an independent human edition.*

| Login | Session roles |
| --- | --- |
| ![Actual login page](<screenshots/web-login.png>) | ![Actual session-role management](<screenshots/admin-role-page-1.png>) |

| Terminology and retention | History and review |
| --- | --- |
| ![Actual terminology/retention controls](<screenshots/admin-overview.png>) | ![Actual transcript history loading](<screenshots/web-transcript-history.png>) |

Administration and captions share one Web workbench. [Web guide](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/web/README.en.md>) · [API guide](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/README.en.md>).

## Watch the workflow

![Actual Web role-page recording at4x speed](<gifs/web-admin-demo.gif>)

*Explicit role loading and Next; silent GIF preview at4× speed. [Original-speed MP4](<recordings/web-admin-demo-raw.mp4>) · [Short MP4](<recordings/web-admin-demo.mp4>)*

## Chrome extension module demo

![Actual extension management module in a UI harness](<screenshots/extension-harness-role-page.png>)

![Extension module connecting and loading roles, at4x speed](<gifs/extension-harness-demo.gif>)

Actual sidepanel HTML/CSS and management modules connect to the real local API; the harness mocks Chrome messaging. **This is not a loaded MV3 extension or capture validation.** Only successful Connect/Load roles are claimed, not Save or page navigation. [Original-speed MP4](<recordings/extension-harness-demo-raw.mp4>) · [Short MP4](<recordings/extension-harness-demo.mp4>) · [Extension guide](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/chrome-extension/README.en.md>).

## Native interface studies

![Windows, macOS, Android and iOS source-interface studies, not running applications](<previews/native-previews.png>)

These studies are drawn from current control source: **NOT BUILT, not device photographs or runtime screenshots**. Permanent Chinese/English labels remain inside each image. Controls are regrouped for explanation; actual OS layout may differ. The illustrated idle state has empty captions and no fabricated recognition result.

| Desktop source studies | Mobile source studies |
| --- | --- |
| [![Windows](<previews/windows-ui-preview.png>)](<previews/windows-ui-preview.png>) | [![Android](<previews/android-ui-preview.png>)](<previews/android-ui-preview.png>) |
| [![macOS](<previews/macos-ui-preview.png>)](<previews/macos-ui-preview.png>) | [![iOS](<previews/ios-ui-preview.png>)](<previews/ios-ui-preview.png>) |

[Control sources, reviewed ranges and generator provenance](<previews/native-preview-provenance.json>) records reference-file hashes. The images establish no SDK/type checking, signing, device or performance validation.

<details>
<summary>Capture and transformation record</summary>

- Actual screenshots/recordings:2026-12-03, Asia/Taipei. The [isolated demo factory](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/demo_site.py>) serves actual Web/API modules with synthetic RAM data; provider remains not_ready, track creation and stream WebSockets are refused.
- Web: login → load20 roles → Next to remaining7; captions and explicit segment-history loading also observed. Raw video:183.666s,1424×848,silent.
- Extension harness: Connect → Load roles returned20 rows. The capability later expired, making the final fill readonly and unexecuted. Raw video:180s,1084×848,stopped at its duration limit, not an entire-task recording.
- Short MP4/GIF: Web115–183s, harness100–179s, local FFmpeg4× speed/downscale/resample, without inserted or redrawn UI. Screenshot composition only arranges/resizes original captures, which are retained.
- Native studies use Pillow and reviewed control source, with no App execution, native build, SDK installation, browser, audio or model invocation.
- The [media manifest](<publication-manifest.json>) records18 image/video files with actual lengths, SHA-256 and type. Hashes verify integrity, not signatures or authenticity.
- Demo, recording and task browser windows were closed.

</details>

## Maintaining these views

Update both README languages, media provenance and relevant version notes with UI changes. Recapture within the current runtime authorization. Preserve original captures and label source studies explicitly; verify before synchronizing through the [publishing workflow](<../publishing/README.en.md>).
