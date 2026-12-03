# Repository publication and on-request maintenance

[简体中文](<README.md>) · [Documentation hub](<../README.en.md>) · [Release records](<../releases/README.en.md>)

> This is a **publication specification and review gate**, not a receipt saying “pushed,” and not production approval. The [publisher](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/publish_repository.py>) interface was checked against its actual argument-parsing source; still verify current help/tests/plan before execution. If missing or different, stop and reconcile rather than inventing a plausible replacement command.

## 1. One repository, nine bounded branches

The only confirmed Git remote is:

~~~text
git@github.com:copypasteltd/cantonese-realtime-translation.git
~~~

The [GitHub repository](<https://github.com/copypasteltd/cantonese-realtime-translation>) uses author **carzygod / carzyg@outlook.com**. Remote configuration is not proof of a push. Public readability is not a commercial source/model license. The repository license remains unspecified and owner-decided; do not invent MIT/commercial terms.

| Branch | Generated content focus | Entry/link rule |
| --- | --- | --- |
| main | Complete canonical source filtered by publication exclusions; integration changes happen here | Authoritative code, contracts, builds and overall status |
| docs | Documentation-content projection: hub, architecture, requirements, implementation/remediation, publication and media provenance | Retain docs paths; source links target main, not a second copied canonical codebase |
| web | Web source and necessary shared/build support | Retain apps/web; generate root landing from the component README, rebasing links |
| extension | Chrome extension source and necessary shared support | Retain apps/chrome-extension; no borrowing Web private entry points |
| windows | Independent Windows project and related support | Retain apps/windows; not_built unchanged |
| macos | Independent macOS project and related support | Retain apps/macos; not_built unchanged |
| android | Independent Android project and related support | Retain apps/android; not_built unchanged |
| ios | Independent iOS project and related support | Retain apps/ios; not_built unchanged |
| server | API/inference-worker with necessary contracts/examples/test support | Retain services paths; no models/runtime databases/production keys |

The **reviewed plan** defines the exact allowlist, shared dependency closure and support scripts; projections do not automatically copy all main. Main's all-client checks may not run inside a component projection. Component commands retain canonical paths; return to main for missing cross-client context rather than weakening boundaries.

main uses the product root worktree; the other eight branches use its .worktrees directory. Root .publication holds local plans/publication.json mapping receipts. .worktrees and .publication are ignored local metadata, not public source. Compare identity/history/content before handling existing directories, worktrees, branches or remote refs. Never delete/reset/rebase/force/overwrite unknown work.

**Edit canonical source/docs on main, then regenerate projections.** Do not hand-patch docs/component branches: it creates untraceable drift. Fix main, check it, replan and update projections through ordinary successor commits, not history rewrites. Generated branches do not imply automatic background publication.

## 2. Human requests and permissions remain separate

Updates run manually only on an explicit request. No scheduler, background watcher/synchronization, silently pushing hook or automatic publication service. The current request authorizes the one remote above, not extra repositories/mirrors, GitHub Release uploads, package registries, stores or a public demo service.

Default work remains CODE BUILD ONLY. The separate exception allows only a temporary loopback/in-memory/NON-MODEL Web/API demo and page-media capture: no audio, inference/providers, native apps/SDKs/compilation, installs or Docker/WSL/virtualization. CANTO_RUNTIME_AUTHORIZED=1 is only an accidental-start guard, not human permission. Stop owned demo/recording processes and close unused task tabs afterwards.

## 3. Publication state machine: plan → review/stage → apply → push → verify

| Stage | Permitted effects | Required evidence/review |
| --- | --- | --- |
| plan | Read selected source and construct public-file/branch plan; only the selected local plan output may be written | Exact remote, source hashes, exclusions, nine branch trees, media selection; local/remote collisions still require apply/push preflight |
| Review/stage gate | Human review of the plan/candidate bytes; not network publication or an invented extra CLI | Sensitive data, fixture truth, bilingual links, license, media consent/labels, build scope, readiness limits |
| apply | Offline generation of Git content, commits and local independent worktrees | Unchanged reviewed hashes, fixed author, safe paths, approved bytes only; generated OIDs/content hashes/source relation |
| push | Explicit network write to the single remote, atomic and non-force for nine branches | Recheck destination/remote refs; preserve unknown history; no implicit tags/extra refs |
| verify | Read refs from that same remote and compare actual local generated OIDs | Every intended ref matches; differences remain unverified, not “command sent therefore success” |

**Stage is a review gate, not a stage subcommand in the current interface.** The agreed actions are plan, apply, push and verify only. apply is not a remote update; do not say “nine branches published” before verification. Matching OIDs prove consistency of selected Git objects, not signatures, licensing, actual test execution or product security.

### Agreed CLI interface

From the complete main source worktree root, use existing Python. No password/token arguments. Git/SSH uses the user's existing credential channel; do not copy private keys into the project.

~~~text
python tooling/publish_repository.py --include-media plan --output .publication/plan.json
# Review the plan first; only then execute this still-offline local operation:
python tooling/publish_repository.py --include-media apply --plan .publication/plan.json --message "Publish 0.36.0 source baseline and bilingual documentation" --author-name carzygod --author-email carzyg@outlook.com
# These next steps contact the confirmed GitHub remote; do not blindly chain them:
python tooling/publish_repository.py --include-media push
python tooling/publish_repository.py --include-media verify
~~~

Global --root PATH, --remote URL and --include-media go **before** the subcommand. An explicit --remote must equal the sole confirmed URL above. Keep root/remote/media selection consistent across steps. plan accepts --output; apply uses --plan, --message, --author-name, --author-email. --no-worktrees is only for an explicitly chosen no-worktree plan, not a silent substitute for the requested independent worktrees. A no-media plan cannot silently gain media later. Changed files/stale plans require replan/review, not bypassing hashes.

These are interface examples, not this run's execution record. The coordinating publisher records real help, exit codes, generated hashes, remote readback and results; current status is in the [0.36.0 publication record](<../releases/0.36.0-publication.en.md>).

## 4. Candidate source and exclusions

Use an explicit allowlist plus denylist/content review. [.gitignore](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/.gitignore>) or a clean-looking git status is insufficient. In particular exclude:

- .venv/virtual environments, node_modules, caches, __pycache__, .runtime, .data, actual service data/databases, SQLite/WAL/SHM, runtime secrets and actual local configuration.
- Keys, real passwords/tokens, cookies/CSRF, SSH/certificate private keys, unapproved actual model approval/config files, machine-absolute paths, real accounts, logs/traces/crash dumps, original audio/private content.
- Model weights/runtime binaries, corpora/actual evaluation inputs, downloads/wheelhouses/SDKs/installers, dist/bin/obj, old source/Web/extension ZIPs and other packaged artifacts.
- Prototype code, files outside product, symlink/reparse escapes, unrelated worktree content, Git metadata and auto-discovered extra media.

Source, actual dependency declarations/locks, secret-free examples, contracts, synthetic fixtures and reviewed docs may be retained. The [code-check summary](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/artifacts/code-check/summary.json>) and [declared dependency inventory](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/artifacts/dependency-inventory.json>) are **explicit exceptions**, not permission to upload all artifacts/logs/ZIPs. Label historical reports historical. A declaration inventory is not a complete runtime SBOM/license/CVE audit.

Synthetic fixture passwords may remain only after confirming that they are labelled fixtures and not effective production credentials. Do not remove security tests merely to eliminate keyword matches, and do not excuse real secrets because they appear in tests. Review candidate bytes without echoing actual secrets.

### Git and credential safety

1. Confirm working/repository roots and record pre-existing user/collaborator edits. Select approved candidates only; never git-add an entire disk/untracked tree.
2. Use only the confirmed author. A remote nickname is not authority: the final URL must match exactly.
3. Read target refs before push. Unknown same-name branches, non-fast-forwards or concurrent changes require review. Inspect atomic failures; no forced push/ref deletion/alternate-protocol bypass.
4. Existing SSH agents/system credentials may serve Git, but never copy/log/publish secrets. Do not print credential-helper/environment/private-key contents to diagnose auth.
5. Read every intended ref from the same remote after push and compare OIDs. Claim only verified scope; otherwise keep pending.

## 5. Bilingual/media maintenance and later manual updates

For each explicit update request:

1. Change actual source/docs on main within app boundaries. Check [implementation status](<../implementation-status.md>), [98 requirements](<../implementation-ledger.md>) and [T01–T30](<../remediation-status.md>). Update only evidence-supported items, never bulk-upgrade acceptance.
2. Update Chinese/English READMEs, version records and changelog together. Features, limits, numbers, commands and links must correspond. Confirm any owner license decision; otherwise retain “unspecified.”
3. If media exists, review its manifest: explicit path/SHA-256/public=true/contains_personal_data=false, capture method/version/commands and limitations. Include only approved files with --include-media. Missing manifest, wrong digest or private data excludes it. The [media index](<../media/README.en.md>) tracks pending/actual states; the coordinator generates docs/media/publication-manifest.json from real approved files.
4. Label actual Web/admin captures “actual page, NON-MODEL demo”; extension harness “not actual MV3 runtime”; synthetic captions synthetic. Native not_built targets get no runtime images. Never use generated/re-skinned UI as a claimed native screenshot.
5. Rerun the existing-environment [no-service unified check](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/code-check.mjs>) and publisher tests; record current commands/time/results/hashes. Do not reuse historical 3052 as a latest result. Report missing dependencies; do not install.
6. Replan/review, offline apply, inspect scope, then explicitly push/verify. Mark publication complete only after remote readback evidence exists.

If no network update is requested, stop at local review/apply and say “not pushed.” If only docs, media or local checks finished, report only those facts. Repository publication does not establish real audio/model quality, native compilation, distributed HA, signing/notarization/stores or license approval.
