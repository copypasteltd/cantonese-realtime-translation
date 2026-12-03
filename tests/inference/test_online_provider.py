"""Fake-only adapter tests. Never import sherpa native code or read real weights."""
from __future__ import annotations

import builtins
import importlib
import struct
import sys
import tempfile
import traceback
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "inference-worker"))
from inference_worker import online_provider
from inference_worker.config import ONLINE_MODEL_PROFILE, ONLINE_PROVIDER, Settings
from inference_worker.providers import ProviderError


class FakeConverter:
    def __init__(self):
        self.inputs = []

    def convert(self, text):
        self.inputs.append(text)
        return text.replace("廣東", "广东").replace("話", "话")


class FakeStream:
    def __init__(self, recognizer):
        self.recognizer = recognizer
        self.waveforms = []
        self.finished = False

    def accept_waveform(self, rate, samples):
        self.recognizer.call("accept")
        if self.finished:
            raise AssertionError("input already finished")
        self.waveforms.append((rate, samples.copy()))
        self.recognizer.backlog += self.recognizer.steps_per_frame

    def input_finished(self):
        self.recognizer.call("input_finished")
        self.finished = True
        if self.recognizer.finish_result is not None:
            self.recognizer.text = self.recognizer.finish_result


class FakeRecognizer:
    def __init__(self):
        self.calls = []
        self.streams = []
        self.failures = {}
        self.text = ""
        self.endpoint = False
        self.backlog = 0
        self.steps_per_frame = 1
        self.forever_ready = False
        self.decode_calls = 0
        self.reset_calls = 0
        self.finish_result = None

    def call(self, operation):
        self.calls.append(operation)
        if operation in self.failures:
            raise self.failures[operation]

    def create_stream(self):
        self.call("create_stream")
        stream = FakeStream(self)
        self.streams.append(stream)
        return stream

    def is_ready(self, stream):
        self.call("is_ready")
        return self.forever_ready or self.backlog > 0

    def decode_stream(self, stream):
        self.call("decode_stream")
        self.decode_calls += 1
        self.backlog = max(0, self.backlog - 1)

    def get_result(self, stream):
        self.call("get_result")
        return self.text  # The installed OnlineRecognizer API returns STRING.

    def is_endpoint(self, stream):
        self.call("is_endpoint")
        return self.endpoint

    def reset(self, stream):
        self.call("reset")
        self.reset_calls += 1
        self.text = ""
        self.endpoint = False
        self.backlog = 0
        return True


class OnlineProviderTests(unittest.TestCase):
    def make_session(self, *, timeout=2.0):
        recognizer = FakeRecognizer()
        converter = FakeConverter()
        provider = online_provider.SherpaOnlineASR(
            recognizer, converter, numpy, timeout_seconds=timeout)
        session = provider.create_stream()
        self.addCleanup(session.close)
        return recognizer, session, converter

    def assert_fixed_error(self, code, operation):
        with self.assertRaises(ProviderError) as caught:
            operation()
        self.assertEqual(str(caught.exception), code)
        self.assertIsNone(caught.exception.__cause__)
        rendered = "".join(traceback.format_exception(caught.exception))
        self.assertNotIn("PRIVATE_CAPTION", rendered)
        self.assertNotIn("PRIVATE_MODEL_PATH", rendered)

    def test_import_is_lazy_without_native_or_optional_imports(self):
        original = builtins.__import__

        def guarded(name, *args, **kwargs):
            if name.split(".")[0] in {"numpy", "sherpa_onnx", "opencc"}:
                raise AssertionError("optional/native import outside explicit load")
            return original(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=guarded):
            importlib.reload(online_provider)

    def fake_loader(self, root):
        recognizer = FakeRecognizer()
        converter = FakeConverter()
        options = {}
        conversions = []

        def factory(**kwargs):
            options.update(kwargs)
            return recognizer

        def opencc(mode):
            conversions.append(mode)
            return converter

        modules = {
            "sherpa_onnx": types.SimpleNamespace(
                OnlineRecognizer=types.SimpleNamespace(from_transducer=factory)),
            "opencc": types.SimpleNamespace(OpenCC=opencc),
        }
        settings = Settings(asr_provider=ONLINE_PROVIDER, model_dir=str(root),
                            asr_timeout_seconds=60)
        return settings, modules, recognizer, converter, options, conversions

    def test_load_exact_transducer_kwargs_and_t2s_with_fake_imports(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[2]) as temporary:
            root = Path(temporary)
            for name in ("encoder.onnx", "decoder.onnx", "joiner.onnx", "tokens.txt"):
                (root / name).touch()  # Empty fixture names only; never real weights.
            settings, modules, recognizer, converter, options, conversions = self.fake_loader(root)
            with patch.dict(sys.modules, modules):
                provider = online_provider.SherpaOnlineASR.load(settings)
            self.assertIs(provider.recognizer, recognizer)
            self.assertIs(provider.converter, converter)
            self.assertIs(provider.numpy, numpy)
            self.assertEqual(provider.timeout_seconds, 2.0)
            self.assertEqual(conversions, ["t2s"])
            self.assertEqual(options, {
                "encoder": str(root / "encoder.onnx"),
                "decoder": str(root / "decoder.onnx"),
                "joiner": str(root / "joiner.onnx"),
                "tokens": str(root / "tokens.txt"),
                "num_threads": 4, "provider": "cpu", "sample_rate": 16000,
                "feature_dim": 80, "decoding_method": "greedy_search",
                "enable_endpoint_detection": True,
                "rule1_min_trailing_silence": 2.4,
                "rule2_min_trailing_silence": 1.2,
                "rule3_min_utterance_length": 12.0,
            })
            session = provider.create_stream()
            self.assertIs(session._stream, recognizer.streams[0])
            self.assertEqual(recognizer.calls, ["create_stream"])
            session.close()

    def test_load_validates_root_assets_before_any_optional_import(self):
        original = builtins.__import__

        def guarded(name, *args, **kwargs):
            if name.split(".")[0] in {"numpy", "sherpa_onnx", "opencc"}:
                raise AssertionError("should validate before optional imports")
            return original(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=guarded):
            for root in ("", "relative"):
                self.assert_fixed_error("online_configuration_invalid", lambda: online_provider.SherpaOnlineASR.load(
                    Settings(asr_provider=ONLINE_PROVIDER, model_dir=root)))
            with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[2]) as root:
                self.assert_fixed_error("online_model_files_missing", lambda: online_provider.SherpaOnlineASR.load(
                    Settings(asr_provider=ONLINE_PROVIDER, model_dir=root)))
                self.assert_fixed_error("online_configuration_invalid", lambda: online_provider.SherpaOnlineASR.load(
                    Settings(asr_provider="disabled", model_dir=root)))

    def test_load_native_failure_is_redacted_and_has_no_fallback(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[2]) as root:
            settings, modules, recognizer, _, _, _ = self.fake_loader(root)
            modules["sherpa_onnx"].OnlineRecognizer.from_transducer = lambda **_: (_ for _ in ()).throw(
                RuntimeError("PRIVATE_MODEL_PATH PRIVATE_CAPTION"))
            with patch.dict(sys.modules, modules), patch.object(Path, "is_file", return_value=True):
                self.assert_fixed_error("online_load_failed", lambda: online_provider.SherpaOnlineASR.load(settings))
            self.assertEqual(recognizer.calls, [])

    def test_pcm_is_real_contiguous_float32_little_endian_normalized(self):
        recognizer, session, _ = self.make_session()
        self.assertEqual(session.feed(struct.pack("<hhhh", -32768, -16384, 0, 32767), 0), [])
        rate, samples = recognizer.streams[0].waveforms[0]
        self.assertEqual(rate, 16000)
        self.assertEqual(samples.dtype, numpy.float32)
        self.assertTrue(samples.flags.c_contiguous)
        numpy.testing.assert_array_equal(samples, [-1, -0.5, 0, 32767 / 32768])
        self.assertEqual(session.accepted_samples, 4)
        self.assertNotIn("pcm", vars(session))
        self.assertNotIn("samples", vars(session))

    def test_changed_actual_partial_endpoint_final_revision_and_next_segment(self):
        recognizer, session, converter = self.make_session()
        frame = bytes(3200 * 2)
        recognizer.text = "  廣東\r\n話 \t "
        first, = session.feed(frame, 0)
        self.assertEqual(first["source_text"], "广东 话")
        self.assertEqual(converter.inputs, [recognizer.text])
        self.assertEqual(set(first), {"type", "segment_id", "revision", "source_revision",
                                    "start_ms", "end_ms", "source_text", "is_final",
                                    "model_profile_version"})
        self.assertEqual((first["start_ms"], first["end_ms"]), (0, 200))
        self.assertEqual(first["type"], "asr.partial")
        self.assertFalse(first["is_final"])
        self.assertEqual(first["model_profile_version"], ONLINE_MODEL_PROFILE)
        self.assertEqual(session.feed(frame, 3200), [])  # unchanged, no fake update
        recognizer.text = "廣東話新"
        second, = session.feed(frame, 6400)
        self.assertEqual(second["segment_id"], first["segment_id"])
        recognizer.endpoint = True
        final, = session.feed(frame, 9600)
        self.assertEqual(final["type"], "asr.final")
        self.assertTrue(final["is_final"])
        self.assertEqual(final["source_text"], second["source_text"])
        self.assertEqual(final["segment_id"], first["segment_id"])
        self.assertEqual([event["revision"] for event in (first, second, final)], [1, 2, 3])
        self.assertEqual([event["source_revision"] for event in (first, second, final)], [1, 2, 3])
        self.assertEqual((final["start_ms"], final["end_ms"]), (0, 800))
        self.assertEqual(recognizer.reset_calls, 1)
        recognizer.text = "下一句"
        next_event, = session.feed(frame, 12800)
        self.assertNotEqual(next_event["segment_id"], first["segment_id"])
        self.assertEqual(next_event["revision"], 1)
        self.assertEqual((next_event["start_ms"], next_event["end_ms"]), (800, 1000))
        self.assertRegex(next_event["segment_id"], r"^[a-f0-9]{32}-[0-9]+$")

    def test_new_actual_endpoint_result_can_partial_then_final_same_call(self):
        recognizer, session, _ = self.make_session()
        recognizer.text, recognizer.endpoint = "真實結果", True
        partial, final = session.feed(bytes(320), 0)
        self.assertEqual([partial["type"], final["type"]], ["asr.partial", "asr.final"])
        self.assertEqual([partial["revision"], final["revision"]], [1, 2])
        self.assertEqual(partial["segment_id"], final["segment_id"])

    def test_empty_actual_result_never_reuses_previous_partial_or_invents_final(self):
        recognizer, session, _ = self.make_session()
        recognizer.text = "previous actual"
        session.feed(bytes(320), 0)
        recognizer.text, recognizer.endpoint = " \r\n\t", True
        self.assertEqual(session.feed(bytes(320), 160), [])
        self.assertEqual(recognizer.reset_calls, 1)
        self.assertEqual(session._last_text, "")
        self.assertEqual(session.finish(), [])
        self.assertEqual(len(recognizer.streams[0].waveforms), 2)

    def test_finish_real_final_revision_excludes_padding_from_time_and_billing(self):
        recognizer, session, _ = self.make_session()
        recognizer.text = "actual"
        partial, = session.feed(bytes(6400), 0)
        stream = recognizer.streams[0]
        final, = session.finish()
        self.assertTrue(stream.finished)
        self.assertEqual(recognizer.calls.count("input_finished"), 1)
        self.assertLess(max(i for i, call in enumerate(recognizer.calls) if call == "accept"),
                        recognizer.calls.index("input_finished"))
        self.assertEqual(final["revision"], partial["revision"] + 1)
        self.assertEqual(final["segment_id"], partial["segment_id"])
        self.assertEqual(final["end_ms"], 200)
        self.assertEqual(session.accepted_samples, 3200)
        rate, tail = stream.waveforms[-1]
        self.assertEqual((rate, len(tail)), (16000, 8000))
        self.assertEqual(tail.dtype, numpy.float32)
        self.assertTrue(numpy.all(tail == 0))
        self.assertTrue(session._closed)
        self.assertIsNone(session._stream)
        self.assertEqual(session._last_text, "")

    def test_finish_uses_new_actual_text_without_synthetic_partial(self):
        recognizer, session, _ = self.make_session()
        self.assertEqual(session.feed(bytes(640), 0), [])
        recognizer.finish_result = "actual final only"
        final, = session.finish()
        self.assertEqual(final["type"], "asr.final")
        self.assertEqual(final["revision"], 1)
        self.assertEqual(final["end_ms"], 20)
        self.assertEqual(final["source_text"], recognizer.finish_result)

    def test_never_fabricates_partial_or_final_for_empty_results(self):
        recognizer, session, _ = self.make_session()
        for pts in (0, 3200, 6400):
            self.assertEqual(session.feed(bytes(6400), pts), [])
        self.assertEqual(session.finish(), [])
        self.assertEqual(session.accepted_samples, 9600)
        self.assertEqual(recognizer.reset_calls, 0)

    def test_empty_finish_does_not_pad_or_caption_even_if_native_has_text(self):
        recognizer, session, _ = self.make_session()
        recognizer.text = "must not invent zero-audio caption"
        self.assertEqual(session.finish(), [])
        self.assertEqual(recognizer.streams[0].waveforms, [])
        self.assertTrue(recognizer.streams[0].finished)

    def test_pcm_validation_precedes_native_calls_without_consuming_state(self):
        recognizer, session, _ = self.make_session()
        recognizer.calls.clear()
        for value in (b"", b"x", bytes(6402), bytearray(2), "xx", None):
            self.assert_fixed_error("online_invalid_pcm", lambda: session.feed(value, 0))
            self.assertEqual(session.accepted_samples, 0)
            self.assertEqual(recognizer.calls, [])
        self.assertEqual(session.feed(bytes(2), 0), [])
        self.assertEqual(session.accepted_samples, 1)

    def test_exact_pts_gap_overlap_repeat_and_wrong_type_rejected_before_provider(self):
        recognizer, session, _ = self.make_session()
        for pts in (1, -1, True, 0.0, None):
            self.assert_fixed_error("online_invalid_pts", lambda: session.feed(bytes(2), pts))
        self.assertEqual(session.feed(bytes(320), 0), [])
        recognizer.calls.clear()
        for pts in (0, 159, 161, 320, False):
            self.assert_fixed_error("online_invalid_pts", lambda: session.feed(bytes(2), pts))
            self.assertEqual(recognizer.calls, [])
        self.assertEqual(session.accepted_samples, 160)
        self.assertEqual(session.feed(bytes(2), 160), [])
        self.assertEqual(session.accepted_samples, 161)

    def test_close_idempotent_drops_native_pointer_text_and_disallows_reuse(self):
        recognizer, session, _ = self.make_session()
        recognizer.text = "actual text"
        session.feed(bytes(2), 0)
        recognizer.calls.clear()
        session.close()
        session.close()
        self.assertIsNone(session._stream)
        self.assertEqual(session._last_text, "")
        self.assert_fixed_error("online_stream_closed", lambda: session.feed(bytes(2), 1))
        self.assert_fixed_error("online_stream_closed", session.finish)
        self.assertEqual(recognizer.calls, [])

    def test_session_identifiers_are_unique_generated_and_separate_native_streams(self):
        recognizer, one, _ = self.make_session()
        provider = online_provider.SherpaOnlineASR(recognizer, FakeConverter(), numpy)
        two = provider.create_stream()
        self.addCleanup(two.close)
        self.assertRegex(one.session_id, r"^[a-f0-9]{32}$")
        self.assertNotEqual(one.session_id, two.session_id)
        self.assertIsNot(one._stream, two._stream)

    def test_provider_failures_are_fixed_redacted_and_discard_stream(self):
        for operation in ("accept", "is_ready", "decode_stream", "get_result", "is_endpoint", "reset"):
            with self.subTest(operation=operation):
                recognizer, session, _ = self.make_session()
                recognizer.endpoint = True
                recognizer.failures[operation] = RuntimeError("PRIVATE_MODEL_PATH PRIVATE_CAPTION")
                self.assert_fixed_error("online_decode_failed", lambda: session.feed(bytes(320), 0))
                self.assertIsNone(session._stream)
                self.assertEqual(session._last_text, "")
                self.assertTrue(session._closed)

    def test_finish_failure_is_redacted_discards_stream_and_returns_no_fake_final(self):
        recognizer, session, _ = self.make_session()
        recognizer.text = "actual"
        session.feed(bytes(320), 0)
        recognizer.failures["input_finished"] = RuntimeError("PRIVATE_MODEL_PATH PRIVATE_CAPTION")
        self.assert_fixed_error("online_decode_failed", session.finish)
        self.assertIsNone(session._stream)
        self.assertEqual(session._last_text, "")

    def test_explicit_false_reset_is_failure_not_a_fabricated_next_segment(self):
        recognizer, session, _ = self.make_session()
        recognizer.text, recognizer.endpoint = "actual", True
        with patch.object(recognizer, "reset", return_value=False):
            self.assert_fixed_error("online_decode_failed", lambda: session.feed(bytes(2), 0))
        self.assertIsNone(session._stream)

    def test_native_create_failure_is_fixed_and_redacted(self):
        recognizer = FakeRecognizer()
        recognizer.failures["create_stream"] = RuntimeError("PRIVATE_MODEL_PATH PRIVATE_CAPTION")
        provider = online_provider.SherpaOnlineASR(recognizer, FakeConverter(), numpy)
        self.assert_fixed_error("online_stream_creation_failed", provider.create_stream)

    def test_get_result_requires_string_not_result_text_object(self):
        recognizer, session, _ = self.make_session()
        recognizer.text = types.SimpleNamespace(text="PRIVATE_CAPTION")
        self.assert_fixed_error("online_decode_failed", lambda: session.feed(bytes(2), 0))

    def test_output_control_chars_and_oversized_text_fail_closed(self):
        for text in ("a\x00b", "a\x1bb", "a\u202eb", "a\ud800b", "x" * 2001):
            with self.subTest(length=len(text)):
                recognizer, session, _ = self.make_session()
                recognizer.text = text
                self.assert_fixed_error("online_decode_failed", lambda: session.feed(bytes(2), 0))
                self.assertTrue(session._closed)

    def test_decode_step_limit_is_128_per_feed_and_drops_stream(self):
        recognizer, session, _ = self.make_session()
        recognizer.forever_ready = True
        recognizer.text = "must not emit on exhaustion"
        with patch.object(online_provider.time, "monotonic", return_value=0):
            self.assert_fixed_error("online_decode_budget_exceeded", lambda: session.feed(bytes(2), 0))
        self.assertEqual(recognizer.decode_calls, 128)
        self.assertNotIn("get_result", recognizer.calls)
        self.assertIsNone(session._stream)

    def test_decode_exact_step_limit_can_complete(self):
        recognizer, session, _ = self.make_session()
        recognizer.steps_per_frame = 128
        recognizer.text = "actual"
        with patch.object(online_provider.time, "monotonic", return_value=0):
            event, = session.feed(bytes(2), 0)
        self.assertEqual(event["source_text"], "actual")
        self.assertEqual(recognizer.decode_calls, 128)

    def test_finish_has_one_shared_decode_bound_and_no_final_on_exhaustion(self):
        recognizer, session, _ = self.make_session()
        session.feed(bytes(2), 0)
        recognizer.forever_ready = True
        recognizer.text = "must not emit"
        calls_before = recognizer.decode_calls
        with patch.object(online_provider.time, "monotonic", return_value=0):
            self.assert_fixed_error("online_decode_budget_exceeded", session.finish)
        self.assertEqual(recognizer.decode_calls - calls_before, 128)
        self.assertTrue(recognizer.streams[0].finished)
        self.assertIsNone(session._stream)

    def test_cooperative_deadline_shorter_budget_has_no_persistent_cost(self):
        recognizer, session, _ = self.make_session(timeout=0.25)
        recognizer.text = "actual"
        with patch.object(online_provider.time, "monotonic", return_value=1000000):
            session.feed(bytes(320), 0)
        with patch.object(online_provider.time, "monotonic", side_effect=[2000000, 2000000, 2000000.3]):
            self.assert_fixed_error("online_decode_budget_exceeded", lambda: session.feed(bytes(320), 160))
        self.assertEqual(recognizer.decode_calls, 1)
        self.assertIsNone(session._stream)

    def test_invalid_budgets_fail_closed_and_normal_budget_is_capped(self):
        for value in (0, -1, float("nan"), float("inf"), True, "bad", None):
            self.assert_fixed_error("online_configuration_invalid", lambda: self.make_session(timeout=value))
        _, session, _ = self.make_session(timeout=60)
        self.assertEqual(session._timeout_seconds, 2.0)


if __name__ == "__main__":
    unittest.main()
