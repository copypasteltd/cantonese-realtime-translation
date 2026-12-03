"""Read-only local model preflight for a future supervisor; never launches anything.

Importing this module does not import the worker package, providers, runtime, SDKs,
or inference libraries. The CLI requires an explicit JSON config and is plan-only
unless --verify-assets is supplied. Only that opt-in (or an explicit call to
preflight_local_models) delegates manifest/approval/asset reads to model_policy.
Filesystem checks before verification use metadata only, never model contents.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import re
import stat
import sys
import time
from collections.abc import Mapping
from pathlib import Path, PureWindowsPath


ROOT = Path(__file__).resolve().parents[1]
_WORKER_FILES = ROOT / "services" / "inference-worker" / "inference_worker"
MAX_CONFIG_BYTES = 64 * 1024
ASR_REQUIRED_FILES = (
    "encoder_adaptor.int8.onnx",
    "llm.int8.onnx",
    "embedding.int8.onnx",
    "Qwen3-0.6B/tokenizer.json",
    "Qwen3-0.6B/tokenizer_config.json",
    "Qwen3-0.6B/vocab.json",
    "Qwen3-0.6B/merges.txt",
)
_PATH_FIELDS = (
    "asr_model_dir", "translation_model", "llama_server",
    "model_manifest", "model_approval",
)
_REQUIRED_FIELDS = frozenset((*_PATH_FIELDS, "model_manifest_sha256",
                              "model_approval_sha256", "purpose"))
_ALLOWED_FIELDS = _REQUIRED_FIELDS | {"notice"}
_PURPOSES = frozenset({"local-evaluation", "commercial-service"})
_ERROR_CODES = frozenset({
    "model_preflight_invalid_config", "model_preflight_invalid_json",
    "model_preflight_invalid_pin", "model_preflight_invalid_purpose",
    "model_preflight_unsafe_path", "model_preflight_missing_asset",
    "model_preflight_policy_unavailable", "model_preflight_policy_failed",
    "model_preflight_invalid_policy_result",
})


class ModelPreflightError(ValueError):
    """Public errors contain only a fixed, path-free code."""

    def __init__(self, code="model_preflight_invalid_config"):
        self.code = code if isinstance(code, str) and code in _ERROR_CODES else "model_preflight_invalid_config"
        super().__init__(self.code)


def _local_path(raw):
    # Reject URLs, UNC/network shares, Windows device namespaces, drive-relative
    # paths, control characters, dot traversal and NTFS alternate data streams.
    # No expansion of ~, variables or relative paths is performed.
    if (not isinstance(raw, str) or not raw or raw != raw.strip() or
            any(ord(char) < 32 or ord(char) == 127 for char in raw) or
            raw.startswith(("//", chr(92))) or "://" in raw):
        raise ModelPreflightError("model_preflight_unsafe_path")
    path = Path(raw)
    drive = PureWindowsPath(raw).drive
    colon_tail = raw[len(drive):] if re.fullmatch(r"[A-Za-z]:", drive) else raw
    if (not path.is_absolute() or ":" in colon_tail or
            any(part == ".." for part in raw.replace(chr(92), "/").split("/"))):
        raise ModelPreflightError("model_preflight_unsafe_path")
    return path


def _require_kind(path, *, directory=False):
    # lstat each ancestor as well: do not follow a link/junction into an
    # unapproved asset tree. Reject special files before any open can block.
    for component in (*reversed(path.parents), path):
        info = component.lstat()
        reparse = getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        if stat.S_ISLNK(info.st_mode) or reparse:
            raise ModelPreflightError("model_preflight_unsafe_path")
        is_final = component == path
        if not ((is_final and not directory and stat.S_ISREG(info.st_mode)) or
                ((not is_final or directory) and stat.S_ISDIR(info.st_mode))):
            raise ModelPreflightError("model_preflight_unsafe_path")


def _pin(raw):
    if not isinstance(raw, str) or not re.fullmatch(r"[0-9A-Fa-f]{64}", raw):
        raise ModelPreflightError("model_preflight_invalid_pin")
    return raw.lower()


def _validate_config(config):
    if (not isinstance(config, Mapping) or
            not _REQUIRED_FIELDS.issubset(config) or
            not set(config).issubset(_ALLOWED_FIELDS)):
        raise ModelPreflightError("model_preflight_invalid_config")
    purpose = config["purpose"]
    if not isinstance(purpose, str) or purpose not in _PURPOSES:
        raise ModelPreflightError("model_preflight_invalid_purpose")
    normalized = {
        "model_manifest_sha256": _pin(config["model_manifest_sha256"]),
        "model_approval_sha256": _pin(config["model_approval_sha256"]),
        "purpose": purpose,
    }
    if "notice" in config:
        if not isinstance(config["notice"], str) or len(config["notice"]) > 4096:
            raise ModelPreflightError("model_preflight_invalid_config")
        # This inert comment never grants authorization and is not reflected in
        # either policy results or CLI output (it may contain sensitive text).
    paths = {name: _local_path(config[name]) for name in _PATH_FIELDS}
    if paths["translation_model"].suffix.lower() != ".gguf":
        raise ModelPreflightError("model_preflight_invalid_config")
    try:
        for name, path in paths.items():
            _require_kind(path, directory=(name == "asr_model_dir"))
        for relative in ASR_REQUIRED_FILES:
            _require_kind(paths["asr_model_dir"].joinpath(*relative.split("/")))
    except ModelPreflightError:
        raise
    except (OSError, ValueError, RuntimeError):
        raise ModelPreflightError("model_preflight_missing_asset") from None
    normalized.update({name: str(path) for name, path in paths.items()})
    return normalized


def _load_worker_file(filename):
    # The only executable project imports permitted here are these two reviewed
    # standalone files, never inference_worker.__init__, app or runtime.
    if filename not in {"config", "model_policy"}:
        raise ModelPreflightError("model_preflight_policy_unavailable")
    name = "_canto_preflight_" + filename
    previous = sys.modules.get(name)
    try:
        spec = importlib.util.spec_from_file_location(name, _WORKER_FILES / (filename + ".py"))
        if spec is None or spec.loader is None:
            raise ModelPreflightError("model_preflight_policy_unavailable")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module  # Needed by standard-library dataclasses.
        # Execute the loader's source without creating __pycache__ files.
        source = spec.loader.get_source(name)
        if source is None:
            raise ModelPreflightError("model_preflight_policy_unavailable")
        exec(compile(source, str(spec.origin), "exec"), module.__dict__)
        return module
    except Exception:
        raise ModelPreflightError("model_preflight_policy_unavailable") from None
    finally:
        if previous is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = previous


def _profile():
    profile = _load_worker_file("config").MODEL_PROFILE
    if not isinstance(profile, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", profile):
        raise ModelPreflightError("model_preflight_policy_unavailable")
    return profile


def _bindings(config):
    model = Path(config["translation_model"])
    runtime = Path(config["llama_server"])
    return {
        "asr": {"root": config["asr_model_dir"], "required": list(ASR_REQUIRED_FILES)},
        "mt": {"root": str(model.parent), "required": [model.name]},
        "runtime": {"root": str(runtime.parent), "required": [runtime.name]},
    }


def _sanitize_policy(result, config, profile):
    # Never pass arbitrary verifier messages, paths, asset names or extra
    # metadata back to the supervisor / CLI. Pin and purpose/profile identity
    # must match the invocation rather than trusting a merely truthy result.
    if (not isinstance(result, dict) or result.get("verified") is not True or
            result.get("manifest_sha256") != config["model_manifest_sha256"] or
            result.get("approval_sha256") != config["model_approval_sha256"] or
            result.get("purpose") != config["purpose"] or result.get("profile") != profile):
        raise ModelPreflightError("model_preflight_invalid_policy_result")
    count = result.get("asset_count")
    total = result.get("total_bytes")
    roles = result.get("roles")
    if (type(count) is not int or count < len(ASR_REQUIRED_FILES) + 2 or
            type(total) is not int or total < 0 or
            not isinstance(roles, list) or len(roles) != 3 or
            any(not isinstance(role, str) for role in roles) or
            set(roles) != {"asr", "mt", "runtime"}):
        raise ModelPreflightError("model_preflight_invalid_policy_result")
    sanitized = {
        "verified": True,
        "manifest_sha256": config["model_manifest_sha256"],
        "approval_sha256": config["model_approval_sha256"],
        "purpose": config["purpose"], "profile": profile,
        "asset_count": count, "total_bytes": total, "roles": sorted(roles),
    }
    expiry = result.get("approval_expires_at")
    if type(expiry) not in {int, float} or not math.isfinite(expiry) or expiry <= time.time():
        raise ModelPreflightError("model_preflight_invalid_policy_result")
    sanitized["approval_expires_at"] = expiry
    return sanitized


def preflight_local_models(config, *, verify=None):
    """Validate explicit local paths, verify all 3 role bindings, return launch data.

    This API is an explicit verification request. It never changes os.environ,
    writes files, generates an approval, starts a process, or loads a model.
    verify is a testable callable with model_policy.verify_model_policy's exact
    signature. None lazily imports only that standalone policy file.
    """
    try:
        validated = _validate_config(config)
        profile = _profile()
        bindings = _bindings(validated)
        if verify is None:
            verify = _load_worker_file("model_policy").verify_model_policy
        if not callable(verify):
            raise ModelPreflightError("model_preflight_policy_unavailable")
        try:
            result = verify(
                validated["model_manifest"], validated["model_manifest_sha256"],
                validated["model_approval"], validated["model_approval_sha256"],
                purpose=validated["purpose"], profile=profile, bindings=bindings,
            )
        except Exception:
            raise ModelPreflightError("model_preflight_policy_failed") from None
        policy = _sanitize_policy(result, validated, profile)
        return {
            "policy": policy,
            "worker_env": {
                "CANTO_MODEL_MANIFEST": validated["model_manifest"],
                "CANTO_MODEL_MANIFEST_SHA256": validated["model_manifest_sha256"],
                "CANTO_MODEL_APPROVAL": validated["model_approval"],
                "CANTO_MODEL_APPROVAL_SHA256": validated["model_approval_sha256"],
                "CANTO_MODEL_PURPOSE": validated["purpose"],
                "CANTO_MT_MODEL_PATH": validated["translation_model"],
                "CANTO_MT_RUNTIME_PATH": validated["llama_server"],
            },
            "paths": {name: validated[name] for name in (
                "asr_model_dir", "translation_model", "llama_server")},
        }
    except ModelPreflightError:
        raise
    except Exception:
        raise ModelPreflightError("model_preflight_invalid_config") from None


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ModelPreflightError("model_preflight_invalid_json")
        result[key] = value
    return result


def _reject_constant(_value):
    raise ModelPreflightError("model_preflight_invalid_json")


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ModelPreflightError("model_preflight_invalid_json")
    return number


def read_model_config(raw):
    """Read only an explicitly supplied <=64KiB strict UTF-8 JSON config.

    This validates JSON/schema/local path metadata but never opens the policy
    documents or assets. The supervisor must still call preflight_local_models
    before creating runtime files, binding sockets or launching children.
    """
    try:
        path = _local_path(raw)
        _require_kind(path)
        with path.open("rb") as stream:
            data = stream.read(MAX_CONFIG_BYTES + 1)
        if len(data) > MAX_CONFIG_BYTES:
            raise ModelPreflightError("model_preflight_invalid_json")
        # utf-8 is strict (no replacement, BOM, NaN/Infinity or duplicate keys).
        decoded = json.loads(data.decode("utf-8", errors="strict"),
                             object_pairs_hook=_unique_object,
                             parse_constant=_reject_constant, parse_float=_finite_float)
        return _validate_config(decoded)
    except ModelPreflightError:
        raise
    except Exception:
        raise ModelPreflightError("model_preflight_invalid_json") from None


class _Parser(argparse.ArgumentParser):
    def error(self, _message):
        # argparse's default error can echo untrusted arguments, including paths.
        raise ModelPreflightError("model_preflight_invalid_config")


def main(argv=None, *, verify=None):
    """CLI hook. Plan mode never imports/calls model_policy or opens model data."""
    parser = _Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--config", required=True, help="Explicit absolute local JSON config (no default)")
    parser.add_argument("--verify-assets", action="store_true", help="Opt in to pinned policy and asset hashing")
    try:
        args = parser.parse_args(argv)
        config = read_model_config(args.config)
        if args.verify_assets:
            output = preflight_local_models(config, verify=verify)
        else:
            validated = _validate_config(config)
            output = {"mode": "plan", "assets_verified": False, "config": validated,
                      "profile": _profile(), "bindings": _bindings(validated)}
        print(json.dumps(output, ensure_ascii=True, allow_nan=False, sort_keys=True))
        return 0
    except ModelPreflightError as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        return 2
    except Exception:
        print(json.dumps({"error": "model_preflight_invalid_config"}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
