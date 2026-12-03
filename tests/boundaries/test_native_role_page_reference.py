"""Finite native role-page assertions only; does not execute native decoders/clients."""
from copy import deepcopy
from pathlib import Path
import random
import sys
import unittest
HERE=Path(__file__).resolve().parent
if str(HERE)not in sys.path:sys.path.insert(0,str(HERE))
from native_role_page_reference import NativeRolePages,read_page

def page(after='0',next_cursor='60',previous=None,start=3):
    cursors=[str(start+i*3)for i in range(20)]
    return {'roles':[{'user_id':'u'+str(start+i),'role':'viewer','revoked':0,'version':i+1}for i in range(20)],'directory_page':{'kind':'roles','tenant_id':'team','session_id':'session','version':'a'*64,'page_size':20,'after':after,'next':next_cursor,'previous':previous,'row_cursors':cursors}}

class NativeRolePageReferenceTests(unittest.TestCase):
    def test_01_model_wholepage_scope_and_late_row_faults_never_partially_publish(self):
        flow=NativeRolePages();original=flow.initial(page(),1000);op=flow.begin(original,'next',1001);bad=page('60','120','0',63);bad['roles'][-1]['revoked']=True
        with self.assertRaises(ValueError):flow.publish(op,bad,1002)
        self.assertIs(flow.loaded,original);self.assertTrue(flow.blocked)
        for change in({'kind':'members'},{'tenant_id':'other'},{'session_id':'other'},{'after':'00'},{'page_size':True},{'version':'A'*64},{'extra':0}):
            value=page();value['directory_page'].update(change)
            with self.assertRaises(ValueError):read_page(value)
    def test_02_canonical_cursor_bounds_and_aligned_sparse_rows_are_exact(self):
        for raw in('','00','+1','-1','1.0','1e1','１','1\n','9007199254740992',1,True,None):
            value=page();value['directory_page']['row_cursors'][-1]=raw
            with self.assertRaises(ValueError):read_page(value)
        value=page();self.assertEqual(len(read_page(value)['rows']),20)
        for edits in(lambda m:m['row_cursors'].pop(),lambda m:m['row_cursors'].__setitem__(1,'3'),lambda m:m.update(next='59')):
            value=page();edits(value['directory_page'])
            with self.assertRaises(ValueError):read_page(value)
    def test_03_original_deadline_does_not_renew_during_generated_forward_flips(self):
        rng=random.Random(2335)
        for _ in range(70):
            flow=NativeRolePages();loaded=flow.initial(page(),1000);now=1000
            for index in range(rng.randrange(1,20)):
                old=flow.loaded;op=flow.begin(old,'next',now+1);after=old.document['page']['next'];start=int(after)+3;next_cursor=str(start+57);now+=50
                self.assertTrue(flow.publish(op,page(after,next_cursor,'0',start),now));self.assertLessEqual(flow.loaded.deadline,loaded.deadline)
    def test_04_previous_zero_retains_original_pin_and_current_loaded_object(self):
        flow=NativeRolePages();old=flow.initial(page(),1000);op=flow.begin(old,'next',1001);flow.publish(op,page('60','120','0',63),1002);current=flow.loaded;op=flow.begin(current,'previous',1003)
        self.assertEqual(op.after,'0');self.assertTrue(flow.publish(op,page(),1004));self.assertEqual(flow.loaded.deadline,old.deadline)
        with self.assertRaises(ValueError):flow.begin(old,'next',1005)
        self.assertFalse(flow.blocked)
    def test_05_wrong_card_old_object_or_disallowed_direction_does_not_disturb_successor(self):
        flow=NativeRolePages();old=flow.initial(page(),1000);flow.reset();current=flow.initial(page(),1001)
        for loaded,direction in((old,'next'),(current,'arbitrary')):
            with self.assertRaises(ValueError):flow.begin(loaded,direction,1002)
            self.assertIs(flow.loaded,current);self.assertIsNone(flow.pending);self.assertFalse(flow.blocked)
    def test_06_page_failure_preserves_copyable_draft_and_old_display_but_requires_reload(self):
        flow=NativeRolePages();old=flow.initial(page(),1000);flow.draft={'user':'typed','role':'collector','revoked':True};flow.confirm=True;op=flow.begin(old,'next',1001);flow.fail(op)
        self.assertIs(flow.loaded,old);self.assertEqual(flow.draft,{'user':'typed','role':'collector','revoked':True});self.assertTrue(flow.confirm)
        with self.assertRaises(ValueError):flow.expected('u3','viewer',1002)
    def test_07_reset_fences_old_success_failure_and_pending_release(self):
        flow=NativeRolePages();old=flow.initial(page(),1000);op=flow.begin(old,'next',1001);flow.reset();current=flow.initial(page(),1002)
        self.assertFalse(flow.publish(op,page('60','120','0',63),1003));flow.fail(op);self.assertIs(flow.loaded,current);self.assertFalse(flow.blocked)
    def test_08_new_page_rebinds_tuple_cas_only_resets_confirmation_and_shorter_content_expiry(self):
        flow=NativeRolePages();old=flow.initial(page(),1000);flow.draft={'user':'u3','role':'viewer','revoked':True};flow.confirm=True;op=flow.begin(old,'next',1001)
        value=page('60','120','0',63);value['roles'][0].update(user_id='u3',role='collector',version=9);flow.publish(op,value,1002,content=2000)
        self.assertFalse(flow.confirm);self.assertEqual(flow.draft,{'user':'u3','role':'viewer','revoked':True});self.assertEqual(flow.expected('u3','viewer',1003),0);self.assertEqual(flow.expected('u3','collector',1003),9);self.assertEqual(flow.loaded.deadline,2000)
        with self.assertRaises(ValueError):flow.expected('u3','collector',2000)
if __name__=='__main__':unittest.main()
