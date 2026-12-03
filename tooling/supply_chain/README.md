# Source declaration and artifact integrity tools

These stdlib tools inspect fixed source text and ZIP bytes only: no installs/restores/downloads, registry or installed-environment scan, manifest execution, model/device/browser/service/native SDK startup.

```text
python -X utf8 -B tooling/dependency_inventory.py
python -X utf8 -B tooling/dependency_inventory.py --check
python -X utf8 -B tooling/verify_source_archive.py --archive <ABSOLUTE_SOURCE_ZIP> [--sha256 <EXPECTED_DIGEST>]
```

The [contract](<../../contracts/source-provenance-v1.md>) defines18fixed declaration sources, narrow parsers, unsupported coverage, historical declaration/pin conflicts now narrowly aligned (runtime compatibility unverified), source snapshots, deterministic ZIP scope, v2 manifest and bounded no-extraction verification. [Inventory](<../../artifacts/dependency-inventory.json>) is a **declaration inventory**, not complete runtime SBOM/license/CVE evidence.

- [declarations.py](<declarations.py>):pure fixed-text parsing and conservative numeric pin comparison.
- [source_files.py](<source_files.py>):bounded no-link regular-file snapshots.
- [archive.py](<archive.py>):deterministic in-memory ZIP builder, fixed metadata and manifestv2.
- [verify.py](<verify.py>):bounded in-memory source ZIP content/evidence checker.
- [install_plan.py](<install_plan.py>):pure exact-lock/profile/approved local wheel-manifest planning; [bootstrap](<../bootstrap_environment.py>) is read-only by default, with real installation separately gated and not exercised here.

Run the [synthetic supply-chain suite](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/tests/supply_chain>) or unified code check, not a package manager. Integrity does not prove publisher authenticity, real test execution, dependency compatibility, native builds, license permission or product acceptance. Actual transitive graphs, signed attestations, artifact-lock hashes, vulnerability remediation and release review remain unfinished.
