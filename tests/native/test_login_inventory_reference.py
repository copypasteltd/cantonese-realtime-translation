"""Independent finite login-credential model, no native/DOM/HTTP execution."""
from copy import deepcopy
from pathlib import Path
import random
import sys
import unittest
HERE=Path(__file__).resolve().parent
if str(HERE)not in sys.path:sys.path.insert(0,str(HERE))
from login_inventory_reference import LoginInventoryReference,login_page,password,revocation

def page(n=3):
    rows=[{'login_id':f'login_{i:04d}','kind':'cookie'if i%2==0 else'bearer','created_at':None if i==0 else 100+i,'expires_at':20000+i,'is_current':i==0}for i in range(n)]
    return {'logins':rows,'limit':50,'next_after':rows[-1]['login_id']if n==50 else None,'scope':'account_credentials','device_identity':'not_attested'}

def receipt(row):return {'ok':True,'revoked_login_id':row['login_id'],'requires_login':row['is_current'],'revoked_tracks':2,'scope':'selected_credential_only'}

class LoginInventoryReferenceTests(unittest.TestCase):
    def ready(self,which=0):
        model=LoginInventoryReference();model.replace();ticket=model.begin_load();model.accept(ticket,page());model.select(f'login_{which:04d}');return model
    def test_page_whitelist_unknown_creation_and_no_hardware_attestation(self):
        value=page();validated=login_page(value);self.assertIsNone(validated['logins'][0]['created_at']);self.assertEqual(validated['device_identity'],'not_attested')
        value['logins'][0]['login_id']='mutated';self.assertEqual(validated['logins'][0]['login_id'],'login_0000')
        for extra in('token','hash','csrf','ip','user_agent'):
            value=page();value['logins'][0][extra]='private'
            with self.assertRaises(ValueError):login_page(value)
    def test_generated_keyset_pages_replace_without_accumulation(self):
        rng=random.Random(1411)
        for _ in range(45):
            n=rng.randrange(201,510);rows=page(50)['logins'];allrows=[{**rows[i%50],'login_id':f'login_{i:06d}','is_current':i==0}for i in range(n)]
            after=None;seen=[];model=LoginInventoryReference();model.replace()
            for offset in range(0,n,50):
                current=allrows[offset:offset+50];value={**page(),'logins':current,'next_after':current[-1]['login_id']if offset+50<n else None}
                ticket=model.begin_load();self.assertTrue(model.accept(ticket,value,after));self.assertLessEqual(len(model.page['logins']),50);seen.extend(row['login_id']for row in model.page['logins']);after=value['next_after']
            self.assertEqual(seen,[row['login_id']for row in allrows])
    def test_schema_order_current_expiry_and_cursor_types_reject(self):
        for mutate in(lambda v:v['logins'].reverse(),lambda v:v['logins'][1].update(is_current=True),lambda v:v['logins'][0].update(expires_at=True),lambda v:v['logins'][0].update(created_at=999999),lambda v:v.update(next_after='login_0002'),lambda v:v.update(limit=True),lambda v:v.update(device_identity='verified_machine')):
            value=page();mutate(value)
            with self.assertRaises(ValueError):login_page(value)
        with self.assertRaises(ValueError):login_page(page(),'login_0000')
    def test_selection_requires_loaded_id_and_confirmation_resets_when_target_changes(self):
        model=self.ready();model.confirmed=True;model.password_text='temporary';model.select('login_0001');self.assertFalse(model.confirmed);self.assertEqual(model.password_text,'')
        with self.assertRaises(ValueError):model.select('unknown')
    def test_password_literal_and_scalar_bounds_no_normalization(self):
        value='  e\u0301 literal password  ';self.assertEqual(password(value),value);self.assertEqual(password('𠮷'*1024),'𠮷'*1024)
        for value in('',' ','\u0000x','\ud800','x'*1025):
            with self.assertRaises(ValueError):password(value)
    def test_submit_discards_password_and_never_records_secret_for_retry(self):
        model=self.ready(1);model.password_text='fixture current password';model.confirmed=True;ticket,row=model.submit()
        self.assertEqual(model.password_text,'');self.assertNotIn('fixture current password',repr(model.posts));self.assertTrue(model.needs_refresh)
        with self.assertRaises(ValueError):model.submit()
        self.assertEqual(len(model.posts),1)
    def test_current_self_success_wins_cancel_but_never_replacement_login(self):
        model=self.ready();model.password_text='fixture current';model.confirmed=True;ticket,row=model.submit();model.cancel();account=model.account
        self.assertTrue(model.completed(ticket,row,receipt(row)));self.assertGreater(model.account,account);self.assertIsNone(model.page)
        model=self.ready();model.password_text='fixture current';model.confirmed=True;ticket,row=model.submit();model.replace();new=model.account
        self.assertFalse(model.completed(ticket,row,receipt(row)));self.assertEqual(model.account,new)
    def test_other_login_success_and_wrong_password_preserve_current_account(self):
        model=self.ready(1);model.password_text='fixture current';model.confirmed=True;ticket,row=model.submit();account=model.account
        self.assertTrue(model.completed(ticket,row,receipt(row)));self.assertEqual(model.account,account);self.assertIsNone(model.page)
        model=self.ready(1);model.password_text='wrong fixture';model.confirmed=True;ticket,row=model.submit();account=model.account
        self.assertTrue(model.rejected(ticket,403));self.assertEqual(model.account,account);self.assertEqual(model.password_text,'')
    def test_receipt_target_requireslogin_actual_bool_and_counts_are_not_coerced(self):
        row=page()['logins'][0]
        for patch in({'revoked_login_id':'other'},{'requires_login':False},{'requires_login':1},{'revoked_tracks':True},{'revoked_tracks':-1},{'scope':'all_credentials'},{'ok':1}):
            with self.assertRaises(ValueError):revocation({**receipt(row),**patch},row['login_id'],True)
    def test_old_result_or_release_cannot_repopulate_or_unlock_new_owned_request(self):
        model=self.ready();old=model.begin_load();model.replace();current=model.begin_load();self.assertFalse(model.accept(old,page()));model.release(old);self.assertEqual(model.busy_owner,current)
        model.release(current);self.assertIsNone(model.busy_owner)
if __name__=='__main__':unittest.main()
