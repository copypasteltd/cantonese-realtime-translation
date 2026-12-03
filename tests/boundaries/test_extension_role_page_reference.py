"""Finite extension page-capability invariants; no Chrome/network/timer execution."""
from pathlib import Path
import random
import sys
import unittest
HERE=Path(__file__).resolve().parent
if str(HERE)not in sys.path:sys.path.insert(0,str(HERE))
from extension_role_page_reference import RolePageReference

def row(role='viewer',version=3):return {'user_id':'user','role':role,'version':version}

class ExtensionRolePageReferenceTests(unittest.TestCase):
    def test_01_initial_expiry_is_minimum_of_original_cap_auth_and_content(self):
        for auth,content in((900000,900000),(120000,900000),(900000,100001)):
            flow=RolePageReference();cap=flow.initial(100000,auth=auth,content=content);self.assertEqual(cap.expires,min(400000,auth,content))
    def test_02_generated_page_flips_rotate_tokens_without_renewing_original_deadline(self):
        rng=random.Random(2234)
        for _ in range(80):
            flow=RolePageReference();initial=flow.initial(1000);now=1000;tokens={initial.token}
            for index in range(rng.randrange(1,20)):
                cap=flow.cap;now+=rng.randrange(1,1000);op=flow.begin(cap.token,cap.pin,cap.next,'req'+str(index),now)
                self.assertTrue(flow.publish(op,now,rows=[row()],next_cursor=str((index+2)*20)));self.assertLessEqual(flow.cap.expires,initial.expires)
                self.assertNotIn(flow.cap.token,tokens);tokens.add(flow.cap.token)
    def test_03_old_wrong_card_token_pin_or_arbitrary_cursor_never_consumes_current_cap(self):
        flow=RolePageReference();cap=flow.initial(1000)
        for token,pin,after in(('wrong',cap.pin,'20'),(cap.token,'b'*64,'20'),(cap.token,cap.pin,'19'),(cap.token,cap.pin,'0')):
            with self.assertRaises(ValueError):flow.begin(token,pin,after,'request',1001)
            self.assertIs(flow.cap,cap);self.assertFalse(flow.blocked);self.assertIsNone(flow.pending)
    def test_04_previous_zero_is_valid_continuation_only_with_current_pin_and_token(self):
        flow=RolePageReference();first=flow.initial(1000);op=flow.begin(first.token,first.pin,'20','request-next',1001);flow.publish(op,1002,rows=[row()],next_cursor='40',previous='0')
        next_cap=flow.cap;op=flow.begin(next_cap.token,next_cap.pin,'0','request-previous',1003);self.assertTrue(flow.publish(op,1004,rows=[row('collector',9)],next_cursor='20',previous=None));self.assertEqual(flow.cap.after,'0');self.assertEqual(flow.cap.pin,first.pin)
    def test_05_failed_flip_blocks_save_and_does_not_replace_typed_draft(self):
        flow=RolePageReference();cap=flow.initial(1000);flow.draft={'user':'copyable','role':'controller','action':'revoke'};op=flow.begin(cap.token,cap.pin,'20','next',1001);flow.failed(op)
        self.assertEqual(flow.draft,{'user':'copyable','role':'controller','action':'revoke'});self.assertIsNone(flow.cap)
        with self.assertRaises(ValueError):flow.expected('user','viewer',1002)
    def test_06_old_cancel_and_old_expiry_callback_cannot_clear_rotated_successor(self):
        flow=RolePageReference();old=flow.initial(1000);op=flow.begin(old.token,old.pin,'20','next',1001);flow.publish(op,1002,rows=[row()],next_cursor='40');current=flow.cap
        self.assertFalse(flow.cancel(old.request,old.token));self.assertFalse(flow.cancel(op.request,old.token));self.assertIs(flow.cap,current)
        self.assertTrue(flow.cancel(current.request,current.token));self.assertIsNone(flow.cap)
    def test_07_replacement_scope_blocks_old_page_success_and_finally(self):
        flow=RolePageReference();old=flow.initial(1000);op=flow.begin(old.token,old.pin,'20','next',1001);flow.reset();new=flow.initial(1002)
        self.assertFalse(flow.publish(op,1003,rows=[row()],next_cursor='40'));flow.failed(op);self.assertIs(flow.cap,new);self.assertFalse(flow.blocked)
    def test_08_flip_preserves_fields_resets_confirmation_and_uses_current_tuple_cas_only(self):
        flow=RolePageReference();cap=flow.initial(1000);flow.draft={'user':'user','role':'viewer','action':'revoke'};flow.confirm=True
        op=flow.begin(cap.token,cap.pin,'20','next',1001);flow.publish(op,1002,rows=[row('collector',9)],next_cursor='40')
        self.assertEqual(flow.draft,{'user':'user','role':'viewer','action':'revoke'});self.assertFalse(flow.confirm);self.assertEqual(flow.expected('user','viewer',1003),0);self.assertEqual(flow.expected('user','collector',1003),9)
        flow.saved(1003)
        with self.assertRaises(ValueError):flow.expected('user','collector',1004)
if __name__=='__main__':unittest.main()
