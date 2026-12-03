# Exact offline Python installation plan｜v1 code contract

> CODE BUILD ONLY. This change addresses T01/T02 at declaration/plan/guard level. No package was installed, downloaded, restored, imported as a native provider or run as a product service for this batch. Tests use tiny synthetic wheel-shaped byte files and injected runners; the one child smoke test runs only the Python plan/unauthorized CLI, not pip, venv, a model or an application.

## Dependency decision (T01)

The previous service constraints disagreed with the existing checked-in exact locks. After read-only inspection of the current Python wrapper interfaces and package metadata, service declarations now use **websockets==17.4**, **sherpa-onnx==2.0.3** and its explicit **sherpa-onnx-core==2.0.3** companion. Locks were not upgraded or replaced with guessed downgrade versions. No broad upper-bound widening is used.

- The product API uses FastAPI WebSocket/ASGI, not a direct websockets client/server constructor. Read-only source inspection of the existing Uvicorn SansIO adapter and installed17.4 Python signatures found matching named interfaces and explicit handling for17.x headers.
- The online recognizer wrapper exposes from_transducer, create_stream, decode_stream, is_ready, get_result returning text, is_endpoint and reset; the offline Nano wrapper exposes the currently used from_funasr_nano keywords, create/decode and stream.result.text. Existing2.0.3 wrapper signatures match product call sites. sherpa-onnx metadata requires core==2.0.3.

These observations are **Python source interface evidence only**, not proof of native DLL/ABI, actual model compatibility, recognition quality, network handshake, dependency security or legal approval. The fixed declaration inventory now must have zero pin conflicts and no missing/ambiguous direct pin before installation execution. Actual runtime acceptance remains unverified.

## Default invocation is a read-only plan

```text
python tooling/bootstrap_environment.py
python tooling/bootstrap_environment.py --profile inference
```

[The entry](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/bootstrap_environment.py>) no longer invokes venv/pip at import or ordinary invocation and no longer installs floating requirements ranges. It reads exactly the base and inference lock texts, validates a narrow exact numeric name==version grammar and the sole fixed inference-to-base include, then prints a deterministic structured plan. Profile is control or inference. UTF-8 byte hashes of both locks commit exact source bytes. Control uses the base pins; inference merges the base and inference pins, rejecting cross-lock disagreement. Duplicate normalized names and URLs/editable/markers/options/extra includes reject.

The plan always reports install_ready:false until a separately authorized execute path has checked actual approved local artifacts. It does not discover or download a wheel, guess artifact hashes or claim vulnerability/license approval. sys.dont_write_bytecode is set before the first project import so an ordinary invocation without -B does not create project __pycache__. Cold-cache CLI and unauthorized-execute smoke tests use only Python and verify no project/runtime directory writes.

## Separately authorized execution (not exercised here)

A future real install requires all of:

1. An explicit human request permitting installation, separate from the current code-only phase. The environment flag is an accidental-start guard, not consent by itself.
2. --execute, profile selection and CANTO_INSTALL_AUTHORIZED=1. Authorization is checked before execute data reads, wheel reads, mkdir, writes or children.
3. Windows/amd64/CPython3.12 target, no automatic alternate platform or ABI fallback.
4. An operator-reviewed manifest at config/python-artifacts.control.json or config/python-artifacts.inference.json and its independently supplied --manifest-sha256.
5. Exactly the selected locked packages represented by matching local wheel files under .wheelhouse/{profile}/. No extra/missing/duplicate names or implicit transitive resolution.

[The template](<../config/python-artifacts.example.json>) intentionally has approval:pending, zero pins and no wheel rows; it is **not runnable approval**. Do not synthesize reviewed hashes or treat a familiar package name as license consent.

## Manifest and artifact contract

Top-level exact fields:

```text
{schema_version:1,approval:"operator-reviewed",
 target:{os:"windows",arch:"amd64",python:"cp312"},
 lock_sha256:{"requirements.lock":<64lowerhex>,"requirements-inference.lock":<64lowerhex>},
 wheels:[{name,version,filename,bytes,sha256},...]}
```

Names normalize by PEP503; versions are narrow numeric literals, not complete PEP440. One reviewed wheel is required per normalized selected package/version. Filenames must be safe basenames matching distribution/version and a conservatively supported tag: py3/py2.py3-none-any or cp312-(cp312|abi3|none)-win_amd64. This is a targeted allowlist, not a universal wheel-tag solver; otherwise compatible tag combinations may be refused pending explicit support. An exact locked declaration is not an installed/resolved/transitive graph proof.

At most256wheels; each1..512MiB and total≤2GiB. Both lock hashes and manifest SHA must match. Duplicate keys/nonfinite/excessive JSON nesting reject. Source wheel ancestors/files reject symlink/reparse/nonregular paths. Chunked hashing enforces declared size and compares pre/post path/descriptor metadata; Windows cross-API ctime/suffix-execute differences remain narrow. Every original wheel is verified **before** creating an environment/output directory.

No actual wheel was read in this implementation batch. Test wheel-shaped byte fixtures are not valid packages and are never handed to a real installer. Real wheel origin, signatures, package metadata, native payload, licenses and vulnerabilities require operator review outside these fixture checks. SHA-256 integrity does not establish authenticity or safe code.

## Isolated install workflow

Only after all admission checks, a new unique owned directory is created under .runtime/locked-environments/. Existing .venv and prior environments are not overwritten or auto-activated. Approved artifacts are copied to private staging while hashing the same stream. Requirements list exact **local staged wheel URI + SHA-256**, not a package-name candidate search. The child environment strips ambient PYTHONPATH, index/proxy variables and sets pip config to os.devnull.

Future child commands create the new venv, invoke isolated pip with no-index/no-deps/require-hashes/only-binary/no-cache and then pip check. There is no network/index fallback, source distribution build, upgrade discovery or resolver of extra dependencies. All18declaration-file evidence, both lock bytes and manifest bytes are rechecked before each child and after all children. A persistent service requirements change with unchanged locks therefore cannot report success. Staged wheel hashes are rechecked before completion.

Installing approved packages is still executing trusted Python/package-manager behavior: package .pth/startup or future native/library effects are **not sandboxed or proven network-free by these flags**. The tool disables installer discovery/fallback; it does not certify that arbitrary reviewed package code cannot have side effects. No actual execution was performed to substantiate a stronger claim.

Nonzero/uncertain child exits and detected evidence drift fail without exposing child stdout/stderr/paths/secrets. Cleanup targets only this newly allocated owned environment tree, never an existing environment or original wheel inputs. Point-in-time filesystem races, cleanup interruption, OS permission failures and child-process deadlines remain limitations, not an atomic installation transaction. A successful future install is not product/native/model runtime validation and does not start a content service.

## Tests and data exclusions

[17new plan/guard tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/supply_chain/test_install_plan.py>) cover exact pins, rejects, manifest/target/size/hash matching, default no children, unauthorized zero reads/writes, fake offline commands, injected failures preserving an old environment, lock and full-declaration drift, linked wheels and plain-Python cold-cache no-write behavior. The original synthetic two-conflict parser case remains as a regression even though current real declarations now align.

.wheelhouse, real python-artifacts.control/inference manifests and wheel files are excluded from source delivery and common source/test scans. Only the deliberately pending template ships. No credentials, actual operator artifacts or local environment are included in the source baseline.

T01 declaration conflict and T02 plan/guard source can be considered code-level remediated; T02 is **not fully closed** until approved real artifacts and an authorized clean-environment installation have been validated. Other platform profiles, wheel metadata/dependency graph audit, complete supply-chain/NOTICE/CVE, real native/provider compatibility and product acceptance remain unfinished. See [T01–T30 status](<../docs/remediation-status.md>).
