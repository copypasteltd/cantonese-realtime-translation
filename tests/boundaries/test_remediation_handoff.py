"""Twenty isolated handoff boundary tests; fixture evidence is not product acceptance.

Only official mapping builders and small checked-in source documents seed synthetic
roots. Product services, browser/audio/model/native modules and toolchains never run.
"""
import ast
from collections import Counter
from contextlib import redirect_stdout
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
from types import ModuleType
import unittest
from unittest.mock import patch

from tooling import remediation_handoff as handoff
from tooling import update_implementation_ledger as ledger_generator
from tooling import update_remediation_status as status_generator
from tooling.supply_chain.declarations import MANIFEST_PATHS
from tooling.supply_chain.source_files import read_regular_bytes
from tooling.dependency_inventory import build_inventory

ROOT = Path(__file__).absolute().parents[2]
SOURCE = read_regular_bytes(ROOT, "tooling/remediation_handoff.py").decode("utf-8")
REQUIREMENTS = json.loads(read_regular_bytes(ROOT, "docs/requirements/requirements.json").decode("utf-8"))
PACKAGE = json.loads(read_regular_bytes(ROOT, "package.json").decode("utf-8"))
DECLARATIONS = {path: read_regular_bytes(ROOT, path) for path in MANIFEST_PATHS if path != "package.json"}


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def valid_summary():
    names = (
        "build-independent-clients", "client-boundaries", "static-source-parse", "declared-dependency-inventory",
        "node-unit-and-native-static", "python-no-socket-suites", "windows-source-contract", "macos-source-contract",
    )
    counts = {names[4]: 17, names[5]: 29, names[6]: 3, names[7]: 2}
    steps = []
    for name in names:
        row = {"name": name, "exit_code": 0, "seconds": 0.25, "passed": True, "timeout_ms": 120000, "timed_out": False}
        if name in counts:
            row["tests"] = counts[name]
        steps.append(row)
    return {"phase": "code-build-only", "generated_at": "2026-12-02T00:00:00.000Z", "service_start_allowed": False,
            "model_load_allowed": False, "browser_start_allowed": False, "native_compilation_verified": False,
            "steps": steps, "passed": True, "executed_test_assertions": 51,
            "evidence_limit": "Synthetic fixture and source assertions only; not runtime, native compilation or acceptance."}


class RemediationHandoffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seed = tempfile.TemporaryDirectory()
        cls.seed_root = Path(cls.seed.name)
        paths = set(handoff.CONTRACT_PATHS)
        for _, _, _, names, _, _ in status_generator.TASKS:
            paths.update(names.split(";"))
        for _, names, _ in ledger_generator.build_mappings().values():
            paths.update(names)
        # Existence markers exercise selected-file integrity only, never implementation.
        for name in sorted(paths):
            target = cls.seed_root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"synthetic mapped source marker\n")
        for name, raw in DECLARATIONS.items():
            target = cls.seed_root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        package = copy.deepcopy(PACKAGE)
        package["version"] = status_generator.VERSION
        fixed = {"package.json": package, "docs/requirements/requirements.json": REQUIREMENTS,
                 "artifacts/code-check/summary.json": valid_summary()}
        for name, value in fixed.items():
            target = cls.seed_root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(encode(value))
        (cls.seed_root / "artifacts/dependency-inventory.json").write_bytes(encode(build_inventory(cls.seed_root)))
        cls.expected_status = status_generator.build_status(cls.seed_root)
        cls.expected_ledger = ledger_generator.build_ledger(cls.seed_root)
        (cls.seed_root / "docs/remediation-status.json").write_bytes(encode(cls.expected_status))
        (cls.seed_root / "docs/implementation-ledger.json").write_bytes(encode(cls.expected_ledger))
        cls.seed_files = {p.relative_to(cls.seed_root).as_posix(): p.read_bytes() for p in cls.seed_root.rglob("*") if p.is_file()}

    @classmethod
    def tearDownClass(cls):
        cls.seed.cleanup()

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name, raw in self.seed_files.items():
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        self.status = copy.deepcopy(self.expected_status)
        self.ledger = copy.deepcopy(self.expected_ledger)
        # Expected official documents were built from the real mappings above.
        # Only builder calls are isolated; parsing, classification, paths and hashes are real.
        self.status_patch = patch.object(status_generator, "build_status", return_value=self.status)
        self.ledger_patch = patch.object(ledger_generator, "build_ledger", return_value=self.ledger)
        self.status_patch.start()
        self.ledger_patch.start()
        self.addCleanup(self.status_patch.stop)
        self.addCleanup(self.ledger_patch.stop)

    def load(self, name):
        return json.loads((self.root / name).read_bytes().decode("utf-8"))

    def save(self, name, value):
        (self.root / name).write_bytes(encode(value))

    def summary(self):
        return self.load("artifacts/code-check/summary.json")

    def rejected(self, code=None, call=None):
        with self.assertRaises(handoff.HandoffError) as failed:
            (call or (lambda: handoff.build_handoff(self.root)))()
        self.assertNotIn(str(self.root), str(failed.exception))
        if code:
            self.assertEqual(failed.exception.code, code)
        return failed.exception.code

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
                for p in self.root.rglob("*") if p.is_file()}

    def test_01_import_and_build_are_read_only_and_use_no_runtime_imports(self):
        module = ModuleType("handoff_import_fixture")
        module.__file__ = str(ROOT / "tooling/remediation_handoff.py")
        with patch.object(Path, "read_text", side_effect=AssertionError("import read")), \
                patch.object(Path, "read_bytes", side_effect=AssertionError("import read")), \
                patch("builtins.open", side_effect=AssertionError("import open")), \
                patch.object(os, "open", side_effect=AssertionError("import open")), \
                redirect_stdout(io.StringIO()) as printed:
            exec(compile(SOURCE, module.__file__, "exec"), module.__dict__)
        self.assertEqual(printed.getvalue(), "")
        self.assertTrue(callable(module.build_handoff))
        imports = {node.module.split(".")[0] for node in ast.walk(ast.parse(SOURCE)) if isinstance(node, ast.ImportFrom)}
        imports.update(alias.name.split(".")[0] for node in ast.walk(ast.parse(SOURCE)) if isinstance(node, ast.Import) for alias in node.names)
        self.assertLessEqual(imports, {"__future__", "argparse", "collections", "hashlib", "json", "math", "os", "pathlib", "re", "stat", "sys", "tempfile", "tooling"})
        before = self.snapshot()
        with patch.object(Path, "write_text", side_effect=AssertionError("build write")), \
                patch.object(Path, "write_bytes", side_effect=AssertionError("build write")), \
                patch.object(os, "replace", side_effect=AssertionError("build replace")), redirect_stdout(io.StringIO()) as printed:
            handoff.build_handoff(self.root)
        self.assertEqual(printed.getvalue(), "")
        self.assertEqual(self.snapshot(), before)

    def test_02_repeated_builds_are_deterministic_without_growth(self):
        first = handoff.build_handoff(self.root)
        before = self.snapshot()
        for _ in range(3):
            current = handoff.build_handoff(self.root)
            self.assertEqual(encode(current), encode(first))
            self.assertEqual(len(current["evidence_manifest"]), len(first["evidence_manifest"]))
            self.assertEqual(current["code_check"]["executed_test_assertions"], 51)
        self.assertEqual(self.snapshot(), before)

    def test_03_all_30_and_98_preserved_with_nonexclusive_counts(self):
        value = handoff.build_handoff(self.root)
        self.assertEqual([r["id"] for r in value["tasks"]], [f"T{i:02d}" for i in range(1, 31)])
        self.assertEqual(value["requirement_ids"], [r["id"] for r in REQUIREMENTS])
        self.assertEqual(len(set(value["requirement_ids"])), 98)
        self.assertEqual((value["task_count"], value["remaining_task_count"], value["product_requirements_accepted"]), (30, 30, 0))
        self.assertIs(value["objective_complete"], False)
        for original, row in zip(self.status["tasks"], value["tasks"]):
            self.assertEqual((row["title"], row["current_state"], row["current_code_delivery"], row["remaining"]),
                             (original["title"], original["state"], original["code_delivery"], original["remaining"]))
            self.assertEqual(row["product_acceptance"], "not_evaluated")
            self.assertIs(row["runtime_verified"], False)
        for category, count in value["gate_category_counts"].items():
            self.assertEqual(count, len({r["id"] for r in value["tasks"] if category in r["gate_categories"]}))
        self.assertGreater(sum(value["gate_category_counts"].values()), 30)

    def test_04_missing_duplicate_reordered_task_and_requirement_ids_reject(self):
        for bad in (self.status["tasks"][:-1], [self.status["tasks"][0]] + self.status["tasks"][:-1], list(reversed(self.status["tasks"]))):
            changed = copy.deepcopy(self.expected_status)
            changed["tasks"] = bad
            self.save("docs/remediation-status.json", changed)
            self.rejected("handoff_status")
        self.save("docs/remediation-status.json", self.status)
        original = self.load("docs/requirements/requirements.json")
        for bad in (original[:-1], original[:-1] + [original[0]]):
            self.save("docs/requirements/requirements.json", bad)
            self.rejected("handoff_requirements")
        self.save("docs/requirements/requirements.json", original)
        changed = copy.deepcopy(self.ledger)
        changed["requirements"][0]["id"] = "UNKNOWN-001"
        self.save("docs/implementation-ledger.json", changed)
        self.rejected("handoff_ledger")

    def test_05_source_changed_same_test_count_invalidates_replayed_handoff(self):
        old = handoff.build_handoff(self.root)
        path = self.root / "services/api/streaming.py"
        previous = path.read_bytes()
        path.write_bytes(b"x" * len(previous))
        new = handoff.build_handoff(self.root)
        self.assertEqual(old["code_check"], new["code_check"])
        self.assertNotEqual(old["source_fingerprint"], new["source_fingerprint"])
        self.rejected("handoff_report", lambda: handoff.verify_handoff(self.root, old))
        self.assertTrue(handoff.verify_handoff(self.root, new))

    def test_06_version_mismatch_and_generator_source_changes_reject_replay(self):
        original = self.load("package.json")
        changed = copy.deepcopy(original)
        changed["version"] = "99.99.99"
        self.save("package.json", changed)
        # Keep the independently checked declaration manifest honest for this version test.
        self.save("artifacts/dependency-inventory.json", build_inventory(self.root))
        self.rejected("handoff_version")
        self.save("package.json", original)
        self.save("artifacts/dependency-inventory.json", build_inventory(self.root))
        with patch.object(status_generator, "VERSION", "99.99.99"):
            self.rejected("handoff_version")
        before = handoff.build_handoff(self.root)
        path = self.root / "tooling/update_implementation_ledger.py"
        path.write_bytes(path.read_bytes() + b"# changed contract\n")
        self.rejected("handoff_report", lambda: handoff.verify_handoff(self.root, before))

    def test_07_summary_requires_successful_exact_eight_ordered_steps(self):
        original = self.summary()
        variants = []
        for field, value in (("passed", False), ("phase", "runtime")):
            bad = copy.deepcopy(original)
            bad[field] = value
            variants.append(bad)
        for kind in ("missing", "reordered", "duplicated", "unknown"):
            bad = copy.deepcopy(original)
            if kind == "missing": bad["steps"].pop()
            elif kind == "reordered": bad["steps"][0], bad["steps"][1] = bad["steps"][1], bad["steps"][0]
            elif kind == "duplicated": bad["steps"][1] = bad["steps"][0]
            else: bad["steps"][0]["name"] = "promoted-job"
            variants.append(bad)
        for bad in variants:
            with self.subTest(bad=bad["phase"], steps=len(bad["steps"])):
                self.save("artifacts/code-check/summary.json", bad)
                self.rejected("handoff_summary")

    def test_08_summary_exit_timeout_and_pass_types_must_be_actual(self):
        original = self.summary()
        for key, values in {"exit_code": [True, False, None, 1, "0"], "passed": [1, False], "timed_out": [0, True],
                            "timeout_ms": [True, 0, -1, 0.1], "seconds": [True, -0.1, "0"]}.items():
            for value in values:
                bad = copy.deepcopy(original)
                bad["steps"][0][key] = value
                self.save("artifacts/code-check/summary.json", bad)
                self.rejected("handoff_summary")
        bad = copy.deepcopy(original)
        del bad["steps"][0]["timed_out"]
        self.save("artifacts/code-check/summary.json", bad)
        self.rejected("handoff_summary")

    def test_09_all_runtime_browser_model_native_flags_are_false_only(self):
        original = self.summary()
        for flag in ("service_start_allowed", "model_load_allowed", "browser_start_allowed", "native_compilation_verified"):
            for value in (True, 0, None, "false"):
                bad = copy.deepcopy(original)
                bad[flag] = value
                self.save("artifacts/code-check/summary.json", bad)
                self.rejected("handoff_summary")

    def test_10_four_suite_counts_and_total_have_strict_integer_sum(self):
        original = self.summary()
        for index in range(4, 8):
            for value in (True, False, 0, -1, 1.0, "1"):
                bad = copy.deepcopy(original)
                bad["steps"][index]["tests"] = value
                self.save("artifacts/code-check/summary.json", bad)
                self.rejected("handoff_summary")
        for value in (True, False, 0, 52, 51.0, "51"):
            bad = copy.deepcopy(original)
            bad["executed_test_assertions"] = value
            self.save("artifacts/code-check/summary.json", bad)
            self.rejected("handoff_summary")
        bad = copy.deepcopy(original)
        del bad["steps"][4]["tests"]
        self.save("artifacts/code-check/summary.json", bad)
        self.rejected("handoff_summary")

    def test_11_stale_saved_status_and_ledger_reject_even_same_count(self):
        bad = copy.deepcopy(self.status)
        bad["tasks"][0]["remaining"] += " stale row"
        self.save("docs/remediation-status.json", bad)
        self.rejected("handoff_stale_status")
        self.save("docs/remediation-status.json", self.status)
        bad = copy.deepcopy(self.ledger)
        bad["requirements"][0]["remaining"] += " stale row"
        self.save("docs/implementation-ledger.json", bad)
        self.rejected("handoff_stale_ledger")
        self.save("docs/implementation-ledger.json", self.ledger)
        for field, value in (("product_requirements_accepted", False), ("objective_complete", 0)):
            bad = copy.deepcopy(self.status)
            bad[field] = value
            self.save("docs/remediation-status.json", bad)
            self.rejected("handoff_status")
        self.save("docs/remediation-status.json", self.status)
        bad = copy.deepcopy(self.ledger)
        bad["requirements"][0]["acceptance_status"] = "accepted"
        self.save("docs/implementation-ledger.json", bad)
        self.rejected("handoff_ledger")

    def test_12_inventory_conflicts_flags_and_declaration_hashes_reject(self):
        original = self.load("artifacts/dependency-inventory.json")
        for conflicts in ({}, None, [{"conflict": "fixture"}]):
            bad = copy.deepcopy(original)
            bad["conflicts"] = conflicts
            self.save("artifacts/dependency-inventory.json", bad)
            self.rejected("handoff_inventory")
        bad = copy.deepcopy(original)
        bad["verification"]["installed"] = 0
        self.save("artifacts/dependency-inventory.json", bad)
        self.rejected("handoff_inventory")
        bad = copy.deepcopy(original)
        bad["files"][0]["sha256"] = "0" * 64
        self.save("artifacts/dependency-inventory.json", bad)
        self.rejected("handoff_inventory")

    def test_13_unsafe_sensitive_missing_source_and_selfcycle_paths_reject(self):
        paths = ("../outside", "/absolute", "C:/outside", "//host/share", "docs/../outside", "docs/.env",
                 "services/.runtime/auth.json", "config/model-assets.json", "docs/private.db", "corpora/file.json",
                 "artifacts/local/anything.json", handoff.OUTPUT_JSON, handoff.OUTPUT_MD,
                 "docs/Remediation-handoff.json", "docs/REMEDIATION-HANDOFF.MD", "docs/remediation-handoff.extra")
        for path in paths:
            bad = copy.deepcopy(self.status)
            bad["tasks"][0]["evidence_paths"] = [path]
            self.save("docs/remediation-status.json", bad)
            self.rejected("handoff_unsafe_path")
        self.save("docs/remediation-status.json", self.status)
        (self.root / "services/api/streaming.py").unlink()
        self.rejected("handoff_source")
        self.rejected("handoff_unsafe_path", lambda: handoff.build_handoff(Path("relative")))

    def test_14_symlink_reparse_and_output_link_guards_fail_closed(self):
        # Deterministic metadata simulation also works where Windows symlink privilege is absent.
        path = self.root / "services/api/streaming.py"
        original_lstat = os.lstat
        class Linked:
            st_mode = 0o120777
            st_file_attributes = 0x400
        def lstat(target, *args, **kwargs):
            if Path(target) == path:
                return Linked()
            return original_lstat(target, *args, **kwargs)
        with patch.object(os, "lstat", side_effect=lstat):
            self.rejected("handoff_unsafe_path")
        output = self.root / handoff.OUTPUT_MD
        output.write_bytes(b"existing reserved output")
        # Simulate an accepted-name hardlink/Windows short-name alias of that output.
        original_path_lstat = Path.lstat
        def aliased_lstat(target, *args, **kwargs):
            if target == path:
                return original_path_lstat(output, *args, **kwargs)
            return original_path_lstat(target, *args, **kwargs)
        with patch.object(Path, "lstat", aliased_lstat):
            self.rejected("handoff_unsafe_path")
        output.unlink()
        output.mkdir()
        before = self.snapshot()
        self.rejected("handoff_output", lambda: handoff.main(self.root))
        self.assertEqual(self.snapshot(), before)

    def test_15_individual_aggregate_and_unique_file_budgets_reject(self):
        with patch.object(handoff, "MAX_FILE_BYTES", 16):
            self.rejected("handoff_budget")
        with patch.object(handoff, "MAX_TOTAL_BYTES", 64):
            self.rejected("handoff_budget")
        with patch.object(handoff, "MAX_EVIDENCE_FILES", 6):
            self.rejected("handoff_budget")

    def test_16_duplicate_nonfinite_invalid_utf8_and_unknown_fields_reject(self):
        for raw in (b'{"phase":1,"phase":2}', b'{"seconds":NaN}', b'{"seconds":Infinity}',
                    b'{"seconds":1e9999}', b'\xff', b'{invalid'):
            (self.root / "artifacts/code-check/summary.json").write_bytes(raw)
            self.rejected("handoff_json")
        self.save("artifacts/code-check/summary.json", valid_summary())
        for name in handoff.INPUT_PATHS:
            original = self.load(name)
            bad = copy.deepcopy(original)
            if type(bad) is list:
                bad[0]["unrecognized"] = "fixture"
            else:
                bad["unrecognized"] = "fixture"
            self.save(name, bad)
            self.rejected()
            self.save(name, original)

    def test_17_full_rebuild_rejects_report_hash_evidence_gates_unknowns(self):
        original = handoff.build_handoff(self.root)
        variants = []
        for field, value in (("source_fingerprint", "0" * 64), ("product_requirements_accepted", False),
                             ("objective_complete", 0), ("unexpected", "field")):
            bad = copy.deepcopy(original)
            bad[field] = value
            variants.append(bad)
        for kind in ("evidence", "gate", "next", "permission", "missing"):
            bad = copy.deepcopy(original)
            if kind == "evidence": bad["evidence_manifest"][0]["sha256"] = "0" * 64
            elif kind == "gate": bad["tasks"][0]["gate_categories"] = ["code_work"]
            elif kind == "next": bad["tasks"][0]["next_code_or_prep_step"] = "execute now"
            elif kind == "permission": bad["permissions"]["model_load_allowed"] = True
            else: del bad["tasks"][0]["remaining"]
            variants.append(bad)
        for bad in variants:
            self.rejected("handoff_report", lambda bad=bad: handoff.verify_handoff(self.root, bad))
        self.assertTrue(handoff.verify_handoff(self.root, original))

    def test_18_reviewed_classification_signals_and_plaintext_no_permissions(self):
        value = handoff.build_handoff(self.root)
        rows = {row["id"]: row for row in value["tasks"]}
        for task in ("T03", "T04", "T06", "T07", "T10", "T11", "T15", "T17", "T18", "T19", "T20", "T21", "T22", "T23", "T24"):
            self.assertIs(rows[task]["code_work_remaining"], True)
            self.assertIn("code_work", rows[task]["gate_categories"])
        self.assertIs(rows["T12"]["code_work_remaining"], False)
        self.assertIn("native_build_authorization", rows["T12"]["gate_categories"])
        self.assertIn("policy_decision", rows["T13"]["gate_categories"])
        self.assertIn("external_evidence", rows["T13"]["gate_categories"])
        self.assertIn("evidence_maintenance", rows["T30"]["gate_categories"])
        self.assertNotIn("runtime_authorization", rows["T24"]["gate_categories"])
        for number in range(25, 30):
            row = rows[f"T{number:02d}"]
            self.assertIn("future_scope", row["gate_categories"])
            self.assertTrue(row["next_code_or_prep_step"].startswith("Postpone"))
        self.assertTrue(all(flag is False for flag in value["permissions"].values()))
        self.assertTrue(all(r["execution_authorized"] is False for r in value["tasks"]))
        self.assertNotIn("commands", value)
        text = handoff.render_markdown(value)
        self.assertEqual(sum(line.startswith(tuple(f"| T{i:02d} " for i in range(1, 31))) for line in text.splitlines()), 30)
        self.assertIn("do not sum", text)
        self.assertIn("not native acceptance", text)
        unknown = dict(handoff.TASK_GATES)
        del unknown["T30"]
        with patch.object(handoff, "TASK_GATES", unknown):
            self.rejected()

    def test_19_default_output_parity_check_no_writes_and_corrupt_report_refusal(self):
        with redirect_stdout(io.StringIO()):
            document = handoff.main(self.root)
        self.assertEqual(self.load(handoff.OUTPUT_JSON), document)
        self.assertEqual((self.root / handoff.OUTPUT_MD).read_text(encoding="utf-8"),
                         handoff.render_markdown(self.load(handoff.OUTPUT_JSON)))
        before = self.snapshot()
        with patch.object(os, "replace", side_effect=AssertionError("check wrote")), redirect_stdout(io.StringIO()):
            self.assertEqual(handoff.main(self.root, check=True), document)
        self.assertEqual(self.snapshot(), before)
        (self.root / handoff.OUTPUT_JSON).write_bytes(b'{"schema_version":1,"schema_version":1}')
        corrupted = self.snapshot()
        self.rejected("handoff_json", lambda: handoff.main(self.root, check=True))
        self.assertEqual(self.snapshot(), corrupted)
        self.save(handoff.OUTPUT_JSON, {**document, "unknown": True})
        self.rejected("handoff_report", lambda: handoff.main(self.root, check=True))
        self.assertFalse(any(p.name.endswith(".tmp") for p in (self.root / "docs").iterdir()))

    def test_20_cache_reads_once_then_all_end_hashes_are_checked(self):
        original = handoff._read
        reads = Counter()
        def reader(root, path):
            reads[path] += 1
            return original(root, path)
        with patch.object(handoff, "_read", side_effect=reader):
            value = handoff.build_handoff(self.root)
        self.assertEqual(set(reads), {r["path"] for r in value["evidence_manifest"]})
        self.assertEqual(set(reads.values()), {2})
        reads.clear()
        changed = "services/api/streaming.py"
        def race(root, path):
            reads[path] += 1
            if path == changed and reads[path] == 2:
                target = self.root / path
                target.write_bytes(b"z" * len(target.read_bytes()))
            return original(root, path)
        with patch.object(handoff, "_read", side_effect=race):
            self.rejected("handoff_changed")
        self.assertEqual(reads[changed], 2)
        self.assertIn("no atomic global", " ".join(value["limitations"]))


if __name__ == "__main__":
    unittest.main()
