"""Finite desktop event-change requirements properties, not native execution."""
from pathlib import Path
import random
import sys
import unittest
HERE=Path(__file__).resolve().parent
if str(HERE)not in sys.path:sys.path.insert(0,str(HERE))
from desktop_event_reference import ChangeDetector,cursor,page

def initial(at='1'):return {'cursor':at,'resync_required':False,'events':[],'snapshot':{'id':'session','permissions':{'read':True}},'partial_segments':[]}
def delta(at='1',events=None,partials=None):return {'cursor':at,'resync_required':False,'events':events or[],'partial_segments':partials or[]}
def state(at='2'):return {'type':'session.state','session_id':'session','event_id':'evt_'+at,'cursor':at,'created':1,'state':'idle','completed':False,'version':2}
def partial():return {'segment_id':'partial','session_id':'session','track_id':'track','source_text':'fixture','revision':1,'source_revision':1,'start_ms':0,'end_ms':100,'is_final':False,'translated_text':None}
def ready():
    feed=ChangeDetector();p=feed.prepare(initial(),now=0);feed.commit(p,True);return feed

class DesktopEventReferenceTests(unittest.TestCase):
    def test_signed64_cursor_canonical_roundtrip_and_invalid_spelling(self):
        rng=random.Random(1801)
        for number in[0,1,9223372036854775807]+[rng.randrange(9223372036854775808)for _ in range(150)]:self.assertEqual(cursor(str(number)),number)
        for bad in('',True,0,1.0,'01','+1','1.0','1e2','1\n','9223372036854775808','１２'):
            with self.assertRaises(ValueError):cursor(bad)
    def test_page_validation_is_atomic_even_bad_last_event_and_cursor_cannot_jump(self):
        feed=ready();before=(feed.cursor,feed.had_volatile,feed.metadata_at)
        for value in(delta('3',[state('2'),{**state('3'),'session_id':'foreign'}]),delta('3'),delta('3',[state('2')]),delta('2',[{**state('2'),'completed':1}])):
            with self.assertRaises(ValueError):feed.prepare(value,now=1)
            self.assertEqual((feed.cursor,feed.had_volatile,feed.metadata_at),before)
    def test_full_snapshot_failure_never_advances_cursor_then_same_page_can_retry(self):
        feed=ready();p=feed.prepare(delta('2',[state()]),now=1);self.assertTrue(p.needs_snapshot)
        with self.assertRaises(ValueError):feed.commit(p,False)
        self.assertEqual(feed.cursor,'1');feed.abort(p);p=feed.prepare(delta('2',[state()]),now=2);feed.commit(p,True);self.assertEqual(feed.cursor,'2')
    def test_valid_quiet_delta_skips_full_snapshot_without_renewing_metadata_or_capture_authority(self):
        feed=ready()
        for second in range(1,15):
            p=feed.prepare(delta(),now=second);self.assertFalse(p.needs_snapshot);feed.commit(p);self.assertEqual(feed.metadata_at,0)
        p=feed.prepare(delta(),now=15);self.assertTrue(p.needs_snapshot);feed.commit(p,True);self.assertEqual(feed.metadata_at,15)
    def test_current_and_previous_volatile_force_refresh_including_clearing_projection(self):
        feed=ready();p=feed.prepare(delta(partials=[partial()]),now=1);self.assertTrue(p.needs_snapshot);feed.commit(p,True)
        p=feed.prepare(delta(),now=2);self.assertTrue(p.needs_snapshot);feed.commit(p,True)
        p=feed.prepare(delta(),now=3);self.assertFalse(p.needs_snapshot)
        for malformed in([partial(),partial()],None,[{**partial(),'revision':True}],[{**partial(),'event_id':'bad'}]):
            with self.assertRaises(ValueError):page({**delta(),'partial_segments':malformed},'session','1')
    def test_initial_zero_and_resync_snapshot_never_silently_skip_and_resync_can_lower(self):
        feed=ChangeDetector();p=feed.prepare(initial('0'),now=0);feed.commit(p,True)
        p=feed.prepare(initial('0'),now=1);self.assertTrue(p.needs_snapshot);feed.commit(p,True)
        feed=ready();value={**initial('0'),'resync_required':True};p=feed.prepare(value,now=2);feed.commit(p,True);self.assertEqual(feed.cursor,'0')
        with self.assertRaises(ValueError):page({**delta(),'resync_required':True},'session','1')
    def test_reset_and_replaced_proposal_prevent_old_commit_or_snapshot_clock_rewind(self):
        feed=ready();old=feed.prepare(delta('2',[state()]),now=1);feed.reset()
        with self.assertRaises(ValueError):feed.commit(old,True)
        self.assertEqual(feed.cursor,'0');p=feed.prepare(initial(),now=5);new=feed.prepare(initial(),now=6)
        with self.assertRaises(ValueError):feed.commit(p,True)
        feed.commit(new,True)
        with self.assertRaises(ValueError):feed.prepare(delta(),now=5)
    def test_bounded_draft_marker_is_trigger_only_not_native_translation_draft_validation(self):
        feed=ready();p=feed.prepare({**delta(),'translation_drafts':[{'source_text':'unrendered marker'}]},now=1);self.assertTrue(p.needs_snapshot)
        self.assertFalse(hasattr(p.summary,'source_text'));self.assertEqual(p.summary.count,0)
        for bad in('notarray',[{}]*65):
            with self.assertRaises(ValueError):page({**delta(),'translation_drafts':bad},'session','1')
    def test_late_actual_snapshot_volatile_forces_clear_without_skipping_cursor(self):
        feed=ready();proposal=feed.prepare(delta(),now=15)
        self.assertTrue(proposal.needs_snapshot);feed.commit(proposal,True,snapshot_volatile=True)
        self.assertEqual(feed.cursor,'1');self.assertTrue(feed.had_volatile)
        clear=feed.prepare(delta(),now=16);self.assertTrue(clear.needs_snapshot);feed.commit(clear,True,snapshot_volatile=False)
        self.assertFalse(feed.had_volatile);quiet=feed.prepare(delta(),now=17);self.assertFalse(quiet.needs_snapshot);feed.commit(quiet)
        feed.remember_snapshot(18,True);manual_clear=feed.prepare(delta(),now=19);self.assertTrue(manual_clear.needs_snapshot)
        self.assertEqual(feed.cursor,'1');feed.commit(manual_clear,True,snapshot_volatile=False)
        self.assertFalse(feed.had_volatile)
        with self.assertRaises(ValueError):page({**initial('0'),'resync_required':False},'session','1')
if __name__=='__main__':unittest.main()
