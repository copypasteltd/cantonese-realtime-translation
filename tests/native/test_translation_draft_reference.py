"""Finite optional-draft properties; no native parser/SDK/model/audio execution."""
from copy import deepcopy
from pathlib import Path
import random
import sys
import unittest
HERE=Path(__file__).resolve().parent
if str(HERE)not in sys.path:sys.path.insert(0,str(HERE))
from translation_draft_reference import project,DraftProjectionReference

def source(**patch):return {'session_id':'session','track_id':'track','segment_id':'segment','revision':7,'source_revision':7,'start_ms':10,'end_ms':500,'source_text':'甲乙丙丁原文尚在增加','translated_text':None,'is_final':False,**patch}
def candidate(**patch):return {'session_id':'session','track_id':'track','segment_id':'segment','source_revision':7,'revision':2,'start_ms':10,'end_ms':500,'source_text':'甲乙丙丁','translated_text':'合成候选译文','is_final':False,'kind':'translation-draft','source_basis':'observed-prefix','model_profile_version':'fixture-profile',**patch}
def snapshot(**patch):return {'id':'session','tracks':[{'id':'track'}],'segments':[],'partial_segments':[source()],'translation_drafts':[candidate()],**patch}

class TranslationDraftReferenceTests(unittest.TestCase):
    def test_01_valid_prefix_and_maxwait_publication_revision_is_not_source_revision(self):
        for basis in('observed-prefix','max-wait'):
            for revision in(1,2,7,9007199254740991):
                row=candidate(source_basis=basis,revision=revision);self.assertEqual(project(snapshot(translation_drafts=[row])),[row])
        original=snapshot();copy=project(original);original['translation_drafts'][0]['translated_text']='changed';self.assertEqual(copy[0]['translated_text'],'合成候选译文')
    def test_02_exact_fields_actual_types_safe_bounds_and_literal_text(self):
        for patch in({'source_revision':True},{'revision':'2'},{'revision':0},{'start_ms':-1},{'end_ms':7200001},{'is_final':0},{'kind':'final'},{'source_basis':'stable'},{'event_id':'evt_1'},{'epoch':3},{'translated_text':''},{'source_text':'x\u200b'},{'translated_text':'x\x00'},{'translated_text':'x'*2001}):
            with self.subTest(patch=patch),self.assertRaises(ValueError):project(snapshot(translation_drafts=[candidate(**patch)]))
        for missing in candidate():
            row=candidate();del row[missing]
            with self.assertRaises(ValueError):project(snapshot(translation_drafts=[row]))
        row=candidate(translated_text='  原样\t换行\n𠮷  ');self.assertEqual(project(snapshot(translation_drafts=[row]))[0]['translated_text'],row['translated_text'])
        self.assertEqual(project(snapshot(translation_drafts=[candidate(translated_text='x\u0085y')]))[0]['translated_text'],'x\u0085y')
        for code in range(0x1C,0x20):
            with self.assertRaises(ValueError):project(snapshot(translation_drafts=[candidate(translated_text='x'+chr(code))]))
    def test_03_all_rows_validate_before_filtering_or_atomic_publication(self):
        state=DraftProjectionReference();self.assertTrue(state.accept(state.ticket(),snapshot()));before=deepcopy(state.drafts)
        bad=candidate(track_id='unknown',segment_id='finalized',source_revision=1,translated_text='\ud800')
        with self.assertRaises(ValueError):state.accept(state.ticket(),snapshot(translation_drafts=[candidate(),bad]))
        self.assertEqual(state.drafts,before)
        with self.assertRaises(ValueError):project(snapshot(translation_drafts=[candidate(),candidate(revision=3)]))
    def test_04_detached_scope_revision_time_or_prefix_is_suppressed_but_malformed_rejects(self):
        for patch in({'segment_id':'different'},{'source_revision':8},{'start_ms':11},{'end_ms':499},{'source_text':'不相干前缀'}):self.assertEqual(project(snapshot(translation_drafts=[candidate(**patch)])),[])
        for patch in({'session_id':'foreign'},{'track_id':'other'}):
            with self.assertRaises(ValueError):project(snapshot(translation_drafts=[candidate(**patch)]))
    def test_05_literal_unicode_prefix_does_not_accept_canonical_equivalent_replacement(self):
        nfd=source(source_text='e\u0301 original');nfc=candidate(source_text='é',translated_text='candidate')
        self.assertEqual(project(snapshot(partial_segments=[nfd],translation_drafts=[nfc])),[])
        exact=candidate(source_text='e\u0301');self.assertEqual(project(snapshot(partial_segments=[nfd],translation_drafts=[exact])),[exact])
    def test_06_final_precedence_uses_all_durable_rows_not_only_last_rendered_200(self):
        rows=[{'id':'segment','track_id':'track'}]+[{'id':'s'+str(i),'track_id':'track'}for i in range(9999)]
        self.assertEqual(project(snapshot(segments=rows,translation_drafts=[candidate(revision=9007199254740991)])),[])
        self.assertEqual(project(snapshot(partial_segments=[])),[])
        for changes in ({'completed':True},{'state':'draining'},{'state':'ended'},{'state':'other'}):self.assertEqual(project(snapshot(**changes)),[])
        for changes in ({'completed':1},{'state':None},{'completed':None}):
            with self.assertRaises(ValueError):project(snapshot(**changes))
        # Even terminal snapshots must reject malformed candidates before suppression.
        with self.assertRaises(ValueError):project(snapshot(completed=True,translation_drafts=[candidate(translated_text='')]))
    def test_07_omission_clear_stop_and_stale_identity_never_modify_durable_history(self):
        state=DraftProjectionReference();old=state.ticket();state.accept(old,snapshot(segments=[{'id':'other','track_id':'track'}]));durable=deepcopy(state.durable)
        self.assertTrue(state.volatile());state.drop_live();self.assertFalse(state.volatile());self.assertEqual(state.durable,durable)
        state.accept(old,snapshot());omitted=snapshot();del omitted['translation_drafts'];state.accept(old,omitted);self.assertEqual(state.drafts,[])
        state.replace();self.assertFalse(state.accept(old,snapshot()));self.assertEqual(state.drafts,[])
        for malformed in(None,'rows',{},[candidate()]*65):
            with self.assertRaises(ValueError):project(snapshot(translation_drafts=malformed))
    def test_08_generated_literal_prefix_binding_and_source_revision_replacement(self):
        rng=random.Random(2032)
        for _ in range(150):
            text=''.join(rng.choice('甲乙丙丁𠮷é')for _ in range(rng.randrange(3,40)));cut=rng.randrange(1,len(text)+1)
            row=candidate(source_text=text[:cut]);snap=snapshot(partial_segments=[source(source_text=text)],translation_drafts=[row]);self.assertEqual(project(snap),[row])
            snap['partial_segments'][0]['source_revision']+=1;self.assertEqual(project(snap),[])
if __name__=='__main__':unittest.main()
