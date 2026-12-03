"""Finite requirements evidence for native gate lifetimes, never SDK/native execution."""
from pathlib import Path
import random
import sys
import unittest
HERE=Path(__file__).resolve().parent
if str(HERE)not in sys.path:sys.path.insert(0,str(HERE))
from native_gate_reference import NativeGateLifecycle

def policy(paused=False,version=0):return {'session_id':'session','paused':paused,'version':version,'scope':'new_tracks_only','requires_explicit_start':True,'applies_after_all_tracks_ended':True}

def loaded():
    model=NativeGateLifecycle();model.login();ticket=model.begin();model.accept(ticket,policy());model.finish(ticket);return model

class NativeGateLifecycleTests(unittest.TestCase):
    def test_normal_snapshot_observation_keeps_independent_version_and_confirmation(self):
        model=loaded();baseline=model.loaded;model.confirmed=True
        for _ in range(100):model.observe()
        self.assertIs(model.loaded,baseline);self.assertEqual(baseline['document']['version'],0);self.assertTrue(model.confirmed);self.assertEqual(model.posts,[])
    def test_missing_or_wrong_loaded_object_rejects_before_erasing_successor(self):
        model=loaded();old=model.loaded;model.clear();ticket=model.begin();model.accept(ticket,policy());model.finish(ticket);current=model.loaded;model.confirmed=True
        for stale in(None,old):
            with self.assertRaises(ValueError):model.submit(stale,True)
            self.assertIs(model.loaded,current);self.assertTrue(model.confirmed)
        model.submit(current,True);self.assertEqual(len(model.posts),1)
    def test_deadline_and_safe_version_overflow_never_make_a_post(self):
        model=loaded();model.confirmed=True
        with self.assertRaises(ValueError):model.submit(model.loaded,True,now=1300)
        self.assertEqual(model.posts,[])
        model.loaded['document']['version']=9007199254740991
        with self.assertRaises(ValueError):model.submit(model.loaded,True)
        self.assertEqual(model.posts,[])
    def test_one_shot_conflict_uncertainty_and_success_require_load_not_retry(self):
        model=loaded();baseline=model.loaded;model.confirmed=True;model.submit(baseline,True)
        self.assertTrue(baseline['consumed']);self.assertFalse(model.confirmed)
        for _ in range(3):
            with self.assertRaises(ValueError):model.submit(baseline,True)
        self.assertEqual(len(model.posts),1)
    def test_current_account401_survives_cancel_and_resource_switch_but_not_new_login(self):
        model=loaded();old=model.begin();model.select('tenant','new-session');self.assertTrue(model.denied(old,401));self.assertIsNone(model.sid)
        model=loaded();old=model.begin();model.login();current=model.account;self.assertFalse(model.denied(old,401));self.assertEqual(model.account,current)
    def test_current_resource403_survives_operation_cancel_but_preserves_new_selection(self):
        model=loaded();old=model.begin();model.clear();model.confirmed=True;self.assertTrue(model.denied(old,403));self.assertFalse(model.confirmed)
        model=loaded();old=model.begin();model.select('tenant','new-session');self.assertFalse(model.denied(old,403));self.assertEqual(model.sid,'new-session')
    def test_generated_old_completions_cannot_restore_gate_or_unlock_new_request(self):
        rng=random.Random(1729)
        for _ in range(100):
            model=loaded();baseline=model.loaded;model.confirmed=True;old=model.submit(baseline,True)
            for __ in range(rng.randrange(1,5)):model.select()
            new=model.begin();self.assertFalse(model.saved(old,baseline,True,policy(True,1)));model.finish(old);self.assertEqual(model.busy,new);self.assertIsNone(model.loaded)
    def test_resume_receipt_disables_capture_authority_until_real_authorized_refresh(self):
        model=NativeGateLifecycle();model.login();ticket=model.begin();model.accept(ticket,policy(True,7));model.finish(ticket);model.refresh_capture(True);model.confirmed=True
        baseline=model.loaded;save=model.submit(baseline,False);self.assertTrue(model.saved(save,baseline,False,policy(False,8)))
        self.assertFalse(model.capture_fresh);self.assertIsNone(model.loaded);self.assertFalse(model.confirmed);self.assertEqual(model.posts,[{'expected_version':7,'paused':False,'confirmed':True}])
        model.refresh_capture(False);self.assertFalse(model.capture_fresh);model.refresh_capture(True);self.assertTrue(model.capture_fresh)
if __name__=='__main__':unittest.main()
