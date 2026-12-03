"""Session management wire fixtures: memory SQLite/no-socket ASGI; no model or client runtime."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import time
import unittest
from services.api.glossary import content_hash
from services.api.store import digest
_spec=importlib.util.spec_from_file_location('session_management_no_socket_fixture',Path(__file__).with_name('test_desktop_content_contract.py'))
_fixture=importlib.util.module_from_spec(_spec);_spec.loader.exec_module(_fixture)


class SessionManagementContractTests(unittest.TestCase):
    setUp=_fixture.DesktopContentContractTests.setUp
    send=_fixture.DesktopContentContractTests.send
    request=_fixture.DesktopContentContractTests.request
    def get(self,card,user='owner'):return self.request('GET',self.base+'/'+card,user=user)
    def post(self,card,body,user='owner'):return self.request('POST',self.base+'/'+card,user=user,json=body)
    def roles(self,**values):return self.post('roles',{'user_id':'viewer','role':'viewer','expected_version':1,'revoked':True,**values})
    def glossary(self,entries,version=0,**extra):return self.post('glossary',{'entries':entries,'expected_version':version,'allow_active':False,**extra})
    def policy(self,days,version):return self.post('retention',{'retention_days':days,'expected_version':version})

    def test_01_role_read_integer_and_write_boolean_types_are_distinct(self):
        before=self.get('roles');self.assertEqual(before.status_code,200,before.text)
        self.assertIs(type(before.json()['roles'][0]['revoked']),int)
        changed=self.roles();self.assertEqual(changed.status_code,200,changed.text)
        self.assertIs(type(changed.json()['role']['revoked']),bool);self.assertTrue(changed.json()['role']['revoked'])
        self.assertEqual(changed.json()['role']['version'],2)
        row=next(r for r in self.get('roles').json()['roles']if r['role']=='viewer')
        self.assertIs(type(row['revoked']),int);self.assertEqual(row['revoked'],1)

    def test_02_role_is_a_compound_key_and_missing_target_uses_version_zero(self):
        result=self.roles(user_id='collector',role='viewer',expected_version=0,revoked=False)
        self.assertEqual(result.status_code,200,result.text);self.assertEqual(result.json()['role']['version'],1)
        rows=self.get('roles').json()['roles'];self.assertEqual(len(rows),4)
        self.assertEqual(len({(r['user_id'],r['role'])for r in rows}),4)
        self.assertEqual(self.roles(user_id='owner',expected_version=0).status_code,422)
        self.assertEqual(self.roles(user_id='foreign',expected_version=0).status_code,404)

    def test_03_stale_role_version_never_overwrites_latest_grant(self):
        self.assertEqual(self.roles().status_code,200)
        conflict=self.roles(revoked=False);self.assertEqual(conflict.status_code,409,conflict.text)
        self.assertEqual(conflict.json()['error']['code'],'version_conflict')
        row=next(r for r in self.get('roles').json()['roles']if r['user_id']=='viewer'and r['role']=='viewer')
        self.assertEqual((row['version'],row['revoked']),(2,1))
        self.assertEqual(self.roles(revoked=False,expected_version=2).json()['role']['version'],3)

    def test_04_readable_peers_and_nonowner_org_admin_do_not_gain_policy_rights(self):
        self.store.execute("UPDATE memberships SET role='org_admin' WHERE user_id='controller'")
        for user in ('viewer','collector','controller','foreign'):
            for card in ('roles','glossary','retention'):
                reply=self.get(card,user);self.assertEqual(reply.status_code,404,(card,user,reply.text))
                self.assertNotIn('合成记录',reply.text);self.assertNotIn('机器译文',reply.text)
            self.assertEqual(self.post('roles',{'user_id':'viewer','role':'viewer','expected_version':1,'revoked':True},user).status_code,404)
            self.assertEqual(self.post('glossary',{'expected_version':0,'entries':[],'allow_active':False},user).status_code,404)
            self.assertEqual(self.post('retention',{'expected_version':1,'retention_days':1},user).status_code,404)

    def test_05_null_inherits_empty_overrides_and_reset_restores_current_workspace_terms(self):
        self.store.execute("UPDATE memberships SET role='org_admin' WHERE user_id='owner'")
        tenant=[{'source':'鄧生','target':'邓先生'}]
        saved=self.request('POST','/v1/glossary',json={'entries':tenant,'expected_version':0})
        self.assertEqual(saved.status_code,200,saved.text)
        initial=self.get('glossary').json();self.assertIsNone(initial['entries']);self.assertFalse(initial['override'])
        self.assertEqual(initial['effective']['entries'],tenant);self.assertEqual(initial['effective']['version'],'tenant1/session0')
        empty=self.glossary([]);self.assertEqual(empty.status_code,200,empty.text)
        self.assertTrue(empty.json()['override']);self.assertEqual(empty.json()['entries'],[]);self.assertEqual(empty.json()['effective']['entries'],[])
        reset=self.glossary(None,1);self.assertEqual(reset.status_code,200,reset.text)
        self.assertFalse(reset.json()['override']);self.assertIsNone(reset.json()['entries'])
        self.assertEqual(reset.json()['effective']['entries'],tenant);self.assertEqual(reset.json()['content_hash'],content_hash(None))
        self.assertEqual(reset.json()['applies_to'],'future_segments')

    def test_06_glossary_preserves_literal_spelling_and_detached_segment_context(self):
        entries=[{'source':' ＡＢＣ ','target':'甲乙丙'},{'source':'e\u0301','target':'组合'}]
        reply=self.glossary(entries);self.assertEqual(reply.status_code,200,reply.text)
        document=reply.json();self.assertEqual(document['entries'],entries);self.assertEqual(document['effective']['entries'],entries)
        self.assertEqual(document['content_hash'],content_hash(entries))
        pinned=self.app.state.glossary.effective_terms('session');expected=deepcopy(pinned)
        self.assertEqual(self.glossary([{'source':'新','target':'后续'}],1).status_code,200)
        self.assertEqual(pinned,expected);self.assertEqual(expected['entries'],entries)
        self.assertEqual(self.store.one("SELECT source_text FROM segments WHERE id='one'")['source_text'],'粵語%_!𠮷')

    def test_07_glossary_collision_size_and_cas_reject_without_mutating_original(self):
        for entries in ([{'source':'Ａ','target':'一'},{'source':'a','target':'二'}],[{'source':'bad\u200b','target':'x'}],[{'source':'x'*81,'target':'y'}],[{'source':str(n),'target':'y'}for n in range(51)]):
            reply=self.glossary(entries);self.assertEqual(reply.status_code,422,reply.text)
        self.assertEqual(self.get('glossary').json()['version'],0)
        self.assertEqual(self.glossary([{'source':'一','target':'壹'}]).status_code,200)
        reply=self.glossary([],0);self.assertEqual(reply.status_code,409);self.assertEqual(reply.json()['error']['code'],'glossary_version_conflict')
        self.assertEqual(self.get('glossary').json()['version'],1)

    def test_08_active_and_completed_glossary_rules_are_not_policy_write_permission(self):
        self.store.execute("UPDATE sessions SET state='live'WHERE id='session'")
        self.assertEqual(self.glossary([]).status_code,409)
        self.store.execute("UPDATE sessions SET state='idle',completed=1 WHERE id='session'")
        self.assertEqual(self.glossary([]).status_code,409)
        self.assertEqual(self.get('glossary').status_code,200)
        current=self.get('retention').json();reply=self.policy(2,current['version'])
        self.assertEqual(reply.status_code,200,reply.text);self.assertTrue(reply.json()['completed'])

    def test_09_retention_uses_loaded_policy_version_not_caption_snapshot_version(self):
        loaded=self.get('retention').json();self.store.execute("UPDATE sessions SET version=version+1 WHERE id='session'")
        reply=self.policy(7,loaded['version']);self.assertEqual(reply.status_code,409,reply.text)
        self.assertEqual(self.get('retention').json()['retention_days'],loaded['retention_days'])
        refreshed=self.get('retention').json();reply=self.policy(7,refreshed['version'])
        self.assertEqual(reply.status_code,200,reply.text);self.assertEqual(reply.json()['version'],refreshed['version']+1)
        self.assertEqual(reply.json()['retention_days'],7)

    def test_10_expired_policy_metadata_remains_owner_readable_without_content(self):
        self.store.execute("UPDATE sessions SET expires_at=? WHERE id='session'",(time.time()-5,))
        self.assertEqual(self.request('GET',self.base).status_code,410)
        reply=self.get('retention');self.assertEqual(reply.status_code,200,reply.text)
        doc=reply.json();self.assertEqual(doc['session_id'],'session');self.assertTrue(doc['expired']);self.assertFalse(doc['accessible'])
        self.assertNotIn('title',doc);self.assertNotIn('segments',doc);self.assertNotIn('source_text',doc)
        self.assertEqual(self.policy(30,doc['version']).status_code,410)

    def test_11_zero_days_is_completion_plus_grace_and_not_ram_only_or_audio_storage(self):
        current=self.get('retention').json();reply=self.policy(0,current['version']);self.assertEqual(reply.status_code,200,reply.text)
        doc=reply.json();self.assertIsNone(doc['expires_at']);self.assertFalse(doc['original_audio_stored']);self.assertEqual(doc['deletion_scope'],'local_sqlite_content')
        self.assertEqual(set(doc['needs_contract']),{'database_backups','exported_files','object_storage','physical_sqlite_erasure'})
        version=self.store.one("SELECT version FROM sessions WHERE id='session'")['version']
        completed=self.request('POST',self.base+'/complete',json={'expected_version':version})
        self.assertEqual(completed.status_code,200,completed.text)
        after=self.get('retention').json();self.assertGreater(after['expires_at'],time.time()+55);self.assertLess(after['expires_at'],time.time()+65)
        self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM segments')['n'],3)

    def test_12_idle_shortening_can_immediately_expire_policy_and_never_erases_export_or_audio_objects(self):
        self.store.execute("UPDATE sessions SET created=? WHERE id='session'",(time.time()-3*86400,))
        before=self.get('retention').json();reply=self.policy(1,before['version']);self.assertEqual(reply.status_code,200,reply.text)
        after=reply.json();self.assertTrue(after['expired']);self.assertFalse(after['accessible']);self.assertEqual(after['version'],before['version']+1)
        self.assertFalse(after['original_audio_stored']);self.assertEqual(self.get('retention').status_code,200)
        self.assertEqual(self.request('GET',self.base).status_code,410)
        self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM segments')['n'],3)

    def test_13_schema_scope_credential_and_active_policy_boundaries_are_enforced(self):
        for body in ({'retention_days':True,'expected_version':1},{'retention_days':0.0,'expected_version':1},{'retention_days':366,'expected_version':1},{'retention_days':1,'expected_version':True}):
            self.assertEqual(self.post('retention',body).status_code,422)
        self.store.execute("UPDATE tracks SET state='active'WHERE id='track'")
        version=self.get('retention').json()['version'];self.assertEqual(self.policy(1,version).status_code,409)
        self.store.execute("UPDATE tracks SET state='ended'WHERE id='track'")
        self.store.execute("UPDATE auth_tokens SET active_tenant_id='foreign' WHERE hash=?",(digest('fixture-owner'),))
        for card in ('roles','glossary','retention'):self.assertNotEqual(self.get(card).status_code,200)
        self.store.execute('DELETE FROM auth_tokens WHERE hash=?',(digest('fixture-owner'),))
        for card in ('roles','glossary','retention'):self.assertEqual(self.get(card).status_code,401)


if __name__=='__main__':unittest.main()
