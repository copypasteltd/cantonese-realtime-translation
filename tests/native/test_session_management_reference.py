"""Independent finite session-management oracle tests; not any client runtime."""
from copy import deepcopy
from pathlib import Path
import random
import sys
import unittest
HERE=Path(__file__).resolve().parent
if str(HERE)not in sys.path:sys.path.insert(0,str(HERE))
from session_management_reference import SessionManagementReference,roles,terms,role_patch,glossary_patch,retention_patch

class SessionManagementReferenceTests(unittest.TestCase):
    def test_role_get_integer_and_post_bool_are_checked_separately_and_normalized(self):
        row={'user_id':'member','role':'viewer','revoked':1,'version':2}
        self.assertIs(roles({'roles':[row]})['roles'][0]['revoked'],True)
        with self.assertRaises(ValueError):roles({'roles':[{**row,'revoked':True}]})
        self.assertIs(roles({'role':{**row,'revoked':False}},saved=True)['roles'][0]['revoked'],False)
        with self.assertRaises(ValueError):roles({'role':row},saved=True)
    def test_role_compound_version_and_explicit_confirmation_do_not_infer_admin_authority(self):
        document={'roles':[{'user_id':'member','role':'viewer','revoked':False,'version':2}]}
        self.assertEqual(role_patch(document,'member','viewer',True,True),{'user_id':'member','role':'viewer','revoked':True,'expected_version':2})
        self.assertEqual(role_patch(document,'member','collector',False,True)['expected_version'],0)
        for role,confirm in(('owner',True),('viewer',False),('viewer',1)):
            with self.assertRaises(ValueError):role_patch(document,'member',role,True,confirm)
    def test_null_inheritance_empty_override_and_literal_unicode_remain_distinct(self):
        doc={'version':7};self.assertIsNone(glossary_patch(doc,None)['entries']);self.assertEqual(glossary_patch(doc,[])['entries'],[])
        entries=[{'source':' ＡＢＣ ','target':'保留原样'},{'source':'e\u0301','target':'组合'}]
        self.assertEqual(glossary_patch(doc,entries),{'expected_version':7,'entries':entries,'allow_active':False})
        self.assertEqual(entries[0]['source'],' ＡＢＣ ')
    def test_glossary_collision_control_scalar_and_total_budgets(self):
        for entries in ([{'source':'Ａ','target':'一'},{'source':'a','target':'二'}],[{'source':'ß','target':'一'},{'source':'SS','target':'二'}],[{'source':'x\u200b','target':'y'}],[{'source':'x'*81,'target':'y'}],[{'source':str(i),'target':'x'}for i in range(51)]):
            with self.assertRaises(ValueError):terms(entries)
        self.assertEqual(terms([{'source':'𠮷'*80,'target':'保留'}])[0]['source'],'𠮷'*80)
    def test_policy_patch_uses_loaded_policy_version_and_zero_is_not_missing(self):
        doc={'version':19,'expired':False,'accessible':True}
        self.assertEqual(retention_patch(doc,0),{'retention_days':0,'expected_version':19})
        for value in(True,0.0,-1,366,'0'):
            with self.assertRaises(ValueError):retention_patch(doc,value)
        with self.assertRaises(ValueError):retention_patch({**doc,'expired':True,'accessible':False},30)
    def test_conflict_and_uncertain_submission_preserve_copyable_draft_and_never_retry(self):
        model=SessionManagementReference();model.select('t','s');ticket=model.begin('glossary');model.loaded(ticket,{'version':2,'entries':None})
        model.draft={'entries':[{'source':'未保存','target':'草稿'}]};before=deepcopy(model.draft)
        model.submit({'expected_version':2,'entries':model.draft['entries']});model.rejected(ticket,409)
        self.assertEqual(model.draft,before);self.assertEqual(model.document['version'],2);self.assertEqual(len(model.posts),1)
        with self.assertRaises(ValueError):model.submit({'expected_version':2,'entries':[]})
    def test_generated_identity_replacements_reject_old_documents_denials_and_busy_release(self):
        rng=random.Random(1325)
        for _ in range(100):
            model=SessionManagementReference();model.select('A','one');old=model.begin('roles')
            for __ in range(rng.randrange(1,7)):model.select('B','two')
            new=model.begin('retention');self.assertFalse(model.loaded(old,{'private':'old'}));self.assertFalse(model.rejected(old,401));model.release(old)
            self.assertEqual(model.busy,new);self.assertIsNone(model.document)
    def test_current_401_and_resource_denial_win_operation_cancel_but_not_replacement_identity(self):
        model=SessionManagementReference();model.select('t','s');old=model.begin('roles');model.begin('retention')
        self.assertTrue(model.rejected(old,401));self.assertIsNone(model.session)
        model.select('t','s');old=model.begin('roles');model.begin('glossary');self.assertTrue(model.rejected(old,403));self.assertIsNone(model.document)
        model.select('B','new');self.assertFalse(model.rejected(old,403));self.assertEqual(model.session,'new')
    def test_normal_metadata_poll_does_not_replace_user_draft_or_loaded_version(self):
        model=SessionManagementReference();model.select('t','s');ticket=model.begin('retention');model.loaded(ticket,{'version':8,'retention_days':30})
        model.draft['retention_days']=0;model.metadata();self.assertEqual(model.draft['retention_days'],0);self.assertEqual(model.document['version'],8)
        model.clear();self.assertIsNone(model.document);self.assertIsNone(model.draft)
    def test_missing_load_nonidle_wrong_rights_or_reload_state_never_mints_an_automatic_post(self):
        model=SessionManagementReference();model.select('t','s')
        with self.assertRaises(ValueError):model.submit({})
        ticket=model.begin('roles');model.loaded(ticket,{'roles':[]})
        for args in({'allowed':False},{'idle':False}):
            with self.assertRaises(ValueError):model.submit({},**args)
        self.assertEqual(model.posts,[])
if __name__=='__main__':unittest.main()
