"""Finite properties for mobile event/final-read interleavings. Never native/runtime evidence."""
from pathlib import Path
import random
import sys
import unittest
HERE=Path(__file__).resolve().parent
if str(HERE)not in sys.path:sys.path.insert(0,str(HERE))
from mobile_event_reference import MobileEventFlow

def first(cursor='1'):return {'events':[],'cursor':cursor,'resync_required':False,'snapshot':{'id':'session','permissions':{'read':True}}}
def quiet(cursor='1',partials=None):return {'events':[],'cursor':cursor,'resync_required':False,'partial_segments':partials or[]}
def partial():return {'session_id':'session','track_id':'track','segment_id':'partial','revision':1,'source_revision':1,'start_ms':0,'end_ms':100,'source_text':'synthetic','is_final':False,'translated_text':None}
def state(cursor='2'):return {'type':'session.state','session_id':'session','event_id':'evt_'+cursor,'cursor':cursor,'created':0,'state':'live','completed':False,'version':2}
def initialized():
    flow=MobileEventFlow();flow.replace();flow.start();ticket=flow.begin();proposal=flow.event_page(ticket,first(),0);flow.publish(ticket,proposal,now=0);flow.settle(ticket);return flow

class MobileEventFlowTests(unittest.TestCase):
    def test_01_quiet_delta_keeps_permission_age_and_capture_barrier_until_real_metadata_due(self):
        flow=initialized();flow.capture_fresh=False;published=flow.metadata_publications
        for second in range(1,15):
            ticket=flow.begin();proposal=flow.event_page(ticket,quiet(),second);self.assertFalse(proposal.needs_snapshot);flow.settle(ticket)
        self.assertEqual(flow.metadata_publications,published);self.assertFalse(flow.capture_fresh);self.assertEqual(flow.actual_gets,1)
        ticket=flow.begin();proposal=flow.event_page(ticket,quiet(),15);self.assertTrue(proposal.needs_snapshot);flow.publish(ticket,proposal,now=15)
        self.assertEqual(flow.metadata_publications,published+1);self.assertTrue(flow.capture_fresh)
    def test_02_stop_invalidates_old_proposal_and_final_waits_for_exact_singleflight_owner(self):
        flow=initialized();old=flow.begin();proposal=flow.event_page(old,{**quiet('2'),'events':[state()]},1);flow.stop()
        self.assertFalse(flow.publish(old,proposal,True,1));self.assertIsNone(flow.request_final());final=flow.settle(old)
        self.assertIsNotNone(final);self.assertEqual(final.kind,'final');self.assertEqual(flow.final_gets,1)
        self.assertIsNone(flow.settle(old));self.assertEqual(flow.slot,final);self.assertTrue(flow.publish(final,volatile=True,now=2));self.assertFalse(flow.rendered_partial)
    def test_03_actual_snapshot_partial_arrives_after_empty_event_and_forces_next_clear(self):
        flow=initialized();ticket=flow.begin();proposal=flow.event_page(ticket,quiet(),15);flow.publish(ticket,proposal,True,15);flow.settle(ticket)
        self.assertTrue(flow.rendered_partial);ticket=flow.begin();proposal=flow.event_page(ticket,quiet(),16);self.assertTrue(proposal.needs_snapshot)
        flow.publish(ticket,proposal,False,16);flow.settle(ticket);self.assertFalse(flow.rendered_partial);ticket=flow.begin();self.assertFalse(flow.event_page(ticket,quiet(),17).needs_snapshot)
    def test_04_failed_snapshot_does_not_advance_original_cursor_or_publish_partial_success(self):
        flow=initialized();ticket=flow.begin();proposal=flow.event_page(ticket,{**quiet('2'),'events':[state()]},1);self.assertEqual(flow.detector.cursor,'1')
        flow.fail_snapshot(ticket,proposal);flow.settle(ticket);self.assertEqual(flow.detector.cursor,'1');self.assertEqual(flow.metadata_publications,1)
        next_ticket=flow.begin();proposal=flow.event_page(next_ticket,{**quiet('2'),'events':[state()]},2);flow.publish(next_ticket,proposal,False,2);self.assertEqual(flow.detector.cursor,'2')
    def test_05_current401_survives_stop_serial_but_replacement_account_is_protected(self):
        flow=initialized();old=flow.begin();flow.stop();self.assertTrue(flow.denied(old,401));self.assertFalse(flow.active)
        flow=initialized();old=flow.begin();flow.replace();account=flow.account;self.assertFalse(flow.denied(old,401));self.assertEqual(flow.account,account)
    def test_06_current_resource403_survives_stop_but_never_clears_new_selection(self):
        flow=initialized();old=flow.begin();flow.stop();self.assertTrue(flow.denied(old,403));self.assertFalse(flow.capture_fresh)
        flow=initialized();old=flow.begin();flow.select();resource=flow.resource;self.assertFalse(flow.denied(old,403));self.assertEqual(flow.resource,resource)
    def test_07_manual_preflight_final_are_real_gets_and_automatic_stops_after_stop(self):
        flow=MobileEventFlow();flow.replace()
        self.assertIsNone(flow.begin())
        for kind in('manual','preflight','final'):
            ticket=flow.begin(kind);self.assertIsNotNone(ticket);self.assertTrue(flow.publish(ticket,volatile=False,now=1));flow.settle(ticket)
        self.assertEqual(flow.actual_gets,3);self.assertEqual(flow.events_gets,0)
        flow.start();flow.stop();self.assertIsNone(flow.begin());self.assertEqual(flow.events_gets,0)
    def test_08_generated_new_run_or_identity_rejects_old_page_and_finally_cannot_unlock_successor(self):
        rng=random.Random(1931)
        for _ in range(100):
            flow=initialized();old=flow.begin();flow.replace()if rng.randrange(2)else flow.select();flow.start();current=flow.begin()
            self.assertIsNone(flow.event_page(old,quiet(),1));self.assertIsNone(flow.settle(old));self.assertEqual(flow.slot,current);self.assertEqual(flow.detector.cursor,'0')
if __name__=='__main__':unittest.main()
