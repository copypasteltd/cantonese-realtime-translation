"""Native bearer export ASGI contract only; memory SQLite/no sockets/models/devices."""
import asyncio
import hashlib
import importlib.util
import json
from pathlib import Path
import time
import unittest
import httpx
from services.api import create_app,Settings
from services.api.store import digest
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('native_export_no_socket',ROOT/'tests/api/test_events.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)


class Provider:
    async def health(self):return {'ready':False,'profile':'fixture-not-executed'}
    async def transcribe(self,*args):raise AssertionError('No model calls')
    async def translate(self,*args):raise AssertionError('No model calls')


class NativeExportContractTests(unittest.TestCase):
    def setUp(self):
        self.loop=fixture.NoSocketLoop();self.addCleanup(self.loop.close)
        self.app=create_app(Settings(db_path=':memory:',allow_native_clients=True),provider=Provider())
        self.store=self.app.state.store;self.addCleanup(self.store.db.close)
        now=time.time()
        with self.store.transaction()as db:
            for tenant in ('team','other'):db.execute('INSERT INTO tenants VALUES(?,?)',(tenant,'Synthetic '+tenant))
            for user in ('owner','viewer','collector','controller','foreign'):
                tenant='other'if user=='foreign'else'team'
                db.execute('INSERT INTO users VALUES(?,?,?,?,?)',(user,tenant,user+'@example.test','Fixture','not-a-login-hash'))
                db.execute("INSERT INTO memberships VALUES(?,?,'member','active',1,?)",(tenant,user,now))
                db.execute("INSERT INTO auth_tokens(hash,user_id,kind,csrf,expires,active_tenant_id)VALUES(?,?,'bearer',NULL,?,?)",(digest('fixture-'+user),user,now+600,tenant))
            db.execute("INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,created,started_at,expires_at)VALUES('session','owner','team','合成标题','conversation','yue-zh-CN',?,?,?)",(now,now,now+600))
            db.execute("INSERT INTO usage VALUES('session',320)")
            db.execute("INSERT INTO tracks(id,session_id,source_type,client_instance,state,epoch,last_seen,token_hash,token_expires,origin_scope,auth_hash)VALUES('track','session','mic','fixture','ended',1,?,'fixture-stream',?,'native',?)",(now,now+300,digest('fixture-owner')))
            db.execute("INSERT INTO segments VALUES('segment','session','track',10,1110,'机器粵語𠮷','机器译文',2,1,1,'fixture-profile','complete')")
            for role in ('viewer','collector','controller'):
                db.execute("INSERT INTO session_roles VALUES('session',?,?,0,1,?)",(role,role,now))
        self.url='/v1/sessions/session/transcript/export'

    def request(self,method,path,token='owner',**kwargs):
        async def send():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://127.0.0.1:18930')as client:
                return await client.request(method,path,headers={'Authorization':'Bearer fixture-'+token},**kwargs)
        return self.loop.run_until_complete(asyncio.wait_for(send(),5))

    def test_all_eight_combinations_have_strict_types_no_store_and_shared_edition_version(self):
        mimes={'txt':'text/plain','json':'application/json','srt':'application/x-subrip','vtt':'text/vtt'}
        for edition in ('machine','reviewed'):
            versions=set()
            for format,mime in mimes.items():
                reply=self.request('GET',self.url+'?format='+format+'&edition='+edition)
                self.assertEqual(reply.status_code,200,reply.text)
                self.assertEqual(reply.headers['content-type'].split(';')[0],mime)
                self.assertEqual(reply.headers['cache-control'],'no-store')
                self.assertEqual(reply.headers['x-content-type-options'],'nosniff')
                self.assertRegex(reply.headers['x-result-version'],r'^[a-f0-9]{64}$')
                self.assertEqual(len(reply.content),int(reply.headers['content-length']))
                reply.content.decode('utf-8','strict');versions.add(reply.headers['x-result-version'])
            self.assertEqual(len(versions),1)

    def test_read_scope_never_implies_export_even_for_collector_or_controller(self):
        for user in ('viewer','collector','controller'):
            self.assertEqual(self.request('GET','/v1/sessions/session',token=user).status_code,200)
            reply=self.request('GET',self.url,token=user)
            self.assertEqual(reply.status_code,404,reply.text)
            self.assertNotIn('机器粵語',reply.text)
        self.assertEqual(self.request('GET',self.url,token='foreign').status_code,404)

    def test_expiry_revoked_credentials_and_workspace_changes_deny_export(self):
        self.store.execute("UPDATE sessions SET expires_at=?WHERE id='session'",(time.time()-1,))
        self.assertEqual(self.request('GET',self.url).status_code,410)
        self.store.execute("UPDATE sessions SET expires_at=?WHERE id='session'",(time.time()+600,))
        self.store.execute("UPDATE auth_tokens SET active_tenant_id='other'WHERE hash=?",(digest('fixture-owner'),))
        self.assertNotEqual(self.request('GET',self.url).status_code,200)
        self.store.execute('DELETE FROM auth_tokens WHERE hash=?',(digest('fixture-owner'),))
        self.assertEqual(self.request('GET',self.url).status_code,401)

    def test_reviewed_edition_is_explicit_and_local_payload_digest_is_not_server_result_version(self):
        machine=self.request('GET',self.url+'?format=json&edition=machine')
        saved=self.request('POST','/v1/sessions/session/segments/segment/edits',json={'expected_edit_version':0,'source_text':'人工改稿','translated_text':'人工译文'})
        self.assertEqual(saved.status_code,201,saved.text)
        reviewed=self.request('GET',self.url+'?format=json&edition=reviewed')
        self.assertEqual(machine.json()['segments'][0]['source_text'],'机器粵語𠮷')
        self.assertEqual(reviewed.json()['segments'][0]['source_text'],'人工改稿')
        self.assertEqual(reviewed.json()['segments'][0]['origin'],'human')
        self.assertEqual(reviewed.json()['result_version'],reviewed.headers['x-result-version'])
        self.assertNotEqual(hashlib.sha256(reviewed.content).hexdigest(),reviewed.headers['x-result-version'])
        self.assertEqual(self.store.one("SELECT source_text FROM segments WHERE id='segment'")['source_text'],'机器粵語𠮷')

    def test_volatile_partial_never_enters_any_downloaded_edition(self):
        from types import SimpleNamespace
        self.app.state.streams.connections['fixture-live']=SimpleNamespace(online_partial={'segment_id':'temporary','source_text':'VOLATILE_PRIVATE_FIXTURE'})
        for edition in ('machine','reviewed'):
            for format in ('txt','json','srt','vtt'):
                reply=self.request('GET',self.url+'?format='+format+'&edition='+edition)
                self.assertEqual(reply.status_code,200,reply.text)
                self.assertNotIn('VOLATILE_PRIVATE_FIXTURE',reply.text)
                self.assertNotIn('partial_segments',reply.text)

    def test_completed_session_still_exports_while_bad_format_and_unknown_query_values_reject(self):
        self.store.execute("UPDATE sessions SET completed=1,state='idle'WHERE id='session'")
        self.assertEqual(self.request('GET',self.url+'?format=srt&edition=reviewed').status_code,200)
        for suffix in ('?format=pdf','?format=../../private','?edition=all','?edition=reviewed%0A'):
            self.assertEqual(self.request('GET',self.url+suffix).status_code,422)


if __name__=='__main__':unittest.main()
