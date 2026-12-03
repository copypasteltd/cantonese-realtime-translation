"""Bounded caller-supplied declarations, not an installed dependency inventory.

No filesystem access, manifest execution, graph resolution or registry access.
Unsupported text is deliberately not reflected into reports or exceptions.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from xml.parsers import expat

__all__ = ["DeclarationError", "MANIFEST_PATHS", "inventory_documents"]

MANIFEST_PATHS: tuple[str, ...] = (
    "requirements.txt",
    "requirements.lock",
    "requirements-inference.lock",
    "services/api/requirements.txt",
    "services/inference-worker/requirements.txt",
    "package.json",
    "apps/web/package.json",
    "apps/chrome-extension/src/manifest.json",
    "packages/audio/package.json",
    "packages/protocol/package.json",
    "packages/session-state/package.json",
    "packages/stream-client/package.json",
    "apps/windows/CantoneseCaption.Windows.csproj",
    "apps/android/app/build.gradle.kts",
    "apps/android/build.gradle.kts",
    "apps/android/settings.gradle.kts",
    "apps/macos/Package.swift",
    "apps/ios/project.yml",
)

_MAX_FILE = 128 * 1024
_MAX_TOTAL = 1024 * 1024
_MAX_DEPTH = 32
_ERROR_CODES = frozenset({
    "invalid_documents", "invalid_manifest_paths", "invalid_document_text",
    "file_too_large", "total_too_large", "nesting_too_deep", "invalid_json",
    "duplicate_json_key", "nonfinite_json_number", "invalid_npm_manifest",
    "invalid_chrome_manifest", "invalid_xml", "forbidden_xml_declaration",
    "xml_node_limit", "invalid_lock_include", "invalid_error_code",
})
_NUMBER = r"[0-9]{1,6}(?:\.[0-9]{1,6}){0,5}"
_PYTHON_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,126}[A-Za-z0-9])?\Z")
_REQUIREMENT = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)[ \t]*((?:>=|<=|==|!=|>|<).+)\Z")
_CLAUSE = re.compile(r"(>=|<=|==|!=|>|<)[ \t]*(" + _NUMBER + r")\Z")
_NPM_NAME = re.compile(r"(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*\Z")
_LITERAL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
_NPM_VERSION = r"(?:[0-9]{1,6}|[xX*])(?:\.(?:[0-9]{1,6}|[xX*])){0,5}(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?"
_NPM_ATOM = re.compile(r"(?:>=|<=|>|<|=|~|\^)?[ ]*v?" + _NPM_VERSION + r"\Z")
_NPM_TAG = re.compile(r"[a-z][a-z0-9._-]{0,63}\Z")
_CHROME_PATH = "apps/chrome-extension/src/manifest.json"
_BASE_LOCK = "requirements.lock"
_INFERENCE_LOCK = "requirements-inference.lock"
_REQUIREMENTS = ("requirements.txt", "services/api/requirements.txt", "services/inference-worker/requirements.txt")
_DEPENDENCY_MAPS = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")


class DeclarationError(ValueError):
    """Fixed public code only; submitted text is neither retained nor displayed."""

    def __init__(self, code: str):
        self.code = code if type(code) is str and code in _ERROR_CODES else "invalid_error_code"
        super().__init__(self.code)


def _check_text(text: str) -> None:
    if type(text) is not str:
        raise DeclarationError("invalid_document_text")
    for char in text:
        if unicodedata.category(char) in {"Cc", "Cf", "Cs"} and char not in "\t\r\n":
            raise DeclarationError("invalid_document_text")


def _line(text: str, offset: int) -> int:
    return 1 + len(re.findall(r"\r\n|\r|\n", text[:offset]))


def _numeric(value: str) -> tuple[int, ...] | None:
    if type(value) is not str or not re.fullmatch(_NUMBER, value):
        return None
    return tuple(int(part) for part in value.split("."))


def _padded(value: str) -> tuple[int, ...]:
    parts = _numeric(value)
    assert parts is not None
    return parts + (0,) * (6 - len(parts))


def _component(ecosystem: str, name: str, requirement: str, version: str | None,
               path: str, line: int, scope: str = "declared") -> dict:
    return {"ecosystem": ecosystem, "name": name, "requirement": requirement,
            "resolved_version": version, "source_path": path, "line": line, "scope": scope}


def _unsupported(diagnostics: list, path: str, line: int, reason: str) -> None:
    diagnostics.append({"code": "unsupported_declaration", "reason": reason, "path": path, "line": line})


def _parse_requirements(text: str, path: str, components: list, diagnostics: list) -> bool:
    is_lock = path in {_BASE_LOCK, _INFERENCE_LOCK}
    includes_base = False
    for number, raw in enumerate(re.split(r"\r\n|\r|\n", text), 1):
        value = raw.strip(" \t")
        if not value or value.startswith("#"):
            continue
        if value.startswith(("-r", "--requirement", "-c", "--constraint")):
            if path == _INFERENCE_LOCK and number == 1 and raw == "-r requirements.lock":
                includes_base = True
                continue
            raise DeclarationError("invalid_lock_include")
        match = _REQUIREMENT.fullmatch(value)
        if not match or not _PYTHON_NAME.fullmatch(match[1]):
            _unsupported(diagnostics, path, number, "unsupported_requirement_syntax")
            continue
        name = re.sub(r"[-_.]+", "-", match[1]).lower()
        clauses = [_CLAUSE.fullmatch(part.strip(" \t")) for part in match[2].split(",")]
        if not clauses or any(clause is None for clause in clauses):
            _unsupported(diagnostics, path, number, "unsupported_requirement_syntax")
            continue
        pairs = [(clause[1], clause[2]) for clause in clauses]
        if is_lock and (len(pairs) != 1 or pairs[0][0] != "=="):
            _unsupported(diagnostics, path, number, "lock_requires_exact_numeric_pin")
            continue
        requirement = ",".join(operator + version for operator, version in pairs)
        exact = pairs[0][1] if len(pairs) == 1 and pairs[0][0] == "==" else None
        components.append(_component("pypi", name, requirement, exact, path, number,
                                     "lock" if is_lock else "declared"))
    return includes_base


def _json_depth(text: str) -> None:
    depth = 0
    quoted = escaped = False
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in "[{":
            depth += 1
            if depth > _MAX_DEPTH:
                raise DeclarationError("nesting_too_deep")
        elif char in "}]":
            depth -= 1


def _json_document(text: str) -> dict:
    _json_depth(text)

    def unique(pairs: list) -> dict:
        result = {}
        for key, value in pairs:
            if key in result:
                raise DeclarationError("duplicate_json_key")
            result[key] = value
        return result

    def nonfinite(_value: str) -> None:
        raise DeclarationError("nonfinite_json_number")

    try:
        result = json.loads(text, object_pairs_hook=unique, parse_constant=nonfinite)
    except (ValueError, RecursionError) as error:
        if isinstance(error, DeclarationError):
            raise
        raise DeclarationError("invalid_json") from None
    if type(result) is not dict:
        raise DeclarationError("invalid_json")
    pending = [result]
    while pending:
        value = pending.pop()
        if type(value) is dict:
            for key, item in value.items():
                _check_text(key)
                pending.append(item)
        elif type(value) is list:
            pending.extend(value)
        elif type(value) is str:
            _check_text(value)
        elif type(value) is float and not math.isfinite(value):
            raise DeclarationError("nonfinite_json_number")
    return result


def _json_key_lines(text: str) -> dict:
    """Locate keys in already validated JSON, including compact/nested maps."""
    decoder = json.JSONDecoder()
    locations = {}

    def skip(index: int) -> int:
        while index < len(text) and text[index] in " \t\r\n":
            index += 1
        return index

    def walk(index: int, path: tuple) -> int:
        index = skip(index)
        if text[index] == "{":
            index = skip(index + 1)
            while text[index] != "}":
                start = index
                key, index = decoder.raw_decode(text, index)
                locations[path + (key,)] = _line(text, start)
                index = walk(skip(index) + 1, path + (key,))
                index = skip(index)
                if text[index] != ",":
                    break
                index = skip(index + 1)
            return index + 1
        if text[index] == "[":
            index = skip(index + 1)
            number = 0
            while text[index] != "]":
                index = walk(index, path + (number,))
                number += 1
                index = skip(index)
                if text[index] != ",":
                    break
                index = skip(index + 1)
            return index + 1
        return decoder.raw_decode(text, index)[1]

    walk(0, ())
    return locations


def _safe_npm_spec(value: str) -> bool:
    if not 1 <= len(value) <= 128 or not re.fullmatch(r"[A-Za-z0-9*^~<>=| .+:-]+", value):
        return False
    if value.startswith("workspace:"):
        tail = value[len("workspace:"):]
        return tail in {"*", "^", "~"} or _safe_npm_spec(tail) and not tail.startswith("workspace:")
    if ":" in value:
        return False
    if _NPM_TAG.fullmatch(value):
        return True
    for branch in value.split("||"):
        branch = branch.strip(" ")
        if not branch:
            return False
        if " - " in branch:
            ends = branch.split(" - ")
            if len(ends) != 2 or not all(re.fullmatch(_NPM_VERSION, end) for end in ends):
                return False
        else:
            atoms = re.findall(r"(?:>=|<=|>|<|=|~|\^)?[ ]*[^ ]+", branch)
            if not atoms or not all(_NPM_ATOM.fullmatch(atom.strip(" ")) for atom in atoms):
                return False
    return True


def _parse_npm(text: str, path: str, components: list, diagnostics: list, limitations: list) -> None:
    data = _json_document(text)
    if "name" in data and (type(data["name"]) is not str or len(data["name"]) > 128
                           or not _NPM_NAME.fullmatch(data["name"])):
        raise DeclarationError("invalid_npm_manifest")
    if "version" in data and (type(data["version"]) is not str or len(data["version"]) > 128
                              or not re.fullmatch(_NPM_VERSION, data["version"])):
        raise DeclarationError("invalid_npm_manifest")
    if "private" in data and type(data["private"]) is not bool:
        raise DeclarationError("invalid_npm_manifest")
    if "workspaces" in data:
        workspaces = data["workspaces"]
        if type(workspaces) is dict and set(workspaces) == {"packages"}:
            workspaces = workspaces["packages"]
        if type(workspaces) is not list:
            raise DeclarationError("invalid_npm_manifest")
        for item in workspaces:
            if (type(item) is not str or not 1 <= len(item) <= 128
                    or not re.fullmatch(r"[a-zA-Z0-9_.*-]+(?:/[a-zA-Z0-9_.*-]+)*", item)
                    or any(part in {".", ".."} for part in item.split("/"))):
                raise DeclarationError("invalid_npm_manifest")
    lines = _json_key_lines(text)
    declarations = 0
    for field in _DEPENDENCY_MAPS:
        dependencies = data.get(field, {})
        if type(dependencies) is not dict:
            raise DeclarationError("invalid_npm_manifest")
        for name, requirement in dependencies.items():
            declarations += 1
            number = lines[(field, name)]
            if type(requirement) is not str:
                raise DeclarationError("invalid_npm_manifest")
            if len(name) > 128 or not _NPM_NAME.fullmatch(name) or not _safe_npm_spec(requirement):
                _unsupported(diagnostics, path, number, "unsupported_npm_dependency")
                continue
            components.append(_component("npm", name, requirement,
                                         requirement if _numeric(requirement) else None, path, number))
            if requirement.startswith("workspace:"):
                diagnostics.append({"code": "workspace_declaration", "path": path,
                                    "line": number, "name": name})
    if not declarations:
        limitations.append("no_dependency_declarations")
        diagnostics.append({"code": "no_dependency_declarations", "path": path})


def _parse_chrome(text: str) -> None:
    data = _json_document(text)
    if (type(data.get("manifest_version")) is not int or data["manifest_version"] != 3
            or type(data.get("name")) is not str or not 1 <= len(data["name"]) <= 128
            or _numeric(data.get("version")) is None):
        raise DeclarationError("invalid_chrome_manifest")


def _parse_project(text: str, path: str, components: list, diagnostics: list) -> None:
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.IGNORECASE):
        raise DeclarationError("forbidden_xml_declaration")
    parser = expat.ParserCreate(namespace_separator="}")
    stack = []
    references = []
    active = None
    nodes = 0

    def start(tag: str, attrs: dict) -> None:
        nonlocal nodes, active
        nodes += 1
        if nodes > 256:
            raise DeclarationError("xml_node_limit")
        if len(stack) >= _MAX_DEPTH:
            raise DeclarationError("nesting_too_deep")
        tag = tag.rsplit("}", 1)[-1]
        if not stack and tag != "Project":
            raise DeclarationError("invalid_xml")
        for value in attrs.values():
            _check_text(value)
        stack.append(tag)
        if tag == "PackageReference":
            if active is not None:
                raise DeclarationError("invalid_xml")
            active = {"attrs": attrs, "line": parser.CurrentLineNumber, "versions": [], "bad": False}
        elif active is not None:
            if tag == "Version" and stack[-2] == "PackageReference" and not attrs:
                active["versions"].append("")
            else:
                active["bad"] = True

    def chars(value: str) -> None:
        _check_text(value)
        if active is not None:
            if stack[-1] == "Version" and active["versions"]:
                active["versions"][-1] += value
            elif value.strip():
                active["bad"] = True

    def end(tag: str) -> None:
        nonlocal active
        if tag.rsplit("}", 1)[-1] == "PackageReference":
            references.append(active)
            active = None
        stack.pop()

    parser.StartElementHandler = start
    parser.CharacterDataHandler = chars
    parser.EndElementHandler = end
    try:
        parser.Parse(text, True)
    except expat.ExpatError:
        raise DeclarationError("invalid_xml") from None
    for reference in references:
        attrs = reference["attrs"]
        versions = reference["versions"]
        version = attrs.get("Version") if "Version" in attrs else (versions[0].strip() if len(versions) == 1 else None)
        name = attrs.get("Include", "")
        numeric = version[1:-1] if type(version) is str and version.startswith("[") and version.endswith("]") else version
        if (reference["bad"] or set(attrs) - {"Include", "Version"} or len(versions) > 1
                or "Version" in attrs and versions or not _LITERAL_NAME.fullmatch(name)
                or _numeric(numeric) is None):
            _unsupported(diagnostics, path, reference["line"], "unsupported_nuget_reference")
            continue
        components.append(_component("nuget", name, version, numeric, path, reference["line"]))


def _kotlin_tokens(text: str) -> list:
    """Lex literal candidates, never interpreting Kotlin or comment/string bodies."""
    tokens = []
    index = 0
    while index < len(text):
        if text[index].isspace():
            index += 1
        elif text.startswith("//", index):
            match = re.search(r"[\r\n]", text[index:])
            index = len(text) if match is None else index + match.start()
        elif text.startswith("/*", index):
            index += 2
            depth = 1
            while index < len(text) and depth:
                if text.startswith("/*", index):
                    depth += 1
                    index += 2
                elif text.startswith("*/", index):
                    depth -= 1
                    index += 2
                else:
                    index += 1
        elif text.startswith('"""', index):
            end = text.find('"""', index + 3)
            index = len(text) if end < 0 else end + 3
        elif text[index] == '"':
            start = index
            index += 1
            while index < len(text):
                if text[index] == "\\":
                    index += 2
                elif text[index] == '"':
                    break
                else:
                    index += 1
            if index < len(text):
                tokens.append(("string", text[start + 1:index], start))
                index += 1
        else:
            match = re.match(r"[A-Za-z_][A-Za-z0-9_]*", text[index:])
            if match:
                tokens.append(("word", match[0], index))
                index += len(match[0])
            else:
                tokens.append(("symbol", text[index], index))
                index += 1
    return tokens


def _parse_gradle(text: str, path: str, components: list, diagnostics: list) -> None:
    tokens = _kotlin_tokens(text)
    blocks = []
    for index, (kind, value, offset) in enumerate(tokens):
        if value == "{":
            blocks.append(tokens[index - 1][1] if index else "")
        elif value == "}" and blocks:
            blocks.pop()
        if kind != "word" or index and tokens[index - 1][1] == ".":
            continue
        tail = tokens[index:index + 6]
        literal_call = (len(tail) >= 4 and tail[1][1] == "(" and tail[2][0] == "string" and tail[3][1] == ")")
        if value == "implementation":
            if not literal_call:
                _unsupported(diagnostics, path, _line(text, offset), "unsupported_gradle_expression")
                continue
            parts = tail[2][1].split(":")
            if len(parts) != 3 or not all(_LITERAL_NAME.fullmatch(part) for part in parts[:2]) or _numeric(parts[2]) is None:
                _unsupported(diagnostics, path, _line(text, offset), "unsupported_gradle_dependency")
                continue
            components.append(_component("maven", ":".join(parts[:2]), parts[2], parts[2], path, _line(text, offset)))
        elif value == "id" and "plugins" in blocks and literal_call and len(tail) == 6 and tail[4][1] == "version" and tail[5][0] == "string":
            name, version = tail[2][1], tail[5][1]
            if not _LITERAL_NAME.fullmatch(name) or _numeric(version) is None:
                _unsupported(diagnostics, path, _line(text, offset), "unsupported_gradle_plugin")
                continue
            components.append(_component("gradle-plugin", name, version, version, path, _line(text, offset), "build-plugin"))
    diagnostics.append({"code": "static_gradle_partial", "path": path})


def _satisfies(version: str, requirement: str) -> bool:
    left = _padded(version)
    for part in requirement.split(","):
        clause = _CLAUSE.fullmatch(part)
        assert clause is not None
        operator, right = clause[1], _padded(clause[2])
        if not {">=": left >= right, ">": left > right, "<=": left <= right,
                "<": left < right, "==": left == right, "!=": left != right}[operator]:
            return False
    return True


def _compare_locks(components: list, includes_base: bool, diagnostics: list) -> list:
    def pins(paths: set, lock_path: str) -> dict:
        grouped = {}
        for component in components:
            if component["scope"] == "lock" and component["source_path"] in paths:
                grouped.setdefault(component["name"], []).append(component)
        result = {}
        for name, candidates in sorted(grouped.items()):
            if len({_padded(candidate["resolved_version"]) for candidate in candidates}) != 1:
                diagnostics.append({"code": "conflicting_lock_pins", "name": name, "lock_path": lock_path})
                result[name] = None
            else:
                result[name] = min(candidates, key=lambda item: (item["source_path"], item["resolved_version"], item["line"]))
        return result

    base = pins({_BASE_LOCK}, _BASE_LOCK)
    inference = pins({_INFERENCE_LOCK, _BASE_LOCK} if includes_base else {_INFERENCE_LOCK}, _INFERENCE_LOCK)
    conflicts = []
    for component in components:
        source = component["source_path"]
        if component["ecosystem"] != "pypi" or source not in _REQUIREMENTS:
            continue
        target = _INFERENCE_LOCK if source == _REQUIREMENTS[2] else _BASE_LOCK
        available = inference if target == _INFERENCE_LOCK else base
        name = component["name"]
        if name not in available:
            diagnostics.append({"code": "missing_pin", "name": name, "source_path": source, "lock_path": target})
        elif available[name] is None:
            diagnostics.append({"code": "ambiguous_lock_pin", "name": name, "source_path": source, "lock_path": target})
        elif not _satisfies(available[name]["resolved_version"], component["requirement"]):
            pin = available[name]
            conflicts.append({"code": "declared_pin_conflict", "name": name, "source_path": source,
                              "lock_path": pin["source_path"], "locked_version": pin["resolved_version"],
                              "requirement": component["requirement"]})
    return conflicts


def _stable_unique(items: list) -> list:
    return [json.loads(value) for value in sorted({json.dumps(item, sort_keys=True, ensure_ascii=True) for item in items})]


def inventory_documents(documents: dict[str, str]) -> dict:
    """Inspect the exact source catalogue without filesystem/runtime probes.

    resolved_version is an exact numeric source literal, not installation or
    resolution proof. Range declarations remain null even if a lock pin fits.
    """
    if type(documents) is not dict:
        raise DeclarationError("invalid_documents")
    if any(type(path) is not str for path in documents) or set(documents) != set(MANIFEST_PATHS):
        raise DeclarationError("invalid_manifest_paths")
    encoded = {}
    total = 0
    for path in sorted(MANIFEST_PATHS):
        text = documents[path]
        if type(text) is not str:
            raise DeclarationError("invalid_document_text")
        if len(text) > _MAX_FILE:
            raise DeclarationError("file_too_large")
        _check_text(text)
        payload = text.encode("utf-8")
        if len(payload) > _MAX_FILE:
            raise DeclarationError("file_too_large")
        total += len(payload)
        if total > _MAX_TOTAL:
            raise DeclarationError("total_too_large")
        encoded[path] = payload
    files, components, diagnostics = [], [], []
    includes_base = False
    for path in sorted(MANIFEST_PATHS):
        text = documents[path]
        coverage = "narrow-parsed"
        limitations = ["source_declarations_only", "dependency_graph_unknown"]
        if path in _REQUIREMENTS or path in {_BASE_LOCK, _INFERENCE_LOCK}:
            format_name = "requirements-lock" if path.endswith(".lock") else "requirements"
            included = _parse_requirements(text, path, components, diagnostics)
            includes_base = includes_base or included
            if path.endswith(".lock"):
                limitations.append("python_lock_directness_unknown")
        elif path == _CHROME_PATH:
            format_name, coverage = "chrome-manifest-json", "static-metadata-only"
            _parse_chrome(text)
            limitations.extend(["static_no_external_dependency_graph", "unknown_graph"])
        elif path.endswith("package.json"):
            format_name = "npm-package-json"
            _parse_npm(text, path, components, diagnostics, limitations)
            limitations.append("npm_declarations_not_installed")
        elif path.endswith(".csproj"):
            format_name = "csproj-xml"
            _parse_project(text, path, components, diagnostics)
            limitations.append("static_xml_partial")
        elif path.endswith(".gradle.kts"):
            format_name = "gradle-kotlin"
            _parse_gradle(text, path, components, diagnostics)
            limitations.append("static_gradle_partial")
        else:
            format_name = "swift-package" if path.endswith(".swift") else "project-yaml"
            coverage = "static-metadata-only"
            limitations.extend(["static_no_external_dependency_graph", "unknown_graph"])
            diagnostics.append({"code": "unknown_graph", "path": path})
        files.append({"path": path, "format": format_name, "sha256": hashlib.sha256(encoded[path]).hexdigest(),
                      "bytes": len(encoded[path]), "coverage": coverage, "limitations": sorted(limitations)})
    components = list({(item["ecosystem"], item["name"], item["requirement"], item["source_path"], item["line"]): item
                       for item in components}.values())
    components.sort(key=lambda item: (item["ecosystem"], item["name"], item["requirement"], item["source_path"], item["line"]))
    conflicts = _compare_locks(components, includes_base, diagnostics)
    return {"schema_version": 1, "kind": "declared-dependency-inventory", "scope": "fixed-source-declarations-v1",
            "files": files, "components": components, "conflicts": _stable_unique(conflicts),
            "diagnostics": _stable_unique(diagnostics),
            "verification": {"installed": False, "downloaded": False, "license_verified": False,
                             "vulnerabilities_checked": False, "transitive_graph_complete": False,
                             "model_assets_included": False}, "product_acceptance": "not_evaluated"}
