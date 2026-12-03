# Pinned local model assets and operator approval｜v1 code contract

> CODE BUILD ONLY. This document describes implemented source and temporary-fixture tests, not approval to start services or use any real model. It is not legal advice, independent licence verification, a digital signature scheme, remote-provider attestation, or a complete software supply-chain audit.

## Admission and trust boundary

The future operator must independently pin BOTH the manifest bytes and the approval bytes by SHA-256. Environment/local configuration is the trusted administrative boundary; a caller able to replace both documents and both pins can attest a different policy. The verifier cannot establish who actually approved it or whether a licence interpretation is correct. There is no automatic production approval, self-discovered model path, download, licence guessing or approval writer.

Default ASR and MT providers remain disabled. Disabled startup does not open a model or policy document. An enabled provider requires a matching profile, intended purpose, pinned approved record and verified declared files BEFORE its loader runs. Worker readiness remains false and inference returns503 when admission fails. A policy result alone does not grant human runtime permission; CANTO_RUNTIME_AUTHORIZED=1 is still only an anti-accidental-start guard.

## Documents and independent pins

The documents use strict UTF-8 JSON, at most256KiB each, unique keys, no NaN/infinity, no unknown schema fields. Both pins must be64hex characters and match the exact document bytes before either document is interpreted. Relative document paths, UNC/device/ADS paths, traversal, symlinks, junction/reparse components and nonregular documents are rejected. Only explicit absolute local paths are accepted.

Manifest fields:

```text
{schema_version:1, profile, assets:[
  {id, role:"asr"|"mt"|"runtime", path:<POSIX relative>, bytes:<positive integer>, sha256, license_id}
]}
```

Maximum128assets,64GiB per asset and128GiB global declared bytes. Asset IDs and role/path combinations are unique, including Windows case aliases. Relative paths cannot contain traversal, absolute/drive syntax, backslashes, device names, controls or ambiguous trailing components. All roles are schema-validated; all extra assets declared in a bound role are hashed, not merely the required subset.

Approval fields:

```text
{schema_version:1, profile, manifest_sha256,
 purposes:["local-evaluation"|"commercial-service"], approved_by, decision:"approved",
 approved_at:<UTC RFC3339>, expires_at:<UTC RFC3339>,
 license_records:[{license_id,evidence_sha256,attribution_required,attribution_notice,restrictions_acknowledged}]}
```

Exact profile/manifest digest/purpose must match. Approval cannot be future-dated, expired, inverted or valid for more than366days. License records exactly cover all manifest license IDs, including unbound roles; each must acknowledge restrictions. Required attribution must contain a nonblank notice. The evidence digest is an operator assertion/reference: this implementation does not fetch or independently evaluate its legal source.

## Explicit bindings and asset verification

The caller supplies role-to-root bindings with an absolute local directory and required relative files. Nano ASR requires the three INT8 ONNX files plus tokenizer.json, tokenizer_config.json, vocab.json and merges.txt below Qwen3-0.6B. The separate [private online provider](<private-online-asr-v1.md>) instead binds encoder.onnx, decoder.onnx, joiner.onnx and tokens.txt with its distinct profile; a Nano approval cannot authorize that profile. MT and runtime require the configured GGUF and native executable basename. The standalone policy helper hashes only bound roles but checks all manifest/license schema. Future local supervisor binds all3roles; the worker binds selected providers.

Each selected regular file must match declared exact size and SHA-256. Reading is chunked≤1MiB with cooperative monotonic deadline checks; pre/post path-chain and file-descriptor metadata detect observed replacements/changes. Symlinks and reparse/junction components are refused. Windows cross-API comparisons account narrowly for CPython lstat/fstat ctime semantics and suffix-inferred execute bits; same-source pre/post comparisons retain complete ctime/mode. Tests cover a tiny .exe file as data only, never execution.

Verification is point-in-time and does not lock bytes for a later ONNX loader or subprocess. It does not prevent an administrator/malicious local writer changing files after validation. Deployments must use OS-protected immutable/read-only asset stores or a stronger bound loader/signed artifact mechanism. A deadline is checked before/after reads; Python stdlib cannot preempt a blocked OS I/O call. Large-file throughput and actual model layouts have not been measured in this phase.

## Worker and supervisor enforcement

Worker configuration adds CANTO_MODEL_MANIFEST, CANTO_MODEL_MANIFEST_SHA256, CANTO_MODEL_APPROVAL, CANTO_MODEL_APPROVAL_SHA256, CANTO_MODEL_PURPOSE, CANTO_MT_MODEL_PATH, CANTO_MT_RUNTIME_PATH and CANTO_POLICY_TIMEOUT_SECONDS (default120, maximum600). No dotenv or actual config is discovered. Existing ASR/MT/load/body budgets remain independent.

A dedicated bounded verification worker completes before loaders. UTC expiry and a separately captured monotonic deadline control readiness; clock rollback cannot prolong a loaded approval. Admission is rechecked after request body parsing, inside the actual inference executor call, and before returning output. A result crossing expiry is discarded. Already-running native work cannot necessarily be cancelled, and its stage slot remains held until true completion; do not claim it was killed.

Local MT bindings only permit loopback endpoints: hashing local paths cannot attest what arbitrary remote services serve. Even a loopback health response does not cryptographically prove which model an externally started server loaded; the supervisor starts the selected checked executable/model, but stronger process attestation remains unfinished. An externally supplied remote URL is therefore not an approved substitute.

Future tooling/run_local.py verifies policy BEFORE creating runtime directories, secret files, logs, port probes or child processes. Each launch and translation-readiness probe checks UTC/monotonic expiry, probe timeouts are limited by remaining approval, and the existing child-owner cleanup stops its own processes on expiry. No such launch was run during this code phase.

## Read-only preflight tool

The current CLI and local supervisor remain Nano phrase-mode configuration only; online provider configuration/startup integration is not implemented there. The explicit CLI requires an absolute --config. Without --verify-assets it validates a bounded config and local metadata only; it does not open manifest/approval/weight bytes or report assets_verified:true. With that explicit flag it hashes only the declared configured files and returns sanitized verification metadata plus trusted local worker handoff paths; it never starts a listener/provider/process or writes approvals. No command in this phase was run against real model configuration or weights.

The [local config example](<../config/local-models.example.json>), [manifest example](<../config/model-assets.example.json>) and [approval example](<../config/model-approval.example.json>) are intentionally unapproved placeholders. Zero hashes,1-byte asset sizes, decision pending, empty attribution and unacknowledged restrictions are not usable grants. Do not change those into actual operational approvals without a human review and independent digest calculation. Real documents/pins should remain in the operator-controlled policy store, outside public source packages.

## Public state and errors

Private worker health adds model_policy:{verified,status,purpose,manifest_sha256}. It never exposes paths, approval text, approver IDs, notices, licence evidence or secrets. Fixed failure codes include model_policy_missing/invalid/pin_mismatch/deadline, model_approval_rejected/expired, model_purpose_denied and model_asset_missing/mismatch/unsafe/changed. The API only consumes provider ready/profile; no signed legal compliance claim is propagated.

## Evidence and remaining work

[Asset policy tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/inference/test_model_policy.py>) use temporary tinyfiles for pins, strict JSON, schema, roles, traversal/symlink/junction, tamper, file changes, expiry and Windows metadata. [Preflight tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/boundaries/test_model_preflight.py>) exercise plan-only/no-open and an actual nine-tiny-asset policy integration. [Runtime admission tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/inference/test_model_gate_runtime.py>), [mock HTTP boundary tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/inference/test_worker.py>) and [supervisor ordering tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/boundaries/test_supervisor_model_gate.py>) cover disabled/failed/expired admission, upload/dispatch races and zero-start side effects. No actual weight was inspected or executed.

Real legal review, accepted attribution delivery, authenticated approvals/KMS, signed manifests/SBOM, immutable loader binding, model/runtime provenance, GPU/CPU throughput, approved deployment region and true streaming ASR remain incomplete. Existing Nano weight licensing is not assumed Apache solely from its code package; the operator must review the exact artifact licence before approving purpose.
