"""Independent synthetic content/CAS lifecycle reference, NOT C#/Swift execution."""
from copy import deepcopy
from pathlib import Path
import random
import sys
import unittest
HERE=Path(__file__).resolve().parent
if str(HERE)not in sys.path:sys.path.insert(0,str(HERE))
from transcript_content_reference import ContentReferenceError,TranscriptContentReference,effective_baseline,edit_patch


def history(version=0):
    return {'session_id':'session','segment_id':'segment','edit_version':version,
            'machine':{'source_text':'机器原稿','translated_text':'机器译文','revision':2},
            'history':[{'id':7,'segment_id':'segment','source_text':'机器原稿','translated_text':None}],
            'human_edits':[]if version==0 else[{'edit_version':version,'source_text':'人工覆写','translated_text':None}]}


class TranscriptContentReferenceTests(unittest.TestCase):
    def ready(self):
        model=TranscriptContentReference();model.replace('workspace','session');ticket=model.select('segment')
        self.assertTrue(model.load(ticket,history()));return model,ticket

    def test_only_changed_text_fields_enter_cas_payload_not_machine_field_copies(self):
        baseline=effective_baseline(history())
        self.assertEqual(edit_patch(baseline,'人工改稿','机器译文'),{'expected_edit_version':0,'source_text':'人工改稿'})
        self.assertEqual(edit_patch(baseline,'机器原稿','人工译文','用户说明'),{'expected_edit_version':0,'translated_text':'人工译文','reason':'用户说明'})
        self.assertEqual(history()['machine']['source_text'],'机器原稿')

    def test_effective_baseline_keeps_prior_human_override_and_machine_fallback(self):
        value=history(3);baseline=effective_baseline(value)
        self.assertEqual(baseline,{'edit_version':3,'source_text':'人工覆写','translated_text':'机器译文'})
        self.assertEqual(edit_patch(baseline,'人工覆写','改译'),{'expected_edit_version':3,'translated_text':'改译'})

    def test_noop_reasononly_blank_invalid_unicode_and_overflow_are_rejected(self):
        baseline=effective_baseline(history())
        for source,translation,reason in [('机器原稿','机器译文','reason'),('','机器译文',''),('\u200b','机器译文',''),('\ud800','机器译文',''),('x'*20001,'机器译文',''),('改','机器译文','x'*1001)]:
            with self.subTest(source=repr(source)[:30]),self.assertRaises(ContentReferenceError):edit_patch(baseline,source,translation,reason)
        for version in(True,-1,2147483647,1.0):
            with self.assertRaises(ContentReferenceError):edit_patch({**baseline,'edit_version':version},'改','机器译文')

    def test_literal_unicode_whitespace_and_format_characters_are_not_silently_rewritten(self):
        baseline=effective_baseline(history());text='粵語𠮷\n e\u0301\t%_!\u200b'
        self.assertEqual(edit_patch(baseline,text,'机器译文')['source_text'],text)
        self.assertEqual(edit_patch(baseline,'甲'*20000,'机器译文')['source_text'],'甲'*20000)

    def test_conflict_keeps_draft_and_version_and_never_retries_or_assumes_success(self):
        model,ticket=self.ready();model.draft['source_text']='用户未保存草稿';before=deepcopy(model.draft)
        self.assertEqual(model.submit(ticket)['expected_edit_version'],0)
        self.assertTrue(model.rejected(ticket,409));self.assertEqual(model.draft,before);self.assertEqual(model.baseline['edit_version'],0)
        self.assertEqual(len(model.posts),1)
        with self.assertRaises(ContentReferenceError):model.submit(ticket)
        self.assertEqual(len(model.posts),1)
        reload=model.select('segment');self.assertTrue(model.load(reload,history(2)));self.assertFalse(model.conflict)

    def test_generated_account_session_or_segment_replacement_rejects_old_history_and_error(self):
        rng=random.Random(609)
        for _ in range(120):
            model,ticket=self.ready()
            for __ in range(rng.randrange(1,8)):model.replace('new-workspace','new-session');model.select('new-segment')
            before=model.ticket();self.assertFalse(model.load(ticket,history()));self.assertFalse(model.rejected(ticket,409))
            self.assertFalse(model.rejected(ticket,401));self.assertEqual(model.ticket(),before)
            self.assertIsNone(model.history);self.assertIsNone(model.draft)

    def test_current_401_precedes_display_serial_but_old_identity_cannot_clear_replacement(self):
        model,ticket=self.ready();model.select('other-segment')
        self.assertTrue(model.rejected(ticket,401));self.assertIsNone(model.session);self.assertIsNone(model.draft)
        model.replace('B','B-session');self.assertFalse(model.rejected(ticket,401));self.assertEqual(model.session,'B-session')

    def test_background_metadata_never_overwrites_typing_and_old_busy_release_cannot_unlock_new(self):
        model,ticket=self.ready();model.draft['source_text']='typing';model.update_metadata();self.assertEqual(model.draft['source_text'],'typing')
        new=model.select('next');model.release(ticket);self.assertEqual(model.busy_owner,new)
        model.release(new);self.assertIsNone(model.busy_owner)

    def test_search_page_replaces_rows_and_preserves_literal_query_and_bounded_offset(self):
        model,ticket=self.ready();model.rows=[{'id':'old'}]
        query='%_!\n粤語'
        self.assertTrue(model.searched(ticket,query,50,[{'id':'new'}]));self.assertEqual(model.rows,[{'id':'new'}]);self.assertEqual(model.query,query)
        for query,offset,rows in[(' ',0,[]),('x'*501,0,[]),('x',-1,[]),('x',True,[]),('x',1000001,[]),('x',0,[{}]*51)]:
            with self.assertRaises(ContentReferenceError):model.searched(ticket,query,offset,rows)

    def test_write_requires_loaded_version_current_rights_idle_and_not_expired(self):
        for denied in({'allowed':False},{'active':True},{'expired':True}):
            model,ticket=self.ready();model.draft['source_text']='改'
            with self.assertRaises(ContentReferenceError):model.submit(ticket,**denied)
            self.assertEqual(model.posts,[])
        model,ticket=self.ready();model.select('unloaded')
        with self.assertRaises(ContentReferenceError):model.submit(model.ticket())


if __name__=='__main__':unittest.main()
