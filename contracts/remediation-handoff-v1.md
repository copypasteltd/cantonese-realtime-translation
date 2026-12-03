# Evidence-bound remediation handoff | v1 code-stage contract

> T30 consistency/delivery tooling, not whole-objective completion. It preserves all T01–T30 and98requirements, product accepted0, runtime unverified and objective_complete:false. No service, browser, network, audio/model/provider, native SDK/compiler/App, install, containers or WSL is run or authorized by generating this report.

## Purpose and boundaries

The handoff separates remaining code/preparation from tasks requiring explicit runtime/toolchain authorization, approved assets, human business/privacy/legal rules, external platform approval or later scope. Categories overlap: a task can still need code AND approval. No category is a goal-blocked verdict, a request for sandbox escalation, a scheduled task or permission to execute commands. The next action is plain text, not an automatic instruction runner. Tests, source coverage and code-stage tags do not accept product requirements.

The original task title/state/current code delivery/remaining boundary comes from the current [remediation generator](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/update_remediation_status.py>), not a second hand-maintained replacement table. The same30IDs remain in order. Reviewed explicit per-task gate classifications and next code/preparation actions may add detail but cannot delete or mark a task complete. The [98-requirement ledger](<../docs/implementation-ledger.json>) remains separate, with every acceptance uncompleted and every runtime validation unapproved.

## Read-only builder and explicit output

The [handoff builder](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/remediation_handoff.py>) exposes build_handoff(root), verify_handoff(root,document), render_markdown(document) and main(root,check=False). Importing or building starts no process, listener, timer, model, browser or native tool. build/verify only read explicit inputs. Default CLI main explicitly writes only docs/remediation-handoff.json and docs/remediation-handoff.md after all inputs validate; --check verifies the existing report and matching rendered Markdown without writes. Publication is safe per file, not an atomic two-file transaction.

JSON is strict bounded UTF8: duplicate keys and nonfinite numbers reject. Paths are explicit relative regular source files, not globs/URIs/includes; parent traversal, absolute/UNC/reparse/symlink and sensitive runtime/config/model/corpus paths reject. The existing bounded source-reader checks source identity before/after read. File content is never retained in the handoff: only relative path, byte count and SHA256, plus already-sanitized status/ledger metadata. There is no recursive directory scan or transcript/auth/body collection.

## Current input requirements

Six required documents bind the result: package.json, artifacts/code-check/summary.json, artifacts/dependency-inventory.json, docs/remediation-status.json, docs/implementation-ledger.json and docs/requirements/requirements.json. Package/remediation versions must match the current generator version. Saved status and ledger must exactly match fresh read-only outputs from their official builders. Stale rows with the same test count are not accepted as fresh.

The summary must describe the current code-build-only phase and actual Boolean passed:true, with service/model/browser-start flags and native_compilation_verified all actual false. Every required step is present once in the expected order, passed with actual integer exit0and timed_out:false; the four suite counts are actual positive integers and sum exactly to the actual integer executed_test_assertions. Missing fields, numeric Booleans, failed/timed-out steps or an accepted runtime/native flag reject. This is structural/current evidence validation, not authentication of an honest CI host or proof no process anywhere ran.

Dependency declaration conflicts must be an actual empty list. All30tasks must retain product_acceptance:not_evaluated/runtime_verified:false and overall objective_complete:false/product_requirements_accepted actual0. All98unique requirement IDs must match the saved ledger; no product/runtime acceptance can be introduced. Unknown or missing task classifications reject rather than silently dropping future-scope work.

## Mapped evidence fingerprints and freshness

The builder hashes the six inputs, its own contract/tool/generator/checker files, and the unique current source/evidence paths referenced by the official task and requirement mappings. It does not hash itself through its output documents; docs/remediation-handoff.* are excluded from evidence references to avoid a digest cycle. Evidence count/individual/aggregate byte limits reject excess rather than producing a partial-success report.

A deterministic fingerprint binds the sorted selected-file manifest, version/input metadata and task classifications. At the end the selected bytes are read again to detect observed changes during generation. verify_handoff rebuilds from CURRENT files and compares the entire canonical document, not only a caller-supplied digest or test count. Any input/source/classification/version change requires regeneration; tampering with saved counts/manifest/task gates is rejected. Determinism means identical selected inputs yield identical reports, not cryptographic authenticity.

There is no atomic global workspace snapshot: a later edit after the last check can still occur. The fingerprint covers mapped files, not every unreferenced source, runtime asset, secret, dependency binary or externally obtained record. Source archive packaging has its own per-file digest manifest. This report is not a signature, provenance authentication, comprehensive secret/license/CVE audit, native compilation, real quality/P95/capacity assessment or product acceptance.

## Required handoff presentation

The human-readable output must plainly show baseline version, current code-test total and its limits, all30task entries, gate/category overlap and concrete next preparation/code steps. It must list code work that remains without treating forbidden runtime as the sole explanation. Runtime/toolchain/assets/policy/external/later-scope prerequisites must not be rendered as approved. No automatic continuation, deployment, installer or model command is emitted or scheduled.

After generation, changing the official ledger/status or mapped files makes --check fail. Re-run the official generators from a passing current summary, then explicitly regenerate the handoff; there is no automatic repair of invalid evidence. If any read is unreadable, corrupt, unsafe, oversized or unstable, generation fails with a fixed safe error code and no valid-looking partial handoff.

Tests use synthetic temporary files and fixed classifier examples only; they do not exercise native code, provider/models, audio, browser, API listeners or production infrastructure. The tool strengthens T30 traceability while [T01–T30](<../docs/remediation-status.md>) remains incomplete.
