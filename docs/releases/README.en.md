# Release-record index

[简体中文](<README.md>) · [Documentation hub](<../README.en.md>) · [Repository publishing](<../publishing/README.en.md>)

This separates **source-version records, repository publication and distributable product releases**. A written note or locally generated branch is not a push. Readable GitHub branches do not mean native installers, real models, signing, stores or product acceptance are complete.

## Current record

**currentRelease:** [v0.36.0 — Source, Web & Chrome Extension / 源码及Web与扩展构建 (complete Chinese and English body)](<v0.36.0.md>) · [Download, usage and formal-release guide](<RELEASE.en.md>) · [简体中文指南](<RELEASE.md>). Scope is SOURCE + WEB + EXT, targeting a regular non-prerelease. Keep it draft until asset verification; the release owner records actual OIDs, checks and public status. All four native targets remain not_built and product acceptance remains0.

| Baseline | Record | Known evidence | Publication status |
| --- | --- | --- | --- |
| 0.36.0 | [Initial-publication preparation](<0.36.0-publication.en.md>) | Existing source/historical 3052-assertion check; new bilingual docs, projection tooling and current media need their own evidence | Pending the coordinator's current checks, plan/apply/push/verify and actual hashes/remote readback |

0.36.0 comes from the [main version declaration](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/package.json>); adding notes does not silently bump it. See [implementation status](<../implementation-status.md>) for 0.17–0.36 increments/limitations; those historical sections are not rewritten here as signed distribution history.

## Required contents of a record

1. **Scope:** distinguish actual code behavior from documentation/tool/media changes; link authoritative contracts/actual targets, never specifications presented as implementations.
2. **Validation date/source:** commands, existing environment, exit status, test coverage, timestamp/time zone, summary and source digest/Git OID. Label history historical; unrun current checks pending. Never copy an old total as a new result.
3. **Media truth:** distinguish actual-page NON-MODEL demos, extension sidepanel harnesses and source diagrams. Synthetic captions are not recognition; not_built native targets have no runtime capture. Include media only through explicit provenance/hash/public approval/no-personal-data declarations.
4. **Publication target:** the exact single remote, nine-branch mapping and each generated/read-back OID. Record local apply, network push and remote verify separately. Do not imply tags/GitHub Releases/assets were created when they were not.
5. **Remaining scope:** preserve four-native not_built, real-browser/audio/model quality/performance, signing/stores, licensing and production-governance limits; map T01–T30/98 requirements, never bulk-upgrade accepted status.
6. **Paired maintenance:** keep Chinese/English notes, relevant READMEs, changelog and media provenance consistent in the same update. Update manually on an explicit request; no background publication/scheduled synchronization.

## Interpreting evidence

- The [unified checker](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/code-check.mjs>) supports only its actually executed scope. Mocks, native-source assertions and synthetic text/clocks are not real platform/model execution.
- The [historical check summary](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/artifacts/code-check/summary.json>) traces an existing baseline, but edits require a current check. A report's timestamp alone does not bind it to subsequently changed bytes.
- The [evidence-bound handoff](<../remediation-handoff.md>) verifies mapped-byte consistency, not signing authenticity, legal approval or product acceptance. Rebuilding it needs matching source/ledgers.
- All [T01–T30](<../remediation-status.md>) remain and overall work is incomplete. [Product acceptance](<../implementation-ledger.md>) remains **0 of 98** requirements; release docs cannot erase that boundary.

No repository license has been established. “Release” must not imply MIT/commercial licensing or approved model rights. Source-hash integrity is not publisher signing. A real product distribution needs separately established build, quality, security, rights, platform and authorization evidence, not automatic approval by this index.
