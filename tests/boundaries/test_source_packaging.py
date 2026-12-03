"""Source-package filtering is tested only on temporary files; never launches product code."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

MODULE_PATH = Path(__file__).resolve().parents[2] / "tooling" / "package_sources.py"
spec = importlib.util.spec_from_file_location("package_sources_fixture", MODULE_PATH)
packaging = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packaging)

class SourcePackagingTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.patcher = patch.object(packaging, "ROOT", self.root)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.put("artifacts/code-check/summary.json", json.dumps({"passed": True, "service_start_allowed": False}))

    def put(self, name, text="fixture data"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def selected(self):
        return {path.relative_to(self.root).as_posix() for path in packaging.sources()}

    def test_runtime_data_secrets_models_and_caches_are_excluded(self):
        self.put("README.md")
        self.put("services/api/app.py")
        self.put("config/local-models.example.json")
        bad = [".env", "config/local-models.json", "services/api/model-assets.json", "docs/model-approval.json", "services/api/evaluation-reference.json",
               "docs/evaluation-results.json", "services/Evaluation-Inputs/private.json", "tests/Corpora/private.txt", "services/evaluation-inputs/private.json", "tests/corpora/private.txt", "docs/evaluation-data/private.json", "services/api/.env.production",
               "services/api/.ENV.local", "services/api/CERT.PEM", "services/api/store.db",
               "services/api/store.db-wal", "services/api/store.db-shm", "services/api/log.log",
               "apps/ios/key.p12", "apps/android/release.keystore", "services/api/vault.kdbx",
               "apps/web/dist/config.json", ".runtime/secret.json", ".data/users.json",
               ".venv/installed.py", "apps/web/node_modules/package/index.js",
               "services/api/__pycache__/cache.pyc", "services/api/model.onnx",
               "services/api/model.gguf", "artifacts/local/runtime.json", "services/api/python-artifacts.control.json",
               "docs/python-artifacts.inference.json", ".wheelhouse/control/package.whl", "services/.wheelhouse/package.whl"]
        for name in bad:
            self.put(name)
        selected = self.selected()
        self.assertEqual(selected, {"README.md", "services/api/app.py", "config/local-models.example.json",
                                    "artifacts/code-check/summary.json"})
        self.assertFalse(selected.intersection(bad))

    def test_failed_or_runtime_authorized_report_refuses_delivery(self):
        for report in ({"passed": False, "service_start_allowed": False},
                       {"passed": True, "service_start_allowed": True}):
            self.put("artifacts/code-check/summary.json", json.dumps(report))
            with self.assertRaises(AssertionError):
                list(packaging.sources())

    def test_symlink_files_and_directories_never_escape_source_root(self):
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_text("fixture outside", encoding="utf-8")
        links = [self.root / "services" / "linked-dir", self.root / "services" / "linked-file.txt"]
        links[0].parent.mkdir(parents=True, exist_ok=True)
        try:
            links[0].symlink_to(outside, target_is_directory=True)
            links[1].symlink_to(outside / "secret.txt")
        except (OSError, NotImplementedError):
            self.skipTest("Host does not allow temporary symlinks; symlink runtime guard is unexercised")
        selected = self.selected()
        self.assertFalse(any("linked" in name for name in selected))
        self.assertFalse(any("secret" in name for name in selected))

if __name__ == "__main__":
    unittest.main()
