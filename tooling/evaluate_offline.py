"""Analyze explicit pre-recorded JSON text/timing only. NEVER execute a model or audio."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tooling.offline_evaluation.input_files import EvaluationInputError, read_document


class _Arguments(argparse.ArgumentParser):
    def error(self, message):
        raise EvaluationInputError("eval_input_invalid")


def main(argv=None):
    parser = _Arguments(description="Offline text/timing evaluation only; no audio/model/service execution.", allow_abbrev=False)
    parser.add_argument("--reference", required=True, help="Explicit absolute local reference JSON path")
    parser.add_argument("--results", required=True, help="Explicit absolute local results JSON path")
    parser.add_argument("--split", choices=("holdout", "development", "all"), default="holdout")
    try:
        args = parser.parse_args(argv)
        reference, reference_digest = read_document(args.reference)
        results, results_digest = read_document(args.results)
        from tooling.offline_evaluation.report import evaluate
        report = evaluate(reference, results, split=args.split)
        report["reference_file_sha256"] = reference_digest
        report["results_file_sha256"] = results_digest
        print(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False))
        return 0
    except Exception as error:
        # Public errors are fixed categories, not arbitrary schema/OS/library text.
        allowed = {"eval_input_invalid", "eval_input_unsafe", "eval_input_too_large", "eval_input_changed",
                   "eval_schema_invalid", "eval_split_leakage", "eval_dataset_mismatch", "eval_unknown_result",
                   "eval_budget", "eval_timing_invalid", "eval_review_invalid", "eval_split_invalid",
                   "metric_invalid_text", "metric_invalid_input", "metric_budget"}
        code = getattr(error, "code", None)
        if type(code) is not str or code not in allowed:
            code = "eval_input_invalid"
        print(json.dumps({"error": code, "product_acceptance": "not_evaluated"}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
