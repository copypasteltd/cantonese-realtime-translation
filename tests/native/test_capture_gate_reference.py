"""Independent stop-first admission policy model, not native/UI/runtime evidence."""
from copy import deepcopy
from pathlib import Path
import random
import sys
import unittest
HERE=Path(__file__).resolve().parent
if str(HERE)not in sys.path:sys.path.insert(0,str(HERE))
from capture_gate_reference import CaptureGateReference,document,capture_paused,can_capture

def snapshot(**updates):return {'capture_paused':False,'permissions':{'read':True,'capture':True},'completed':False,'state':'idle','expires_at':None,**updates}

class CaptureGateReferenceTests(unittest.TestCase):
    def test_document_is_detached_closed_and_zero_is_a_real_loaded_version(self):
        model=CaptureGateReference();value=model.policy();parsed=document(value,'session');value['paused']=True
        self.assertFalse(parsed['paused']);self.assertEqual(parsed['version'],0)
        for patch in({'version':True},{'version':0.0},{'paused':1},{'requires_explicit_start':False},{'scope':'live_resume'},{'actor_id':'private'}):
            with self.assertRaises(ValueError):document({**model.policy(),**patch},'session')
    def test_pause_requires_stop_all_collectors_and_never_forces_a_live_stop(self):
        for kwargs in({'idle':False},{'ended':False},{'control':False},{'completed':True},{'expired':True}):
            model=CaptureGateReference();model.load();model.confirmed=True
            with self.assertRaises(ValueError):model.submit(True,**kwargs)
            self.assertFalse(model.paused);self.assertEqual(model.version,0);self.assertEqual(model.started,0)
    def test_resume_only_opens_new_track_admission_and_never_starts_automatically(self):
        model=CaptureGateReference();model.load();model.confirmed=True;model.submit(True)
        with self.assertRaises(ValueError):model.start()
        model.load();model.confirmed=True;reply=model.submit(False);self.assertFalse(reply['paused']);self.assertEqual(model.started,0)
        model.start();self.assertEqual(model.started,1)
    def test_generated_serial_transitions_use_exact_loaded_versions_and_explicit_confirmation(self):
        rng=random.Random(1607);model=CaptureGateReference()
        for _ in range(150):
            model.load();model.confirmed=True;target=not model.paused;before=model.version
            reply=model.submit(target);self.assertEqual(reply['version'],before+1);self.assertEqual(reply['paused'],target)
            with self.assertRaises(ValueError):model.submit(not target)
            if rng.randrange(4)==0:model.clear();self.assertIsNone(model.loaded)
        self.assertEqual(model.started,0)
    def test_conflict_and_uncertainty_keep_original_loaded_version_and_never_retry(self):
        model=CaptureGateReference();model.load();loaded=deepcopy(model.loaded);model.confirmed=True;model.version=1
        with self.assertRaisesRegex(ValueError,'version_conflict'):model.submit(True)
        self.assertEqual(model.loaded,loaded);self.assertTrue(model.blocked);self.assertEqual(len(model.posts),1)
        with self.assertRaisesRegex(ValueError,'reload_required'):model.submit(True)
        self.assertEqual(len(model.posts),1)
    def test_legacy_missing_false_and_present_actual_bool_are_distinct_from_null_or_number(self):
        self.assertFalse(capture_paused({}));self.assertTrue(capture_paused({'capture_paused':True}));self.assertFalse(capture_paused({'capture_paused':False}))
        for malformed in(None,0,1,'false','true',[],{}):
            with self.assertRaises(ValueError):capture_paused({'capture_paused':malformed})
    def test_paused_hint_denies_even_if_a_malformed_permission_claim_says_capture_true(self):
        self.assertTrue(can_capture(snapshot()));self.assertFalse(can_capture(snapshot(capture_paused=True)))
        for changed in({'completed':True},{'state':'draining'},{'expires_at':999}):self.assertFalse(can_capture(snapshot(**changed)))
        self.assertTrue(can_capture({k:v for k,v in snapshot().items()if k!='capture_paused'}))
    def test_clear_replacement_and_max_version_do_not_mutate_remote_policy_or_auto_start(self):
        model=CaptureGateReference();model.load();model.confirmed=True;model.submit(True);before=model.policy();model.replace()
        self.assertIsNone(model.loaded);self.assertFalse(model.confirmed);self.assertEqual(model.policy(),before);self.assertEqual(model.started,0)
        model.version=9007199254740991;model.load();model.confirmed=True
        with self.assertRaisesRegex(ValueError,'version_overflow'):model.submit(False)
        self.assertEqual(model.posts,[{'paused':True,'expected_version':0,'confirmed':True}])
if __name__=='__main__':unittest.main()
