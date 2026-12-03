# Bounded offline caption evaluation

Pure standard-library tools for explicit pre-recorded JSON text/review/timing inputs. No audio/model/corpus acquisition, network, service, native tool or browser is started. CLI prints aggregate content-minimized JSON to stdout; it has no report-file writer.

```text
python -X utf8 -B tooling/evaluate_offline.py --reference <ABSOLUTE_JSON_PATH> --results <ABSOLUTE_JSON_PATH> [--split holdout|development|all]
```

See the [frozen-v1 contract](<../../contracts/offline-evaluation-v1.md>) for exact schemas, budgets, normalization, failure policy, review disagreement, latency anchors and privacy limitations. [Reference example](<../../config/evaluation-reference.example.json>) and [results example](<../../config/evaluation-results.example.json>) are intentionally synthetic; their scores are not actual model/corpus evidence.

- [metrics.py](<metrics.py>):remove Unicode whitespace then NFC; bounded two-row character alignment and nearest-rank latency quantiles.
- [schema.py](<schema.py>):exact fields/types, declared split isolation, operation/text/time budgets, no unknown result IDs.
- [input_files.py](<input_files.py>):explicit absolute regular JSON,8MiB/32depth, no linked/reparse sources, observed stability checks.
- [report.py](<report.py>):counts/coverage/strata/digests only; failed ASR stays in denominator, unresolved reviews remain visible.

Test only with the [evaluation suite](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/tests/evaluation>) or the unified code check. product_acceptance and release_gate are always not_evaluated. Real authorization, corpus/reference quality, model accuracy, independent reviewers, end-to-end timing and signed release decisions remain external unfinished requirements.
