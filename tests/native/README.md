# Native source checks

Run from product: `python -m unittest discover -s tests/native -p test_*.py -v`. Standard library only; no install. These check independent entries, permissions, native API source, and CAV1 reference vectors including sequences above 2^53. These are static/reference tests, NOT native compilation, physical capture or server integration.

[Caption vectors](<caption-vectors.json>) and the [Python oracle](<caption_reference.py>) are synthetic independent requirements references, never execution of C#/Swift/Kotlin. Four app-specific partial suites inspect bounded parsing/rendering and scoped cleanup source; [reference tests](<test_caption_reference.py>) exercise generated replacement/identity/confirmed401 invariants. They cannot establish platform-parser equivalence or runtime UI correctness.

The [narrow literal checker](<../../tooling/native_literal_check.py>) is only a diagnostic for ordinary strings crossing physical lines/EOF, not a native language parser or compiler. Full boundaries and unfinished work: [native caption contract](<../../contracts/native-caption-projection-v1.md>).

[Desktop directory](<../../contracts/desktop-workspace-directory-v1.md>) and [mobile directory](<../../contracts/mobile-workspace-directory-v1.md>) suites inspect independent app source and execute finite Python requirements models only. [Mobile directory oracle](<mobile_directory_reference.py>) covers pending permission, idle/release, fresh authorization and scope changes; it does not execute Android/iOS behavior. Native build/decoder/UI/device acceptance remains unverified.
