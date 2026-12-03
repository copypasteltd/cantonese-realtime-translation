# Declared dependencies and source artifact provenance｜v1 code contract

> CODE BUILD ONLY. This is a **source declaration inventory and artifact-content integrity tool**, not a complete runtime SBOM, registry/installed-environment scan, license or vulnerability audit, signature, SLSA attestation, or production release approval. No dependencies were installed, restored or downloaded; no package manager, model, browser, device, native SDK or service was started.

## Fixed source inventory

[dependency_inventory.py](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/dependency_inventory.py>) reads exactly the18paths declared by [MANIFEST_PATHS](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/supply_chain/declarations.py>). It never executes a manifest, follows an include to an arbitrary path, enumerates installed distributions or queries a registry. Each source is≤128KiB and the combined declarations≤1MiB. Reads reject linked/reparse ancestors and nonregular files, use bounded descriptor reads, and compare observed identity/metadata before and after. Windows cross-API mode/ctime differences are narrowly handled; full same-source comparisons remain intact.

```text
python -X utf8 -B tooling/dependency_inventory.py
python -X utf8 -B tooling/dependency_inventory.py --check
```

The first command atomically replaces only [the inventory](<../artifacts/dependency-inventory.json>) under the existing safe artifacts directory. The second compares current fixed-source bytes with that inventory without rewriting it. Output is a fixed summary, never arbitrary source lines or exception/path text. Conflicts are data, not automatically repaired; exit0 means inventory generation/check succeeded, not that declarations are compatible or approved. Unknown flags and abbreviated options are rejected.

### Parsing scope

| Family | What is observed | What remains unknown |
|---|---|---|
| Root/API/worker requirements and two locks | Narrow PEP503 name normalization; numeric comparison clauses; exact numeric lock pins; only the fixed inference-to-base lock include | Full PEP440, extras, environment markers, URL/VCS/editable dependencies, artifact hashes and installed/transitive graph |
| Root/Web/shared package JSON | Named dependency maps, safe literal specs, workspace declarations, exact-field types and duplicate-key rejection | npm resolution, lockfile graph, install scripts, bundled/browser transitive content |
| Windows project XML | Literal PackageReference Include/Version; XML entity/doctype rejection and node cap | NuGet restore/lock/artifact/license metadata and actual NAudio/native linkage |
| Android Kotlin Gradle | Narrow literal implementation coordinates and versioned plugin IDs | Executed Gradle evaluation, dynamic aliases, complete repository/dependency/variant graph |
| Extension MV3, Swift package, iOS project YAML | Hashed fixed metadata sources and explicit coverage limitations | Runtime/framework/SDK dependency graphs; static metadata is not proof of no dependencies |

Unsupported declarations produce fixed reason/path/line diagnostics, not raw text or URLs. Rows on the same source line with the same diagnostic category can collapse into a unique location; diagnostics are not a count of every unparsed token. Source line locations and declaration records remain deterministic. There is no third-party ownership/license inference from a familiar package name.

resolved_version denotes only an exact numeric source literal, **not a successfully resolved or installed version**. Range declarations stay null even when a compared lock pin satisfies them. Python lock directness is unknown; repeated occurrences in different declarations are separate records, not unique library counts. All six inventory verification flags stay false: installed, downloaded, license_verified, vulnerabilities_checked, transitive_graph_complete and model_assets_included. Model files are excluded rather than misrepresented as audited dependencies.

The report commits each fixed source path/byte-count/SHA-256 and deterministic sorted declaration/conflict/diagnostic collections. It does not include local absolute paths or installed-environment secrets. UTF-8 text, JSON nesting≤32, exact duplicate-key rejection and numeric/text budgets constrain parsing.

### Remediated declaration conflicts (0.17.0)

The current18sources yield43declaration records,0conflicts and11diagnostics. The historical0.16 API websockets<17 versus lock17.4 and worker sherpa<2 versus lock2.0.3 conflicts were checked against existing Python wrapper/ASGI signatures, then service declarations were narrowly pinned to websockets==17.4 and sherpa-onnx/core==2.0.3. Locks were not changed, no broad range expansion was used, and nothing was installed. This closes source-declaration disagreement, not native/model/network compatibility acceptance.

The [offline install plan](<offline-install-plan-v1.md>) defaults to exact-lock read-only output. Future separately authorized execution requires a pinned operator artifact manifest and verified local wheels, uses local URI/hash inputs with no index/dependency resolver/source build, and creates only a new isolated owned environment. No real reviewed wheel or installation was executed. Licenses/CVE/artifact authenticity and full runtime graph remain unverified. Independent app/component versions need not equal the aggregate source-baseline version.

## Deterministic artifact byte snapshots

[package_sources.py](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/package_sources.py>) selects the existing allowed code/document/example paths, snapshots regular-file bytes through [the bounded source reader](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/supply_chain/source_files.py>), and requires the dependency inventory to equal a freshly calculated inventory of the fixed declarations. The source ZIP also includes that exact inventory and the code-check summary.

[The archive builder](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/supply_chain/archive.py>) receives bytes only. It sorts entries and fixes timestamp to1980-01-01, Unix regular-file mode0644, compression and empty extra/comment metadata. For identical input bytes, version and Python/zlib implementation, the ZIP bytes are identical, regardless of mapping insertion order or original filesystem timestamp. Web/extension static ZIPs use the same metadata builder. This is not bit-reproducibility across different compression implementations, SDKs or fresh builds. A newly generated check summary contains its own measured times/date; changed summary/source bytes correctly produce changed archive digests.

Manifest v2 is the unique product/CODE_BASELINE_MANIFEST.json. It has exact keys, source-baseline version, CODE BUILD ONLY phase, production/native/runtime-acceptance false flags, full source path/size/SHA-256 records and two provenance pointers:

```text
provenance: {
 dependencies:{path:"artifacts/dependency-inventory.json",sha256:<digest>},
 code_check:{path:"artifacts/code-check/summary.json",sha256:<digest>},
 registry:"fixed-source-declarations-v1"
}
```

The root package version must match the aggregate manifest version. Inventory file records bind all18independently fixed paths to the archive records and actual bytes; an altered dependency file cannot be hidden by merely recomputing the outer ZIP manifest while leaving a stale inventory. Source archive entries must equal the manifest set exactly; no omitted, extra or duplicate/alias member can silently pass.

All source/static payloads are validated in memory before any deliverable is published. Output ancestors are checked before creating missing directories, so an existing linked/reparse artifacts ancestor cannot create a packages directory elsewhere before rejection. Temporary-file writes flush/fsync and replace each file atomically. Multi-file publication is **not** a transaction: an OS failure after one archive replacement may leave an older package index; verify index and all archive digests rather than assuming an interrupted release completed. Concurrent filesystem replacement is still a point-in-time snapshot concern, not an immutable lock.

Common sensitive runtime/model/corpus/cache/key paths remain excluded. This is a fixed exclusion policy, not a comprehensive scanner for arbitrary secrets renamed under allowed source paths. The existing literal private-key marker check is likewise narrow and cannot establish absence of all secrets.

## Bounded source ZIP verification

[verify_source_archive.py](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/verify_source_archive.py>) reads exactly one caller-selected absolute local ZIP, optionally with an independently retained expected digest:

```text
python -X utf8 -B tooling/verify_source_archive.py --archive <ABSOLUTE_SOURCE_ZIP> [--sha256 <EXPECTED_SHA256>]
```

It never extracts, executes, downloads or imports archive contents. The pure [verify_archive_bytes](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/supply_chain/verify.py>) API accepts already supplied bytes. Bounds: compressed≤32MiB, entries≤2000, each uncompressed member≤8MiB, manifest≤2MiB and total uncompressed≤64MiB. Central-directory member count is checked before object allocation; actual stored/DEFLATE output is independently bounded and checked against CRC, size and SHA rather than trusting claimed lengths. Budgeted ZIP64 structures are supported. Encrypted/unsupported compression, directories, symlinks/nonregular Unix members, overlapping ranges and inconsistent headers reject.

Paths are relative UTF-8,≤512bytes,≤16components and≤180bytes per component. Absolute/traversal/empty components, backslashes, colon/Windows special aliases, reserved device names, trailing dot/space and control/format/surrogate characters reject. NFC+casefold identities reject Unicode/case alias collisions. The verifier can retain a unique decomposed Unicode path as exact data; the builder emits only canonical NFC names. No file is ever materialized.

Evidence JSON rejects duplicate keys, excessive nesting, nonfinite numbers and malformed types. Inventory must retain all unverified flags and product_acceptance:not_evaluated; its fixed source records must match actual archive payloads. Summary requires CODE BUILD ONLY-compatible phase, actual false service/model/browser/native-compilation flags, positive assertion count, and nonempty successful steps with actual integer exit0. These are declarations carried with a content digest, **not independent proof that those tests really ran on those files**. The local delivery check additionally compares every packaged source payload with the current workspace snapshot; a recipient without that workspace has only content/evidence consistency.

Verification returns digest/counts and verified:true for the specified integrity scope while authenticity_verified, license_verified, vulnerability_audit and native_build_verified remain false, and product_acceptance remains not_evaluated. An expected SHA retained through a trusted independent channel detects changed bytes; a digest included beside an attacker-modifiable ZIP/index does not establish publisher authenticity. There is no signing identity, certificate trust, append-only attestation, license approval or CVE lookup.

Standalone verification specifically accepts v2 **source** archives, not legacy v1 packages or static Web/extension ZIPs; older baselines remain historical artifacts rather than silently upgraded evidence. Static ZIPs retain the package-index hash/filter checks but do not claim the same full source-evidence verifier coverage.

## Evidence and unfinished work

Original74content/declaration tests plus [17exact-lock/install-plan guard tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/supply_chain/test_install_plan.py>) now total91supply-chain tests. The original groups are: [24declaration](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/supply_chain/test_declarations.py>), [24verifier](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/supply_chain/test_verify.py>), [9source/ZIP](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/supply_chain/test_source_files.py>), [11integration](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/supply_chain/test_integration.py>) and [6packaging side-effect](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/supply_chain/test_packaging_guards.py>) cases. Inputs are synthetic, except fixed checked-in dependency declarations read as text. Tests cover known range conflicts, malformed/unsupported input, hashes, stale/forged evidence, deterministic ZIPs, actual length/CRC budgets, aliases/links and rejected operations with no premature external reads/writes. They never restore dependencies or run product services.

Two source-review findings were fixed: summary read through unbounded Path.read_text before the safe reader, and mkdir through an output ancestor before link checks. New regression tests prove refusal before descriptor opening/content reading and before an external packages directory is created. Broader OS races/nonpreemptible I/O remain documented limits.

Complete runtime/transitive SBOMs, approved real dependency artifact hashes and installation/runtime compatibility acceptance (source-declaration conflicts are now resolved), vulnerability feeds/remediation, third-party license/notice review, model rights approval, signing/notarization/store release, fresh native reproducible builds and independent CI/publisher attestations remain incomplete. Source integrity and code tests do not mark any product requirement accepted; see [implementation status](<../docs/implementation-status.md>).
