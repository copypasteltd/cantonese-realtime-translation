# Offline text, review and latency evaluation｜v1 code contract

> CODE BUILD ONLY. This tool analyzes explicitly supplied JSON reference/result records. It does **not** read audio, acquire a corpus, invoke ASR/MT, install a dependency, open a device/browser/listener, start a service or compile a native app. All tests and supplied examples are synthetic. Metric code correctness is not evidence of real Cantonese accuracy, translation quality, end-to-end latency or a release decision.

## Explicit read-only CLI

[The command](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/evaluate_offline.py>) requires two explicit absolute local JSON paths:

```text
python -X utf8 -B tooling/evaluate_offline.py --reference <ABSOLUTE_REFERENCE_JSON> --results <ABSOLUTE_RESULTS_JSON> [--split holdout|development|all]
```

No default discovery, glob, directory scan, audio locator, model provider or implicit network is used. The command reads only the selected JSON files and prints a sanitized aggregate JSON report to stdout; it has no report-file writer or overwrite option. Shell redirection, if chosen separately by an operator, is outside this tool. Invalid arguments do not echo user-supplied values; abbreviated option names are disabled. Success exits0; controlled input/schema/metric failure exits2, emits code-only JSON to stderr and no partial success report. --help is ordinary local argument help, not an evaluation.

The [bounded reader](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/offline_evaluation/input_files.py>) accepts regular files with a .json suffix, at most8MiB each. Paths must be absolute local paths: traversal, UNC/device/alternate-data-stream syntax, unsafe control/alias components, symlinks, junction/reparse ancestors and nonregular files reject. UTF-8 is strict, JSON nesting≤32, duplicate keys and NaN/Infinity reject. Pre/post path/descriptor identity, metadata and length observations reject detected replacement/change; Windows cross-API ctime/suffix-execute-bit differences are handled narrowly while same-source comparisons retain full metadata.

This is point-in-time reading, not an immutable file lock or cryptographic proof of origin. A blocked OS read is not preempted by an independent process deadline. The caller controls explicit local input and output permissions. A malformed document is not an invitation to read referenced paths: the schema has no audio_path, URL acquisition, include or notes field. Spoken URLs inside actual transcript text remain ordinary data and are never followed.

## Frozen reference schema

All levels use exact fields and actual JSON types. Reference top-level:

```text
{schema_version:1,dataset_id,kind,authorization,
 normalization:"nfc-drop-whitespace-v1",items:[...]}
```

kind is synthetic or operator-attested. Synthetic authorization is exactly {basis:"synthetic"}; operator authorization is exactly {basis:"operator-attested",evidence_sha256:<64lowerhex>,purpose:"local-evaluation"}. This is a local assertion, not independently verified permission, consent, speaker identity or legal approval. A file hash alone does not establish lawful use.

Each item has exactly:

```text
{id,split:"development"|"holdout",speaker_id,source_group,
 strata:[...],reference_status:"scorable"|"unintelligible",
 source_text:<string|null>,duration_ms,latency_group:"warm"|"cold"|"short"}
```

IDs are ASCII letters/digits/underscore/hyphen,1..128characters. Reference count is1..1000; durations are actual integers1..7200000ms, total≤172800000ms (48h). Scorable source is nonblank,≤2000raw and normalized Unicode codepoints; unintelligible source must be null. Normalized reference units total≤200000. UTF-8, control/surrogate/format text rules apply; whitespace controls are permitted only as explicitly removable whitespace.

Strata are nonempty, unique selections from near_field, far_field, noise, overlap, code_switch, terms, numbers, names, negation, profanity. They are operator labels, not acoustic/language classifications performed by the tool. A declared speaker_id **and** source_group must each occur in only one split. The tool rejects declared development/holdout leakage across either identifier; it cannot discover that two different labels identify the same person/source.

Default scoring selects holdout. --split development/all is explicit and labelled in the report; it is not presented as independent holdout evidence. The **entire** reference/results pair is validated first, including unselected split rows, so another split cannot hide malformed data, leaked identities or unknown result IDs. An empty selected split is explicit, with null metrics rather than an invented perfect score.

## Frozen result schema

Result top-level:

```text
{schema_version:1,dataset_id,run_id,model_profile,
 evidence_kind:"synthetic"|"operator-attested",
 translation_input:"asr-output"|"reference-source",
 conditions:{hardware_profile,network_profile,concurrency,model_warmup},
 results:[...]}
```

Dataset must match; evidence_kind must exactly match reference kind (no synthetic-to-real upgrade). Profile/hardware/network/run labels use the bounded identifier format. Concurrency is an actual integer1..64; model_warmup is warm/cold/mixed. These labels are asserted conditions, not measured hardware/network/model execution. They are committed in document hashes but withheld from aggregate output.

Result count0..1000; missing reference results are valid coverage gaps, while duplicate/unknown IDs reject. Each row has exact id/asr/mt/timing fields:

```text
asr:{status:"ok"|"failed"|"not_run",text:<string|null>}
mt:{status:"ok"|"failed"|"not_run",text:<string|null>,reviews:[...],adjudication:<object|null>}
```

Successful ASR may be empty and is still counted as empty_ok; failed/not_run text must be null. Successful MT is nonblank and≤4000codepoints; failed/not_run MT has null text, empty reviews and null adjudication. ASR is≤2000raw/normalized codepoints. Total result text≤400000characters. MT on asr-output requires ASR ok; MT on reference-source requires scorable reference and is reported as a different evaluation path, not silently mixed with full-pipeline translation.

Per scorable successful-ASR alignment is at most1000000cells; sum of such pairs≤20000000cells. Both schema and metric use the identical normalization order. The report calculates each selected alignment once and reuses counts for overlapping strata, rather than multiplying DP work by label count. Missing/failed/not_run ASR uses an empty hypothesis and needs no DP matrix.

## ASR counts and normalization

[Pure metrics](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/offline_evaluation/metrics.py>) implement the versioned rule nfc-drop-whitespace-v1: **remove every str.isspace() codepoint first, then NFC**. This composes base/mark pairs made adjacent by whitespace removal. Punctuation, case, Cantonese colloquial characters, traditional/simplified distinctions, digits and names are preserved; there is no OpenCC or language rewrite. This is a deliberately narrow auxiliary metric, not a fully signed-off Cantonese/code-switch normalization standard.

Levenshtein alignment counts Unicode codepoints, retaining only two DP rows. Equal-cost paths choose diagonal, then deletion, then insertion. The API exposes substitutions/deletions/insertions/distance and denominators, not aligned transcript strings. CER=distance/reference_units; it can exceed1 with insertions and is **not accuracy=1−CER**. Empty reference yields null CER in the pure helper. Scorable evaluation references cannot be empty.

Every selected scorable item remains in the reference denominator. Missing, failed, not_run or empty-ok ASR is evaluated as empty hypothesis and counted as deletions, not removed to improve quality. Result statuses and missing/empty counts remain separate. Unintelligible rows remain in corpus/result coverage and strata, but have no CER denominator because they have no asserted reference. No mixed-speech word metric or automatic assessment of overlap intelligibility is invented.

## Human MT reviews and unresolved flags

Each review is exactly {reviewer_id,fidelity:1..5,major_errors:[...]}. At most two distinct reviewers are accepted per MT output. Major-error categories are number, negation, person_name, unit_amount, date_timezone, subject and profanity. An optional adjudication has the same shape, requires two disagreeing reviews and a distinct third reviewer. Disagreement can remain unadjudicated and must not be silently averaged.

Mean fidelity and accepted-score histogram include only two agreeing independent reviewer IDs or a supplied distinct adjudication. No review, one review and pending adjudication are counted separately, excluded from the score mean but retained in coverage. IDs/records do not authenticate actual reviewers, independence or faithful human work. There is no model-based translation similarity score or automatic quality judgment.

major_error_items counts accepted rated-item decisions only and explicitly labels that denominator. observed_major_error_flags records per-item union of every entered review/adjudication; unresolved_major_error_flags separately records single-review or unadjudicated disagreement flags. Observed allegations remain visible even if later adjudicated away, and are explicitly **not independently confirmed factual errors**. Zero accepted errors does not mean every item was reviewed or every reviewer reported no error.

## Declared same-client latency

A non-null timing row is exactly:

```text
{clock_domain:"same-client-monotonic",speech_start_ms,speech_end_ms,
 partial_render_ms,source_final_render_ms,translation_final_render_ms}
```

Times are actual integers0..2^53−1. Start/end must exist and end≥start. Render marks may be null; present partial≥start, source/translation final≥end, and present successive rendering marks cannot move backwards. Source/partial marks require ASR ok; translation mark requires MT ok. A server queue-start timestamp, unrelated wall clock or different-device viewer clock is not accepted as this contract.

The report computes first_partial=partial_render−speech_start, source_final=source_final_render−speech_end, translation_final=translation_final_render−speech_end. Warm/cold/short groups remain separate, each with expected/count/missing and nearest-rank p50/p95/p99, min/max. Nearest rank is sorted[ceil(p×n/100)−1], no interpolation. Missing render is missing—not zero latency or a success. Small samples, failures, coverage and condition declarations must be reviewed; a fast observed subset alone cannot establish a P95 SLO.

Timing provenance is not measured/authenticated by the evaluator: it does not prove a partial was meaningful, speech endpoints were correct, clocks were actually shared/monotonic or measurements contained capture/network/queue/render work. Cross-device viewer delay, stop-response latency, stage RTF and long-running concurrency tests remain separate unfinished instrumentation/acceptance work. Candidate PRD targets are not automatically applied or signed off.

## Content-minimized report and deterministic hashes

[Report aggregation](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/offline_evaluation/report.py>) returns counts, denominators, fixed enum strata/groups, metrics, coverage and limitations. It withholds source/translation text, item/speaker/source/reviewer IDs, dataset/run/profile/hardware/network labels and local input paths. SHA-256 of canonical validated documents commits their content; CLI adds raw file-byte digests. Key ordering in canonical objects is deterministic; array ordering remains part of the input commitment. There is no generated-at clock that changes otherwise identical reports.

Reports always contain product_acceptance:"not_evaluated" and release_gate:"not_evaluated". Operator-attested records stay marked not independently verified. Successful execution means the bounded analysis completed, not that recognition, translation, corpus rights or release requirements passed. Counts and hashes can still reveal activity or allow comparison of guessed small inputs; “content-minimized” is not an anonymity/confidentiality proof or an access-control mechanism. Handle reports under the operator’s own data policy.

Common operational evaluation-input names and directories are excluded from source packaging: evaluation-reference.json, evaluation-results.json, evaluation-data, evaluation-inputs and corpora. Only intentionally synthetic [reference](<../config/evaluation-reference.example.json>) and [results](<../config/evaluation-results.example.json>) examples ship. Exclusions are not a comprehensive detector for arbitrary sensitive files placed under a different name; actual corpora should live outside source/distributable roots.

## Synthetic example and evidence

The example files are explicitly synthetic, not a recording/transcription benchmark or actual human review. Supply their **absolute** paths to the CLI above to inspect behavior. Their counts/errors/latencies must never be published as model accuracy or deployment performance. No real corpus was acquired or read for this implementation.

78evaluation test methods: [19metrics](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/evaluation/test_metrics.py>), [22schema](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/evaluation/test_schema.py>), [16report](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/evaluation/test_report.py>), [11input-file](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/evaluation/test_input_files.py>), [10CLI](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/evaluation/test_cli.py>). Coverage includes1600small generated metric pairs against an independent matrix oracle, split leakage, alignment budgets, Unicode normalization, coverage/adjudication/latency anchors, read-only deterministic reports, symlink/reparse/metadata checks and error redaction. Temporary fixture inputs are tiny synthetic text/time records.

Actual authorized representative corpus, real speaker/source holdout isolation, signed normalization/threshold rules, actual model-generated results, independent language reviewers/adjudication, target-network/client render instrumentation, representative sample size, P95/RTF/capacity/long-duration evidence, true native/device/browser behavior and product release approval remain unfinished. The [implementation status](<../docs/implementation-status.md>) and [requirements ledger](<../docs/implementation-ledger.md>) keep product acceptance at0; this evaluator does not change that conclusion.
