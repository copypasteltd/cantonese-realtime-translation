"""Stdlib-only policy tests; every document/asset is a tiny temporary fixture.

Fixture approvals are deliberately synthetic test data, never operational grants.
No service, provider, SDK, model installation, audio, or network is used.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import stat
import sys
import tempfile
import traceback
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

WORKER_ROOT = Path(__file__).resolve().parents[2] / "services" / "inference-worker"
if str(WORKER_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKER_ROOT))

from inference_worker import model_policy as policy
from inference_worker.model_policy import ModelPolicyError, verify_model_policy


def digest(data):
    return hashlib.sha256(data).hexdigest()


class ModelPolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="policy-test-only-")
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve()
        self.root = self.home / "assets"
        self.root.mkdir()
        self.content = b"tiny-asr-fixture"
        (self.root / "weights.bin").write_bytes(self.content)
        self.now = datetime(2026, 11, 20, 12, tzinfo=timezone.utc)
        self.manifest = {"schema_version": 1, "profile": "test-profile-v1", "assets": [
            {"id": "asr-test", "role": "asr", "path": "weights.bin",
             "bytes": len(self.content), "sha256": digest(self.content), "license_id": "test-license"}]}
        self.approval = {"schema_version": 1, "profile": "test-profile-v1",
                         "manifest_sha256": "0" * 64,
                         "purposes": ["local-evaluation"], "approved_by": "test-operator",
                         "decision": "approved", "approved_at": "2026-11-01T00:00:00Z",
                         "expires_at": "2026-12-01T00:00:00Z",
                         "license_records": [self.record("test-license")]}
        self.bindings = {"asr": {"root": str(self.root), "required": ["weights.bin"]}}
        self.manifest_path = self.home / "manifest.json"
        self.approval_path = self.home / "approval.json"
        self.save()

    @staticmethod
    def record(license_id):
        return {"license_id": license_id, "evidence_sha256": digest(b"test-only-evidence"),
                "attribution_required": False, "attribution_notice": "",
                "restrictions_acknowledged": True}

    def save(self, *, manifest_raw=None, approval_raw=None, link_manifest=True):
        data = json.dumps(self.manifest, ensure_ascii=True).encode() if manifest_raw is None else manifest_raw
        self.manifest_path.write_bytes(data)
        self.manifest_pin = digest(data)
        if link_manifest:
            self.approval["manifest_sha256"] = self.manifest_pin
        data = json.dumps(self.approval, ensure_ascii=True).encode() if approval_raw is None else approval_raw
        self.approval_path.write_bytes(data)
        self.approval_pin = digest(data)

    def verify(self, **kwargs):
        args = {"manifest_path": self.manifest_path, "manifest_sha256": self.manifest_pin,
                "approval_path": self.approval_path, "approval_sha256": self.approval_pin,
                "purpose": "local-evaluation", "profile": "test-profile-v1",
                "bindings": self.bindings, "now": self.now}
        args.update(kwargs)
        return verify_model_policy(**args)

    def rejected(self, code, **kwargs):
        with self.assertRaises(ModelPolicyError) as caught:
            self.verify(**kwargs)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(str(caught.exception), code)
        self.assertEqual(caught.exception.args, (code,))
        return caught.exception

    def add_asset(self, *, role="asr", name="other.bin", license_id="test-license", present=True):
        content = b"extra-fixture"
        if present:
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_bytes(content)
        self.manifest["assets"].append({"id": role + "-" + str(len(self.manifest["assets"])),
            "role": role, "path": name, "bytes": len(content), "sha256": digest(content),
            "license_id": license_id})

    def test_success_safe_summary_and_expiry_epoch(self):
        result = self.verify()
        self.assertEqual(result, {"verified": True, "manifest_sha256": self.manifest_pin,
            "approval_sha256": self.approval_pin, "purpose": "local-evaluation",
            "profile": "test-profile-v1", "asset_count": 1, "total_bytes": len(self.content),
            "roles": ["asr"], "approval_expires_at": datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp()})
        self.assertNotIn(str(self.home), repr(result))
        self.assertNotIn("license_records", result)
        self.assertEqual(self.verify(manifest_sha256=self.manifest_pin.upper())["manifest_sha256"], self.manifest_pin)

    def test_both_document_pins_mandatory_and_independent(self):
        for key in ("manifest_sha256", "approval_sha256"):
            for bad in (None, "", True, 64, "f" * 63, "g" * 64, "0" * 64):
                with self.subTest(key=key, bad=bad):
                    self.rejected("model_policy_pin_mismatch", **{key: bad})
        self.rejected("model_policy_pin_mismatch", approval_sha256=self.manifest_pin)
        self.approval_path.write_bytes(self.approval_path.read_bytes() + b" ")
        self.rejected("model_policy_pin_mismatch")
        self.save()
        self.manifest_path.write_bytes(self.manifest_path.read_bytes() + b" ")
        self.rejected("model_policy_pin_mismatch")

    def test_document_missing_and_directory_rejected(self):
        self.rejected("model_policy_missing", manifest_path=self.home / "absent-secret.json")
        self.rejected("model_policy_missing", approval_path=self.home / "absent-secret.json")
        self.rejected("model_policy_invalid", approval_path=self.root)

    def test_bad_json_duplicate_keys_utf8_bom_constants_and_nesting(self):
        bad_documents = [b"\xff", b"\xef\xbb\xbf{}", b"{", b"[]", b"null",
                         b'{"schema_version":1,"schema_version":1}',
                         b'{"nested":{"same":1,"same":2}}',
                         b'{"x":NaN}', b'{"x":Infinity}', b'{"x":-Infinity}',
                         b"[" * 2000 + b"0" + b"]" * 2000]
        for raw in bad_documents:
            with self.subTest(raw=raw[:35]):
                self.save(manifest_raw=raw)
                self.rejected("model_policy_invalid")
                self.save()
                self.save(approval_raw=raw)
                # Valid JSON of the wrong top-level type is a schema rejection;
                # some Python versions parse deep arrays below their own limit.
                try:
                    parsed = json.loads(raw.decode("utf-8", errors="strict"), parse_constant=lambda value: (_ for _ in ()).throw(ValueError()))
                except (UnicodeError, ValueError, RecursionError):
                    code = "model_policy_invalid"
                else:
                    code = "model_policy_invalid" if isinstance(parsed, dict) else "model_approval_rejected"
                self.rejected(code)

    def test_document_size_budget_applies_to_both(self):
        for key in ("manifest_raw", "approval_raw"):
            with self.subTest(key=key):
                self.save(**{key: b" " * (256 * 1024 + 1)})
                self.rejected("model_policy_invalid")
                self.save()

    def test_document_256kib_boundary_allowed(self):
        raw = json.dumps(self.manifest).encode()
        self.save(manifest_raw=raw + b" " * (256 * 1024 - len(raw)))
        self.assertTrue(self.verify()["verified"])

    def test_manifest_strict_top_and_asset_fields(self):
        original = copy.deepcopy(self.manifest)
        variants = [{**original, "unknown": "secret"},
                    {key: value for key, value in original.items() if key != "profile"},
                    {**original, "schema_version": True}, {**original, "schema_version": 1.0},
                    {**original, "schema_version": 2}, {**original, "profile": "other-profile"},
                    {**original, "assets": []}, {**original, "assets": {}},
                    {**original, "assets": [None]}]
        for field, value in (("id", "bad id"), ("license_id", "../bad"), ("role", "gpu"),
                             ("role", True), ("bytes", True), ("bytes", 1.0), ("bytes", 0),
                             ("bytes", -1), ("bytes", 64 * 1024 ** 3 + 1),
                             ("sha256", "x" * 64), ("sha256", None)):
            item = {**original["assets"][0], field: value}
            variants.append({**original, "assets": [item]})
        variants.append({**original, "assets": [{**original["assets"][0], "extra": True}]})
        for value in variants:
            with self.subTest(value=value):
                self.manifest = value
                self.save()
                self.rejected("model_policy_invalid")

    def test_duplicate_ids_paths_and_case_aliases_rejected(self):
        original = copy.deepcopy(self.manifest["assets"][0])
        for item in (original, {**original, "id": "different"},
                     {**original, "id": "different", "path": "WEIGHTS.BIN"}):
            with self.subTest(item=item):
                self.manifest["assets"] = [original, item]
                self.save()
                self.rejected("model_policy_invalid")

    def test_manifest_asset_count_and_global_byte_budget(self):
        original = self.manifest["assets"][0]
        for count, size in ((129, 1), (3, 64 * 1024 ** 3)):
            with self.subTest(count=count, size=size):
                self.manifest["assets"] = [{**original, "id": f"id-{i}", "path": f"a-{i}.bin",
                                             "bytes": size} for i in range(count)]
                self.save()
                self.rejected("model_policy_invalid")

    def test_only_bound_roles_opened_but_all_roles_schema_validated(self):
        self.add_asset(role="mt", present=False)
        self.add_asset(role="runtime", name="runtime.bin", present=False)
        self.save()
        opened = []
        real_open = os.open
        def tracked_open(path, flags, *args, **kwargs):
            opened.append(Path(path))
            return real_open(path, flags, *args, **kwargs)
        with patch.object(policy.os, "open", side_effect=tracked_open):
            result = self.verify()
        self.assertEqual(result["roles"], ["asr"])
        self.assertEqual(result["asset_count"], 1)
        self.assertEqual(set(opened), {self.manifest_path, self.approval_path, self.root / "weights.bin"})
        self.manifest["assets"][1]["bytes"] = True
        self.save()
        self.rejected("model_policy_invalid")

    def test_all_extra_bound_assets_hashed_not_just_required(self):
        self.add_asset(name="nested/extra.bin")
        self.save()
        result = self.verify()
        self.assertEqual(result["asset_count"], 2)
        self.assertEqual(result["total_bytes"], len(self.content) + len(b"extra-fixture"))
        (self.root / "nested/extra.bin").write_bytes(b"tamperfixture")
        self.rejected("model_asset_mismatch")

    def test_roles_sorted_and_counts_of_bound_subset(self):
        self.add_asset(role="runtime", name="runtime.bin")
        self.add_asset(role="mt", name="mt.bin")
        self.bindings = {role: {"root": str(self.root), "required": []} for role in ("runtime", "mt", "asr")}
        self.save()
        result = self.verify()
        self.assertEqual(result["roles"], ["asr", "mt", "runtime"])
        self.assertEqual(result["asset_count"], 3)

    def test_binding_schema_required_paths_and_missing_role(self):
        variants = [None, {}, [], {"unknown": {}}, {"asr": {}},
                    {"asr": {"root": str(self.root), "files": []}},
                    {"asr": {"root": str(self.root), "required": "weights.bin"}},
                    {"asr": {"root": str(self.root), "required": ["weights.bin", "WEIGHTS.BIN"]}}]
        for value in variants:
            with self.subTest(value=value):
                self.rejected("model_policy_invalid", bindings=value)
        for value in ({"asr": {"root": str(self.root), "required": ["missing.bin"]}},
                      {"mt": {"root": str(self.root), "required": []}}):
            self.rejected("model_asset_missing", bindings=value)

    def test_unsafe_relative_paths_in_both_manifest_and_required(self):
        bad_paths = ("../weights.bin", "./weights.bin", "x/../weights.bin", "x/./weights.bin",
                     "x//weights.bin", "/weights.bin", "C:/weights.bin", "weights.bin:stream",
                     "x\\weights.bin", "weights.bin ", "two words.bin", "x/weights.bin/",
                     "x\t.bin", "x\x00.bin", "x\u2003.bin", "x\ud800.bin",
                     "NUL", "con.txt", "LPT1.bin", "trailing.", "?")
        for value in bad_paths:
            with self.subTest(value=value):
                self.manifest["assets"][0]["path"] = value
                self.save()
                self.rejected("model_asset_unsafe")
                self.manifest["assets"][0]["path"] = "weights.bin"
                self.save()
                self.rejected("model_asset_unsafe", bindings={"asr": {"root": str(self.root), "required": [value]}})

    def test_unsafe_unbound_asset_path_validated_without_open(self):
        self.add_asset(role="mt", present=False)
        self.manifest["assets"][1]["path"] = "../secret.bin"
        self.save()
        self.rejected("model_asset_unsafe")

    def test_root_must_be_absolute_existing_real_directory(self):
        for root, code in (("relative-dir", "model_asset_unsafe"),
                           (str(self.home / "missing"), "model_asset_missing"),
                           (str(self.root / "weights.bin"), "model_asset_unsafe"),
                           (str(self.root / ".." / "assets"), "model_asset_unsafe")):
            with self.subTest(root=root):
                self.rejected(code, bindings={"asr": {"root": root, "required": []}})

    def test_symlink_file_directory_root_and_ancestor_rejected(self):
        outside = self.home / "other-assets"
        outside.mkdir()
        (outside / "weights.bin").write_bytes(self.content)
        link = self.home / "link-root"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest("Symlink creation unavailable: " + type(exc).__name__)
        self.rejected("model_asset_unsafe", bindings={"asr": {"root": str(link), "required": []}})
        (outside / "child").mkdir()
        self.rejected("model_asset_unsafe", bindings={"asr": {"root": str(link / "child"), "required": []}})
        (self.root / "weights.bin").unlink()
        (self.root / "weights.bin").symlink_to(outside / "weights.bin")
        self.rejected("model_asset_unsafe")
        (self.root / "weights.bin").unlink()
        (self.root / "nested").symlink_to(outside, target_is_directory=True)
        self.manifest["assets"][0]["path"] = "nested/weights.bin"
        self.bindings["asr"]["required"] = ["nested/weights.bin"]
        self.save()
        self.rejected("model_asset_unsafe")

    def test_windows_junction_reparse_attributes_rejected(self):
        real_lstat = os.lstat
        def with_reparse(path):
            value = real_lstat(path)
            if Path(path) == self.root:
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400)
            return value
        with patch.object(policy.os, "lstat", side_effect=with_reparse):
            self.rejected("model_asset_unsafe")

    def test_missing_asset_exact_size_and_hash_tamper(self):
        path = self.root / "weights.bin"
        for data in (b"too short", self.content + b"too long", b"X" * len(self.content)):
            with self.subTest(data=data):
                path.write_bytes(data)
                self.rejected("model_asset_mismatch")
        path.unlink()
        self.rejected("model_asset_missing")

    def test_approval_strict_schema_profile_pin_and_decision(self):
        original = copy.deepcopy(self.approval)
        variants = [{**original, "extra": True},
                    {key: value for key, value in original.items() if key != "decision"}]
        for field, value in (("schema_version", True), ("schema_version", 1.0),
                             ("profile", "other-profile"), ("manifest_sha256", "0" * 64),
                             ("manifest_sha256", None), ("approved_by", "bad name"),
                             ("decision", "pending"), ("decision", True), ("purposes", []),
                             ("purposes", ["local-evaluation", "local-evaluation"]),
                             ("purposes", ["other-purpose"]), ("purposes", [True])):
            variants.append({**original, field: value})
        for value in variants:
            with self.subTest(value=value):
                self.approval = value
                self.save(link_manifest=False)
                self.rejected("model_approval_rejected")

    def test_commercial_use_requires_explicit_purpose_grant(self):
        self.rejected("model_purpose_denied", purpose="commercial-service")
        for value in (None, True, "commercial", ""):
            self.rejected("model_purpose_denied", purpose=value)
        self.approval["purposes"].append("commercial-service")
        self.save()
        self.assertTrue(self.verify(purpose="commercial-service")["verified"])

    def test_approval_times_future_expired_order_validity_and_utc(self):
        original = copy.deepcopy(self.approval)
        for field, value in (("approved_at", "2026-11-21T00:00:00Z"),
                             ("expires_at", "2026-11-01T00:00:00Z"),
                             ("expires_at", "2026-10-31T00:00:00Z"),
                             ("expires_at", "2027-11-03T00:00:00Z"),
                             ("approved_at", "2026-11-01"),
                             ("approved_at", "2026-11-01T00:00:00+08:00"),
                             ("approved_at", "2026-11-01T00:00:00"),
                             ("approved_at", "2026-02-30T00:00:00Z"),
                             ("approved_at", 123)):
            with self.subTest(field=field, value=value):
                self.approval = {**original, field: value}
                self.save()
                self.rejected("model_approval_rejected")
        self.approval = original
        self.save()
        self.rejected("model_approval_expired", now=datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.rejected("model_approval_expired", now=datetime(2026, 12, 2, tzinfo=timezone.utc))
        self.rejected("model_policy_invalid", now=datetime(2026, 11, 20))
        self.approval["approved_at"] = "2026-11-01T00:00:00+00:00"
        self.approval["expires_at"] = "2027-11-02T00:00:00Z"
        self.save()
        self.assertTrue(self.verify()["verified"])  # Exactly 366 days.

    def test_license_exact_coverage_including_unbound_roles(self):
        self.add_asset(role="mt", present=False, license_id="mt-test-license")
        self.save()
        self.rejected("model_approval_rejected")
        self.approval["license_records"].append(self.record("mt-test-license"))
        self.save()
        self.assertTrue(self.verify()["verified"])
        self.approval["license_records"].append(self.record("unused-test-license"))
        self.save()
        self.rejected("model_approval_rejected")

    def test_license_records_strict_types_ack_notice_evidence_and_duplicates(self):
        original = self.record("test-license")
        variants = [[original, original], [], None, [{**original, "extra": True}]]
        for field, value in (("license_id", "unsafe id"), ("evidence_sha256", "0"),
                             ("evidence_sha256", True), ("attribution_required", 1),
                             ("attribution_required", None), ("restrictions_acknowledged", False),
                             ("restrictions_acknowledged", 1), ("attribution_notice", False),
                             ("attribution_notice", "x" * 4001), ("attribution_notice", "\ud800")):
            variants.append([{**original, field: value}])
        for value in variants:
            with self.subTest(value=value):
                self.approval["license_records"] = value
                self.save()
                self.rejected("model_approval_rejected")
        for notice in ("", " ", "\t\n"):
            self.approval["license_records"] = [{**original, "attribution_required": True, "attribution_notice": notice}]
            self.save()
            self.rejected("model_approval_rejected")
        self.approval["license_records"] = [{**original, "attribution_required": True, "attribution_notice": "x" * 4000}]
        self.save()
        self.assertTrue(self.verify()["verified"])

    def test_deadline_monotonic_before_open_and_during_asset_chunk(self):
        with patch.object(policy.time, "monotonic", side_effect=[10.0, 11.0]), patch.object(policy.os, "open") as opened:
            self.rejected("model_policy_deadline", timeout_seconds=0.5)
            opened.assert_not_called()
        for timeout in (0, -1, True, "30", float("nan"), float("inf")):
            self.rejected("model_policy_invalid", timeout_seconds=timeout)
        clock = [0.0]
        real_fdopen = os.fdopen
        asset_path = self.root / "weights.bin"
        real_open = os.open
        descriptors = set()
        def record_open(path, flags, *args, **kwargs):
            descriptor = real_open(path, flags, *args, **kwargs)
            if Path(path) == asset_path:
                descriptors.add(descriptor)
            return descriptor
        class DeadlineStream:
            def __init__(self, stream):
                self.stream = stream
            def __enter__(self):
                return self
            def __exit__(self, *args):
                self.stream.close()
            def fileno(self):
                return self.stream.fileno()
            def read(self, size):
                self_test.assertEqual(size, 1024 * 1024)
                clock[0] = 31.0
                return self.stream.read(size)
        self_test = self
        def wrap_fdopen(descriptor, *args, **kwargs):
            stream = real_fdopen(descriptor, *args, **kwargs)
            return DeadlineStream(stream) if descriptor in descriptors else stream
        with patch.object(policy.time, "monotonic", side_effect=lambda: clock[0]), \
             patch.object(policy.os, "open", side_effect=record_open), \
             patch.object(policy.os, "fdopen", side_effect=wrap_fdopen):
            self.rejected("model_policy_deadline")

    def test_fd_metadata_change_and_path_replacement_detected(self):
        real_fstat = os.fstat
        asset_info = (self.root / "weights.bin").stat()
        calls = [0]
        def changed_fstat(descriptor):
            info = real_fstat(descriptor)
            if (info.st_dev, info.st_ino) == (asset_info.st_dev, asset_info.st_ino):
                calls[0] += 1
                if calls[0] == 2:
                    fields = {name: getattr(info, name) for name in ("st_dev", "st_ino", "st_mode",
                              "st_nlink", "st_size", "st_mtime_ns", "st_ctime_ns")}
                    fields["st_mtime_ns"] += 1
                    fields["st_file_attributes"] = getattr(info, "st_file_attributes", 0)
                    return SimpleNamespace(**fields)
            return info
        with patch.object(policy.os, "fstat", side_effect=changed_fstat):
            self.rejected("model_asset_changed")
        real_lstat = os.lstat
        count = [0]
        def replaced_lstat(path):
            info = real_lstat(path)
            if Path(path) == self.root / "weights.bin":
                count[0] += 1
                if count[0] >= 2:
                    fields = {name: getattr(info, name) for name in ("st_dev", "st_ino", "st_mode",
                              "st_nlink", "st_size", "st_mtime_ns", "st_ctime_ns")}
                    fields["st_ino"] += 1
                    fields["st_file_attributes"] = getattr(info, "st_file_attributes", 0)
                    return SimpleNamespace(**fields)
            return info
        with patch.object(policy.os, "lstat", side_effect=replaced_lstat):
            self.rejected("model_asset_changed")

    def test_windows_cross_api_ctime_exception_preserves_all_other_identity_fields(self):
        fields = dict(st_dev=1, st_ino=2, st_mode=stat.S_IFREG | 0o600, st_nlink=1,
                      st_size=15, st_mtime_ns=100, st_ctime_ns=90, st_file_attributes=32)
        path_info = SimpleNamespace(**fields)
        fd_info = SimpleNamespace(**{**fields, "st_ctime_ns": 100})
        self.assertEqual(policy._fd_matches_path(fd_info, path_info), os.name == "nt")
        self.assertNotEqual(policy._metadata(fd_info), policy._metadata(path_info))
        for field in ("st_dev", "st_ino", "st_mode", "st_nlink", "st_size",
                      "st_mtime_ns", "st_file_attributes"):
            with self.subTest(field=field):
                delta = stat.S_IWGRP if field == "st_mode" else 1
                changed = SimpleNamespace(**{**fields, field: fields[field] + delta})
                self.assertFalse(policy._fd_matches_path(changed, path_info))
        executable = SimpleNamespace(**{**fields, "st_mode": fields["st_mode"] | 0o111})
        self.assertEqual(policy._fd_matches_path(executable, path_info), os.name == "nt")
        directory = SimpleNamespace(**{**fields, "st_mode": stat.S_IFDIR | 0o600})
        self.assertFalse(policy._fd_matches_path(directory, path_info))

    def test_windows_runtime_exe_fixture_hashes_without_execution(self):
        self.add_asset(role="runtime", name="runtime-fixture.exe")
        self.bindings["runtime"] = {"root": str(self.root), "required": ["runtime-fixture.exe"]}
        self.save()
        result = self.verify()
        self.assertEqual(result["roles"], ["asr", "runtime"])
        self.assertEqual(result["asset_count"], 2)

    def test_public_error_codes_and_redaction_without_os_exception_chain(self):
        secret = "sensitive-test-path-and-license-content"
        error = ModelPolicyError(secret)
        self.assertEqual(error.code, "model_policy_invalid")
        self.assertNotIn(secret, repr(error))
        with patch.object(policy.os, "lstat", side_effect=PermissionError(secret)):
            try:
                self.verify()
            except ModelPolicyError as caught:
                rendered = "".join(traceback.format_exception(caught))
                self.assertEqual(caught.code, "model_policy_invalid")
                self.assertNotIn(secret, rendered)
                self.assertNotIn(str(self.home), rendered)
                self.assertTrue(caught.__suppress_context__)
            else:
                self.fail("Expected redacted ModelPolicyError")

    def test_absolute_document_paths_reject_relative_unc_ads_and_controls_before_io(self):
        for key in ("manifest_path", "approval_path"):
            for value in ("relative.json", "C:relative.json", "//server/share/secret.json",
                          "\\\\server\\share\\secret.json", str(self.home / "x:stream"),
                          str(self.home / "x\x00.json"), str(self.home / "x\n.json")):
                with self.subTest(key=key, value=value):
                    self.rejected("model_policy_invalid", **{key: value})

    def test_expiry_rechecked_after_hash_but_explicit_test_now_is_fixed(self):
        clock = [self.now]
        real_sha256 = hashlib.sha256
        class SlowHash:
            def __init__(self):
                self.inner = real_sha256()
            def update(self, data):
                self.inner.update(data)
                clock[0] = datetime(2026, 12, 1, tzinfo=timezone.utc)
            def hexdigest(self):
                return self.inner.hexdigest()
        def timed_hash(data=b""):
            return real_sha256(data) if data else SlowHash()
        def observed_now(value):
            return value if value is not None else clock[0]
        with patch.object(policy, "_now", side_effect=observed_now), \
             patch.object(policy.hashlib, "sha256", side_effect=timed_hash):
            self.rejected("model_approval_expired", now=None)
            clock[0] = self.now
            self.assertTrue(self.verify(now=self.now)["verified"])

    def test_module_imports_only_stdlib_and_has_no_approval_writer(self):
        self.assertEqual(policy.__all__, ["ModelPolicyError", "verify_model_policy"])
        self.assertNotIn("providers", policy.__dict__)
        self.assertNotIn("config", policy.__dict__)
        self.assertIn("NOT legal advice", policy.__doc__)
        self.assertEqual(set(policy._CODES), {"model_policy_missing", "model_policy_invalid",
            "model_policy_pin_mismatch", "model_approval_rejected", "model_purpose_denied",
            "model_approval_expired", "model_asset_missing", "model_asset_mismatch",
            "model_asset_unsafe", "model_asset_changed", "model_policy_deadline"})


if __name__ == "__main__":
    unittest.main()
