"""Shared synthetic vectors + generated Python oracle only, not native validation."""
import copy
import json
import random
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from caption_reference import ProjectionRejected, ScopedProjection, project


def source(segment="seg", track="track", *, final=False, revision=1):
    return {"id": segment, "segment_id": segment, "track_id": track,
            "session_id": "session", "revision": revision, "source_revision": revision,
            "is_final": final, "start_ms": 0, "end_ms": 20,
            "source_text": "fixture source", "translated_text": "fixture translation" if final else None,
            "model_profile_version": "fixture-profile"}


def snapshot(durable=None, partials=None):
    return {"id": "session", "tracks": [{"id": "track"}],
            "segments": durable or [], "partial_segments": partials or []}


class CaptionReferenceTests(unittest.TestCase):
    def test_all_shared_vectors_match_the_declared_oracle(self):
        fixture = json.loads((HERE / "caption-vectors.json").read_text(encoding="utf-8"))
        self.assertEqual(fixture["schema_version"], 1)
        self.assertEqual(len(fixture["vectors"]), 29)
        for vector in fixture["vectors"]:
            with self.subTest(name=vector["name"]):
                if not vector["expected"]["accept"]:
                    with self.assertRaises(ProjectionRejected):
                        project(vector["snapshot"], fixture["expected_session_id"])
                else:
                    value = project(vector["snapshot"], fixture["expected_session_id"])
                    self.assertEqual(len(value["segments"]), vector["expected"]["durable_count"])
                    self.assertEqual(len(value["partial_segments"]), vector["expected"]["partial_count"])

    def test_generated_replacement_never_accumulates_partial_history(self):
        rng = random.Random(9009)
        state = ScopedProjection()
        state.reset("account", "session")
        for revision in range(1, 501):
            final = rng.randrange(9) == 0
            rows = [source(final=final, revision=revision)]
            current = snapshot(rows if final else [], [] if final else rows)
            self.assertTrue(state.accept(state.begin(), current))
            self.assertLessEqual(len(state.value["partial_segments"]), 1)
            self.assertEqual(len(state.value["segments"]), int(final))
            if not final:
                self.assertEqual(state.value["partial_segments"][0]["revision"], revision)
        self.assertTrue(state.accept(state.begin(), snapshot()))
        self.assertEqual(state.value, {"segments": [], "partial_segments": []})

    def test_generated_old_requests_cannot_restore_or_clear_another_identity(self):
        rng = random.Random(201)
        state = ScopedProjection()
        for round_number in range(200):
            state.reset("old", "session")
            old = state.begin()
            state.reset("new", "session")
            new = state.begin()
            state.accept(new, snapshot([source(final=True)]))
            before = copy.deepcopy(state.value)
            self.assertFalse(state.accept(old, snapshot(partials=[source(revision=round_number+1)])))
            self.assertFalse(state.failed(old, rng.choice([401, 403, 404, 410, None])))
            self.assertEqual(state.value, before)
            self.assertEqual(state.owner, "new")

    def test_latest_read_wins_even_in_the_same_identity_and_session(self):
        state = ScopedProjection(); state.reset("account", "session")
        old = state.begin(); new = state.begin()
        self.assertTrue(state.accept(new, snapshot([source(final=True, revision=4)])))
        self.assertFalse(state.accept(old, snapshot(partials=[source(revision=3)])))
        self.assertFalse(state.failed(old, 401))
        self.assertEqual(len(state.value["segments"]), 1)

    def test_confirmed_credential_loss_clears_same_identity_even_after_stop_or_new_read(self):
        state = ScopedProjection(); state.reset("account", "session")
        state.accept(state.begin(), snapshot([source(final=True)]))
        confirmed = state.begin(); state.begin()  # Stop/newer render ticket cannot undo API revocation.
        self.assertTrue(state.authoritative_revocation(confirmed))
        self.assertIsNone(state.owner); self.assertIsNone(state.session)
        self.assertEqual(state.value, {"segments": [], "partial_segments": []})

    def test_old_identity_credential_loss_cannot_clear_a_new_login_even_with_same_session(self):
        state = ScopedProjection(); state.reset("account", "session"); old = state.begin()
        state.reset("account", "session")  # ABA login has the same labels, a different epoch.
        state.accept(state.begin(), snapshot([source(final=True)]))
        self.assertFalse(state.authoritative_revocation(old))
        self.assertEqual(state.owner, "account"); self.assertEqual(len(state.value["segments"]), 1)

    def test_auth_failure_clears_both_domains_but_resource_denial_does_not_clear_account(self):
        for status in (401, 403, 404, 410):
            state = ScopedProjection(); state.reset("account", "session")
            state.accept(state.begin(), snapshot(partials=[source()]))
            self.assertTrue(state.failed(state.begin(), status))
            self.assertEqual(state.value, {"segments": [], "partial_segments": []})
            self.assertIsNone(state.session)
            self.assertEqual(state.owner, None if status == 401 else "account")

    def test_transport_or_validation_failure_drops_live_only_without_inventing_a_final(self):
        state = ScopedProjection(); state.reset("account", "session")
        current = snapshot([source("final", final=True)], [source("partial")])
        state.accept(state.begin(), current)
        state.failed(state.begin())
        self.assertEqual(len(state.value["segments"]), 1)
        self.assertEqual(state.value["partial_segments"], [])
        self.assertEqual(state.value["segments"][0]["id"], "final")

    def test_invalid_rows_are_atomic_and_inputs_and_outputs_are_detached(self):
        state = ScopedProjection(); state.reset("account", "session")
        value = snapshot([source("final", final=True)], [source("partial")])
        original = copy.deepcopy(value)
        state.accept(state.begin(), value)
        value["partial_segments"][0]["source_text"] = "mutated input"
        self.assertEqual(state.value["partial_segments"][0]["source_text"], "fixture source")
        before = copy.deepcopy(state.value)
        invalid = copy.deepcopy(original); invalid["partial_segments"].append(source("duplicate"))
        with self.assertRaises(ProjectionRejected):
            state.accept(state.begin(), invalid)
        self.assertEqual(state.value, before)
        self.assertEqual(original["segments"][0]["source_text"], "fixture source")

    def test_actual_integer_and_codepoint_boundaries_are_not_coerced(self):
        for value in (True, False, "1", 1.0, None, -1, 1 << 53):
            row = source(); row["revision"] = value
            with self.subTest(value=value), self.assertRaises(ProjectionRejected):
                project(snapshot(partials=[row]), "session")
        row = source(); row["source_text"] = "😀" * 2000
        self.assertEqual(len(project(snapshot(partials=[row]), "session")["partial_segments"]), 1)
        row["source_text"] += "😀"
        with self.assertRaises(ProjectionRejected):project(snapshot(partials=[row]), "session")

    def test_known_final_wins_without_mutating_durable_rows_or_creating_translation(self):
        final = source(final=True, revision=2); partial = source(revision=999)
        value = project(snapshot([final], [partial]), "session")
        self.assertEqual(value["partial_segments"], [])
        self.assertEqual(value["segments"][0]["revision"], 2)
        self.assertEqual(value["segments"][0]["translated_text"], "fixture translation")


if __name__ == "__main__":
    unittest.main()
