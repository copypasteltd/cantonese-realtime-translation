"""Tiny in-memory hostile ZIP fixtures, never runtime/product acceptance."""
import copy
import hashlib
import io
import json
import stat
import struct
import unittest
from unittest import mock
import warnings
import zipfile

from tooling.supply_chain import verify as v


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _record(path, data):
    return {"path": path, "bytes": len(data), "sha256": _sha(data)}


def _zip(entries, compression=zipfile.ZIP_DEFLATED, zip64=False):
    output = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(output, "w", compression=compression) as archive:
            for name, data in entries:
                info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                # Preserve hostile raw backslashes even on Windows writers.
                info.filename = name
                info.create_system = 3
                info.external_attr = (stat.S_IFREG | 0o644) << 16
                info.compress_type = compression
                if zip64:
                    with archive.open(info, "w", force_zip64=True) as member:
                        member.write(data)
                else:
                    archive.writestr(info, data)
    return output.getvalue()


def _bundle(*, payloads=None, inventory=None, summary=None, manifest=None,
            raw_inventory=None, raw_summary=None, raw_manifest=None,
            entries=None, compression=zipfile.ZIP_DEFLATED, zip64=False):
    files = {path: b"x" for path in v.MANIFEST_PATHS}
    files.update({"package.json": _json({"version": "1.2.3"}),
                  "README.md": b"code only", "AGENTS.md": b"no runtime"})
    files.update(payloads or {})
    inv = {
        "schema_version": 1, "kind": "declared-dependency-inventory", "scope": v.REGISTRY,
        "files": [dict(_record(path, files[path]), format="fixture", coverage="static-only", limitations=[]) for path in v.MANIFEST_PATHS],
        "components": [{"ecosystem": "npm", "name": "example", "requirement": "^1.0.0",
                        "resolved_version": None, "source_path": "package.json", "line": 1, "scope": "declared"}],
        "conflicts": [{"code": "declared_pin_conflict"}], "diagnostics": [],
        "verification": {key: False for key in ("installed", "downloaded", "license_verified",
                         "vulnerabilities_checked", "transitive_graph_complete", "model_assets_included")},
        "product_acceptance": "not_evaluated",
    }
    if inventory:
        inventory(inv)
    report = {
        "phase": "code-build-only", "passed": True, "service_start_allowed": False,
        "model_load_allowed": False, "browser_start_allowed": False,
        "native_compilation_verified": False,
        "steps": [{"name": "fixture-static-check", "exit_code": 0, "passed": True}],
        "executed_test_assertions": 7,
    }
    if summary:
        summary(report)
    files[v.INVENTORY_PATH] = _json(inv) if raw_inventory is None else raw_inventory
    files[v.SUMMARY_PATH] = _json(report) if raw_summary is None else raw_summary
    doc = {
        "schema_version": 2, "version": "1.2.3-code-baseline", "phase": "CODE BUILD ONLY",
        "production_ready": False, "native_compilation_verified": False,
        "runtime_acceptance_verified": False, "scope": v.SCOPE,
        "files": [_record(path, data) for path, data in sorted(files.items())],
        "provenance": {"registry": v.REGISTRY,
                       "dependencies": {"path": v.INVENTORY_PATH, "sha256": _sha(files[v.INVENTORY_PATH])},
                       "code_check": {"path": v.SUMMARY_PATH, "sha256": _sha(files[v.SUMMARY_PATH])}},
    }
    if manifest:
        manifest(doc)
    members = [("product/" + path, data) for path, data in sorted(files.items())]
    members.append((v.MANIFEST_NAME, _json(doc) if raw_manifest is None else raw_manifest))
    if entries:
        members = entries(members)
    return _zip(members, compression, zip64)


def _patch(blob, path, *, flags=None, method=None, size=None, crc=None, attrs=None, data_flip=False):
    """Change matching local/central claims without expanding any payload."""
    changed = bytearray(blob)
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        info = archive.getinfo(path)
        local = info.header_offset
        central = archive.start_dir
        for row in archive.infolist():
            name_size, extra_size, comment_size = struct.unpack_from("<HHH", blob, central + 28)
            if row.filename == path:
                break
            central += 46 + name_size + extra_size + comment_size
        for value, fmt, local_offset, central_offset in (
            (flags, "<H", 6, 8), (method, "<H", 8, 10), (size, "<I", 22, 24), (crc, "<I", 14, 16)
        ):
            if value is not None:
                struct.pack_into(fmt, changed, local + local_offset, value)
                struct.pack_into(fmt, changed, central + central_offset, value)
        if attrs is not None:
            struct.pack_into("<I", changed, central + 38, attrs)
        if data_flip:
            name_size, extra_size = struct.unpack_from("<HH", blob, local + 26)
            changed[local + 30 + name_size + extra_size] ^= 0x40
    return bytes(changed)


class VerifyArchiveTests(unittest.TestCase):
    def reject(self, blob, code, anchor=None):
        with self.assertRaises(v.ArchiveVerificationError) as raised:
            v.verify_archive_bytes(blob, anchor)
        self.assertEqual(raised.exception.code, code)
        self.assertEqual(str(raised.exception), code)
        self.assertIsNone(raised.exception.__cause__)
        return raised.exception

    def test_01_valid_fixture_is_integrity_only_without_filesystem(self):
        blob = _bundle()
        with mock.patch("builtins.open", side_effect=AssertionError("filesystem")), \
             mock.patch.object(zipfile.ZipFile, "extract", side_effect=AssertionError("extract")), \
             mock.patch.object(zipfile.ZipFile, "extractall", side_effect=AssertionError("extractall")):
            result = v.verify_archive_bytes(blob)
        self.assertEqual(result, {
            "verified": True, "archive_sha256": _sha(blob), "source_files": 22,
            "declared_components": 1, "declaration_conflicts": 1, "code_check_assertions": 7,
            "integrity_scope": "archive-content-and-declared-evidence-only",
            "authenticity_verified": False, "license_verified": False,
            "vulnerability_audit": False, "native_build_verified": False,
            "product_acceptance": "not_evaluated",
        })
        self.assertEqual(len(v.MANIFEST_PATHS), 18)

    def test_02_stored_and_in_budget_zip64_supported(self):
        for compression in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            for zip64 in (False, True):
                with self.subTest(compression=compression, zip64=zip64):
                    self.assertTrue(v.verify_archive_bytes(_bundle(compression=compression, zip64=zip64))["verified"])
        blob = _bundle()
        end = len(blob) - 22
        count, size, start = struct.unpack_from("<HII", blob, end + 10)
        record = struct.pack("<4sQHHIIQQQQ", b"PK\x06\x06", 44, 45, 45, 0, 0, count, count, size, start)
        locator = struct.pack("<4sIQI", b"PK\x06\x07", 0, end, 1)
        eocd = bytearray(blob[end:])
        struct.pack_into("<HHII", eocd, 8, 0xFFFF, 0xFFFF, 0xFFFFFFFF, 0xFFFFFFFF)
        self.assertTrue(v.verify_archive_bytes(blob[:end] + record + locator + eocd)["verified"])

    def test_03_digest_anchor_checks_actual_bytes_before_parse(self):
        blob = _bundle()
        self.assertEqual(v.verify_archive_bytes(blob, _sha(blob))["archive_sha256"], _sha(blob))
        with mock.patch.object(v.zipfile, "ZipFile", side_effect=AssertionError("parsed before anchor")):
            for anchor in ("0" * 64, "A" * 64, "f" * 63, 1, True):
                with self.subTest(anchor=anchor):
                    self.reject(blob, "package_digest", anchor)
        self.reject(b"not zip", "package_digest", "0" * 64)

    def test_04_invalid_input_and_compressed_budget(self):
        for value in (None, "zip", bytearray(b"zip"), b"", b"not zip", _bundle()[:-1]):
            with self.subTest(kind=type(value).__name__):
                self.reject(value, "package_invalid")
        with mock.patch.object(v, "MAX_COMPRESSED", 20):
            self.reject(b"x" * 21, "package_budget")
        self.assertEqual(v.MAX_COMPRESSED, 32 * 1024 * 1024)

    def test_05_exact_product_prefix_and_single_manifest(self):
        self.reject(_bundle(entries=lambda rows: rows[:-1]), "package_manifest")
        self.reject(_bundle(entries=lambda rows: rows + [rows[-1]]), "package_path")
        self.reject(_bundle(entries=lambda rows: [("other/readme", b"x")] + rows), "package_path")
        self.reject(_bundle(entries=lambda rows: [(name.replace("product/", "Product/", 1), data) for name, data in rows]), "package_path")

    def test_06_extraneous_or_missing_manifest_payload(self):
        self.reject(_bundle(entries=lambda rows: rows + [("product/extra.txt", b"x")]), "package_manifest")
        self.reject(_bundle(entries=lambda rows: [(name, data) for name, data in rows if name != "product/README.md"]), "package_manifest")
        self.reject(_bundle(manifest=lambda doc: doc["files"].append(_record("missing", b"x"))), "package_manifest")
        self.reject(_bundle(manifest=lambda doc: doc["files"].append(_record("CODE_BASELINE_MANIFEST.json", b"x"))), "package_manifest")

    def test_07_exact_unicode_casefold_and_nfc_duplicates(self):
        for names in (("README.md", "README.md"), ("README.md", "readme.md"),
                      ("Straße", "STRASSE"), ("café", "cafe\u0301")):
            with self.subTest(names=names):
                rows = [("product/" + name, b"x") for name in names]
                self.reject(_bundle(entries=lambda original: rows + original), "package_path")
        self.assertTrue(v.verify_archive_bytes(_bundle(payloads={"docs/粤语字幕.txt": "文字".encode(), "docs/cafe\u0301.txt": b"x"}))["verified"])

    def test_08_unsafe_paths_windows_reserved_and_specials(self):
        paths = ("../secret", "/absolute", "a//b", "./a", "a/../b", "a/", "a.", "a ",
                 "CON", "con.txt", "PRN.md", "AUX", "NUL.txt", "COM1", "lpt9.ext",
                 "a:b", "a\\b", "a?b", "a*b", "a|b", 'a"b', "a<b", "a>b",
                 "a\x01b", "a\x7fb", "a\u202eb", "a\u200db")
        for path in paths:
            with self.subTest(path=repr(path)):
                self.reject(_bundle(entries=lambda rows: [("product/" + path, b"x")] + rows), "package_path")
        with self.assertRaises(v.ArchiveVerificationError) as error:
            v._name("a\ud800")
        self.assertEqual(error.exception.code, "package_path")

    def test_09_path_byte_component_depth_limits(self):
        for path in ("a" * 181, "语" * 61, "/".join(["x"] * 16), "/".join(["a" * 170] * 3)):
            with self.subTest(path_length=len(path)):
                self.reject(_bundle(entries=lambda rows: [("product/" + path, b"x")] + rows), "package_path")
        self.assertEqual(v._name("a" * 180), "a" * 180)
        self.assertEqual(v._name("/".join(["x"] * 16)), "/".join(["x"] * 16))

    def test_10_directories_symlinks_and_unix_nonregular(self):
        blob = _bundle()
        self.reject(_bundle(entries=lambda rows: [("product/folder/", b"")] + rows), "package_path")
        for mode in (stat.S_IFLNK, stat.S_IFIFO, stat.S_IFSOCK, stat.S_IFCHR, stat.S_IFBLK, stat.S_IFDIR):
            with self.subTest(mode=mode):
                self.reject(_patch(blob, "product/README.md", attrs=(mode | 0o644) << 16), "package_path")
        self.reject(_patch(blob, "product/README.md", attrs=0x10), "package_path")

    def test_11_encryption_and_compression_allowlist(self):
        blob = _bundle()
        for flags in (1, 0x40, 0x2000):
            self.reject(_patch(blob, "product/README.md", flags=flags), "package_invalid")
        for method in (zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA, 99):
            self.reject(_patch(blob, "product/README.md", method=method), "package_invalid")

    def test_12_crc_and_payload_sha_mismatch(self):
        blob = _bundle(compression=zipfile.ZIP_STORED)
        self.reject(_patch(blob, "product/README.md", data_flip=True), "package_content")
        self.reject(_patch(blob, "product/README.md", crc=0), "package_content")
        self.reject(_bundle(manifest=lambda doc: doc["files"][0].update(sha256="0" * 64)), "package_content")
        self.reject(_bundle(manifest=lambda doc: doc["files"][0].update(bytes=1)), "package_content")

    def test_13_member_count_and_claimed_member_size_caps(self):
        self.reject(_zip([("product/f" + str(index), b"") for index in range(2001)]), "package_budget")
        self.reject(_patch(_bundle(), "product/README.md", size=v.MAX_MEMBER + 1), "package_budget")
        self.reject(_patch(_bundle(), v.MANIFEST_NAME, size=v.MAX_MANIFEST + 1), "package_budget")
        with mock.patch.object(v, "MAX_TOTAL", 1):
            self.reject(_bundle(), "package_budget")
        self.assertEqual((v.MAX_MEMBERS, v.MAX_MEMBER, v.MAX_MANIFEST, v.MAX_TOTAL),
                         (2000, 8 * 1024 * 1024, 2 * 1024 * 1024, 64 * 1024 * 1024))

    def test_14_actual_output_cannot_hide_behind_forged_size(self):
        blob = _bundle(payloads={"docs/expanded.txt": b"x" * 4096})
        self.reject(_patch(blob, "product/docs/expanded.txt", size=1), "package_content")
        with mock.patch.object(v, "MAX_MEMBER", 1024):
            self.reject(_patch(blob, "product/docs/expanded.txt", size=1024), "package_budget")
        with mock.patch.object(v, "MAX_TOTAL", 100):
            fake = zipfile.ZipInfo("product/example")
            fake.file_size = 4096
            fake.compress_type = zipfile.ZIP_STORED
            fake.CRC = 0
            with self.assertRaises(v.ArchiveVerificationError) as error:
                v._read_member(b"x" * 101, (fake, 0, 101, 4096), [0])
            self.assertEqual(error.exception.code, "package_budget")

    def test_15_manifest_exact_schema_types_and_version(self):
        updates = ({"schema_version": True}, {"schema_version": 1}, {"version": "v1.2.3-code-baseline"},
                   {"version": "1.2-code-baseline"}, {"version": "1.2.4-code-baseline"},
                   {"production_ready": 0}, {"runtime_acceptance_verified": True},
                   {"native_compilation_verified": 0}, {"scope": "production"}, {"extra": "secret"})
        for update in updates:
            with self.subTest(update=update):
                self.reject(_bundle(manifest=lambda doc: doc.update(update)), "package_manifest")
        self.reject(_bundle(payloads={"package.json": _json({"version": 1.2})}), "package_manifest")

    def test_16_manifest_record_types_hashes_and_casefold(self):
        for key, value in (("bytes", True), ("bytes", -1), ("bytes", v.MAX_MEMBER + 1),
                           ("sha256", "A" * 64), ("sha256", "f" * 63)):
            with self.subTest(key=key, value=value):
                self.reject(_bundle(manifest=lambda doc: doc["files"][0].update({key: value})), "package_manifest")
        self.reject(_bundle(manifest=lambda doc: doc["files"].append(copy.deepcopy(doc["files"][0]))), "package_manifest")
        self.reject(_bundle(manifest=lambda doc: doc["files"].append(_record("readme.md", b"x"))), "package_manifest")
        self.reject(_bundle(manifest=lambda doc: doc["files"][0].update(extra=True)), "package_manifest")

    def test_17_manifest_required_payloads_and_provenance_pointers(self):
        for required in ("README.md", "AGENTS.md", "package.json", v.INVENTORY_PATH, v.SUMMARY_PATH):
            with self.subTest(required=required):
                self.reject(_bundle(manifest=lambda doc: doc.update(files=[row for row in doc["files"] if row["path"] != required])), "package_manifest")
        for pointer in ("dependencies", "code_check"):
            self.reject(_bundle(manifest=lambda doc: doc["provenance"][pointer].update(sha256="0" * 64)), "package_evidence")
            self.reject(_bundle(manifest=lambda doc: doc["provenance"][pointer].update(path="README.md")), "package_evidence")
        self.reject(_bundle(manifest=lambda doc: doc["provenance"].update(registry="from-untrusted-report")), "package_evidence")

    def test_18_duplicate_and_nonfinite_json_rejected_everywhere(self):
        self.reject(_bundle(raw_manifest=b'{"schema_version":2,"schema_version":2}'), "package_manifest")
        self.reject(_bundle(raw_summary=b'{"secret":"do-not-print","secret":"second"}'), "package_evidence")
        self.reject(_bundle(raw_inventory=b'{"files":[],"files":[]}'), "package_evidence")
        for token in (b"NaN", b"Infinity", b"-Infinity", b"1e9999"):
            self.reject(_bundle(raw_summary=b'{"extra":' + token + b'}'), "package_evidence")
        self.reject(_bundle(payloads={"package.json": b'{"version":"1.2.3","version":"1.2.3"}'}), "package_manifest")

    def test_19_json_depth_and_utf8_strictness(self):
        for raw in (b"[" * 33 + b"0" + b"]" * 33, b"\xff", b'{"extra":"\\ud800"}'):
            self.reject(_bundle(raw_summary=raw), "package_evidence")
        self.assertEqual(v._json(b"[" * 32 + b"0" + b"]" * 32, "package_evidence"), json.loads(b"[" * 32 + b"0" + b"]" * 32))

    def test_20_summary_requires_real_bools_and_positive_assertions(self):
        for key in ("service_start_allowed", "model_load_allowed", "browser_start_allowed", "native_compilation_verified"):
            for value in (True, 0, None):
                self.reject(_bundle(summary=lambda doc: doc.update({key: value})), "package_evidence")
        for key, value in (("passed", 1), ("executed_test_assertions", True), ("executed_test_assertions", 0),
                           ("executed_test_assertions", "7"), ("phase", "production")):
            self.reject(_bundle(summary=lambda doc: doc.update({key: value})), "package_evidence")
        for steps in ([], {}, [{"exit_code": False, "passed": True}], [{"exit_code": 0, "passed": 1}], [{"exit_code": 1, "passed": True}]):
            self.reject(_bundle(summary=lambda doc: doc.update(steps=steps)), "package_evidence")

    def test_21_inventory_schema_verification_and_nonacceptance(self):
        for key, value in (("schema_version", True), ("kind", "SPDX"), ("scope", "complete"),
                           ("product_acceptance", "passed"), ("extra", True)):
            self.reject(_bundle(inventory=lambda doc: doc.update({key: value})), "package_evidence")
        for key in ("installed", "downloaded", "license_verified", "vulnerabilities_checked", "transitive_graph_complete", "model_assets_included"):
            for value in (0, True):
                self.reject(_bundle(inventory=lambda doc: doc["verification"].update({key: value})), "package_evidence")
        self.reject(_bundle(inventory=lambda doc: doc["verification"].update(extra=False)), "package_evidence")

    def test_22_inventory_fixed_catalog_hash_bytes_and_duplicates(self):
        self.reject(_bundle(inventory=lambda doc: doc["files"].pop()), "package_evidence")
        self.reject(_bundle(inventory=lambda doc: doc["files"].append(copy.deepcopy(doc["files"][0]))), "package_evidence")
        self.reject(_bundle(inventory=lambda doc: doc["files"].append(dict(doc["files"][0], path="Requirements.txt"))), "package_evidence")
        for update in ({"sha256": "0" * 64}, {"bytes": 2}, {"bytes": True}, {"path": v.INVENTORY_PATH}):
            self.reject(_bundle(inventory=lambda doc: doc["files"][0].update(update)), "package_evidence")

    def test_23_inventory_lists_and_component_scope_shape(self):
        for key in ("components", "conflicts", "diagnostics", "files"):
            self.reject(_bundle(inventory=lambda doc: doc.update({key: {}})), "package_evidence")
        for scope in (None, [], "", "production", "x" * 129):
            self.reject(_bundle(inventory=lambda doc: doc["components"][0].update(scope=scope)), "package_evidence")
        self.reject(_bundle(inventory=lambda doc: doc["components"][0].update(source_path="missing.txt")), "package_evidence")
        self.reject(_bundle(inventory=lambda doc: doc["files"][0].update(limitations={})), "package_evidence")
        self.reject(_bundle(inventory=lambda doc: doc.update(conflicts=["not a record"])), "package_evidence")
        # Counts are not a proof that conflicts/diagnostics are true or consistent.
        result = v.verify_archive_bytes(_bundle(inventory=lambda doc: doc.update(conflicts=[{}, {}], diagnostics=[{}])))
        self.assertEqual(result["declaration_conflicts"], 2)
        self.assertIs(result["license_verified"], False)

    def test_24_errors_redact_member_json_and_digest_values(self):
        secret = "TOP-SECRET-MARKER"
        errors = [self.reject(_bundle(entries=lambda rows: [("product/../" + secret, secret.encode())] + rows), "package_path"),
                  self.reject(_bundle(raw_summary=('{"secret":"' + secret).encode()), "package_evidence"),
                  self.reject(b"bad zip " + secret.encode(), "package_invalid"),
                  self.reject(_bundle(), "package_digest", secret)]
        for error in errors:
            self.assertNotIn(secret, str(error))
            self.assertNotIn(secret, repr(error))
            self.assertIn(error.code, v.ERROR_CODES)
        self.assertEqual(str(v.ArchiveVerificationError(secret)), "package_invalid")


if __name__ == "__main__":
    unittest.main()
