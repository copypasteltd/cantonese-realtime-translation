"""Tiny temporary fixtures only: no actual model, service, SDK or listener use."""
from __future__ import annotations

import ast
import builtins
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import stat
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "tooling" / "model_preflight.py"


def load_preflight(name="_test_model_preflight"):
    spec = importlib.util.spec_from_file_location(name, SOURCE)
    module = importlib.util.module_from_spec(spec)
    # Compile source rather than write imported bytecode outside the two assigned files.
    exec(compile(SOURCE.read_text(encoding="utf-8"), str(SOURCE), "exec"), module.__dict__)
    return module


preflight = load_preflight()


class ModelPreflightTests(unittest.TestCase):
    def setUp(self):
        # Fixture paths remain inside product; cleanup only removes this owned dir.
        self.temp = tempfile.TemporaryDirectory(prefix=".preflight-fixture-", dir=ROOT / "tests" / "boundaries")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.asr = self.root / "asr"
        for relative in preflight.ASR_REQUIRED_FILES:
            path = self.asr.joinpath(*relative.split("/"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"tiny fixture; not a model")
        self.mt = self.root / "mt" / "fixture.gguf"
        self.runtime = self.root / "runtime" / "fixture-llama-server.exe"
        for path in (self.mt, self.runtime):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"tiny fixture; never executable")
        self.manifest = self.root / "manifest.json"
        self.approval = self.root / "approval.json"
        # Deliberately invalid policy documents: plan mode must not open/parse them.
        self.manifest.write_bytes(b"not a manifest")
        self.approval.write_bytes(b"not an approval")
        self.config_path = self.root / "explicit-config.json"
        self.config = {
            "asr_model_dir": str(self.asr),
            "translation_model": str(self.mt),
            "llama_server": str(self.runtime),
            "model_manifest": str(self.manifest),
            "model_manifest_sha256": "a" * 64,
            "model_approval": str(self.approval),
            "model_approval_sha256": "b" * 64,
            "purpose": "local-evaluation",
            "notice": "sensitive notice is not a license approval",
        }
        self.calls = []

    def success_verifier(self, manifest_path, manifest_sha256, approval_path, approval_sha256,
                         *, purpose, profile, bindings, now=None, timeout_seconds=30):
        self.calls.append({
            "manifest_path": manifest_path, "manifest_sha256": manifest_sha256,
            "approval_path": approval_path, "approval_sha256": approval_sha256,
            "purpose": purpose, "profile": profile, "bindings": bindings,
            "now": now, "timeout_seconds": timeout_seconds,
        })
        return {
            "verified": True, "manifest_sha256": manifest_sha256,
            "approval_sha256": approval_sha256, "purpose": purpose, "profile": profile,
            "asset_count": 9, "total_bytes": 123, "roles": ["runtime", "asr", "mt"],
            "approval_expires_at": 2000000000.0,
            "private_path": str(self.root), "detail": "secret verifier diagnostics",
        }

    def write_config(self, config=None):
        self.config_path.write_text(json.dumps(self.config if config is None else config), encoding="utf-8")
        return str(self.config_path)

    def cli(self, args, *, verify=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = preflight.main(args, verify=verify)
        return code, out.getvalue(), err.getvalue()

    def assert_rejected(self, config):
        verifier = Mock(side_effect=AssertionError("must not verify invalid config"))
        with self.assertRaises(preflight.ModelPreflightError) as caught:
            preflight.preflight_local_models(config, verify=verifier)
        verifier.assert_not_called()
        self.assertRegex(str(caught.exception), r"^model_preflight_[a-z_]+$")
        self.assertNotIn(str(self.root), str(caught.exception))
        return str(caught.exception)

    def test_exact_bindings_env_and_sanitized_policy(self):
        before = dict(os.environ)
        raw = dict(self.config)
        with patch.object(Path, "open", side_effect=AssertionError("no asset opens in wrapper")):
            result = preflight.preflight_local_models(self.config, verify=self.success_verifier)
        self.assertEqual(self.config, raw)
        self.assertEqual(dict(os.environ), before)
        self.assertEqual(set(result), {"policy", "worker_env", "paths"})
        self.assertEqual(result["paths"], {
            "asr_model_dir": str(self.asr), "translation_model": str(self.mt),
            "llama_server": str(self.runtime),
        })
        self.assertEqual(result["worker_env"], {
            "CANTO_MODEL_MANIFEST": str(self.manifest),
            "CANTO_MODEL_MANIFEST_SHA256": "a" * 64,
            "CANTO_MODEL_APPROVAL": str(self.approval),
            "CANTO_MODEL_APPROVAL_SHA256": "b" * 64,
            "CANTO_MODEL_PURPOSE": "local-evaluation",
            "CANTO_MT_MODEL_PATH": str(self.mt), "CANTO_MT_RUNTIME_PATH": str(self.runtime),
        })
        self.assertEqual(len(self.calls), 1)
        call = self.calls[0]
        self.assertEqual(call["manifest_path"], str(self.manifest))
        self.assertEqual(call["manifest_sha256"], "a" * 64)
        self.assertEqual(call["approval_path"], str(self.approval))
        self.assertEqual(call["approval_sha256"], "b" * 64)
        self.assertEqual(call["purpose"], "local-evaluation")
        self.assertEqual(call["profile"], preflight._profile())
        self.assertIsNone(call["now"])
        self.assertEqual(call["timeout_seconds"], 30)
        self.assertEqual(call["bindings"], {
            "asr": {"root": str(self.asr), "required": list(preflight.ASR_REQUIRED_FILES)},
            "mt": {"root": str(self.mt.parent), "required": [self.mt.name]},
            "runtime": {"root": str(self.runtime.parent), "required": [self.runtime.name]},
        })
        self.assertEqual(result["policy"], {
            "verified": True, "manifest_sha256": "a" * 64, "approval_sha256": "b" * 64,
            "purpose": "local-evaluation", "profile": call["profile"],
            "asset_count": 9, "total_bytes": 123, "roles": ["asr", "mt", "runtime"],
            "approval_expires_at": 2000000000.0,
        })
        self.assertNotIn(str(self.root), json.dumps(result["policy"]))

    def test_commercial_purpose_and_uppercase_pins_are_explicit(self):
        config = {**self.config, "purpose": "commercial-service",
                  "model_manifest_sha256": "A" * 64, "model_approval_sha256": "B" * 64}
        result = preflight.preflight_local_models(config, verify=self.success_verifier)
        self.assertEqual(self.calls[0]["purpose"], "commercial-service")
        self.assertEqual(result["worker_env"]["CANTO_MODEL_MANIFEST_SHA256"], "a" * 64)
        self.assertEqual(result["worker_env"]["CANTO_MODEL_APPROVAL_SHA256"], "b" * 64)

    def test_every_required_field_is_mandatory(self):
        for field in preflight._REQUIRED_FIELDS:
            with self.subTest(field=field):
                config = dict(self.config)
                del config[field]
                self.assert_rejected(config)

    def test_pins_are_full_sha256_not_truthy_values(self):
        for field in ("model_manifest_sha256", "model_approval_sha256"):
            for value in ("", None, True, 123, "a" * 63, "g" * 64, "sha256:" + "a" * 64, "a" * 64 + "\n"):
                with self.subTest(field=field, value=value):
                    self.assertEqual(self.assert_rejected({**self.config, field: value}),
                                     "model_preflight_invalid_pin")

    def test_purpose_has_no_default_and_notice_cannot_approve(self):
        for purpose in ("", None, True, "evaluation", "LOCAL-EVALUATION", "local-evaluation ", "commercial"):
            with self.subTest(purpose=purpose):
                self.assertEqual(self.assert_rejected({**self.config, "purpose": purpose}),
                                 "model_preflight_invalid_purpose")
        self.assert_rejected({**self.config, "model_approval_sha256": "", "notice": "APPROVED"})

    def test_relative_urls_network_and_traversal_paths_fail_before_stat(self):
        invalid = ("", None, True, "relative/file", "~/models", "D:models",
                   "https://host.invalid/model", "file:///tmp/model", "s3://bucket/model",
                   "//host/share/model", r"\\host\share\model", r"\\?\C:\model",
                   str(self.root / ".." / "escaped"), str(self.mt) + ":stream",
                   str(self.mt) + "\n", " " + str(self.mt))
        for field in preflight._PATH_FIELDS:
            for value in invalid:
                with self.subTest(field=field, value=value):
                    with patch.object(preflight, "_require_kind", side_effect=AssertionError("syntax first")):
                        self.assertEqual(self.assert_rejected({**self.config, field: value}),
                                         "model_preflight_unsafe_path")

    def test_missing_and_wrong_kind_paths_rejected_without_opening(self):
        for field in preflight._PATH_FIELDS:
            with self.subTest(field=field):
                path = self.root / ("missing.gguf" if field == "translation_model" else "missing")
                self.assert_rejected({**self.config, field: str(path)})
        self.assert_rejected({**self.config, "asr_model_dir": str(self.manifest)})
        self.assert_rejected({**self.config, "llama_server": str(self.root)})
        self.assert_rejected({**self.config, "model_manifest": str(self.root)})
        self.assert_rejected({**self.config, "model_approval": str(self.root)})
        self.assert_rejected({**self.config, "translation_model": str(self.manifest)})

    def test_all_seven_asr_files_are_required_regular_files(self):
        for relative in preflight.ASR_REQUIRED_FILES:
            with self.subTest(relative=relative):
                path = self.asr.joinpath(*relative.split("/"))
                contents = path.read_bytes()  # Our own tiny test fixture only.
                path.unlink()
                try:
                    self.assert_rejected(self.config)
                    path.mkdir()
                    self.assert_rejected(self.config)
                    path.rmdir()
                finally:
                    path.write_bytes(contents)

    def test_links_and_reparse_points_are_rejected(self):
        original = Path.lstat
        for target, attributes in ((self.mt, "link"), (self.asr.parent, "reparse")):
            def fake_lstat(path, *args, **kwargs):
                info = original(path, *args, **kwargs)
                if path == target:
                    return SimpleNamespace(
                        st_mode=stat.S_IFLNK if attributes == "link" else info.st_mode,
                        st_file_attributes=0x400 if attributes == "reparse" else 0,
                    )
                return info
            with self.subTest(target=target, attributes=attributes), patch.object(Path, "lstat", fake_lstat):
                self.assertEqual(self.assert_rejected(self.config), "model_preflight_unsafe_path")

    def test_unknown_fields_and_non_mappings_are_rejected(self):
        for config in (None, [], "config", {}, {**self.config, "approved": True},
                       {**self.config, "notice": True}, {**self.config, "notice": "x" * 4097}):
            with self.subTest(config=type(config).__name__):
                self.assert_rejected(config)

    def test_policy_exception_and_invalid_result_are_fixed_redacted_errors(self):
        secret = str(self.root) + " password-not-for-public-output"
        def failed(*_args, **_kwargs):
            raise OSError(secret)
        with self.assertRaises(preflight.ModelPreflightError) as caught:
            preflight.preflight_local_models(self.config, verify=failed)
        self.assertEqual(str(caught.exception), "model_preflight_policy_failed")
        self.assertTrue(caught.exception.__suppress_context__)
        self.assertNotIn(secret, repr(caught.exception))
        for result in (None, True, {}, {"verified": True, "detail": secret}):
            with self.subTest(result=result):
                with self.assertRaisesRegex(preflight.ModelPreflightError, "^model_preflight_invalid_policy_result$"):
                    preflight.preflight_local_models(self.config, verify=lambda *_a, **_kw: result)

    def test_policy_identity_counts_and_expiry_are_validated(self):
        changes = (
            {"verified": 1}, {"manifest_sha256": "c" * 64}, {"approval_sha256": "c" * 64},
            {"purpose": "commercial-service"}, {"profile": "/private/path"},
            {"roles": ["asr", "mt"]}, {"roles": ["asr", "asr", "runtime"]},
            {"roles": ["asr", "mt", str(self.root)]},
            {"asset_count": True}, {"asset_count": 8}, {"total_bytes": -1},
            {"approval_expires_at": float("nan")}, {"approval_expires_at": float("inf")},
            {"approval_expires_at": True}, {"approval_expires_at": str(self.root)},
            {"approval_expires_at": 0},
        )
        for change in changes:
            def invalid(*args, **kwargs):
                return {**self.success_verifier(*args, **kwargs), **change}
            with self.subTest(change=change):
                with self.assertRaisesRegex(preflight.ModelPreflightError, "^model_preflight_invalid_policy_result$"):
                    preflight.preflight_local_models(self.config, verify=invalid)

    def test_missing_and_expired_policy_expiry_cannot_start(self):
        def no_expiry(*args, **kwargs):
            result = self.success_verifier(*args, **kwargs)
            result.pop("approval_expires_at")
            return result
        with self.assertRaisesRegex(preflight.ModelPreflightError, "^model_preflight_invalid_policy_result$"):
            preflight.preflight_local_models(self.config, verify=no_expiry)
        with patch.object(preflight.time, "time", return_value=2000000000.0):
            with self.assertRaises(preflight.ModelPreflightError) as caught:
                preflight.preflight_local_models(self.config, verify=self.success_verifier)
        self.assertEqual(caught.exception.code, "model_preflight_invalid_policy_result")

    def test_cli_real_policy_hashes_tiny_fixtures_and_detects_tampering(self):
        profile = preflight._profile()
        assets = []
        fixture_paths = [("asr", relative, self.asr.joinpath(*relative.split("/")))
                         for relative in preflight.ASR_REQUIRED_FILES]
        fixture_paths.extend((("mt", self.mt.name, self.mt), ("runtime", self.runtime.name, self.runtime)))
        for index, (role, relative, path) in enumerate(fixture_paths):
            tiny_bytes = path.read_bytes()
            assets.append({"id": "fixture-" + str(index), "role": role, "path": relative,
                           "bytes": len(tiny_bytes), "sha256": hashlib.sha256(tiny_bytes).hexdigest(),
                           "license_id": "test-only-no-real-model-license"})
        manifest = json.dumps({"schema_version": 1, "profile": profile, "assets": assets}).encode("utf-8")
        self.manifest.write_bytes(manifest)
        manifest_pin = hashlib.sha256(manifest).hexdigest()
        now = datetime.now(timezone.utc)
        approval = json.dumps({
            "schema_version": 1, "profile": profile, "manifest_sha256": manifest_pin,
            "purposes": ["local-evaluation"], "approved_by": "unit-test-fixture-only", "decision": "approved",
            "approved_at": (now - timedelta(minutes=1)).isoformat(),
            "expires_at": (now + timedelta(days=1)).isoformat(),
            "license_records": [{"license_id": "test-only-no-real-model-license",
                                 "evidence_sha256": "c" * 64, "attribution_required": False,
                                 "attribution_notice": "Synthetic fixture only; no real approval",
                                 "restrictions_acknowledged": True}],
        }).encode("utf-8")
        self.approval.write_bytes(approval)
        config = {**self.config, "model_manifest_sha256": manifest_pin,
                  "model_approval_sha256": hashlib.sha256(approval).hexdigest()}
        explicit = self.write_config(config)
        before = {path: path.read_bytes() for _, _, path in fixture_paths}
        before.update({self.manifest: manifest, self.approval: approval})
        code, out, err = self.cli(["--config", explicit, "--verify-assets"])
        self.assertEqual(code, 0, err)
        report = json.loads(out)["policy"]
        self.assertTrue(report["verified"])
        self.assertEqual(report["asset_count"], 9)
        self.assertEqual(report["total_bytes"], sum(asset["bytes"] for asset in assets))
        self.assertEqual(report["roles"], ["asr", "mt", "runtime"])
        self.assertAlmostEqual(report["approval_expires_at"], (now + timedelta(days=1)).timestamp())
        for path, data in before.items():
            self.assertEqual(path.read_bytes(), data, "preflight modified read-only input")
        self.mt.write_bytes(b"tampered tiny fixture")
        code, out, err = self.cli(["--config", explicit, "--verify-assets"])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertEqual(json.loads(err), {"error": "model_preflight_policy_failed"})
        self.assertNotIn(str(self.root), err)

    def test_cli_plan_only_opens_config_and_never_calls_verifier(self):
        path = self.write_config()
        real_open = Path.open
        opened = []
        def config_only(path, *args, **kwargs):
            self.assertEqual(path, self.config_path, "plan opened policy or asset data")
            self.assertEqual(args[0] if args else kwargs.get("mode", "r"), "rb")
            opened.append(path)
            return real_open(path, *args, **kwargs)
        verifier = Mock(side_effect=AssertionError("plan must not verify"))
        real_load = preflight._load_worker_file
        def config_module_only(name):
            self.assertEqual(name, "config", "plan imported policy")
            return real_load(name)
        with patch.object(Path, "open", config_only), patch.object(preflight, "_load_worker_file", config_module_only):
            code, out, err = self.cli(["--config", path], verify=verifier)
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertEqual(opened, [self.config_path])
        verifier.assert_not_called()
        result = json.loads(out)
        self.assertEqual(result["mode"], "plan")
        self.assertFalse(result["assets_verified"])
        self.assertNotIn("policy", result)
        self.assertNotIn("worker_env", result)
        self.assertNotIn("notice", result["config"])
        self.assertNotIn(self.config["notice"], out)
        self.assertEqual(result["bindings"]["mt"], {"root": str(self.mt.parent), "required": [self.mt.name]})

    def test_cli_verify_is_explicit_and_uses_injected_hook(self):
        code, out, err = self.cli(["--config", self.write_config(), "--verify-assets"],
                                  verify=self.success_verifier)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(json.loads(out)["policy"]["approval_expires_at"], 2000000000.0)
        self.assertNotIn("secret verifier diagnostics", out)
        self.assertNotIn("private_path", out)

    def test_cli_requires_explicit_config_and_redacts_parser_input(self):
        for args in ([], ["--verify-assets"], ["--config"],
                     ["--unknown", str(self.root)], ["--config", "https://host.invalid/private"]):
            with self.subTest(args=args), patch.object(Path, "open", side_effect=AssertionError("no default reads")):
                code, out, err = self.cli(args)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertRegex(json.loads(err)["error"], "^model_preflight_[a-z_]+$")
                self.assertNotIn(str(self.root), err)
                self.assertNotIn("host.invalid", err)

    def test_strict_json_rejects_duplicates_constants_utf8_bom_and_trailing_data(self):
        payloads = (
            b"{", b"[]", b"null", b"{}{}", b"\xff", b"\xef\xbb\xbf{}",
            b'{"purpose":"local-evaluation","purpose":"commercial-service"}',
            b'{"notice":{"nested":1,"nested":2}}',
            b'{"notice":NaN}', b'{"notice":Infinity}', b'{"notice":-Infinity}',
            b'{"notice":1e10000}',
        )
        for data in payloads:
            with self.subTest(payload=data):
                self.config_path.write_bytes(data)
                with self.assertRaises(preflight.ModelPreflightError):
                    preflight.read_model_config(str(self.config_path))
                code, out, err = self.cli(["--config", str(self.config_path)])
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertNotIn(str(self.root), err)

    def test_config_size_boundary_is_bytes_not_characters(self):
        data = json.dumps(self.config).encode("utf-8")
        self.config_path.write_bytes(data + b" " * (preflight.MAX_CONFIG_BYTES - len(data)))
        result = preflight.read_model_config(str(self.config_path))
        self.assertEqual(result["asr_model_dir"], str(self.asr))
        self.config_path.write_bytes(data + b" " * (preflight.MAX_CONFIG_BYTES + 1 - len(data)))
        with self.assertRaisesRegex(preflight.ModelPreflightError, "^model_preflight_invalid_json$"):
            preflight.read_model_config(str(self.config_path))

    def test_read_model_config_is_metadata_only_and_returns_validated_fields(self):
        path = self.write_config()
        result = preflight.read_model_config(path)
        self.assertEqual(set(result), preflight._REQUIRED_FIELDS)
        self.assertEqual(result["purpose"], "local-evaluation")
        self.assertNotIn("notice", result)
        self.write_config({**self.config, "model_approval_sha256": ""})
        with self.assertRaisesRegex(preflight.ModelPreflightError, "^model_preflight_invalid_pin$"):
            preflight.read_model_config(path)

    def test_no_runtime_imports_at_import_or_validation_time(self):
        real_import = builtins.__import__
        forbidden = {"socket", "subprocess", "multiprocessing", "numpy", "sherpa_onnx",
                     "torch", "onnxruntime", "uvicorn", "fastapi", "inference_worker", "services"}
        def safe_import(name, *args, **kwargs):
            self.assertNotIn(name.split(".")[0], forbidden, "runtime import: " + name)
            return real_import(name, *args, **kwargs)
        with patch.object(builtins, "__import__", safe_import):
            isolated = load_preflight("_test_preflight_isolated")
            result = isolated.preflight_local_models(self.config, verify=self.success_verifier)
        self.assertTrue(result["policy"]["verified"])

    def test_default_verifier_loads_only_policy_and_lightweight_config(self):
        real_load = preflight._load_worker_file
        loaded = []
        def loader(name):
            loaded.append(name)
            if name == "model_policy":
                return SimpleNamespace(verify_model_policy=self.success_verifier)
            return real_load(name)
        with patch.object(preflight, "_load_worker_file", loader):
            result = preflight.preflight_local_models(self.config)
        self.assertTrue(result["policy"]["verified"])
        self.assertEqual(loaded, ["config", "model_policy"])

    def test_unavailable_policy_error_never_exposes_import_path(self):
        real_load = preflight._load_worker_file
        def unavailable(name):
            if name == "model_policy":
                raise RuntimeError(str(self.root))
            return real_load(name)
        with patch.object(preflight, "_load_worker_file", unavailable):
            with self.assertRaises(preflight.ModelPreflightError) as caught:
                preflight.preflight_local_models(self.config)
        self.assertNotIn(str(self.root), str(caught.exception))

    def test_required_asr_contract_matches_shared_declaration_without_import(self):
        source = (ROOT / "services/inference-worker/inference_worker/asset_bindings.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        value = next(node.value for node in tree.body if isinstance(node, ast.Assign) and
                     any(isinstance(target, ast.Name) and target.id == "ASR_REQUIRED_FILES" for target in node.targets))
        self.assertEqual(preflight.ASR_REQUIRED_FILES, ast.literal_eval(value))

    def test_source_has_no_launch_network_or_write_apis(self):
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
        imports = [name.name for node in ast.walk(tree) for name in (
            node.names if isinstance(node, (ast.Import, ast.ImportFrom)) else [])]
        self.assertFalse(set(imports) & {"socket", "subprocess", "numpy", "sherpa_onnx", "runtime", "providers", "app"})
        forbidden = {"Popen", "run", "system", "socket", "bind", "connect", "listen",
                     "write_text", "write_bytes", "mkdir", "unlink", "rmdir", "touch"}
        self.assertFalse({node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)} & forbidden)


if __name__ == "__main__":
    unittest.main(verbosity=2)
