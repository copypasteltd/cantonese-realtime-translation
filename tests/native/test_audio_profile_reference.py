"""Independent output-format profile model; no native/DSP/runtime validation."""
from copy import deepcopy
from pathlib import Path
import random
import sys
import unittest
HERE=Path(__file__).resolve().parent
if str(HERE)not in sys.path:sys.path.insert(0,str(HERE))
from audio_profile_reference import PROFILE_ID,PROFILE,descriptor,ready_profile,AudioProfileReference

class AudioProfileReferenceTests(unittest.TestCase):
    def test_descriptor_roundtrip_is_detached_and_not_a_capture_attestation(self):
        first=descriptor();first['sample_rate']=48000
        self.assertEqual(descriptor()['sample_rate'],16000);self.assertEqual(descriptor()['scope'],'output_format_only_not_capture_attestation')
        self.assertEqual(ready_profile({'audio_profile':descriptor()},PROFILE_ID),descriptor())
    def test_legacy_request_is_explicit_optout_not_silent_fallback(self):
        self.assertIsNone(ready_profile({},None));self.assertNotIn('audio_profile',AudioProfileReference(None).authenticate())
        with self.assertRaises(ValueError):ready_profile({},PROFILE_ID)
        with self.assertRaises(ValueError):ready_profile({'audio_profile':descriptor()},None)
    def test_actual_integers_boolean_string_float_and_null_coercions_reject(self):
        for key in('schema_version','sample_rate','channels','max_frame_samples'):
            for malformed in(True,False,str(PROFILE[key]),float(PROFILE[key]),None):
                value=descriptor();value[key]=malformed
                with self.subTest(key=key,value=malformed),self.assertRaises(ValueError):ready_profile({'audio_profile':value},PROFILE_ID)
    def test_every_field_missing_extra_or_changed_rejects_before_ready(self):
        for key in PROFILE:
            value=descriptor();del value[key]
            with self.assertRaises(ValueError):ready_profile({'audio_profile':value},PROFILE_ID)
        for key in('device_id','noise_suppression','quality_pass','token','transcript'):
            value=descriptor();value[key]='never-a-profile-field'
            with self.assertRaises(ValueError):ready_profile({'audio_profile':value},PROFILE_ID)
    def test_generated_output_mismatch_never_pumps_prequeued_audio_or_sets_epoch(self):
        rng=random.Random(1505)
        for _ in range(100):
            client=AudioProfileReference();markers=list(range(rng.randrange(1,15)))
            for marker in markers:client.enqueue(marker)
            invalid=descriptor();invalid['sample_rate']=rng.choice([8000,44100,48000,96000]);event={'audio_profile':invalid,'epoch':rng.randrange(100)}
            with self.assertRaises(ValueError):client.accept(event)
            self.assertFalse(client.ready);self.assertTrue(client.failed);self.assertEqual(client.sent,[]);self.assertEqual(client.queue,[]);self.assertIsNone(client.epoch)
    def test_valid_profile_preserves_order_and_only_then_pumps_existing_queue(self):
        client=AudioProfileReference();client.enqueue('one');client.enqueue('two');self.assertEqual(client.sent,[])
        client.accept({'audio_profile':descriptor(),'epoch':3});self.assertEqual(client.sent,['one','two']);self.assertEqual(client.epoch,3)
        client.enqueue('three');self.assertEqual(client.sent,['one','two','three'])
    def test_unknown_requested_id_and_changed_profile_labels_are_not_accepted(self):
        for value in('',PROFILE_ID+'\n',PROFILE_ID+'-changed',True,{},1):
            with self.assertRaises((ValueError,TypeError)):AudioProfileReference(value)
        for key,value in(('scope','capture_verified'),('sample_format','float32'),('id',PROFILE_ID+'\n')):
            changed=descriptor();changed[key]=value
            with self.assertRaises(ValueError):ready_profile({'audio_profile':changed},PROFILE_ID)
    def test_close_clears_profile_and_blocks_later_old_success_or_audio(self):
        client=AudioProfileReference();client.enqueue('old');client.close();self.assertFalse(client.enqueue('late'));self.assertIsNone(client.profile)
        with self.assertRaises(ValueError):client.accept({'audio_profile':descriptor()})
        self.assertEqual(client.sent,[])
    def test_profile_output_ceiling_does_not_imply_twenty_ms_capture_batches_or_vad(self):
        self.assertEqual(PROFILE['max_frame_samples'],3200);self.assertEqual(PROFILE['channels'],1)
        for key in('vad','resampler','echo_cancellation','noise_suppression','input_sample_rate','speaker_id','device_id'):self.assertNotIn(key,PROFILE)
        self.assertEqual(PROFILE['max_frame_samples']/PROFILE['sample_rate'],.2)
    def test_duplicate_ready_cannot_mutate_negotiated_context(self):
        client=AudioProfileReference();client.accept({'audio_profile':descriptor(),'epoch':7});before=deepcopy(client.profile)
        with self.assertRaises(ValueError):client.accept({'audio_profile':descriptor(),'epoch':8})
        self.assertEqual(client.profile,before);self.assertEqual(client.epoch,7)
if __name__=='__main__':unittest.main()
