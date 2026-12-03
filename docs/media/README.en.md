# Actual UI media index

[简体中文](<README.md>) · [Provenance and SHA-256 manifest](<publication-manifest.json>) · [Publishing workflow](<../publishing/README.en.md>)

> Captured 2026-12-03, Asia/Taipei, during the explicitly authorized local **NON-MODEL** demo. Actual [Web source](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/web/src/index.html>) / [API factory](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/app.py>) use synthetic RAM fixtures. This is not recorded speech, recognition/model quality, production or native acceptance. All images/recordings retain the LOCAL DEMO banner and SYNTHETIC text.

## Available media

| Scope | Screenshots | Short video | GIF | Evidence boundary |
|---|---|---|---|---|
| Web login | [PNG](<screenshots/web-login.png>) | [Raw recording](<recordings/web-admin-demo-raw.mp4>) | — | Actual production UI, PUBLIC disposable demo identity, masked password |
| Caption workbench | [PNG](<screenshots/web-workbench.png>) | Raw video covers login/management | — | Seeded bilingual text, not model output |
| Embedded administration/role pages | [Roles](<screenshots/admin-role-page-1.png>), [terms/retention](<screenshots/admin-overview.png>) | [4× MP4](<recordings/web-admin-demo.mp4>) | [GIF](<gifs/web-admin-demo.gif>) | Administration is inside the workbench, not a separately shipped admin App |
| Transcript review/history | [PNG](<screenshots/web-transcript-history.png>) | — | — | Real loading of separate readonly machine/human histories; synthetic fixtures |
| Extension management UI harness | [PNG](<screenshots/extension-harness-role-page.png>) | [4× MP4](<recordings/extension-harness-demo.mp4>) | [GIF](<gifs/extension-harness-demo.gif>) | Actual sidepanel HTML/CSS and panel/manager modules plus real local API; mocked Chrome messaging, **NOT a loaded MV3 extension** |
| Windows/macOS/Android/iOS | Not captured | Not captured | Not fabricated | **NOT BUILT**; no SDK installation, compiler or native App execution |

![Synthetic caption workbench](<screenshots/web-workbench.png>)

![Administration role page](<screenshots/admin-role-page-1.png>)

![Extension UI harness, not MV3 execution](<screenshots/extension-harness-role-page.png>)

## Observed actions and derivation

- Web: actual login → explicit first20-row role Load → Next to remaining7. Caption workbench and explicit segment-history loading were also observed. No Start/capture/audio permission/model invocation.
- Extension harness: explicit Connect → Load roles returned20rows. The loaded capability later expired; the final fill was readonly and not executed. **No successful flip or Save is claimed.** Its recording reached the180-second cap, not the entire task.
- [Raw Web MP4](<recordings/web-admin-demo-raw.mp4>):183.666s,1424×848,silent,BrowserSkill complete/user_stopped.
- [Raw harness MP4](<recordings/extension-harness-demo-raw.mp4>):180s,1084×848,silent,complete/duration_limit.
- Short MP4/GIF: Web source115–183s; harness100–179s. Local FFmpeg trim, **4× speed**, resampling and downscaling, nonessential metadata removed. No inserted or redrawn UI frames. Looping GIFs are previews, not realtime performance evidence.
- Actual byte lengths, SHA-256, sources and transform ranges are in the [manifest](<publication-manifest.json>). Hashes are not signed authenticity or comprehensive security evidence.

## Reproducible safe demo

The [demo tool](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/demo_site.py>) binds only127.0.0.1:18780 with a RAM database. Provider stays not_ready; track POSTs and stream WebSockets are refused. It serves existing static builds and never builds them itself.

```bash
node tooling/build.mjs
CANTO_DEMO_AUTHORIZED=1 python -X utf8 -B -m tooling.demo_site --authorized-demo
```

PUBLIC fixture identity demo@example.test and its source-defined public password are disposable local-demo data, not production secrets. Harness URL: http://127.0.0.1:18780/_demo/extension.

Recording, task Agent Windows and unused task tabs were closed; the managed demo process was stopped and its termination collected. Unrelated applications were untouched. Exported media remain independent files, not remote-recall or physical-erasure evidence.

## Maintenance

On relevant UI changes, update both language READMEs, media provenance and release notes together. Recapture only within authorized scope, then use publisher --include-media to plan/apply/non-force push/verify. Native and real extension lifecycle acceptance remain outstanding; harnesses, placeholders and generated images must never impersonate runtime evidence.
