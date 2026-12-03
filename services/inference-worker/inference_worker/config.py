"""Environment-only configuration. Reading configuration never loads a model."""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from typing import Mapping

ASR_PROVIDER = "sherpa-onnx-funasr-nano"
ONLINE_PROVIDER = "sherpa-onnx-online-transducer"
ONLINE_MODEL_PROFILE = "canto-online-transducer-cpu4-hymt2-stream-terms-v1"
MT_PROVIDER = "openai-compatible"
MODEL_PROFILE = "canto-funasr-nano-int8-cpu4-hymt2-phrase-terms-v2"
SAMPLE_RATE = 16000
MAX_AUDIO_SECONDS = 15
MAX_AUDIO_BYTES = SAMPLE_RATE * 2 * MAX_AUDIO_SECONDS
MAX_TEXT_CHARS = 2000
MAX_JSON_BYTES = 32768  # 2000 source + 4000 terminology characters with UTF-8 metadata


def _budget(env: Mapping[str, str], name: str, default: float, maximum: float) -> float:
    try:
        value = float(env.get(name, str(default)))
    except (ValueError, TypeError):
        raise ValueError("invalid_timeout_configuration") from None
    if not math.isfinite(value) or not 0.01 <= value <= maximum:
        raise ValueError("invalid_timeout_configuration")
    return value


def model_profile(settings) -> str:
    return ONLINE_MODEL_PROFILE if settings.asr_provider == ONLINE_PROVIDER else MODEL_PROFILE


@dataclass(frozen=True)
class Settings:
    asr_provider: str = "disabled"
    mt_provider: str = "disabled"
    model_dir: str = field(default="", repr=False)
    mt_base_url: str = field(default="", repr=False)
    mt_key: str = field(default="", repr=False)
    inference_key: str = field(default="", repr=False)
    asr_timeout_seconds: float = 60.0
    mt_timeout_seconds: float = 30.0
    load_timeout_seconds: float = 120.0
    body_timeout_seconds: float = 5.0
    config_error: bool = False
    model_manifest: str = field(default="", repr=False)
    model_manifest_sha256: str = field(default="", repr=False)
    model_approval: str = field(default="", repr=False)
    model_approval_sha256: str = field(default="", repr=False)
    model_purpose: str = "local-evaluation"
    mt_model_path: str = field(default="", repr=False)
    mt_runtime_path: str = field(default="", repr=False)
    policy_timeout_seconds: float = 120.0

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env
        args = dict(
            asr_provider=env.get("CANTO_ASR_PROVIDER", "disabled"),
            mt_provider=env.get("CANTO_MT_PROVIDER", "disabled"),
            model_dir=env.get("CANTO_ASR_MODEL_DIR", ""),
            mt_base_url=env.get("CANTO_MT_BASE_URL", ""),
            mt_key=env.get("CANTO_MT_KEY", ""),
            inference_key=env.get("CANTO_INFERENCE_KEY", ""),
            model_manifest=env.get("CANTO_MODEL_MANIFEST", ""),
            model_manifest_sha256=env.get("CANTO_MODEL_MANIFEST_SHA256", ""),
            model_approval=env.get("CANTO_MODEL_APPROVAL", ""),
            model_approval_sha256=env.get("CANTO_MODEL_APPROVAL_SHA256", ""),
            model_purpose=env.get("CANTO_MODEL_PURPOSE", "local-evaluation"),
            mt_model_path=env.get("CANTO_MT_MODEL_PATH", ""),
            mt_runtime_path=env.get("CANTO_MT_RUNTIME_PATH", ""),
        )
        try:
            return cls(**args,
                asr_timeout_seconds=_budget(env, "CANTO_ASR_TIMEOUT_SECONDS", 60, 300),
                mt_timeout_seconds=_budget(env, "CANTO_MT_TIMEOUT_SECONDS", 30, 120),
                load_timeout_seconds=_budget(env, "CANTO_LOAD_TIMEOUT_SECONDS", 120, 600),
                body_timeout_seconds=_budget(env, "CANTO_BODY_TIMEOUT_SECONDS", 5, 30),
                policy_timeout_seconds=_budget(env, "CANTO_POLICY_TIMEOUT_SECONDS", 120, 600))
        except ValueError:
            return cls(**args, config_error=True)
