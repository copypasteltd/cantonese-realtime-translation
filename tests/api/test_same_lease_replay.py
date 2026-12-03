"""Pure stdlib metadata fixtures; fake clock only, no services, sockets or SDKs."""

import ast
from dataclasses import dataclass, fields
import gc
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
import weakref


# Avoid services.api.__init__: importing this pure gate must need only stdlib.
_MODULE_PATH = Path(__file__).resolve().parents[2] / "services" / "api" / "same_lease_replay.py"
_SPEC = importlib.util.spec_from_file_location("_same_lease_replay_fixture", _MODULE_PATH)
_GATE = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _GATE
_SPEC.loader.exec_module(_GATE)
ReplayWindow = _GATE.ReplayWindow
ReplayDeferred = _GATE.ReplayDeferred
ReplayError = _GATE.ReplayError
U64_MAX = (1 << 64) - 1


class FakeClock:
    def __init__(self):
        self.now = 10.0
        self.reads = 0

    def __call__(self):
        self.reads += 1
        return self.now


@dataclass
class MetadataFrame:
    epoch: int = 7
    seq: int = 0
    pts: int = 0
    sample_count: int = 160

    @property
    def pcm(self):
        raise AssertionError("gate must never read PCM")


def frame(seq=0, pts=0, sample_count=160, epoch=7):
    return MetadataFrame(epoch, seq, pts, sample_count)


def control(request, through_seq=None, through_pts_end=None):
    return {"type": "audio.replay_begin", "repair_id": request["repair_id"],
            "through_seq": request["observed_seq"] if through_seq is None else str(through_seq),
            "through_pts_end": str(int(request["observed_pts"]) + 160) if through_pts_end is None else str(through_pts_end)}


class ReplayWindowTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.window = ReplayWindow("track-1", 7, 4, clock=self.clock)

    def error(self, code, function, *args, **kwargs):
        with self.assertRaises(ReplayError) as raised:
            function(*args, **kwargs)
        self.assertEqual(code, raised.exception.code)
        self.assertEqual(code, str(raised.exception))

    def deferred(self, value, expected_seq=0, expected_pts=0, credit_ms=2000, window=None):
        with self.assertRaises(ReplayDeferred) as raised:
            (self.window if window is None else window).offer(value, expected_seq, expected_pts, credit_ms)
        return raised.exception.event

    def start(self, through_seq=1, through_pts_end=320):
        request = self.deferred(frame(1, 160))
        self.window.begin(control(request, through_seq, through_pts_end))
        return request

    def commit(self, value, expected_seq=None, expected_pts=None):
        self.window.validate_frame(value, value.seq if expected_seq is None else expected_seq,
                                   value.pts if expected_pts is None else expected_pts)
        return self.window.admitted(value)

    def test_idle_in_order_and_lower_frames_pass_without_episode_or_clock_read(self):
        for value in (frame(), frame(3, 480), frame(1, 160)):
            self.assertIsNone(self.window.offer(value, 3, 480, 2000))
            self.assertIsNone(self.window.validate_frame(value, 3, 480))
            self.assertIsNone(self.window.admitted(value))
        self.assertFalse(self.window.active)
        self.assertFalse(self.window.waiting)
        self.assertEqual(0, self.window.attempts)
        self.assertEqual(0, self.clock.reads)

    def test_future_request_has_exact_metadata_only_schema_and_integer_scope(self):
        request = self.deferred(frame(12, 1920), 10, 1600, 1250)
        self.assertEqual({
            "type": "audio.replay_request", "track_id": "track-1", "epoch": 7,
            "lease_generation": 4, "repair_id": request["repair_id"],
            "expected_seq": "10", "expected_pts": "1600",
            "observed_seq": "12", "observed_pts": "1920", "credit_ms": 1250,
            "max_frames": 100, "max_samples": 32000, "timeout_ms": 2000, "attempt": 1,
        }, request)
        self.assertRegex(request["repair_id"], r"^[A-Za-z0-9_-]{1,128}$")
        for key in ("expected_seq", "expected_pts", "observed_seq", "observed_pts"):
            self.assertIs(type(request[key]), str)
        for key in ("epoch", "lease_generation", "credit_ms", "attempt", "max_frames", "max_samples", "timeout_ms"):
            self.assertIs(type(request[key]), int)
        self.assertTrue(self.window.active)  # end must reject even before begin
        self.assertTrue(self.window.waiting)
        self.assertEqual(1, self.window.attempts)

    def test_waiting_discards_all_bounded_originals_without_request_or_deadline_extension(self):
        self.deferred(frame(12, 1920), 10, 1600)
        for index, value in enumerate((frame(9, 1440), frame(10, 1600), frame(11, 1760), frame(13, 2080))):
            self.clock.now = 10.25 + index * 0.5
            self.assertIsNone(self.deferred(value, 10, 1600))
        self.assertEqual(1, self.window.attempts)
        self.clock.now = 11.999
        self.assertIsNone(self.window.check())
        self.clock.now = 12.0
        self.error("audio_replay_timeout", self.window.check)

    def test_waiting_still_checks_bounds_scope_and_expected_watermark(self):
        self.deferred(frame(1, 160))
        self.error("audio_replay_window", self.window.offer, frame(100, 16000), 0, 0, 2000)
        self.error("audio_replay_window", self.window.offer, frame(2, 31900), 0, 0, 2000)
        self.error("audio_replay_order", self.window.offer, frame(2, 0), 0, 0, 2000)
        self.error("audio_replay_order", self.window.offer, frame(2, 320), 1, 160, 2000)
        self.error("audio_replay_invalid", self.window.offer, frame(2, 320, epoch=8), 0, 0, 2000)
        with self.assertRaises(ReplayDeferred) as raised:
            self.window.validate_frame(frame(), 0, 0)
        self.assertIsNone(raised.exception.event)
        self.assertEqual(1, self.window.attempts)

    def test_exact_two_second_deadline_guards_check_control_offer_and_validation(self):
        for replaying in (False, True):
            for operation in ("check", "begin", "offer", "validate_frame"):
                with self.subTest(replaying=replaying, operation=operation):
                    clock = FakeClock()
                    window = ReplayWindow("track-1", 7, 4, clock=clock)
                    request = self.deferred(frame(1, 160), window=window)
                    if replaying:
                        window.begin(control(request))
                    clock.now = 11.999999
                    self.assertIsNone(window.check())
                    clock.now = 12.0
                    args = {"check": (), "begin": (control(request),),
                            "offer": (frame(), 0, 0, 2000),
                            "validate_frame": (frame(), 0, 0)}[operation]
                    self.error("audio_replay_timeout", getattr(window, operation), *args)
                    clock.now = 13.0
                    self.error("audio_replay_timeout", window.check)
                    self.assertEqual(1, window.attempts)

    def test_begin_does_not_extend_original_deadline(self):
        request = self.deferred(frame(1, 160))
        self.clock.now = 11.75
        self.window.begin(control(request))
        self.assertTrue(self.window.active)
        self.assertFalse(self.window.waiting)
        self.clock.now = 11.99
        self.assertIsNone(self.commit(frame()))
        self.clock.now = 12.0
        self.error("audio_replay_timeout", self.window.validate_frame, frame(1, 160), 1, 160)

    def test_future_sequence_requires_strictly_future_pts(self):
        for pts in (0, 160, 319, 320):
            with self.subTest(pts=pts):
                self.error("audio_replay_order", self.window.offer, frame(3, pts), 2, 320, 2000)
        self.assertEqual(0, self.window.attempts)
        self.assertFalse(self.window.active)

    def test_gap_distance_99_and_target_count_100_are_inclusive_limits(self):
        self.error("audio_replay_window", self.window.offer, frame(100, 16000), 0, 0, 2000)
        self.assertEqual(0, self.window.attempts)
        request = self.deferred(frame(99, 15840))
        self.error("audio_replay_window", self.window.begin, control(request, 100, 16160))
        self.window.begin(control(request, 99, 16000))
        self.assertTrue(self.window.active)
        self.assertFalse(self.window.waiting)

    def test_observed_end_and_begin_target_enforce_32000_sample_window(self):
        self.error("audio_replay_window", self.window.offer, frame(1, 28801, 3200), 0, 0, 2000)
        request = self.deferred(frame(1, 28800, 3200))
        self.error("audio_replay_window", self.window.begin, control(request, 1, 31999))
        self.error("audio_replay_window", self.window.begin, control(request, 1, 32001))
        self.error("audio_replay_window", self.window.begin, control(request, 0, 32000))
        self.window.begin(control(request, 1, 32000))
        self.assertTrue(self.window.active)

    def test_three_completed_episodes_exhaust_connection_lifetime_budget(self):
        identifiers = []
        for attempt in range(1, 4):
            base = (attempt - 1) * 2
            request = self.deferred(frame(base + 1, (base + 1) * 160), base, base * 160)
            self.assertEqual(attempt, request["attempt"])
            identifiers.append(request["repair_id"])
            self.window.begin(control(request))
            self.assertIsNone(self.commit(frame(base, base * 160)))
            complete = self.commit(frame(base + 1, (base + 1) * 160))
            self.assertEqual(str(base + 2), complete["next_seq"])
            self.assertFalse(self.window.active)
            self.assertEqual(attempt, self.window.attempts)
        self.assertEqual(3, len(set(identifiers)))
        self.window.clear()
        self.error("audio_replay_attempts", self.window.offer, frame(7, 1120), 6, 960, 2000)
        self.assertIsNone(self.window.offer(frame(6, 960), 6, 960, 2000))
        self.assertEqual(3, self.window.attempts)

    def test_clear_discards_waiting_and_active_only_never_attempts_or_scope(self):
        first = self.deferred(frame(1, 160))
        self.window.clear()
        self.window.clear()
        self.error("audio_replay_invalid", self.window.begin, control(first))
        self.clock.now = 100.0
        self.assertIsNone(self.window.check())
        self.assertEqual(1, self.window.attempts)
        second = self.deferred(frame(1, 160))
        self.assertNotEqual(first["repair_id"], second["repair_id"])
        self.window.begin(control(second))
        self.window.clear()
        self.assertFalse(self.window.active)
        self.assertFalse(self.window.waiting)
        self.assertEqual(2, self.window.attempts)
        third = self.deferred(frame(1, 160))
        self.assertEqual(("track-1", 7, 4, 3),
                         (third["track_id"], third["epoch"], third["lease_generation"], third["attempt"]))
        self.window.clear()
        self.error("audio_replay_attempts", self.window.offer, frame(1, 160), 0, 0, 2000)
        for name in ("active", "waiting", "attempts"):
            with self.assertRaises(AttributeError):
                setattr(self.window, name, 0)

    def test_active_wrong_sequence_or_pts_is_terminal_not_a_recursive_request(self):
        request = self.deferred(frame(12, 1920), 10, 1600)
        self.window.begin(control(request))
        for value in (frame(9, 1440), frame(11, 1760), frame(13, 2080), frame(10, 1601)):
            with self.subTest(value=value):
                self.error("audio_replay_order", self.window.offer, value, 10, 1600, 2000)
                self.error("audio_replay_order", self.window.validate_frame, value, 10, 1600)
        self.error("audio_replay_order", self.window.validate_frame, frame(10, 1600), 11, 1760)
        self.assertEqual(1, self.window.attempts)
        self.assertTrue(self.window.active)
        self.assertFalse(self.window.waiting)

    def test_target_end_and_observed_metadata_mismatch_fail_before_fake_commit(self):
        self.start(through_seq=2, through_pts_end=480)
        committed = []

        def admit(value):
            self.window.validate_frame(value, value.seq, value.pts)
            committed.append(value.seq)  # stands for caller DB commit
            return self.window.admitted(value)

        self.assertIsNone(admit(frame()))
        self.error("audio_replay_order", admit, frame(1, 160, 159))
        self.assertEqual([0], committed)
        self.assertIsNone(admit(frame(1, 160)))
        for count in (159, 161):
            self.error("audio_replay_order", admit, frame(2, 320, count))
            self.assertEqual([0, 1], committed)
        self.assertEqual("480", admit(frame(2, 320))["accepted_pts_end"])
        self.assertEqual([0, 1, 2], committed)

    def test_postcommit_completion_is_exact_clears_active_and_does_not_resample_clock(self):
        request = self.start()
        with self.assertRaisesRegex(RuntimeError, "replay_frame_not_validated"):
            self.window.admitted(frame())
        value = frame()
        self.window.validate_frame(value, 0, 0)
        value.seq = False  # bool equality with 0 must not bypass metadata checks
        with self.assertRaisesRegex(RuntimeError, "replay_frame_not_validated"):
            self.window.admitted(value)
        self.error("audio_replay_order", self.window.validate_frame, frame(1, 160), 0, 0)
        with self.assertRaisesRegex(RuntimeError, "replay_frame_not_validated"):
            self.window.admitted(frame())
        self.assertIsNone(self.commit(frame()))
        value = frame(1, 160)
        self.clock.now = 11.999
        self.assertIsNone(self.window.offer(value, 1, 160, 0))
        self.window.validate_frame(value, 1, 160)
        reads = self.clock.reads
        self.clock.now = 12.5  # commit completion is not a new wire admission
        complete = self.window.admitted(value)
        self.assertEqual({"type": "audio.replay_complete", "track_id": "track-1",
                          "epoch": 7, "lease_generation": 4, "repair_id": request["repair_id"],
                          "next_seq": "2", "accepted_pts_end": "320"}, complete)
        self.assertEqual(reads, self.clock.reads)
        self.assertFalse(self.window.active)
        self.assertFalse(self.window.waiting)
        self.assertEqual(1, self.window.attempts)
        self.assertIsNone(self.window.check())
        self.assertIsNone(self.window.admitted(value))

    def test_begin_is_exact_schema_safe_id_and_only_once_for_waiting_episode(self):
        self.error("audio_replay_invalid", self.window.begin, control({"repair_id": "stale", "observed_seq": "1", "observed_pts": "160"}))
        request = self.deferred(frame(1, 160))
        good = control(request)
        invalid = [None, [], list(good.items()), {**good, "extra": 1},
                   {key: value for key, value in good.items() if key != "through_seq"},
                   {**good, "type": "audio.replay_complete"}, {**good, "type": True}]
        invalid.extend({**good, "repair_id": value} for value in
                       (None, True, 1, "", "x" * 129, "has space", "id/1", "id\n", "修复", "different-safe-id"))
        for value in invalid:
            with self.subTest(value=value):
                self.error("audio_replay_invalid", self.window.begin, value)
                self.assertTrue(self.window.waiting)
        self.window.begin(good)
        self.error("audio_replay_invalid", self.window.begin, good)
        self.assertEqual(1, self.window.attempts)

    def test_control_u64_strings_reject_noncanonical_ascii_and_all_numeric_coercion(self):
        request = self.deferred(frame(1, 160))
        good = control(request)
        invalid = (None, True, False, 1, 320, 1.0, b"1", "", "01", "00", "+1", "-1",
                   " 1", "1 ", "1\n", "1\x00", "1.0", "1e0", "１", "١",
                   str(U64_MAX + 1), "9" * 10000)
        for key in ("through_seq", "through_pts_end"):
            for value in invalid:
                with self.subTest(key=key, value=repr(value)[:60]):
                    self.error("audio_replay_invalid", self.window.begin, {**good, key: value})
        class StringSubclass(str):
            pass
        self.error("audio_replay_invalid", self.window.begin, {**good, "through_seq": StringSubclass("1")})
        self.window.begin(good)
        self.assertFalse(self.window.waiting)

    def test_scope_frame_headers_and_fixed_errors_reject_bool_coercion(self):
        invalid_scopes = (("", 7, 4), ("x" * 129, 7, 4), ("track\n", 7, 4), ("粤", 7, 4),
                          (True, 7, 4), ("track", True, 4), ("track", "7", 4),
                          ("track", -1, 4), ("track", 1 << 32, 4),
                          ("track", 7, 0), ("track", 7, True), ("track", 7, "4"),
                          ("track", 7, 4.0), ("track", 7, 1 << 53))
        for scope in invalid_scopes:
            self.error("audio_replay_invalid", ReplayWindow, *scope, clock=self.clock)
        self.assertFalse(ReplayWindow("x" * 128, (1 << 32) - 1, (1 << 53) - 1, self.clock).active)
        self.assertFalse(ReplayWindow("track", 0, 1, self.clock).active)
        for key in ("epoch", "seq", "pts", "sample_count"):
            for value in (True, False, "1", 1.0, None, -1):
                candidate = frame()
                setattr(candidate, key, value)
                self.error("audio_replay_invalid", self.window.offer, candidate, 0, 0, 2000)
        for candidate in (object(), SimpleNamespace(epoch=7, seq=0, pts=0), frame(epoch=8),
                          frame(sample_count=0), frame(sample_count=3201)):
            self.error("audio_replay_invalid", self.window.offer, candidate, 0, 0, 2000)
        self.assertEqual("audio_replay_invalid", ReplayError("secret-input-never-echo").code)
        self.assertEqual("audio_replay_invalid", str(ReplayError({"secret": True})))

    def test_expected_credit_and_u64_boundaries_are_exact_and_never_overflow(self):
        for key in ("expected_seq", "expected_pts", "credit_ms"):
            for value in (True, False, "0", 0.0, None, -1):
                arguments = {"expected_seq": 0, "expected_pts": 0, "credit_ms": 2000, key: value}
                self.error("audio_replay_invalid", self.window.offer, frame(1, 160), **arguments)
        self.error("audio_replay_invalid", self.window.offer, frame(1, 160), U64_MAX + 1, 0, 2000)
        self.error("audio_replay_invalid", self.window.offer, frame(1, 160), 0, U64_MAX + 1, 2000)
        self.error("audio_replay_invalid", self.window.offer, frame(1, 160), 0, 0, 2001)
        for value in (frame(U64_MAX, 160), frame(U64_MAX + 1, 160), frame(1, U64_MAX), frame(1, U64_MAX + 1)):
            self.error("audio_replay_invalid", self.window.offer, value, 0, 0, 2000)
        base_seq, base_pts = U64_MAX - 2, U64_MAX - 320
        request = self.deferred(frame(base_seq + 1, base_pts + 160), base_seq, base_pts, 0)
        self.assertEqual(0, request["credit_ms"])
        self.window.begin(control(request, U64_MAX - 1, U64_MAX))
        self.assertIsNone(self.commit(frame(base_seq, base_pts)))
        complete = self.commit(frame(U64_MAX - 1, U64_MAX - 160))
        self.assertEqual((str(U64_MAX), str(U64_MAX)), (complete["next_seq"], complete["accepted_pts_end"]))

    def test_gate_retains_only_scalar_metadata_never_frame_payload_or_pcm_access(self):
        class Payload:
            pass
        payload = Payload()
        value = SimpleNamespace(epoch=7, seq=1, pts=160, sample_count=160, pcm=payload)
        payload_ref = weakref.ref(payload)
        request = self.deferred(value)
        del value, payload
        gc.collect()
        self.assertIsNone(payload_ref())
        self.window.begin(control(request))
        value = frame()  # .pcm raises if accessed
        value_ref = weakref.ref(value)
        self.window.validate_frame(value, 0, 0)
        del value
        gc.collect()
        self.assertIsNone(value_ref())
        self.assertFalse(hasattr(self.window, "__dict__"))
        self.assertTrue(all(type(getattr(self.window._episode, item.name)) in (str, int, float, type(None))
                            for item in fields(self.window._episode)))
        self.assertTrue(all(type(value) is int for value in self.window._prepared))
        tree = ast.parse(_MODULE_PATH.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                self.assertTrue(all(alias.name.split(".")[0] in sys.stdlib_module_names for alias in node.names))
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(0, node.level)
                self.assertIn(node.module.split(".")[0], sys.stdlib_module_names)
            elif isinstance(node, ast.Attribute):
                self.assertNotEqual("pcm", node.attr)

    def test_full_100_frame_32000_sample_episode_is_contiguous_and_metadata_bounded(self):
        request = self.deferred(frame(99, 31680, 320))
        self.window.begin(control(request, 99, 32000))
        for seq in range(100):
            value = frame(seq, seq * 320, 320)
            self.assertIsNone(self.window.offer(value, seq, seq * 320, 0))
            complete = self.commit(value)
            if seq < 99:
                self.assertIsNone(complete)
                self.assertTrue(self.window.active)
                self.assertEqual(1, self.window.attempts)
            else:
                self.assertEqual(("100", "32000"), (complete["next_seq"], complete["accepted_pts_end"]))
                self.assertFalse(self.window.active)
        self.assertEqual(1, self.window.attempts)


if __name__ == "__main__":
    unittest.main()
