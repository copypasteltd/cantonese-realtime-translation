"""Evidence-bound remaining-work handoff; no product/runtime execution or permission grants.

Build/verify are read-only. Freshness is selected-byte equality with official source
builders, not an atomic workspace snapshot, wall-clock promise or security certificate.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

ROOT = Path(__file__).absolute().parents[1]
INPUT_PATHS = (
    "package.json", "artifacts/code-check/summary.json", "artifacts/dependency-inventory.json",
    "docs/remediation-status.json", "docs/implementation-ledger.json", "docs/requirements/requirements.json",
)
CONTRACT_PATHS = (
    "AGENTS.md", "contracts/remediation-handoff-v1.md", "tooling/remediation_handoff.py", "tooling/update_remediation_status.py",
    "tooling/update_implementation_ledger.py", "tooling/code-check.mjs",
    "tooling/supply_chain/source_files.py", "tests/boundaries/test_remediation_handoff.py",
)
OUTPUT_JSON = "docs/remediation-handoff.json"
OUTPUT_MD = "docs/remediation-handoff.md"
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
MAX_EVIDENCE_FILES = 2000
STEP_NAMES = (
    "build-independent-clients", "client-boundaries", "static-source-parse",
    "declared-dependency-inventory", "node-unit-and-native-static", "python-no-socket-suites",
    "windows-source-contract", "macos-source-contract",
)
TEST_STEPS = STEP_NAMES[4:]
GATE_CATEGORIES = {
    "code_work": "Remaining implementation or architecture work; code-only preparation may continue within assigned scope.",
    "runtime_authorization": "Later runtime observation needs a separate explicit authorization; this report grants none.",
    "native_build_authorization": "Later compiler/SDK/platform validation needs separate authorization and a suitable environment.",
    "policy_decision": "Product, privacy, commercial, legal or scope rules remain to be decided by their owners.",
    "external_evidence": "Operator-reviewed artifacts, assets, platform/provider evidence or independent review remain outstanding.",
    "future_scope": "Later release scope is postponed; it remains visible and is not represented as runtime-blocked code.",
    "evidence_maintenance": "Keep official mappings and evidence current; this is not independent acceptance or security certification.",
}
# Explicit reviewed decisions, not keyword inference from supplied report prose.
# Tuple: code work remains, overlapping gates, next plain-text code/preparation step.
TASK_GATES = {
    "T01": (False, ("runtime_authorization", "external_evidence"), "Prepare a compatibility checklist for pinned wrappers, native ABI and clean-environment evidence; retain the unresolved runtime boundary."),
    "T02": (False, ("policy_decision", "external_evidence", "runtime_authorization"), "Prepare an operator-review checklist for the exact wheel manifest, provenance and installation profile; keep installation postponed."),
    "T03": (True, ("code_work", "policy_decision", "external_evidence", "runtime_authorization", "native_build_authorization"), "Specify model-confirmed stable semantics and independent fast/quality scheduling, then add pure boundary cases before any quality measurement."),
    "T04": (True, ("code_work", "policy_decision", "runtime_authorization", "native_build_authorization"), "Design explicit reconnect, cross-epoch recovery and native replay contracts with bounded loss and ownership semantics."),
    "T05": (True, ("code_work", "policy_decision", "runtime_authorization", "native_build_authorization"), "Specify bounded DSP and layered diagnostics separately from output-format negotiation, including privacy and low-speech fallback cases."),
    "T06": (True, ("code_work", "policy_decision", "runtime_authorization"), "Draft the consent, role, memory budget and TTL contract for three-stage short replay before implementing a pure cache state machine."),
    "T07": (True, ("code_work", "policy_decision", "runtime_authorization", "native_build_authorization"), "Define live pause, controller handoff and complete CAS/event transitions; cover stop, expiry and reconnect transitions with fixtures."),
    "T08": (False, ("runtime_authorization", "native_build_authorization", "external_evidence"), "Prepare the real extension and mobile file-provider validation matrix for cancel, overwrite, callback, expiry and saved-copy boundaries."),
    "T09": (False, ("runtime_authorization", "native_build_authorization", "external_evidence"), "Prepare large-history, continuous-edit conflict, accessibility and platform-editor cases while retaining current pagination limitations."),
    "T10": (True, ("code_work", "policy_decision", "runtime_authorization", "native_build_authorization"), "Specify non-Web organization membership, tenant terminology, complete directory pagination and deletion entries with isolated scope/CAS fixtures."),
    "T11": (True, ("code_work", "policy_decision", "external_evidence", "runtime_authorization", "native_build_authorization"), "Define invitation acceptance, recovery and account/backup deletion flows without treating login credentials as attested physical devices."),
    "T12": (False, ("native_build_authorization", "external_evidence"), "Prepare a per-platform compile/error evidence checklist; defer compiler and SDK inspection or execution until separately authorized."),
    "T13": (False, ("policy_decision", "external_evidence", "runtime_authorization"), "Prepare the asset, purpose, legal-review and authorized-corpus evidence checklist; defer real model loading and quality claims."),
    "T14": (False, ("policy_decision", "external_evidence", "runtime_authorization"), "Draft measurement conditions and candidate thresholds for owner review, separating synthetic timing from real end-to-end P95."),
    "T15": (True, ("code_work", "runtime_authorization", "native_build_authorization"), "Specify the complete incremental reducer, stable/gap/usage event families and fair SSE/WS fanout with authorization fixture cases."),
    "T16": (False, ("runtime_authorization", "native_build_authorization", "external_evidence"), "Prepare the six-client device, permission, meeting, weak-network and long-session validation matrix without starting a client."),
    "T17": (True, ("code_work", "policy_decision", "external_evidence", "runtime_authorization"), "Draft participant notice, recording-object, opt-in and supplier/region rules, then implement bounded consent and audit state transitions."),
    "T18": (True, ("code_work", "policy_decision", "external_evidence", "runtime_authorization"), "Design backup tombstones, restore handling and regional deletion coverage, explicitly recording copies outside remote recall."),
    "T19": (True, ("code_work", "policy_decision", "runtime_authorization"), "Define trace correlation, clock semantics and bounded diagnostic TTL metadata from capture to render with synthetic cases."),
    "T20": (True, ("code_work", "policy_decision", "external_evidence", "runtime_authorization"), "Specify multi-instance ownership, durable recovery, audit integrity and alarm/runbook contracts before fault exercises."),
    "T21": (True, ("code_work", "policy_decision", "external_evidence", "runtime_authorization"), "Design tenant fairness and budget accounting with deterministic scheduling fixtures; keep actual GPU capacity and cost unmeasured."),
    "T22": (True, ("code_work", "policy_decision", "external_evidence"), "Prepare runtime/transitive SBOM and NOTICE coverage, CVE disposition and key/signature policy gaps for independent review."),
    "T23": (True, ("code_work", "policy_decision", "external_evidence", "runtime_authorization", "native_build_authorization"), "Specify migration, upgrade/uninstall and rollout rollback contracts; prepare formal endpoint and signing/store review checklists."),
    "T24": (True, ("code_work", "policy_decision", "external_evidence"), "Draft charging, credit, compensation, payment and reconciliation rules before implementing a pure billing ledger."),
    "T25": (True, ("code_work", "future_scope", "native_build_authorization", "runtime_authorization"), "Postpone the R2/P1 overlay, global shortcut, multi-display and sleep feature set; draft independent desktop contracts when that scope is selected."),
    "T26": (True, ("code_work", "future_scope", "policy_decision", "external_evidence", "runtime_authorization"), "Postpone R2/R3 diarization and cited summaries; specify identity uncertainty, source citations and resource isolation when that scope is selected."),
    "T27": (True, ("code_work", "future_scope", "policy_decision", "external_evidence", "runtime_authorization"), "Postpone R2/P1 alternatives and approved fallback; draft adapter, region, retention, opt-out and visible compensation contracts."),
    "T28": (True, ("code_work", "future_scope", "policy_decision", "external_evidence", "runtime_authorization"), "Postpone R4/P1 enterprise identity; draft SSO/SCIM deactivation synchronization, organization rules and exception evidence."),
    "T29": (True, ("code_work", "future_scope", "policy_decision", "external_evidence", "runtime_authorization"), "Postpone the separate R4/P2 bidirectional, TTS and official meeting integration scope; define platform permissions, disclosure and billing first."),
    "T30": (False, ("evidence_maintenance", "external_evidence"), "Maintain exact official mappings and selected-source fingerprints after future changes; prepare independent acceptance review without upgrading zero accepted requirements."),
}


class HandoffError(ValueError):
    """Only fixed public error codes; source contents and host paths are never reflected."""
    def __init__(self, code="handoff_invalid"):
        allowed = {"handoff_invalid", "handoff_schema", "handoff_json", "handoff_unsafe_path",
                   "handoff_budget", "handoff_source", "handoff_changed", "handoff_stale_status",
                   "handoff_stale_ledger", "handoff_version", "handoff_summary", "handoff_inventory",
                   "handoff_requirements", "handoff_status", "handoff_ledger", "handoff_report", "handoff_output"}
        self.code = code if type(code) is str and code in allowed else "handoff_invalid"
        super().__init__(self.code)


def _need(condition, code="handoff_schema"):
    if not condition:
        raise HandoffError(code)


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _json(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            _need(key not in result, "handoff_json")
            result[key] = value
        return result
    def reject(_):
        raise HandoffError("handoff_json")
    try:
        value = json.loads(raw.decode("utf-8", "strict"), object_pairs_hook=pairs, parse_constant=reject)
        _finite_tree(value)
        return value
    except HandoffError:
        raise
    except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError):
        raise HandoffError("handoff_json") from None


def _finite_tree(value, depth=0):
    _need(depth <= 64, "handoff_json")
    if type(value) is float:
        _need(math.isfinite(value), "handoff_json")
    elif type(value) is dict:
        for child in value.values():
            _finite_tree(child, depth + 1)
    elif type(value) is list:
        for child in value:
            _finite_tree(child, depth + 1)


def _keys(value, expected, code="handoff_schema"):
    _need(type(value) is dict and set(value) == set(expected), code)


def _text(value):
    return type(value) is str and bool(value.strip()) and len(value) <= MAX_FILE_BYTES


def _int(value, minimum=0):
    return type(value) is int and value >= minimum


def _paths(value, nonempty=False):
    _need(type(value) is list and (bool(value) or not nonempty))
    _need(all(type(path) is str for path in value))
    # Official rows may reuse a path; the selected manifest/cache deduplicates it.
    for path in value:
        _allowed_path(path)


def _root(root):
    try:
        root = Path(root)
        _need(root.is_absolute() and not str(root).startswith(("\\", "//")) and ".." not in root.parts,
              "handoff_unsafe_path")
        return root
    except (ValueError, TypeError, OSError):
        raise HandoffError("handoff_unsafe_path") from None


def _allowed_path(path):
    _need(type(path) is str and not path.casefold().startswith("docs/remediation-handoff."), "handoff_unsafe_path")
    parts = path.split("/")
    _need(path and not path.startswith("/") and not any(c in path for c in "\\:")
          and all(p not in {"", ".", ".."} for p in parts), "handoff_unsafe_path")
    root_files = {"AGENTS.md", "README.md", "package.json", "requirements.txt", "requirements.lock", "requirements-inference.lock"}
    allowed = path in root_files or (len(parts) > 1 and parts[0] in {"apps", "packages", "services", "contracts", "docs", "tests", "tooling"})
    allowed |= len(parts) > 1 and parts[0] == "config" and parts[-1].endswith(".example.json")
    allowed |= path in {INPUT_PATHS[1], INPUT_PATHS[2]}
    forbidden_parts = {".git", ".venv", ".runtime", ".data", "node_modules", "__pycache__", "evaluation-data",
                       "evaluation-inputs", "corpora", ".wheelhouse", "models", "model", "weights", "databases", "secrets"}
    private_names = {"local-models.json", "model-assets.json", "model-approval.json", "evaluation-reference.json",
                     "evaluation-results.json", "python-artifacts.control.json", "python-artifacts.inference.json"}
    suffixes = {".key", ".pem", ".p12", ".pfx", ".jks", ".keystore", ".kdbx", ".sqlite3", ".sqlite", ".db",
                ".gguf", ".onnx", ".pt", ".pth", ".safetensors", ".wav", ".mp3", ".mp4", ".zip", ".whl", ".pyc", ".log"}
    _need(allowed and not any(p.lower() in forbidden_parts or p.lower().startswith(".env") for p in parts)
          and parts[-1].lower() not in private_names and Path(path).suffix.lower() not in suffixes
          and not path.lower().endswith(("-wal", "-shm")), "handoff_unsafe_path")


def _read(root, path):
    from tooling.supply_chain.source_files import read_regular_bytes, SourceInputError
    try:
        return read_regular_bytes(root, path, max_bytes=MAX_FILE_BYTES)
    except SourceInputError as error:
        codes = {"source_input_unsafe": "handoff_unsafe_path", "source_input_budget": "handoff_budget",
                 "source_input_changed": "handoff_changed"}
        raise HandoffError(codes.get(error.code, "handoff_source")) from None


class _Sources:
    def __init__(self, root):
        self.root, self.cache, self.total = root, {}, 0

    def read(self, path):
        _allowed_path(path)
        if path not in self.cache:
            _need(len(self.cache) < MAX_EVIDENCE_FILES, "handoff_budget")
            # Also reject hardlink/Windows short-name aliases of existing outputs.
            try:
                selected = (self.root / path).lstat()
                for output in (OUTPUT_JSON, OUTPUT_MD):
                    try:
                        reserved = (self.root / output).lstat()
                    except FileNotFoundError:
                        continue
                    _need(not os.path.samestat(selected, reserved), "handoff_unsafe_path")
            except OSError:
                raise HandoffError("handoff_source") from None
            raw = _read(self.root, path)
            self.total += len(raw)
            _need(self.total <= MAX_TOTAL_BYTES, "handoff_budget")
            self.cache[path] = raw
        return self.cache[path]

    def manifest(self):
        return [{"path": path, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}
                for path, raw in sorted(self.cache.items())]

    def verify_end(self):
        for path, raw in sorted(self.cache.items()):
            current = _read(self.root, path)
            _need(len(current) == len(raw) and hashlib.sha256(current).digest() == hashlib.sha256(raw).digest(),
                  "handoff_changed")


def _package(value):
    _keys(value, ("name", "version", "private", "type", "description", "scripts", "workspaces", "engines"))
    _need(value["name"] == "canto-product" and value["private"] is True and value["type"] == "module")
    _need(_text(value["version"]) and _text(value["description"]))
    _keys(value["scripts"], ("build", "test", "check:all", "test:python", "check"))
    _need(all(_text(v) for v in value["scripts"].values()))
    _need(type(value["workspaces"]) is list and value["workspaces"] == ["apps/web", "apps/chrome-extension", "packages/*"])
    _keys(value["engines"], ("node",))
    _need(_text(value["engines"]["node"]))


def _summary(value):
    _keys(value, ("phase", "generated_at", "service_start_allowed", "model_load_allowed", "browser_start_allowed",
                  "native_compilation_verified", "steps", "passed", "executed_test_assertions", "evidence_limit"), "handoff_summary")
    _need(value["phase"] == "code-build-only" and value["passed"] is True, "handoff_summary")
    _need(all(value[k] is False for k in ("service_start_allowed", "model_load_allowed", "browser_start_allowed", "native_compilation_verified")), "handoff_summary")
    _need(_text(value["generated_at"]) and _text(value["evidence_limit"]), "handoff_summary")
    steps = value["steps"]
    _need(type(steps) is list and len(steps) == 8, "handoff_summary")
    counts = {}
    for name, step in zip(STEP_NAMES, steps):
        fields = {"name", "exit_code", "seconds", "passed", "timeout_ms", "timed_out"}
        if name in TEST_STEPS:
            fields.add("tests")
        _keys(step, fields, "handoff_summary")
        _need(step["name"] == name and type(step["exit_code"]) is int and step["exit_code"] == 0
              and step["passed"] is True and step["timed_out"] is False, "handoff_summary")
        seconds = step["seconds"]
        _need(type(seconds) in (int, float) and math.isfinite(seconds) and seconds >= 0
              and _int(step["timeout_ms"], 1), "handoff_summary")
        if name in TEST_STEPS:
            _need(_int(step["tests"], 1), "handoff_summary")
            counts[name] = step["tests"]
    _need(_int(value["executed_test_assertions"], 1) and value["executed_test_assertions"] == sum(counts.values()), "handoff_summary")
    return counts


def _inventory(value, sources):
    _keys(value, ("components", "conflicts", "diagnostics", "files", "kind", "product_acceptance", "schema_version", "scope", "verification"), "handoff_inventory")
    _need(type(value["schema_version"]) is int and value["schema_version"] == 1
          and value["kind"] == "declared-dependency-inventory" and value["scope"] == "fixed-source-declarations-v1"
          and value["product_acceptance"] == "not_evaluated" and type(value["conflicts"]) is list
          and value["conflicts"] == [], "handoff_inventory")
    flags = ("downloaded", "installed", "license_verified", "model_assets_included", "transitive_graph_complete", "vulnerabilities_checked")
    _keys(value["verification"], flags, "handoff_inventory")
    _need(all(v is False for v in value["verification"].values()), "handoff_inventory")
    _need(type(value["files"]) is list and bool(value["files"]), "handoff_inventory")
    seen = set()
    for row in value["files"]:
        _keys(row, ("bytes", "coverage", "format", "limitations", "path", "sha256"), "handoff_inventory")
        path = row["path"]
        _need(type(path) is str and path not in seen and _int(row["bytes"]), "handoff_inventory")
        seen.add(path)
        raw = sources.read(path)
        _need(row["bytes"] == len(raw) and row["sha256"] == hashlib.sha256(raw).hexdigest(), "handoff_inventory")
        _need(_text(row["coverage"]) and _text(row["format"]) and type(row["limitations"]) is list
              and all(_text(v) for v in row["limitations"]), "handoff_inventory")
    _need(type(value["components"]) is list and type(value["diagnostics"]) is list, "handoff_inventory")
    for row in value["components"]:
        _keys(row, ("ecosystem", "line", "name", "requirement", "resolved_version", "scope", "source_path"), "handoff_inventory")
        _need(all(_text(row[k]) for k in ("ecosystem", "name", "requirement", "scope"))
              and (row["resolved_version"] is None or _text(row["resolved_version"]))
              and _int(row["line"], 1) and row["source_path"] in seen, "handoff_inventory")
    for row in value["diagnostics"]:
        _keys(row, ("code", "path"), "handoff_inventory")
        _need(_text(row["code"]) and row["path"] in seen, "handoff_inventory")


def _requirements(value):
    _need(type(value) is list and len(value) == 98, "handoff_requirements")
    ids = []
    fields = ("id", "module", "title", "priority", "release", "client", "description", "acceptance", "depends", "owner", "status", "test_id")
    for row in value:
        _keys(row, fields, "handoff_requirements")
        _need(all(_text(v) for k, v in row.items() if k != "acceptance"), "handoff_requirements")
        _need(re.fullmatch(r"[A-Z]+-[0-9]{3}", row["id"]) is not None and type(row["acceptance"]) is list
              and bool(row["acceptance"]) and all(_text(v) for v in row["acceptance"]), "handoff_requirements")
        ids.append(row["id"])
    _need(len(set(ids)) == 98, "handoff_requirements")
    return ids


def _status(value, assertion_count):
    _keys(value, ("schema_version", "baseline_version", "phase", "source_gap_report_version", "tasks", "task_count",
                  "state_counts", "code_check_assertions", "dependency_declaration_conflicts", "product_requirements_accepted",
                  "services_started", "actual_installation_executed", "native_compilation_verified", "objective_complete", "next_focus", "limitations"), "handoff_status")
    _need(type(value["schema_version"]) is int and value["schema_version"] == 1
          and value["phase"] == "code-build-only-remediation" and type(value["task_count"]) is int
          and value["task_count"] == 30 and _text(value["baseline_version"]) and _text(value["source_gap_report_version"]), "handoff_status")
    for key in ("dependency_declaration_conflicts", "product_requirements_accepted", "services_started"):
        _need(type(value[key]) is int and value[key] == 0, "handoff_status")
    _need(all(value[k] is False for k in ("actual_installation_executed", "native_compilation_verified", "objective_complete"))
          and type(value["code_check_assertions"]) is int and value["code_check_assertions"] == assertion_count, "handoff_status")
    _need(type(value["tasks"]) is list and len(value["tasks"]) == 30, "handoff_status")
    for index, row in enumerate(value["tasks"], 1):
        _keys(row, ("id", "title", "state", "code_delivery", "remaining", "evidence_paths", "product_acceptance", "runtime_verified"), "handoff_status")
        _need(row["id"] == f"T{index:02d}" and all(_text(row[k]) for k in ("title", "state", "code_delivery", "remaining"))
              and row["product_acceptance"] == "not_evaluated" and row["runtime_verified"] is False, "handoff_status")
        _paths(row["evidence_paths"], nonempty=True)
    _need(type(value["state_counts"]) is dict and all(_int(v, 1) for v in value["state_counts"].values())
          and value["state_counts"] == dict(Counter(row["state"] for row in value["tasks"])), "handoff_status")
    _need(type(value["next_focus"]) is list and all(_text(v) for v in value["next_focus"]) and _text(value["limitations"]), "handoff_status")


def _ledger(value, requirements):
    _keys(value, ("schema_version", "date", "scope", "requirements", "code_status_counts", "total_requirements", "product_requirements_accepted", "limitations"), "handoff_ledger")
    _need(type(value["schema_version"]) is int and value["schema_version"] == 1 and type(value["total_requirements"]) is int
          and value["total_requirements"] == 98 and type(value["product_requirements_accepted"]) is int
          and value["product_requirements_accepted"] == 0 and all(_text(value[k]) for k in ("date", "scope", "limitations")), "handoff_ledger")
    _need(type(value["requirements"]) is list and len(value["requirements"]) == 98, "handoff_ledger")
    for original, row in zip(requirements, value["requirements"]):
        _keys(row, ("id", "module", "title", "priority", "release", "code_status", "source_paths", "remaining", "acceptance_status", "runtime_validation"), "handoff_ledger")
        _need(all(row[k] == original[k] for k in ("id", "module", "title", "priority", "release"))
              and _text(row["code_status"]) and _text(row["remaining"]) and row["acceptance_status"] == "未完成产品验收"
              and row["runtime_validation"] == "未获授权；保持关闭", "handoff_ledger")
        _paths(row["source_paths"])
    _need(type(value["code_status_counts"]) is dict and all(_int(v, 1) for v in value["code_status_counts"].values())
          and value["code_status_counts"] == dict(Counter(r["code_status"] for r in value["requirements"])), "handoff_ledger")


def _official(root):
    from tooling import update_remediation_status as status_generator
    from tooling.update_implementation_ledger import build_ledger
    try:
        return status_generator.VERSION, status_generator.build_status(root), build_ledger(root)
    except Exception:
        raise HandoffError("handoff_source") from None


def build_handoff(root=ROOT):
    """Read six strict inputs and mapped sources; write nothing and execute no product code."""
    try:
        root = _root(root)
        sources = _Sources(root)
        package, summary, inventory, status_doc, ledger, requirements = [_json(sources.read(p)) for p in INPUT_PATHS]
        _package(package)
        counts = _summary(summary)
        _inventory(inventory, sources)
        requirement_ids = _requirements(requirements)
        _status(status_doc, summary["executed_test_assertions"])
        _ledger(ledger, requirements)
        for path in CONTRACT_PATHS:
            sources.read(path)
        version, expected_status, expected_ledger = _official(root)
        _need(type(version) is str and package["version"] == version == status_doc["baseline_version"], "handoff_version")
        # Canonical bytes keep bool/int distinctions that ordinary Python dict equality loses.
        _need(_canonical(status_doc) == _canonical(expected_status), "handoff_stale_status")
        _need(_canonical(ledger) == _canonical(expected_ledger), "handoff_stale_ledger")
        for row in expected_status["tasks"]:
            for path in row["evidence_paths"]:
                sources.read(path)
        for row in expected_ledger["requirements"]:
            for path in row["source_paths"]:
                sources.read(path)
        _need(tuple(TASK_GATES) == tuple(f"T{i:02d}" for i in range(1, 31)))
        rows = []
        for row in expected_status["tasks"]:
            code_remaining, gates, next_step = TASK_GATES[row["id"]]
            _need(type(code_remaining) is bool and bool(gates) and len(gates) == len(set(gates))
                  and all(g in GATE_CATEGORIES for g in gates) and ("code_work" in gates) == code_remaining and _text(next_step))
            rows.append({"id": row["id"], "title": row["title"], "current_state": row["state"],
                         "current_code_delivery": row["code_delivery"], "remaining": row["remaining"],
                         "evidence_paths": list(row["evidence_paths"]), "code_work_remaining": code_remaining,
                         "gate_categories": list(gates), "next_code_or_prep_step": next_step,
                         "product_acceptance": "not_evaluated", "runtime_verified": False, "execution_authorized": False})
        manifest = sources.manifest()
        inputs = [next(entry.copy() for entry in manifest if entry["path"] == path) for path in INPUT_PATHS]
        gate_counts = {gate: sum(gate in row["gate_categories"] for row in rows) for gate in GATE_CATEGORIES}
        document = {
            "schema_version": 1, "kind": "evidence-bound-remediation-handoff", "phase": "code-build-only",
            "baseline_version": version, "summary_generated_at_observation": summary["generated_at"],
            "task_count": 30, "remaining_task_count": 30, "requirement_count": 98, "requirement_ids": requirement_ids,
            "product_requirements_accepted": 0, "objective_complete": False, "product_acceptance": "not_evaluated",
            "permissions": {"service_start_allowed": False, "model_load_allowed": False, "browser_start_allowed": False,
                            "native_compilation_allowed": False, "installation_allowed": False, "network_allowed": False,
                            "automatic_execution_allowed": False, "future_continue_grants_permission": False},
            "native_compilation_verified": False, "actual_installation_executed": False,
            "code_check": {"executed_test_assertions": summary["executed_test_assertions"], "test_counts": counts,
                           "mandatory_steps": list(STEP_NAMES), "evidence_limit": summary["evidence_limit"]},
            "inventory_claim": "zero conflicts in the supplied declaration inventory; listed declaration hashes match; no installed/transitive/license/CVE/authenticity claim",
            "gate_categories": GATE_CATEGORIES.copy(), "gate_category_counts": gate_counts,
            "gate_count_semantics": "nonexclusive distinct task membership per category; overlapping counts must not be summed as thirty tasks",
            "tasks": rows, "inputs": inputs, "evidence_manifest": manifest,
            "source_fingerprint": hashlib.sha256(_canonical({"inputs": inputs, "evidence_manifest": manifest, "tasks": rows})).hexdigest(),
            "freshness": "Exact selected input/source byte fingerprints and exact current official builder documents; no wall-clock expiry or whole-workspace atomicity claim.",
            "limitations": [
                "Only six declared inputs, generator contracts and mapped evidence paths are covered; unselected files and extra private data are outside this report.",
                "Input caching plus a final selected-file reread detects observed changes best-effort; there is no atomic global filesystem snapshot or multi-file publication transaction.",
                "Source fingerprints are integrity comparisons, not authenticity, legal/license approval, CVE review, KMS/signature proof or an independent full-path security audit.",
                "Fixture/source assertions are not real microphone/audio, browser/device, model quality, P95/capacity, actual installation, native ABI/SDK/compiler or product acceptance evidence.",
                "Gate classifications are overlapping remaining-work metadata and plain-text preparation; they execute nothing, request no approval and grant no present or future permission.",
                "All thirty tasks remain visible, all ninety-eight requirements remain unaccepted and objective_complete remains false.",
            ],
        }
        sources.verify_end()
        return document
    except HandoffError:
        raise
    except Exception:
        raise HandoffError() from None


def verify_handoff(root, document):
    """Reject unknown fields/tampering/replay by rebuilding the entire expected document."""
    try:
        _need(type(document) is dict, "handoff_report")
        _need(_canonical(document) == _canonical(build_handoff(root)), "handoff_report")
        return True
    except HandoffError:
        raise
    except Exception:
        raise HandoffError("handoff_report") from None


def _cell(value):
    return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("|", "&#124;").replace("\r", " ").replace("\n", " ")


def render_markdown(document):
    """Render inert table text; path metadata never becomes executable actions or raw HTML."""
    lines = ["# Evidence-bound remediation handoff | " + _cell(document["baseline_version"]), "",
             "Code-build-only remaining-work classification. 30 tasks remain; 98 requirements, accepted 0; objective_complete=false.", "",
             "No service, browser, audio, model, compiler/SDK, install or network authorization is granted. Future continue is not a grant.", "",
             "Summary generated_at (quoted observation only): " + _cell(document["summary_generated_at_observation"]), "",
             "Source fingerprint: " + document["source_fingerprint"], "", document["freshness"], "",
             "Gate counts overlap by distinct task membership; do not sum them as a task total.", "",
             "| Category | Tasks | Meaning |", "|---|---:|---|"]
    for key in sorted(document["gate_categories"]):
        meaning = document["gate_categories"][key]
        lines.append("| " + " | ".join(map(_cell, (key, document["gate_category_counts"][key], meaning))) + " |")
    lines += ["", "| Task | Current state / code delivery | Remaining boundary | Code work remains | Overlapping gates | Next plain-text preparation |", "|---|---|---|---|---|---|"]
    for row in document["tasks"]:
        lines.append("| " + " | ".join(map(_cell, (row["id"] + " " + row["title"], row["current_state"] + " / " + row["current_code_delivery"],
                     row["remaining"], str(row["code_work_remaining"]).lower(), ", ".join(row["gate_categories"]), row["next_code_or_prep_step"]))) + " |")
    lines += ["", "Current code-test assertion total: " + str(document["code_check"]["executed_test_assertions"]), "",
              "Four source/fixture test counts (not native acceptance): " + _cell(json.dumps(document["code_check"]["test_counts"], sort_keys=True)), "",
              "Evidence manifest stores relative paths, SHA-256 and byte counts only. JSON carries the complete selected manifest.", ""]
    lines.extend("- " + limitation for limitation in document["limitations"])
    return "\n".join(lines) + "\n"


def _output_guard(root):
    root = _root(root)
    directory = root / "docs"
    for parent in (directory, *directory.parents):
        info = parent.lstat()
        _need(stat.S_ISDIR(info.st_mode) and not stat.S_ISLNK(info.st_mode)
              and not (getattr(info, "st_file_attributes", 0) & 0x400), "handoff_output")
    for path in (OUTPUT_JSON, OUTPUT_MD):
        target = root / path
        try:
            info = target.lstat()
        except FileNotFoundError:
            continue
        _need(stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode)
              and not (getattr(info, "st_file_attributes", 0) & 0x400), "handoff_output")
        _read(root, path)
    return directory


def _publish(root, path, payload):
    directory = _output_guard(root)
    fd, temporary = tempfile.mkstemp(prefix=".remediation-handoff-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        _output_guard(root)
        os.replace(temporary, root / path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def main(root=ROOT, check=False):
    """Generate only the two fixed docs outputs, or check both without output writes."""
    try:
        _need(type(check) is bool)
        root = _root(root)
        document = build_handoff(root)
        json_bytes = (json.dumps(document, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")
        markdown_bytes = render_markdown(document).encode("utf-8")
        _output_guard(root)
        if check:
            saved = _json(_read(root, OUTPUT_JSON))
            _need(_canonical(saved) == _canonical(document), "handoff_report")
            _need(_read(root, OUTPUT_MD) == markdown_bytes, "handoff_report")
        else:
            # Both payloads are validated before either per-file atomic replacement.
            _publish(root, OUTPUT_JSON, json_bytes)
            _publish(root, OUTPUT_MD, markdown_bytes)
        print(json.dumps({"kind": document["kind"], "mode": "check" if check else "generate", "tasks": 30,
                          "requirements": 98, "accepted": 0, "objective_complete": False,
                          "code_check_assertions": document["code_check"]["executed_test_assertions"],
                          "source_fingerprint": document["source_fingerprint"]}, sort_keys=True))
        return document
    except HandoffError:
        raise
    except Exception:
        raise HandoffError("handoff_output") from None


class _Arguments(argparse.ArgumentParser):
    def error(self, message):
        raise HandoffError()


def _cli():
    try:
        parser = _Arguments(description="Code-only evidence-bound handoff; no runtime or permission grants.", allow_abbrev=False)
        parser.add_argument("--check", action="store_true")
        args = parser.parse_args()
        main(check=args.check)
        return 0
    except HandoffError as error:
        print(json.dumps({"error": error.code, "product_acceptance": "not_evaluated"}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    # Direct script entry only; importing/building never modifies the import path.
    sys.path.insert(0, str(ROOT))
    raise SystemExit(_cli())
