"""Synthetic logical-time tests only; no native/model/service/audio or network I/O.

Load the standalone module without services.api.__init__, whose unrelated application
imports are intentionally outside this pure gate contract. No third-party test library.
"""
import ast
import asyncio
import builtins
from contextlib import ExitStack
import io
import os
from pathlib import Path
import random
import socket
import subprocess
import threading
import time
import types
import unittest
from unittest.mock import patch


_PATH = Path(__file__).resolve().parents[2] / "services" / "api" / "draft_candidates.py"
_SOURCE = _PATH.read_text(encoding="utf-8")
_CODE = compile(_SOURCE, str(_PATH), "exec")
_MODULE = types.ModuleType("draft_candidates_under_test")
exec(_CODE, _MODULE.__dict__)
DraftCandidateGate = _MODULE.DraftCandidateGate
MAX_ATTEMPTS = _MODULE.MAX_ATTEMPTS
MIN_INTERVAL_MS = _MODULE.MIN_INTERVAL_MS
MAX_WAIT_MS = _MODULE.MAX_WAIT_MS
MIN_UNITS = _MODULE.MIN_UNITS
OBSERVATIONS = _MODULE.OBSERVATIONS
STABILITY_MS = _MODULE.STABILITY_MS
_MAX_SAFE_INT = (1 << 53) - 1
_FIELDS = {"session_id", "track_id", "segment_id", "source_revision",
           "start_ms", "end_ms", "source_text", "source_basis"}


def partial(revision=1, text="abcdefgh", **changes):
    event = {"session_id": "session_1", "track_id": "track-1", "segment_id": "seg_1",
             "source_revision": revision, "start_ms": 0, "end_ms": 1000,
             "source_text": text, "is_final": False}
    return {**event, **changes}


class WireInt(int):
    pass


class WireString(str):
    pass


class UnknownMetadata:
    def __deepcopy__(self, memo):
        raise AssertionError("unknown metadata must not be copied or interpreted")


class DraftCandidateGateTests(unittest.TestCase):
    def observations(self, gate, text="abcdefgh", revision=1, start=0, **changes):
        for index in range(OBSERVATIONS):
            self.assertTrue(gate.update(partial(revision + index, text, **changes),
                                        start + index * (STABILITY_MS // 2)))

    def spend_budget(self, gate):
        for index in range(MAX_ATTEMPTS):
            now = index * MAX_WAIT_MS
            self.assertTrue(gate.update(partial(index + 1, "abcdefgh" + str(index)), now))
            self.assertIsNotNone(gate.poll(now + MAX_WAIT_MS))
        self.assertTrue(gate.exhausted)

    def test_public_constants_properties_and_no_io_or_background_work(self):
        self.assertEqual((MAX_ATTEMPTS, MIN_INTERVAL_MS, MAX_WAIT_MS, MIN_UNITS,
                          OBSERVATIONS, STABILITY_MS), (4, 1000, 1500, 8, 3, 500))
        tree = ast.parse(_SOURCE)
        imports = {node.module.split(".")[0] for node in ast.walk(tree)
                   if isinstance(node, ast.ImportFrom)}
        imports.update(alias.name.split(".")[0] for node in ast.walk(tree)
                       if isinstance(node, ast.Import) for alias in node.names)
        self.assertEqual(imports, {"__future__", "collections", "re", "unicodedata"})
        self.assertFalse(any(isinstance(node, (ast.AsyncFunctionDef, ast.Await))
                             for node in ast.walk(tree)))
        forbidden = [(builtins, "open"), (io, "open"), (os, "open"),
                     (socket, "socket"), (socket, "create_connection"),
                     (subprocess, "Popen"), (threading.Thread, "start"),
                     (threading.Timer, "start"), (asyncio, "create_task"),
                     (asyncio, "ensure_future"), (time, "time"),
                     (time, "monotonic"), (time, "monotonic_ns"), (time, "sleep")]
        with ExitStack() as stack:
            for owner, name in forbidden:
                stack.enter_context(patch.object(owner, name, side_effect=AssertionError("I/O")))
            namespace = {"__name__": "fresh_pure_gate"}
            exec(_CODE, namespace)
            gate = namespace["DraftCandidateGate"]()
            self.assertIsNone(gate.poll(0))
            self.assertEqual(gate.attempts, 0)
            self.assertIs(gate.exhausted, False)
            self.assertFalse(gate.is_current({}))
            self.assertTrue(gate.update(partial(), 0))
            candidate = gate.poll(1500)
            self.assertIs(type(candidate), dict)
            self.assertTrue(gate.is_current(candidate))
            with self.assertRaises(AttributeError):
                gate.attempts = 0
            with self.assertRaises(AttributeError):
                gate.exhausted = False
            self.assertIsNone(gate.invalidate())
            self.assertIsNone(gate.poll(0))

    def test_required_fields_shape_and_actual_false_partial_only(self):
        for event in (None, [], "event", {}, list(partial().items())):
            with self.subTest(event=event):
                gate = DraftCandidateGate()
                self.assertFalse(gate.update(event, 0))
                self.assertIsNone(gate.poll(MAX_WAIT_MS))
        for field in partial():
            event = partial()
            del event[field]
            with self.subTest(missing=field):
                self.assertFalse(DraftCandidateGate().update(event, 0))
        for value in (True, 0, 1, None, "false", [], {}):
            with self.subTest(is_final=value):
                self.assertFalse(DraftCandidateGate().update(partial(is_final=value), 0))
        self.assertTrue(DraftCandidateGate().update(partial(), 0))

    def test_safe_ids_are_exact_ascii_strings_with_bounded_length(self):
        for field in ("session_id", "track_id", "segment_id"):
            for value in ("", "x" * 129, "a/b", "a.b", "a b", "a\nb", "粤",
                          "../x", "x%20", True, 1, None, WireString("valid")):
                with self.subTest(field=field, value=value):
                    self.assertFalse(DraftCandidateGate().update(partial(**{field: value}), 0))
            for value in ("a", "0_-Z", "a" * 128):
                with self.subTest(field=field, valid=value):
                    self.assertTrue(DraftCandidateGate().update(partial(**{field: value}), 0))

    def test_numeric_fields_reject_coercion_and_accept_wire_boundaries(self):
        for field in ("source_revision", "start_ms", "end_ms"):
            for value in (True, False, 1.0, "1", None, [], float("nan"),
                          float("inf"), WireInt(1)):
                with self.subTest(field=field, value=value):
                    self.assertFalse(DraftCandidateGate().update(partial(**{field: value}), 0))
        for value in (0, -1, _MAX_SAFE_INT + 1):
            self.assertFalse(DraftCandidateGate().update(partial(source_revision=value), 0))
        gate = DraftCandidateGate()
        event = partial(_MAX_SAFE_INT, start_ms=7_200_000, end_ms=7_200_000)
        self.assertTrue(gate.update(event, _MAX_SAFE_INT - MAX_WAIT_MS))
        candidate = gate.poll(_MAX_SAFE_INT)
        self.assertEqual(candidate["source_revision"], _MAX_SAFE_INT)
        self.assertEqual((candidate["start_ms"], candidate["end_ms"]), (7_200_000, 7_200_000))

    def test_timestamp_order_bounds_and_same_scope_start_end_monotonicity(self):
        for changes in ({"start_ms": -1}, {"end_ms": -1}, {"start_ms": 7_200_001},
                        {"end_ms": 7_200_001}, {"start_ms": 1001, "end_ms": 1000}):
            with self.subTest(changes=changes):
                self.assertFalse(DraftCandidateGate().update(partial(**changes), 0))
        gate = DraftCandidateGate()
        self.assertTrue(gate.update(partial(), 0))
        self.assertFalse(gate.update(partial(2, start_ms=1), 100))
        self.assertFalse(gate.update(partial(2, end_ms=999), 100))
        self.assertTrue(gate.update(partial(2, end_ms=1000), 100))
        self.assertTrue(gate.update(partial(3, end_ms=1001), 200))
        candidate = gate.poll(1500)
        self.assertEqual((candidate["start_ms"], candidate["end_ms"]), (0, 1001))

    def test_unicode_validation_rejects_format_surrogate_controls_and_overflow(self):
        invalid = [None, b"abcdefgh", 123, "", " \t\r\n", "\u2003",
                   "x" * 2001, "abcdefgh\x00", "abcdefgh\x07", "abcdefgh\x7f",
                   "abcdefgh\ud800", "abcdefgh\udfff", "abcdefgh\u200b",
                   "abcdefgh\u202e", "abcdefgh\ufeff", "abcdefgh\U000e0001",
                   WireString("abcdefgh")]
        for text in invalid:
            with self.subTest(text=repr(text)):
                gate = DraftCandidateGate()
                self.assertFalse(gate.update(partial(text=text), 0))
                self.assertEqual(gate.attempts, 0)
                self.assertIsNone(gate.poll(1500))

    def test_text_is_preserved_and_units_are_nonwhitespace_codepoints(self):
        for text in (" 12 34\t56\n78 ", "😀" * 8, "a\u0301b\u0301c\u0301d\u0301",
                     " \t粵語漢字Abc😀e\u0301\n\u0085", "粵" * 2000):
            with self.subTest(text=repr(text[:20])):
                gate = DraftCandidateGate()
                self.assertTrue(gate.update(partial(text=text), 0))
                candidate = gate.poll(MAX_WAIT_MS)
                self.assertEqual(candidate["source_text"], text)
                self.assertEqual(candidate["source_basis"], "max-wait")
        gate = DraftCandidateGate()
        self.assertTrue(gate.update(partial(text=" 1 2 3 4 5 6 7 \t\n"), 0))
        self.assertIsNone(gate.poll(10000))
        self.assertEqual(gate.attempts, 0)

    def test_clock_requires_actual_int_and_never_regresses_including_scope_changes(self):
        for value in (True, False, None, "0", 0.0, -1, _MAX_SAFE_INT + 1,
                      float("nan"), float("inf"), WireInt(0)):
            with self.subTest(now=value):
                gate = DraftCandidateGate()
                self.assertFalse(gate.update(partial(), value))
                self.assertIsNone(gate.poll(value))
                self.assertTrue(gate.update(partial(), 0))
        gate = DraftCandidateGate()
        self.assertIsNone(gate.poll(100))
        self.assertFalse(gate.update(partial(), 99))
        self.assertTrue(gate.update(partial(), 100))
        self.assertIsNone(gate.poll(99))
        self.assertTrue(gate.update(partial(2), 100))
        self.assertIsNone(gate.poll(200))
        self.assertFalse(gate.update(partial(3), 199))
        self.assertFalse(gate.update(partial(segment_id="new_segment"), 199))
        self.assertTrue(gate.update(partial(3), 200))
        candidate = gate.poll(1600)
        self.assertEqual(candidate["source_revision"], 3)

    def test_duplicate_and_regressive_updates_are_atomic_and_do_not_observe(self):
        gate = DraftCandidateGate()
        self.assertTrue(gate.update(partial(2), 0))
        for event in (partial(2), partial(1), partial(2, "changedtext"),
                      partial(3, text="bad\u202etext"), partial(3, end_ms=1)):
            with self.subTest(event=event):
                self.assertFalse(gate.update(event, 10000))
        self.assertEqual(len(gate._history), 1)
        # A rejected far-future update does not poison the last accepted clock.
        self.assertTrue(gate.update(partial(3), 250))
        self.assertTrue(gate.update(partial(4), 500))
        candidate = gate.poll(500)
        self.assertEqual(candidate["source_revision"], 4)
        self.assertEqual(candidate["source_basis"], "observed-prefix")
        self.assertEqual(gate.attempts, 1)

    def test_observed_prefix_requires_three_observations_spanning_500ms(self):
        for span in (499, 500):
            with self.subTest(span=span):
                gate = DraftCandidateGate()
                self.assertTrue(gate.update(partial(1), 0))
                self.assertTrue(gate.update(partial(2), 250))
                self.assertIsNone(gate.poll(250))
                self.assertTrue(gate.update(partial(3), span))
                candidate = gate.poll(span)
                if span < STABILITY_MS:
                    self.assertIsNone(candidate)
                    self.assertIsNone(gate.poll(1000))
                else:
                    self.assertEqual(candidate["source_text"], "abcdefgh")
                    self.assertEqual(candidate["source_basis"], "observed-prefix")

    def test_same_timestamp_burst_never_stabilizes_by_poll_wait_alone(self):
        gate = DraftCandidateGate()
        for revision in (1, 2, 3):
            self.assertTrue(gate.update(partial(revision), 0))
        self.assertIsNone(gate.poll(500))
        self.assertIsNone(gate.poll(1499))
        candidate = gate.poll(1500)
        self.assertEqual(candidate["source_basis"], "max-wait")
        self.assertEqual(candidate["source_text"], "abcdefgh")

    def test_common_prefix_uses_only_last_three_observations_and_latest_metadata(self):
        gate = DraftCandidateGate()
        events = [("WRONGPREFIX", 0), ("abcdefghX", 250),
                  ("abcdefghYZ", 500), ("abcdefghQ", 750)]
        for revision, (text, now) in enumerate(events, start=1):
            self.assertTrue(gate.update(partial(revision, text, end_ms=1000 + revision), now))
        self.assertEqual((len(gate._history), gate._history.maxlen), (3, 3))
        candidate = gate.poll(750)
        self.assertEqual(candidate["source_text"], "abcdefgh")
        self.assertEqual(candidate["source_revision"], 4)
        self.assertEqual(candidate["end_ms"], 1004)
        self.assertEqual(candidate["source_basis"], "observed-prefix")

    def test_observed_prefix_prefers_last_punctuation_boundary_only_inside_prefix(self):
        for mark in ".!?，。！？；;":
            with self.subTest(mark=mark):
                gate = DraftCandidateGate()
                common = "abcdefgh." + "ijkl" + mark + "tail"
                for revision, suffix in enumerate(("X", "Y", "Z"), start=1):
                    self.assertTrue(gate.update(partial(revision, common + suffix + "!"),
                                                (revision - 1) * 250))
                candidate = gate.poll(500)
                self.assertEqual(candidate["source_text"], "abcdefgh.ijkl" + mark)
                self.assertEqual(candidate["source_basis"], "observed-prefix")
        gate = DraftCandidateGate()
        self.observations(gate, text="ab，cdefghijkl")
        self.assertIsNone(gate.poll(500))  # An early boundary is below MIN_UNITS.
        self.assertEqual(gate.poll(1500)["source_text"], "ab，cdefghijkl")

    def test_prefix_growth_needs_four_units_and_emissions_need_1000ms_interval(self):
        gate = DraftCandidateGate()
        self.observations(gate)
        self.assertEqual(gate.poll(500)["source_text"], "abcdefgh")
        self.observations(gate, text="abcdefghijk", revision=4, start=750)
        self.assertIsNone(gate.poll(1500))  # Three new units are not enough.
        self.observations(gate, text="abcdefghijkl", revision=7, start=1500)
        candidate = gate.poll(2000)
        self.assertEqual(candidate["source_text"], "abcdefghijkl")
        self.assertEqual(candidate["source_basis"], "observed-prefix")
        other = DraftCandidateGate()
        self.observations(other)
        other.poll(500)
        self.observations(other, text="abcdefghijkl", revision=4, start=750)
        self.assertIsNone(other.poll(1499))
        self.assertEqual(other.poll(1500)["source_basis"], "observed-prefix")
        self.assertEqual(other.attempts, 2)

    def test_max_wait_deadlines_offer_current_rewrites_without_reset_on_observation(self):
        gate = DraftCandidateGate()
        for revision in range(1, 7):
            text = chr(64 + revision) + "fullrewrite" + str(revision)
            self.assertTrue(gate.update(partial(revision, text), (revision - 1) * 250))
        self.assertIsNone(gate.poll(1499))
        first = gate.poll(1500)
        self.assertEqual(first["source_text"], "Ffullrewrite6")
        self.assertEqual(first["source_basis"], "max-wait")
        for revision, now in ((7, 1600), (8, 2000), (9, 2499)):
            self.assertTrue(gate.update(partial(revision, chr(64 + revision) + "nextrewrite"), now))
        self.assertIsNone(gate.poll(2500))
        self.assertIsNone(gate.poll(2999))
        second = gate.poll(3000)
        self.assertEqual(second["source_text"], "Inextrewrite")
        self.assertEqual(second["source_basis"], "max-wait")

    def test_short_or_identical_max_wait_text_never_spends_an_attempt(self):
        gate = DraftCandidateGate()
        self.assertTrue(gate.update(partial(text="short"), 0))
        self.assertIsNone(gate.poll(10000))
        self.assertEqual(gate.attempts, 0)
        self.assertTrue(gate.update(partial(2), 10000))
        self.assertEqual(gate.poll(10000)["source_basis"], "max-wait")
        self.assertTrue(gate.update(partial(3), 11500))
        self.assertIsNone(gate.poll(11500))
        self.assertIsNone(gate.poll(100000))
        self.assertEqual(gate.attempts, 1)

    def test_generated_100_updates_preserve_bounds_intervals_and_four_attempt_cap(self):
        rng = random.Random(4118)
        gate = DraftCandidateGate()
        offers = []
        for revision in range(1, 101):
            now = (revision - 1) * 250
            text = "abcdefgh" + str(revision) + "".join(
                rng.choice("甲乙丙粤語Abcd😀 ") for _ in range(rng.randrange(1, 40)))
            event = partial(revision, text, end_ms=1000 + revision)
            self.assertTrue(gate.update(event, now))
            candidate = gate.poll(now)
            self.assertLessEqual(gate.attempts, MAX_ATTEMPTS)
            self.assertLessEqual(len(gate._history), OBSERVATIONS)
            self.assertEqual(gate._history.maxlen, OBSERVATIONS)
            if candidate is not None:
                self.assertEqual(set(candidate), _FIELDS)
                self.assertTrue(text.startswith(candidate["source_text"]))
                self.assertLessEqual(len(candidate["source_text"]), 2000)
                self.assertGreaterEqual(sum(not c.isspace() for c in candidate["source_text"]), 8)
                self.assertTrue(gate.is_current(candidate))
                offers.append((now, candidate))
        self.assertEqual(len(offers), MAX_ATTEMPTS)
        self.assertEqual(gate.attempts, MAX_ATTEMPTS)
        self.assertTrue(gate.exhausted)
        self.assertTrue(all(later[0] - earlier[0] >= MIN_INTERVAL_MS
                            for earlier, later in zip(offers, offers[1:])))
        self.assertIsNone(gate.poll(100000))

    def test_snapshots_are_detached_known_fields_only_and_ignore_model_metadata(self):
        gate = DraftCandidateGate()
        unknown = UnknownMetadata()
        event = partial(model_profile_version=unknown, cursor={"secret": unknown},
                        event_id="must-not-copy", scheduler_field=unknown)
        self.assertTrue(gate.update(event, 0))
        self.assertIs(event["model_profile_version"], unknown)
        event["source_text"] = "mutated_input"
        event["segment_id"] = "mutated_input"
        candidate = gate.poll(1500)
        self.assertEqual(set(candidate), _FIELDS)
        self.assertEqual(candidate["source_text"], "abcdefgh")
        self.assertEqual(candidate["segment_id"], "seg_1")
        detached = dict(candidate)
        candidate.clear()
        self.assertTrue(gate.is_current(detached))
        self.assertFalse(gate.is_current(candidate))
        self.assertIsNone(gate.poll(3000))
        self.assertEqual(gate.attempts, 1)
        self.assertTrue(gate.update(partial(2, "abcdefghnewtext"), 3000))
        another = gate.poll(3000)
        self.assertEqual(set(another), _FIELDS)
        self.assertEqual(another["source_text"], "abcdefghnewtext")

    def test_is_current_requires_exact_scope_revision_range_and_current_prefix(self):
        gate = DraftCandidateGate()
        for revision, text in enumerate(("abcdefghA", "abcdefghBC", "abcdefghDEF"), start=1):
            self.assertTrue(gate.update(partial(revision, text), (revision - 1) * 250))
        candidate = gate.poll(500)
        self.assertTrue(gate.is_current(candidate))
        self.assertTrue(gate.is_current({**candidate, "scheduler_only": object()}))
        changes = {"session_id": "other", "track_id": "other", "segment_id": "other",
                   "source_revision": 2, "start_ms": 1, "end_ms": 1001,
                   "source_text": "notprefix", "source_basis": "model-stable"}
        for field, value in changes.items():
            with self.subTest(field=field):
                self.assertFalse(gate.is_current({**candidate, field: value}))
                missing = dict(candidate)
                del missing[field]
                self.assertFalse(gate.is_current(missing))
        self.assertFalse(gate.is_current({**candidate, "start_ms": False}))
        self.assertFalse(gate.is_current({**candidate, "source_revision": 3.0}))
        self.assertFalse(gate.is_current({**candidate, "source_text": ""}))
        self.assertFalse(gate.is_current(None))
        self.assertTrue(gate.update(partial(4, "abcdefghDEF"), 750))
        self.assertFalse(gate.is_current(candidate))  # Same text/end is not enough.
        self.assertFalse(gate.update(partial(5, is_final=True), 800))
        gate.invalidate()
        self.assertFalse(gate.is_current(candidate))

    def test_each_scope_change_and_final_invalidation_reset_history_budget_and_clock(self):
        for field in ("session_id", "track_id", "segment_id"):
            with self.subTest(scope_field=field):
                gate = DraftCandidateGate()
                self.spend_budget(gate)
                event = partial(**{field: "new_scope"}, start_ms=0, end_ms=0)
                self.assertTrue(gate.update(event, 6001))
                self.assertEqual(gate.attempts, 0)
                self.assertFalse(gate.exhausted)
                self.assertEqual(len(gate._history), 1)
                self.assertIsNone(gate.poll(6501))
                candidate = gate.poll(7501)
                self.assertEqual(candidate[field], "new_scope")
                self.assertEqual(candidate["source_revision"], 1)
        gate = DraftCandidateGate()
        self.assertTrue(gate.update(partial(), 0))
        candidate = gate.poll(1500)
        # Final handling is deliberately caller-owned, not an accepted update.
        gate.invalidate()
        self.assertFalse(gate.update(partial(2, is_final=True), 1500))
        self.assertFalse(gate.is_current(candidate))
        self.assertEqual(gate.attempts, 0)
        self.assertFalse(gate.exhausted)
        self.assertEqual(len(gate._history), 0)
        self.assertIsNone(gate.poll(1500))
        gate.invalidate()  # Explicit reset is idempotent and clears clock too.
        self.assertTrue(gate.update(partial(segment_id="next_segment"), 0))
        self.assertIsNone(gate.poll(1499))
        self.assertEqual(gate.poll(1500)["segment_id"], "next_segment")


if __name__ == "__main__":
    unittest.main()
