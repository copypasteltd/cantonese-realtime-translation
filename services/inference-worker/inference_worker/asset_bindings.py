"""Declarative asset bindings only. No model imports, network or process execution."""
from pathlib import Path
from urllib.parse import urlsplit

ASR_REQUIRED_FILES = (
    "encoder_adaptor.int8.onnx", "llm.int8.onnx", "embedding.int8.onnx",
    "Qwen3-0.6B/tokenizer.json", "Qwen3-0.6B/tokenizer_config.json",
    "Qwen3-0.6B/vocab.json", "Qwen3-0.6B/merges.txt",
)


ONLINE_REQUIRED_FILES = ("encoder.onnx", "decoder.onnx", "joiner.onnx", "tokens.txt")


def configuration_bindings(settings):
    from .config import ASR_PROVIDER, ONLINE_PROVIDER, MT_PROVIDER
    from .model_policy import ModelPolicyError

    bindings = {}
    if settings.asr_provider in {ASR_PROVIDER, ONLINE_PROVIDER}:
        model_dir = Path(settings.model_dir)
        if not settings.model_dir or not model_dir.is_absolute():
            raise ModelPolicyError("model_asset_unsafe")
        required = ONLINE_REQUIRED_FILES if settings.asr_provider == ONLINE_PROVIDER else ASR_REQUIRED_FILES
        bindings["asr"] = {"root": str(model_dir), "required": list(required)}
    if settings.mt_provider == MT_PROVIDER:
        # Hashing local files cannot attest what an arbitrary external endpoint serves.
        # Remote-provider attestation is deliberately not implemented by this local gate.
        try:
            endpoint = urlsplit(settings.mt_base_url)
            valid_origin = (endpoint.scheme in {"http", "https"} and endpoint.hostname in
                            {"127.0.0.1", "localhost", "::1"} and not endpoint.username and
                            not endpoint.password and not endpoint.query and not endpoint.fragment)
        except (ValueError, TypeError):
            valid_origin = False
        if not valid_origin:
            raise ModelPolicyError("model_policy_invalid")
        for role, raw in (("mt", settings.mt_model_path), ("runtime", settings.mt_runtime_path)):
            path = Path(raw)
            if not raw or not path.is_absolute() or path.name in {"", ".", ".."}:
                raise ModelPolicyError("model_asset_unsafe")
            bindings[role] = {"root": str(path.parent), "required": [path.name]}
    return bindings


def verify_configuration(settings):
    from .config import model_profile
    from .model_policy import verify_model_policy
    return verify_model_policy(
        settings.model_manifest, settings.model_manifest_sha256,
        settings.model_approval, settings.model_approval_sha256,
        purpose=settings.model_purpose, profile=model_profile(settings),
        bindings=configuration_bindings(settings), timeout_seconds=settings.policy_timeout_seconds,
    )
