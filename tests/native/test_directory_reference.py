"""Generated reconciliation/scope invariants, independent Python oracle only."""
import copy
import random
import sys
import unittest
from pathlib import Path
HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path: sys.path.insert(0, str(HERE))
from directory_reference import DirectoryReference


def row(sid="session", *, capture=True, completed=False, state="live"):
    return {"id": sid, "title": "fixture directory title", "version": 1,
            "state": state, "completed": completed, "expires_at": 1000,
            "permissions": {"read": True, "capture": capture, "control": False},
            "segments": [{"source_text": "private caption"}],
            "partial_segments": [{"source_text": "live private"}]}


class DirectoryReferenceTests(unittest.TestCase):
    def ready(self):
        model = DirectoryReference(); model.login("account")
        model.reconcile(model.ticket(), "workspace", {"workspace"})
        return model

    def test_switch_clears_all_private_scope_before_drain_or_request(self):
        model = self.ready(); model.sessions = [row()]; model.selection = row()
        model.captions = ["private"]; model.capture = True; model.pending_creations = {"key": "body"}
        ticket = model.begin_switch()
        self.assertTrue(model.current(ticket)); self.assertFalse(model.capture); self.assertFalse(model.known)
        self.assertEqual((model.sessions, model.selection, model.captions, model.pending_creations), ([], None, [], {}))
        with self.assertRaisesRegex(ValueError, "uncertain"): model.begin_session_select()

    def test_ambiguous_switch_uses_server_get_not_requested_target_or_post_status(self):
        for server in ("workspace", "target", "other"):
            model = self.ready(); ticket = model.begin_switch()
            self.assertTrue(model.reconcile(ticket, server, {"workspace", "target", "other"}))
            self.assertEqual(model.workspace, server); self.assertTrue(model.known)
            self.assertIsNone(model.selection)

    def test_failed_reconciliation_never_allows_sessions_creation_or_capture(self):
        model = self.ready(); ticket = model.begin_switch()
        self.assertTrue(model.reconcile_failed(ticket)); self.assertFalse(model.known)
        self.assertFalse(model.receive_sessions(ticket, [row()])); self.assertFalse(model.may_capture(now=0))
        self.assertIsNone(model.workspace)

    def test_generated_old_account_results_cannot_restore_titles_or_unlock_new_scope(self):
        rng = random.Random(1111)
        for index in range(200):
            model = self.ready(); old = model.ticket(); switch = model.begin_switch()
            model.login("new" if rng.randrange(2) else "account")
            new = model.ticket(); self.assertTrue(model.reconcile(new, "new-workspace", {"new-workspace"}))
            self.assertFalse(model.receive_sessions(old, [row()]))
            self.assertFalse(model.reconcile(switch, "target", {"target"}))
            self.assertFalse(model.reconcile_failed(switch)); self.assertFalse(model.confirmed_revocation(old))
            self.assertEqual(model.workspace, "new-workspace"); self.assertEqual(model.sessions, [])

    def test_metadata_lists_do_not_retain_source_or_live_projection_and_are_detached(self):
        model = self.ready(); source = row(); source_copy = copy.deepcopy(source)
        self.assertTrue(model.receive_sessions(model.ticket(), [source]))
        self.assertNotIn("segments", model.sessions[0]); self.assertNotIn("partial_segments", model.sessions[0])
        source["title"] = "mutated"; self.assertEqual(model.sessions[0]["title"], source_copy["title"])
        self.assertIsNone(model.selection)

    def test_latest_same_scope_list_wins_but_never_steals_an_explicit_session_choice(self):
        model = self.ready(); old_list = model.ticket(); choose = model.begin_session_select()
        self.assertTrue(model.select_from_get(choose, "chosen", row("chosen")))
        self.assertFalse(model.receive_sessions(old_list, [row("older")]))
        self.assertEqual(model.selection["id"], "chosen")

    def test_fresh_selected_get_controls_capture_and_cross_tenant_is_rejected(self):
        model = self.ready(); ticket = model.begin_session_select()
        foreign = row(); foreign["tenant_id"] = "foreign"
        self.assertFalse(model.select_from_get(ticket, "session", foreign)); self.assertFalse(model.may_capture(now=10))
        self.assertTrue(model.select_from_get(ticket, "session", row(capture=False))); self.assertFalse(model.may_capture(now=10))
        for changes in ({"completed": True}, {"state": "draining"}, {"expires_at": 5}):
            value = row(); value.update(changes); model.select_from_get(ticket, "session", value)
            self.assertFalse(model.may_capture(now=10))
        model.select_from_get(ticket, "session", row()); self.assertTrue(model.may_capture(now=10))

    def test_recovery_home_get_does_not_model_a_post_or_make_old_team_rows_visible(self):
        model = self.ready(); model.sessions = [row()]
        ticket = model.begin_switch(); model.reconcile(ticket, "home", {"home"})
        self.assertEqual(model.workspace, "home"); self.assertEqual(model.sessions, [])
        # Server may still require an explicit POST select(home); an access failure re-arms unknown.
        self.assertTrue(model.reconcile_failed(ticket)); self.assertFalse(model.known)


if __name__ == "__main__": unittest.main()
