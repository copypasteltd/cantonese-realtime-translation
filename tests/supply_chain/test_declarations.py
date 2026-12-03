"""Pure synthetic declaration tests plus one fixed-source-only repository test."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from tooling.supply_chain.declarations import DeclarationError, MANIFEST_PATHS, inventory_documents


CHROME = "apps/chrome-extension/src/manifest.json"
PROJECT = "apps/windows/CantoneseCaption.Windows.csproj"
GRADLE = "apps/android/app/build.gradle.kts"
PLUGIN = "apps/android/build.gradle.kts"
SWIFT = "apps/macos/Package.swift"
YAML = "apps/ios/project.yml"
INFERENCE = "services/inference-worker/requirements.txt"


def documents(**changes: str) -> dict[str, str]:
    result = dict.fromkeys(MANIFEST_PATHS, "")
    for path in MANIFEST_PATHS:
        if path.endswith("package.json"):
            result[path] = '{"name":"test-package","version":"1.0.0","private":true}'
    result[CHROME] = '{"manifest_version":3,"name":"Test app","version":"1.0.0"}'
    result[PROJECT] = "<Project/>"
    result["requirements-inference.lock"] = "-r requirements.lock\n"
    result[SWIFT] = "// Source metadata only\n"
    result[YAML] = "name: App\n"
    result.update(changes)
    return result


def declared(result: dict, ecosystem: str = "pypi") -> list[dict]:
    return [item for item in result["components"] if item["ecosystem"] == ecosystem]


def by_path(result: dict) -> dict[str, dict]:
    return {item["path"]: item for item in result["files"]}


class DeclarationTests(unittest.TestCase):
    def assert_code(self, code: str, data: object) -> None:
        with self.assertRaises(DeclarationError) as raised:
            inventory_documents(data)
        self.assertEqual(raised.exception.code, code)
        self.assertEqual(str(raised.exception), code)
        self.assertEqual(raised.exception.args, (code,))

    def test_01_exact_catalog_schema_hashes_and_honest_flags(self):
        data = documents()
        report = inventory_documents(data)
        self.assertIs(type(MANIFEST_PATHS), tuple)
        self.assertEqual(len(MANIFEST_PATHS), 18)
        self.assertIn(CHROME, MANIFEST_PATHS)
        self.assertNotIn("apps/chrome-extension/package.json", MANIFEST_PATHS)
        self.assertEqual(set(report), {"schema_version", "kind", "scope", "files", "components", "conflicts", "diagnostics", "verification", "product_acceptance"})
        self.assertEqual(report["schema_version"], 1)
        self.assertEqual(report["kind"], "declared-dependency-inventory")
        self.assertEqual(report["scope"], "fixed-source-declarations-v1")
        self.assertEqual(report["product_acceptance"], "not_evaluated")
        self.assertEqual(report["components"], [])
        self.assertEqual(report["conflicts"], [])
        self.assertEqual(set(report["verification"]), {"installed", "downloaded", "license_verified", "vulnerabilities_checked", "transitive_graph_complete", "model_assets_included"})
        self.assertTrue(all(value is False for value in report["verification"].values()))
        self.assertEqual([row["path"] for row in report["files"]], sorted(MANIFEST_PATHS))
        for row in report["files"]:
            self.assertEqual(set(row), {"path", "format", "sha256", "bytes", "coverage", "limitations"})
            payload = data[row["path"]].encode("utf-8")
            self.assertEqual(row["bytes"], len(payload))
            self.assertEqual(row["sha256"], hashlib.sha256(payload).hexdigest())
            self.assertIn("source_declarations_only", row["limitations"])

    def test_02_exact_keys_actual_dict_and_nonreflective_errors(self):
        class Dictionary(dict):
            pass
        self.assert_code("invalid_documents", Dictionary(documents()))
        for data in (None, [], "secret-token"):
            self.assert_code("invalid_documents", data)
        missing = documents()
        missing.pop("requirements.txt")
        self.assert_code("invalid_manifest_paths", missing)
        for extra in ("/home/secret", "C:\\private\\token", "../requirements.txt", 7):
            data = documents()
            data[extra] = "do not expose this"
            self.assert_code("invalid_manifest_paths", data)
        self.assertEqual(str(DeclarationError("https://user:token@example.invalid")), "invalid_error_code")

    def test_03_actual_strings_and_forbidden_characters(self):
        class Text(str):
            pass
        for value in (None, 1, b"bytes", Text("text"), "a\0b", "\u200b", "\ud800", "\x01", "\x0b", "\x7f", "\x85"):
            with self.subTest(value=repr(value)):
                self.assert_code("invalid_document_text", documents(**{SWIFT: value}))
        self.assertEqual(inventory_documents(documents(**{SWIFT: "合法\t\r\n"}))["components"], [])

    def test_04_file_byte_bound_exact_and_utf8(self):
        limit = 128 * 1024
        for value in ("x" * limit, "é" * (limit // 2)):
            result = inventory_documents(documents(**{SWIFT: value}))
            self.assertEqual(by_path(result)[SWIFT]["bytes"], limit)
        for value in ("x" * (limit + 1), "é" * (limit // 2 + 1)):
            self.assert_code("file_too_large", documents(**{SWIFT: value}))

    def test_05_aggregate_byte_bound_exact(self):
        data = documents()
        remaining = 1024 * 1024 - sum(len(value.encode("utf-8")) for value in data.values())
        for path in MANIFEST_PATHS:
            amount = min(remaining, 128 * 1024 - len(data[path].encode("utf-8")))
            data[path] += " " * amount
            remaining -= amount
        self.assertEqual(remaining, 0)
        result = inventory_documents(data)
        self.assertEqual(sum(row["bytes"] for row in result["files"]), 1024 * 1024)
        for path in MANIFEST_PATHS:
            if len(data[path]) < 128 * 1024:
                data[path] += " "
                break
        self.assert_code("total_too_large", data)

    def test_06_numeric_ranges_and_zero_padding_properties(self):
        examples = ((">=1.2,<2", True), (">1.2", False), ("<=1.2.0", True),
                    ("<1.2.0.0", False), ("==1.2.0", True), ("!=1.2.0", False),
                    (">=1.0,!=1.1,<=1.2", True), (">=1.3", False), ("<10", True))
        for spec, expected in examples:
            result = inventory_documents(documents(**{"requirements.txt": "demo" + spec,
                                                       "requirements.lock": "demo==1.2"}))
            self.assertEqual(not result["conflicts"], expected, spec)
            if not spec.startswith("=="):
                self.assertIsNone(next(item for item in declared(result) if item["scope"] == "declared")["resolved_version"])
        for number in (0, 1, 2, 99, 999999):
            for zeroes in range(6):
                version = str(number) + ".0" * zeroes
                result = inventory_documents(documents(**{"requirements.txt": "demo==" + version,
                                                           "requirements.lock": "demo==" + str(number)}))
                self.assertEqual(result["conflicts"], [])
        numeric_order = inventory_documents(documents(**{"requirements.txt": "demo>2.2,<11", "requirements.lock": "demo==2.10"}))
        self.assertEqual(numeric_order["conflicts"], [])

    def test_07_pep503_names_dedupe_and_source_line_provenance(self):
        data = documents(**{"requirements.txt": "\r\nFoo._-BAR >= 1 , < 2\rFoo._-BAR>=1,<2\n",
                            "requirements.lock": "foo-bar==1.5", "services/api/requirements.txt": "Foo_Bar>=1,<2"})
        result = inventory_documents(data)
        roots = [item for item in declared(result) if item["source_path"] == "requirements.txt"]
        self.assertEqual([item["line"] for item in roots], [2, 3])
        self.assertTrue(all(item["name"] == "foo-bar" and item["requirement"] == ">=1,<2" for item in roots))
        self.assertEqual(result["conflicts"], [])
        maps = '{"dependencies":{"same":"1.0"},"devDependencies":{"same":"1.0"},"peerDependencies":{"same":"1.0"}}'
        result = inventory_documents(documents(**{"package.json": maps}))
        self.assertEqual(len(declared(result, "npm")), 1)
        self.assertEqual(set(declared(result, "npm")[0]), {"ecosystem", "name", "requirement", "resolved_version", "source_path", "line", "scope"})

    def test_08_unsupported_requirements_are_fixed_reason_not_raw_text(self):
        values = ["demo[extra]>=1", "demo>=1; python_version>'3'", "demo @ https://user:token@evil.invalid/pkg",
                  "--index-url https://secret.invalid", "-e ./local", "demo==1 --hash=sha256:secret",
                  "demo==1rc1", "demo==1.post1", "demo~=1.0", "demo==1.*", "demo==1 # raw-comment",
                  "demo==1000000", "demo==1.2.3.4.5.6.7", "../secret==1", "demo==１２"]
        result = inventory_documents(documents(**{"requirements.txt": "\n".join(values)}))
        self.assertEqual(declared(result), [])
        unsupported = [row for row in result["diagnostics"] if row["code"] == "unsupported_declaration"]
        self.assertEqual(len(unsupported), len(values))
        for row in unsupported:
            self.assertEqual(set(row), {"code", "reason", "path", "line"})
            self.assertEqual(row["reason"], "unsupported_requirement_syntax")
        rendered = json.dumps(result)
        for secret in ("evil.invalid", "secret.invalid", "raw-comment", "python_version", "sha256:secret"):
            self.assertNotIn(secret, rendered)
        maximum = "999999.999999.999999.999999.999999.999999"
        result = inventory_documents(documents(**{"requirements.lock": "demo==" + maximum}))
        self.assertEqual(declared(result)[0]["resolved_version"], maximum)

    def test_09_lock_entries_must_be_exact_numeric_and_directness_unknown(self):
        result = inventory_documents(documents(**{"requirements.lock": "demo>=1,<2\nvalid==1.2\nbad==2rc1\nother==1,<=2"}))
        self.assertEqual([(row["name"], row["scope"], row["resolved_version"]) for row in declared(result)], [("valid", "lock", "1.2")])
        self.assertIn("python_lock_directness_unknown", by_path(result)["requirements.lock"]["limitations"])
        self.assertTrue(any(row.get("reason") == "lock_requires_exact_numeric_pin" for row in result["diagnostics"]))

    def test_10_include_only_exact_first_line_and_merged_base(self):
        data = documents(**{INFERENCE: "demo>=1,<2", "requirements.lock": "demo==1.5"})
        self.assertEqual(inventory_documents(data)["conflicts"], [])
        self.assertFalse(any(row["code"] == "missing_pin" for row in inventory_documents(data)["diagnostics"]))
        for path, value in (("requirements-inference.lock", "\n-r requirements.lock"),
                            ("requirements-inference.lock", "# comment\n-r requirements.lock"),
                            ("requirements-inference.lock", "-r requirements-inference.lock"),
                            ("requirements-inference.lock", "-r ../secret.lock"),
                            ("requirements-inference.lock", "-r requirements.lock\n-r requirements.lock"),
                            ("requirements-inference.lock", " -r requirements.lock"),
                            ("requirements-inference.lock", "--requirement requirements.lock"),
                            ("requirements.lock", "-r requirements-inference.lock"),
                            ("requirements.txt", "-r requirements.lock")):
            self.assert_code("invalid_lock_include", documents(**{path: value}))
        no_include = inventory_documents(documents(**{"requirements-inference.lock": "", "requirements.lock": "demo==1.5", INFERENCE: "demo>=1"}))
        self.assertTrue(any(row["code"] == "missing_pin" for row in no_include["diagnostics"]))

    def test_11_two_known_pin_conflicts_explicit_without_widening(self):
        data = documents(**{"requirements.txt": "websockets>=13,<18",
                            "services/api/requirements.txt": "websockets>=13,<17",
                            INFERENCE: "sherpa-onnx>=1.12.24,<2.0",
                            "requirements.lock": "websockets==17.4",
                            "requirements-inference.lock": "-r requirements.lock\nsherpa-onnx==2.0.3"})
        result = inventory_documents(data)
        self.assertEqual(result["conflicts"], [
            {"code": "declared_pin_conflict", "name": "sherpa-onnx", "source_path": INFERENCE, "lock_path": "requirements-inference.lock", "locked_version": "2.0.3", "requirement": ">=1.12.24,<2.0"},
            {"code": "declared_pin_conflict", "name": "websockets", "source_path": "services/api/requirements.txt", "lock_path": "requirements.lock", "locked_version": "17.4", "requirement": ">=13,<17"}])
        self.assertEqual(data["services/api/requirements.txt"], "websockets>=13,<17")

    def test_12_missing_and_ambiguous_pins_never_claim_resolution(self):
        result = inventory_documents(documents(**{"requirements.txt": "missing>=1"}))
        self.assertIn({"code": "missing_pin", "name": "missing", "source_path": "requirements.txt", "lock_path": "requirements.lock"}, result["diagnostics"])
        result = inventory_documents(documents(**{"requirements.txt": "demo>=1", "requirements.lock": "demo==1\ndemo==2"}))
        self.assertEqual(result["conflicts"], [])
        self.assertTrue(any(row["code"] == "ambiguous_lock_pin" for row in result["diagnostics"]))
        self.assertTrue(any(row["code"] == "conflicting_lock_pins" for row in result["diagnostics"]))
        self.assertIsNone(next(row for row in declared(result) if row["scope"] == "declared")["resolved_version"])

    def test_13_json_duplicates_nested_and_escaped_are_rejected(self):
        for path, text in (("package.json", '{"name":"safe","name":"secret"}'),
                           ("package.json", '{"dependencies":{"demo":"1","demo":"2"}}'),
                           ("package.json", '{"dependencies":{"demo":"1","d\\u0065mo":"2"}}'),
                           ("package.json", '{"ignored":{"token":"one","token":"two"}}'),
                           (CHROME, '{"manifest_version":3,"manifest_version":3}')):
            self.assert_code("duplicate_json_key", documents(**{path: text}))

    def test_14_json_nonfinite_malformed_and_decoded_controls(self):
        for value in ("NaN", "Infinity", "-Infinity", "1e999"):
            self.assert_code("nonfinite_json_number", documents(**{"package.json": '{"ignored":' + value + '}'}))
        for text in ("[]", "null", "{", '{"secret":}', '{"private":true,}'):
            self.assert_code("invalid_json", documents(**{"package.json": text}))
        for escaped in (r"\u0000", r"\u200b", r"\ud800", r"\u007f", r"\u0001"):
            self.assert_code("invalid_document_text", documents(**{"package.json": '{"ignored":"' + escaped + '"}'}))
        inventory_documents(documents(**{"package.json": '{"ignored":"safe\\t\\r\\n"}'}))

    def test_15_json_depth_32_boundary_and_brackets_in_strings(self):
        accepted = '{"ignored":' + '[' * 31 + '0' + ']' * 31 + '}'
        rejected = '{"ignored":' + '[' * 32 + '0' + ']' * 32 + '}'
        inventory_documents(documents(**{"package.json": accepted}))
        self.assert_code("nesting_too_deep", documents(**{"package.json": rejected}))
        inventory_documents(documents(**{"package.json": json.dumps({"ignored": "[" * 200 + '\\"' + "]" * 200})}))

    def test_16_npm_dependency_maps_ranges_workspaces_and_line_numbers(self):
        data = {"name": "@scope/app", "version": "1.0.0", "private": True,
                "workspaces": ["apps/web", "packages/*"],
                "dependencies": {"demo": "^1.2.3", "@scope/internal": "workspace:*"},
                "devDependencies": {"build-tool": "~2.0"},
                "peerDependencies": {"peer": ">=1 <3 || ^4.0"},
                "optionalDependencies": {"optional": "1.0.0", "tagged": "latest", "range": "1.0 - 2.0"}}
        text = json.dumps(data, indent=2)
        result = inventory_documents(documents(**{"package.json": text}))
        rows = {row["name"]: row for row in declared(result, "npm")}
        self.assertEqual(len(rows), 7)
        self.assertIsNone(rows["@scope/internal"]["resolved_version"])
        self.assertEqual(rows["optional"]["resolved_version"], "1.0.0")
        self.assertIsNone(rows["peer"]["resolved_version"])
        for row in rows.values():
            self.assertIn('"' + row["name"] + '"', text.splitlines()[row["line"] - 1])
        self.assertIn({"code": "workspace_declaration", "path": "package.json", "line": rows["@scope/internal"]["line"], "name": "@scope/internal"}, result["diagnostics"])
        self.assertIn("npm_declarations_not_installed", by_path(result)["package.json"]["limitations"])

    def test_17_npm_unsafe_specs_types_and_128_character_bound(self):
        specs = ["https://user:token@evil.invalid/archive", "git+ssh://secret", "file:../private", "link:../private", "../private", "C:\\private", "npm:other@1", "workspace:../private", "$(touch secret)", "1;secret", "x" * 129]
        text = json.dumps({"dependencies": {"unsafe-" + str(index): spec for index, spec in enumerate(specs)}}, indent=2)
        result = inventory_documents(documents(**{"package.json": text}))
        self.assertEqual(declared(result, "npm"), [])
        self.assertEqual(len([row for row in result["diagnostics"] if row["code"] == "unsupported_declaration"]), len(specs))
        rendered = json.dumps(result)
        self.assertNotIn("evil.invalid", rendered)
        self.assertNotIn("../private", rendered)
        for value in (1, True, None, [], {}):
            self.assert_code("invalid_npm_manifest", documents(**{"package.json": json.dumps({"dependencies": {"demo": value}})}))
        for value in ([], None, "secret"):
            self.assert_code("invalid_npm_manifest", documents(**{"package.json": json.dumps({"dependencies": value})}))
        exact_bound = "1.0.0-" + "a" * 122
        result = inventory_documents(documents(**{"package.json": json.dumps({"dependencies": {"demo": exact_bound}})}))
        self.assertEqual(declared(result, "npm")[0]["requirement"], exact_bound)
        result = inventory_documents(documents(**{"package.json": json.dumps({"dependencies": {"demo": exact_bound + "a"}})}))
        self.assertEqual(declared(result, "npm"), [])

    def test_18_npm_metadata_shapes_and_no_dependency_is_only_source_coverage(self):
        invalid = ({"name": "../secret"}, {"name": 3}, {"version": False}, {"version": "file:secret"},
                   {"private": "true"}, {"workspaces": "apps/*"}, {"workspaces": ["../private"]},
                   {"workspaces": ["/private"]}, {"workspaces": ["C:/private"]}, {"workspaces": [True]})
        for item in invalid:
            self.assert_code("invalid_npm_manifest", documents(**{"package.json": json.dumps(item)}))
        report = inventory_documents(documents(**{"package.json": '{"workspaces":{"packages":["packages/*"]}}'}))
        self.assertEqual(declared(report, "npm"), [])
        row = by_path(report)["package.json"]
        self.assertEqual(row["coverage"], "narrow-parsed")
        self.assertIn("no_dependency_declarations", row["limitations"])
        self.assertIn("dependency_graph_unknown", row["limitations"])
        self.assertFalse(report["verification"]["transitive_graph_complete"])

    def test_19_csproj_literal_numeric_and_nested_version_only(self):
        text = ('<Project xmlns="urn:msbuild">\n<ItemGroup>\n'
                '<PackageReference Include="NAudio" Version="[2.2.1]"/>\n'
                '<PackageReference Include="Other"><Version>1.2.0</Version></PackageReference>\n'
                '<PackageReference Include="Unknown" Version="$(Secret)"/>\n'
                '<PackageReference Include="Unsafe" Version="[1,2)"/>\n'
                '</ItemGroup></Project>')
        report = inventory_documents(documents(**{PROJECT: text}))
        rows = declared(report, "nuget")
        self.assertEqual([(row["name"], row["requirement"], row["resolved_version"], row["line"]) for row in rows], [("NAudio", "[2.2.1]", "2.2.1", 3), ("Other", "1.2.0", "1.2.0", 4)])
        self.assertEqual(len([row for row in report["diagnostics"] if row["code"] == "unsupported_declaration"]), 2)
        self.assertNotIn("$(Secret)", json.dumps(report))

    def test_20_csproj_forbids_entities_and_bounds_nodes_depth(self):
        for text in ('<!DOCTYPE Project SYSTEM "https://secret.invalid"><Project/>',
                     '<!DOCTYPE Project [<!ENTITY secret "TOKEN">]><Project/>',
                     '<!ENTITY secret "TOKEN"><Project/>'):
            self.assert_code("forbidden_xml_declaration", documents(**{PROJECT: text}))
        for text in ("<Project>", "<Other/>", "<Project><Invalid></Project>"):
            self.assert_code("invalid_xml", documents(**{PROJECT: text}))
        inventory_documents(documents(**{PROJECT: "<Project>" + "<Item/>" * 255 + "</Project>"}))
        self.assert_code("xml_node_limit", documents(**{PROJECT: "<Project>" + "<Item/>" * 256 + "</Project>"}))
        inventory_documents(documents(**{PROJECT: "<Project>" + "<Item>" * 31 + "</Item>" * 31 + "</Project>"}))
        self.assert_code("nesting_too_deep", documents(**{PROJECT: "<Project>" + "<Item>" * 32 + "</Item>" * 32 + "</Project>"}))

    def test_21_gradle_known_literals_partial_and_no_comment_string_false_positives(self):
        text = ('// implementation("fake:comment:1")\n'
                '/* nested /* implementation("fake:block:2") */ comment */\n'
                'val note = "implementation(\\"fake:string:3\\")"\n'
                'dependencies { implementation("com.squareup.okhttp3:okhttp:4.12.0"); implementation(libs.unknown) }\n'
                'implementation("unsafe:url:https://secret.invalid")\n')
        plugins = 'plugins { id("com.android.application") version "8.9.2" apply false; id("org.jetbrains.kotlin.android") version "2.1.20" apply false }'
        report = inventory_documents(documents(**{GRADLE: text, PLUGIN: plugins}))
        self.assertEqual([(row["name"], row["resolved_version"], row["line"]) for row in declared(report, "maven")], [("com.squareup.okhttp3:okhttp", "4.12.0", 4)])
        self.assertEqual(len(declared(report, "gradle-plugin")), 2)
        self.assertTrue(all(row["scope"] == "build-plugin" for row in declared(report, "gradle-plugin")))
        self.assertNotIn("fake:", json.dumps(report))
        self.assertNotIn("secret.invalid", json.dumps(report))
        for path in (GRADLE, PLUGIN, "apps/android/settings.gradle.kts"):
            self.assertIn("static_gradle_partial", by_path(report)[path]["limitations"])
            self.assertIn({"code": "static_gradle_partial", "path": path}, report["diagnostics"])

    def test_22_swift_yaml_chrome_metadata_unknown_graph_no_execution(self):
        report = inventory_documents(documents(**{SWIFT: 'fatalError("do not execute")', YAML: '!!python/object/apply:os.system [secret]'}))
        for path in (SWIFT, YAML, CHROME):
            row = by_path(report)[path]
            self.assertEqual(row["coverage"], "static-metadata-only")
            self.assertIn("static_no_external_dependency_graph", row["limitations"])
            self.assertIn("unknown_graph", row["limitations"])
        self.assertEqual(report["components"], [])
        self.assertNotIn("fatalError", json.dumps(report))
        self.assert_code("invalid_chrome_manifest", documents(**{CHROME: '{"manifest_version":2,"name":"app","version":"1"}'}))
        inventory_documents(documents(**{CHROME: '{"manifest_version":3,"name":"应用","version":"999.1"}'}))

    def test_23_order_independent_no_input_mutation_and_no_io(self):
        data = documents(**{"requirements.txt": "demo>=1,<2", "requirements.lock": "demo==1.5",
                            "package.json": '{"dependencies":{"z-last":"1","a-first":"2"}}'})
        original = data.copy()
        with patch("builtins.open", side_effect=AssertionError("no filesystem probes")):
            first = inventory_documents(data)
            reversed_input = inventory_documents(dict(reversed(list(data.items()))))
        self.assertEqual(first, reversed_input)
        self.assertEqual(data, original)
        self.assertEqual(first["components"], sorted(first["components"], key=lambda row: (row["ecosystem"], row["name"], row["requirement"], row["source_path"], row["line"])))
        changed = data.copy()
        changed["package.json"] = '{"dependencies":{"a-first":"2","z-last":"1"}}'
        second = inventory_documents(changed)
        self.assertEqual(first["components"], second["components"])
        self.assertEqual(first["diagnostics"], second["diagnostics"])

    def test_24_real_fixed_repository_sources_only(self):
        root = Path(__file__).resolve().parents[2]
        data = {path: (root / path).read_bytes().decode("utf-8") for path in MANIFEST_PATHS}
        report = inventory_documents(data)
        self.assertEqual(len(report["files"]), 18)
        self.assertEqual(report["conflicts"], [])
        pins = {(row["source_path"], row["name"]): row["requirement"] for row in report["components"]}
        self.assertEqual(pins[("services/api/requirements.txt", "websockets")], "==17.4")
        self.assertEqual(pins[(INFERENCE, "sherpa-onnx")], "==2.0.3")
        self.assertEqual(pins[(INFERENCE, "sherpa-onnx-core")], "==2.0.3")
        self.assertFalse(any(row["code"] in {"missing_pin", "unsupported_declaration"} for row in report["diagnostics"]))
        self.assertEqual(declared(report, "npm"), [])
        self.assertEqual(len(declared(report, "nuget")), 1)
        self.assertEqual(len(declared(report, "maven")), 1)
        self.assertEqual(len(declared(report, "gradle-plugin")), 2)
        self.assertTrue(all(value is False for value in report["verification"].values()))


if __name__ == "__main__":
    unittest.main()
