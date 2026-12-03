"""Memory SQLite/no-socket ASGI text fixtures; no model, listener or native runtime."""
import asyncio
import importlib.util
import json
from pathlib import Path
import time
import unittest
import httpx
from services.api import create_app,Settings
from services.api.store import digest
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('desktop_content_no_socket',ROOT/'tests/api/test_events.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)


class Provider:
    async def health(self):return {'ready':False,'profile':'fixture-unused'}
    async def transcribe(self,*args):raise AssertionError('No model')
    async def translate(self,*args):raise AssertionError('No model')


class DesktopContentContractTests(unittest.TestCase):
    def setUp(self):
        self.loop=fixture.NoSocketLoop();self.addCleanup(self.loop.close)
        self.app=create_app(Settings(db_path=':memory:',allow_native_clients=True),provider=Provider())
        self.store=self.app.state.store;self.addCleanup(self.store.db.close)
        now=time.time()
        with self.store.transaction()as db:
            for tenant in ('team','foreign'):db.execute('INSERT INTO tenants VALUES(?,?)',(tenant,'Synthetic '+tenant))
            for user in ('owner','viewer','collector','controller','foreign'):
                tenant='foreign'if user=='foreign'else'team'
                db.execute('INSERT INTO users VALUES(?,?,?,?,?)',(user,tenant,user+'@example.test','Fixture','not-a-password'))
                db.execute("INSERT INTO memberships VALUES(?,?,'member','active',1,?)",(tenant,user,now))
                db.execute("INSERT INTO auth_tokens(hash,user_id,kind,csrf,expires,active_tenant_id)VALUES(?,?,'bearer',NULL,?,?)",(digest('fixture-'+user),user,now+600,tenant))
            db.execute("INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,created,started_at,expires_at)VALUES('session','owner','team','合成记录','conversation','yue-zh-CN',?,?,?)",(now,now,now+600))
            db.execute("INSERT INTO usage VALUES('session',320)")
            db.execute("INSERT INTO tracks(id,session_id,source_type,client_instance,state,epoch,last_seen,token_hash,token_expires,origin_scope,auth_hash)VALUES('track','session','mic','fixture','ended',1,?,'fixture-stream',?,'native',?)",(now,now+300,digest('fixture-owner')))
            for id,start,source in [('one',0,'粵語%_!𠮷'),('two',1000,'普通文字'),('three',2000,'另一段')]:
                db.execute("INSERT INTO segments VALUES(?, 'session','track',?,? ,?,'机器译文',2,1,1,'fixture-profile','complete')",(id,start,start+999,source))
            for role in ('viewer','collector','controller'):db.execute("INSERT INTO session_roles VALUES('session',?,?,0,1,?)",(role,role,now))
        self.base='/v1/sessions/session'

    async def send(self,method,path,user='owner',**kwargs):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://127.0.0.1:18930')as client:
            return await client.request(method,path,headers={'Authorization':'Bearer fixture-'+user},**kwargs)
    def request(self,*args,**kwargs):return self.loop.run_until_complete(asyncio.wait_for(self.send(*args,**kwargs),5))
    def edit(self,payload):return self.request('POST',self.base+'/segments/one/edits',json=payload)

    def test_history_has_distinct_machine_history_ids_and_scoped_immutable_source(self):
        reply=self.request('GET',self.base+'/segments/one/history');self.assertEqual(reply.status_code,200,reply.text)
        body=reply.json();self.assertEqual(body['session_id'],'session');self.assertEqual(body['segment_id'],'one')
        self.assertEqual(body['machine']['id'],'one');self.assertEqual(body['machine']['segment_id'],'one')
        self.assertEqual(body['edit_version'],0);self.assertEqual(body['human_edits'],[])
        self.assertGreaterEqual(len(body['history']),1)
        self.assertIs(type(body['history'][0]['id']),int);self.assertEqual(body['history'][0]['segment_id'],'one')
        self.assertEqual(body['machine']['source_text'],'粵語%_!𠮷');self.assertTrue(body['machine']['is_final'])

    def test_readable_nonowner_roles_and_foreign_tenant_cannot_history_edit_or_search(self):
        for user in ('viewer','collector','controller','foreign'):
            for path in ('/segments/one/history','/segments/one/edits','/search?q=普通'):
                reply=self.request('GET',self.base+path,user=user)
                self.assertEqual(reply.status_code,404,reply.text);self.assertNotIn('机器译文',reply.text)
            reply=self.request('POST',self.base+'/segments/one/edits',user=user,json={'expected_edit_version':0,'source_text':'改'})
            self.assertEqual(reply.status_code,404,reply.text)

    def test_partial_override_follows_machine_for_untouched_fields_without_rewriting_original(self):
        first=self.edit({'expected_edit_version':0,'source_text':'人工原文','reason':'合成说明'})
        self.assertEqual(first.status_code,201,first.text);self.assertEqual(first.json()['edit_version'],1)
        self.assertIsNone(first.json()['human_edit']['translated_text'])
        self.store.execute("UPDATE segments SET translated_text='后到机器译文',revision=3 WHERE id='one'")
        body=self.request('GET',self.base+'/segments/one/history').json()
        self.assertEqual(body['machine']['source_text'],'粵語%_!𠮷');self.assertEqual(body['machine']['translated_text'],'后到机器译文')
        self.assertEqual(body['human_edits'][-1]['source_text'],'人工原文');self.assertIsNone(body['human_edits'][-1]['translated_text'])
        second=self.edit({'expected_edit_version':1,'translated_text':'人审译文'})
        self.assertEqual(second.status_code,201,second.text);self.assertEqual(second.json()['human_edit']['source_text'],'人工原文')
        self.assertEqual(second.json()['human_edit']['translated_text'],'人审译文')
        self.assertEqual(self.store.one("SELECT source_text,translated_text FROM segments WHERE id='one'"),{'source_text':'粵語%_!𠮷','translated_text':'后到机器译文'})

    def test_stale_cas_returns_409_without_resubmission_or_version_increment(self):
        self.assertEqual(self.edit({'expected_edit_version':0,'source_text':'first'}).status_code,201)
        reply=self.edit({'expected_edit_version':0,'source_text':'stale user draft'})
        self.assertEqual(reply.status_code,409,reply.text);self.assertEqual(reply.json()['error']['code'],'edit_version_conflict')
        body=self.request('GET',self.base+'/segments/one/history').json()
        self.assertEqual(body['edit_version'],1);self.assertEqual(len(body['human_edits']),1)
        self.assertEqual(body['human_edits'][0]['source_text'],'first')

    def test_two_same_version_requests_have_one_success_and_one_conflict(self):
        async def exercise():
            replies=await asyncio.gather(self.send('POST',self.base+'/segments/one/edits',json={'expected_edit_version':0,'source_text':'A'}),self.send('POST',self.base+'/segments/one/edits',json={'expected_edit_version':0,'source_text':'B'}))
            self.assertEqual(sorted(r.status_code for r in replies),[201,409])
        self.loop.run_until_complete(asyncio.wait_for(exercise(),5))
        self.assertEqual(self.store.one("SELECT COUNT(*)AS n FROM human_edits WHERE segment_id='one'")['n'],1)

    def test_search_is_literal_across_machine_and_human_and_pages_are_scoped(self):
        for query in ('%','_','!','𠮷','%_!'):
            reply=self.request('GET',self.base+'/search',params={'q':query,'limit':50,'offset':0})
            self.assertEqual(reply.status_code,200,reply.text);body=reply.json()
            self.assertEqual(body['q'],query);self.assertEqual([row['segment_id']for row in body['segments']],['one'])
        self.assertEqual(self.edit({'expected_edit_version':0,'source_text':'人审唯一词'}).status_code,201)
        body=self.request('GET',self.base+'/search',params={'q':'人审唯一词','limit':50,'offset':0}).json()
        self.assertEqual(body['segments'][0]['source_text'],'粵語%_!𠮷');self.assertEqual(body['segments'][0]['effective_source_text'],'人审唯一词')
        body=self.request('GET',self.base+'/search',params={'q':'机器译文','limit':1,'offset':1}).json()
        self.assertEqual(body['limit'],1);self.assertEqual(body['offset'],1);self.assertEqual([r['segment_id']for r in body['segments']],['two'])
        for params in ({'q':' '},{'q':'x'*501},{'q':'x','offset':1000001},{'q':'x','limit':101}):self.assertEqual(self.request('GET',self.base+'/search',params=params).status_code,422)

    def test_missing_text_invalid_null_version_and_unsafe_controls_reject_without_machine_changes(self):
        for payload in ({'expected_edit_version':0,'reason':'only reason'},{'expected_edit_version':0,'source_text':None},{'expected_edit_version':True,'source_text':'bad'},
                        {'expected_edit_version':0,'translated_text':'\u0000bad'},{'expected_edit_version':0,'source_text':'x'*20001},{'expected_edit_version':0,'source_text':'ok','unexpected':'bad'}):
            reply=self.edit(payload);self.assertEqual(reply.status_code,422,reply.text)
        self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM human_edits')['n'],0)
        self.assertEqual(self.store.one("SELECT sample_count FROM usage WHERE session_id='session'")['sample_count'],320)
        self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM frames')['n'],0)

    def test_completed_still_owner_editable_while_expired_revoked_and_changed_scope_are_denied(self):
        self.store.execute("UPDATE sessions SET completed=1 WHERE id='session'")
        self.assertEqual(self.edit({'expected_edit_version':0,'translated_text':'完成后人审'}).status_code,201)
        self.store.execute("UPDATE sessions SET expires_at=?WHERE id='session'",(time.time()-1,))
        for path in ('/segments/one/history','/search?q=词'):self.assertEqual(self.request('GET',self.base+path).status_code,410)
        self.store.execute("UPDATE sessions SET expires_at=?WHERE id='session'",(time.time()+600,))
        self.store.execute("UPDATE auth_tokens SET active_tenant_id='foreign'WHERE hash=?",(digest('fixture-owner'),))
        self.assertNotEqual(self.request('GET',self.base+'/segments/one/history').status_code,200)
        self.store.execute('DELETE FROM auth_tokens WHERE hash=?',(digest('fixture-owner'),))
        self.assertEqual(self.request('GET',self.base+'/search?q=词').status_code,401)


if __name__=='__main__':unittest.main()
