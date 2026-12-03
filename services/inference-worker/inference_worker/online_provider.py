"""Opt-in local streaming transducer adapter; importing it never loads native code.

The caller must approve the exact ONLINE_MODEL_PROFILE and local model assets before
calling load(). No download, hotword injection, or offline/Nano fallback is offered.
Deadlines are cooperative between native calls; they cannot interrupt an in-flight
native decode. The owning manager must serialize feed/finish/close for each session.
"""
from __future__ import annotations

import math
import time
import unicodedata
import uuid
from pathlib import Path

from .config import MAX_TEXT_CHARS, ONLINE_MODEL_PROFILE, ONLINE_PROVIDER, SAMPLE_RATE
from .providers import ProviderError

MAX_FRAME_SAMPLES = 3200
MAX_DECODE_STEPS = 128
FINISH_TAIL_SAMPLES = SAMPLE_RATE // 2


class _DecodeBudgetExceeded(Exception):
    pass


def _decode_budget(value) -> float:
    try:
        budget = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ProviderError("online_configuration_invalid") from None
    if isinstance(value, bool) or not math.isfinite(budget) or budget <= 0:
        raise ProviderError("online_configuration_invalid")
    return min(2.0, budget)


class SherpaOnlineASR:
    """A shared recognizer which creates independent native OnlineStream sessions."""

    provider_name = ONLINE_PROVIDER
    model_profile_version = ONLINE_MODEL_PROFILE

    def __init__(self, recognizer, converter, numpy, *, timeout_seconds=2.0):
        self.recognizer = recognizer
        self.converter = converter
        self.numpy = numpy
        self.timeout_seconds = _decode_budget(timeout_seconds)

    @classmethod
    def load(cls, settings):
        """Load only explicitly configured, already-present, caller-approved assets."""
        try:
            root = Path(settings.model_dir)
            configured = (settings.asr_provider == ONLINE_PROVIDER
                          and bool(settings.model_dir) and root.is_absolute())
        except (TypeError, ValueError, OSError):
            raise ProviderError("online_configuration_invalid") from None
        if not configured:
            raise ProviderError("online_configuration_invalid")
        budget = _decode_budget(settings.asr_timeout_seconds)
        assets = {name: root / filename for name, filename in (
            ("encoder", "encoder.onnx"), ("decoder", "decoder.onnx"),
            ("joiner", "joiner.onnx"), ("tokens", "tokens.txt"))}
        try:
            present = all(path.is_file() for path in assets.values())
        except OSError:
            present = False
        if not present:
            raise ProviderError("online_model_files_missing")

        # These are the only optional/native imports. Nothing above reads weights.
        try:
            import numpy
            import sherpa_onnx
            from opencc import OpenCC

            recognizer = sherpa_onnx.OnlineRecognizer.from_transducer(
                **{name: str(path) for name, path in assets.items()},
                num_threads=4, provider="cpu", sample_rate=SAMPLE_RATE, feature_dim=80,
                decoding_method="greedy_search", enable_endpoint_detection=True,
                rule1_min_trailing_silence=2.4, rule2_min_trailing_silence=1.2,
                rule3_min_utterance_length=12.0)
            return cls(recognizer, OpenCC("t2s"), numpy, timeout_seconds=budget)
        except Exception:
            raise ProviderError("online_load_failed") from None

    def create_stream(self) -> SherpaOnlineSession:
        try:
            stream = self.recognizer.create_stream()
            if stream is None:
                raise ValueError("missing native stream")
            return SherpaOnlineSession(self, stream)
        except Exception:
            raise ProviderError("online_stream_creation_failed") from None


class SherpaOnlineSession:
    """One bounded PCM16LE/mono/16 kHz stream with a sample-based timeline.

    pts_samples is zero-based and must exactly match previously accepted samples.
    No PCM queue or audio copy is retained by this Python session. Only actual
    nonempty recognizer results become events; stability is never inferred.
    """

    def __init__(self, provider: SherpaOnlineASR, stream):
        self._recognizer = provider.recognizer
        self._converter = provider.converter
        self._numpy = provider.numpy
        self._timeout_seconds = provider.timeout_seconds
        self._stream = stream
        self._closed = False
        self._accepted_samples = 0
        self._segment_start_samples = 0
        self.session_id = uuid.uuid4().hex
        self._segment_number = 0
        self._segment_id = self._new_segment_id()
        self._revision = 0
        self._last_text = ""

    @property
    def accepted_samples(self) -> int:
        """Real accepted PCM only; finish padding is never charged or timestamped."""
        return self._accepted_samples

    def _new_segment_id(self) -> str:
        return f"{self.session_id}-{self._segment_number}"

    def _ensure_open(self):
        if self._closed:
            raise ProviderError("online_stream_closed")

    @staticmethod
    def _check_deadline(deadline):
        if time.monotonic() >= deadline:
            raise _DecodeBudgetExceeded

    def _drain(self, deadline):
        steps = 0
        while True:
            self._check_deadline(deadline)
            ready = self._recognizer.is_ready(self._stream)
            self._check_deadline(deadline)
            if not ready:
                return
            if steps >= MAX_DECODE_STEPS:
                raise _DecodeBudgetExceeded
            self._recognizer.decode_stream(self._stream)
            steps += 1
            self._check_deadline(deadline)

    def _text(self, deadline) -> str:
        # Installed OnlineRecognizer.get_result returns str, NOT a .text object.
        result = self._recognizer.get_result(self._stream)
        self._check_deadline(deadline)
        if not isinstance(result, str):
            raise ValueError("invalid native result")
        text = self._converter.convert(result)
        self._check_deadline(deadline)
        if not isinstance(text, str):
            raise ValueError("invalid normalized result")
        # Flatten whitespace/newlines, reject hidden controls and surrogate text.
        # Do not strip model words, rewrite prefixes, or invent stable spans.
        if any(unicodedata.category(char) in {"Cc", "Cf", "Cs"}
               and not char.isspace() for char in text):
            raise ValueError("invalid normalized result")
        text = " ".join(text.split())
        if len(text) > MAX_TEXT_CHARS:
            raise ValueError("normalized result too long")
        return text

    def _event(self, text: str, *, final: bool) -> dict:
        self._revision += 1
        return {
            "type": "asr.final" if final else "asr.partial",
            "segment_id": self._segment_id,
            "revision": self._revision,
            "source_revision": self._revision,
            "start_ms": self._segment_start_samples * 1000 // SAMPLE_RATE,
            "end_ms": self._accepted_samples * 1000 // SAMPLE_RATE,
            "source_text": text,
            "is_final": final,
            "model_profile_version": ONLINE_MODEL_PROFILE,
        }

    def _reset_segment(self, deadline):
        reset = self._recognizer.reset(self._stream)
        self._check_deadline(deadline)
        if reset is False:
            raise ValueError("native reset failed")
        self._segment_start_samples = self._accepted_samples
        self._segment_number += 1
        self._segment_id = self._new_segment_id()
        self._revision = 0
        self._last_text = ""

    def feed(self, pcm: bytes, pts_samples: int) -> list[dict]:
        self._ensure_open()
        # Validate before touching numpy or the native provider. No sample gaps,
        # repeats, overlap, or oversized frames. Container parsing belongs upstream.
        if (not isinstance(pcm, bytes) or len(pcm) % 2
                or not 1 <= len(pcm) // 2 <= MAX_FRAME_SAMPLES):
            raise ProviderError("online_invalid_pcm")
        if (type(pts_samples) is not int or pts_samples != self._accepted_samples):
            raise ProviderError("online_invalid_pts")
        deadline = time.monotonic() + self._timeout_seconds
        try:
            self._check_deadline(deadline)
            samples = self._numpy.frombuffer(pcm, dtype="<i2").astype(self._numpy.float32)
            samples /= 32768.0
            samples = self._numpy.ascontiguousarray(samples, dtype=self._numpy.float32)
            self._stream.accept_waveform(SAMPLE_RATE, samples)
            self._accepted_samples += len(pcm) // 2
            self._check_deadline(deadline)
            self._drain(deadline)
            text = self._text(deadline)
            endpoint = self._recognizer.is_endpoint(self._stream)
            self._check_deadline(deadline)
            events = []
            if text and text != self._last_text:
                events.append(self._event(text, final=False))
                self._last_text = text
            if endpoint:
                if text:
                    events.append(self._event(text, final=True))
                self._reset_segment(deadline)
            return events
        except _DecodeBudgetExceeded:
            self.close()
            raise ProviderError("online_decode_budget_exceeded") from None
        except Exception:
            self.close()
            raise ProviderError("online_decode_failed") from None

    def finish(self) -> list[dict]:
        """Mark input finished, drain bounded decoding, and close this session.

        A nonempty unfinished segment receives one 500 ms zero tail *before*
        input_finished(), as required by OnlineStream's input lifecycle. It is
        decoder-only feature lookahead, not client audio: accepted_samples and
        all event timestamps exclude it. No tail is needed after an endpoint
        reset or on a session which never accepted PCM.
        """
        self._ensure_open()
        deadline = time.monotonic() + self._timeout_seconds
        try:
            pending_audio = self._accepted_samples > self._segment_start_samples
            self._check_deadline(deadline)
            if pending_audio:
                tail = self._numpy.zeros(FINISH_TAIL_SAMPLES, dtype=self._numpy.float32)
                self._stream.accept_waveform(SAMPLE_RATE, tail)
                self._check_deadline(deadline)
            self._stream.input_finished()
            self._check_deadline(deadline)
            self._drain(deadline)
            text = self._text(deadline) if pending_audio else ""
            events = [self._event(text, final=True)] if text else []
        except _DecodeBudgetExceeded:
            raise ProviderError("online_decode_budget_exceeded") from None
        except Exception:
            raise ProviderError("online_decode_failed") from None
        finally:
            self.close()
        return events

    def close(self) -> None:
        """Idempotently release the native stream and text; it cannot be reused."""
        self._stream = None
        self._last_text = ""
        self._closed = True
