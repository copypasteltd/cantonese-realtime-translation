"""In-process resource creation replay tests. No sockets, lifespan, real providers or devices."""
import asyncio
import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import httpx
from services.api import create_app, Settings
from services.api.store import digest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('creation_no_socket', ROOT/'tests/api/test_events.py')
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
ORIGIN = 'http://127.0.0.1:18930'
KEY = 'fixture-operation-0000000000000001'
class Provider:
    ready = True
    async def health(self): return {'ready': self.ready, 'profile': 'explicit-fixture'}
    async def transcribe(self,*args): raise AssertionError('No inference expected')
    async def translate(self,*args): raise AssertionError('No inference expected')

class CreationReplayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.provider = Provider()
        self.app = create_app(Settings(db_path=str(Path(self.tmp.name)/'fixture.db')), provider=self.provider)
        self.store = self.app.state.store; self.addCleanup(self.store.db.close)
        self.loop = fixture.NoSocketLoop(); self.addCleanup(self.loop.close)
        for user in ('a','b'):
            with self.store.transaction() as db:
                db.execute('INSERT INTO tenants VALUES(?,?)', ('tenant-'+user,'Fixture '+user))
                db.execute('INSERT INTO users VALUES(?,?,?,?,?)', ('user-'+user,'tenant-'+user,user+'@example.test','Fixture','not-a-password'))
                db.execute('INSERT INTO auth_tokens(hash,user_id,kind,csrf,expires,active_tenant_id) VALUES(?,?,?,?,?,?)', (digest('cookie-'+user),'user-'+user,'cookie','csrf-'+user,time.time()+600,'tenant-'+user))
            self.app.state.access.initialize_personal('user-'+user,'tenant-'+user)
    async def send(self, method, path, *, user='a', key=KEY, body=None, headers=None):
        values={'Origin':ORIGIN,'X-CSRF-Token':'csrf-'+user}
        if key is not None: values['Idempotency-Key']=key
        if headers: values.update(headers)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url=ORIGIN,cookies={'cav_session':'cookie-'+user}) as client:
            return await client.request(method,path,headers=values,**({'json':body} if body is not None else {}))
    def request(self,*args,**kwargs): return self.loop.run_until_complete(self.send(*args,**kwargs))
    def session(self,key=KEY,user='a',title='Fixture private title'):
        response=self.request('POST','/v1/sessions',user=user,key=key,body={'title':title})
        self.assertEqual(response.status_code,201,response.text)
        return response.json()['session']['id']
    def track(self,sid,key=KEY,user='a',**kwargs):
        return self.request('POST',f'/v1/sessions/{sid}/tracks',user=user,key=key,body={'source_type':'mic','client_instance':'fixed-fixture'},**kwargs)
    def test_session_replay_same_resource_defaults_and_current_snapshot_not_cached_body(self):
        sid=self.session()
        self.store.execute("UPDATE sessions SET title='current edited title',version=4 WHERE id=?",(sid,))
        result=self.request('POST','/v1/sessions',body={'language_pair':'yue-zh-CN','scenario':'conversation','title':'Fixture private title'})
        self.assertEqual(result.status_code,201,result.text); self.assertEqual(result.json()['session']['id'],sid)
        self.assertEqual(result.json()['session']['title'],'current edited title')
        self.assertEqual(result.headers['Idempotency-Replayed'],'true')
        self.assertEqual(self.store.one('SELECT COUNT(*) AS n FROM sessions')['n'],1)
    def test_session_conflict_is_atomic_and_other_account_scope_is_independent(self):
        sid=self.session()
        response=self.request('POST','/v1/sessions',body={'title':'Different body'})
        self.assertEqual(response.status_code,409,response.text);self.assertEqual(response.json()['error']['code'],'idempotency_conflict')
        other=self.session(user='b');self.assertNotEqual(sid,other)
        self.assertEqual(self.store.one('SELECT COUNT(*) AS n FROM sessions')['n'],2)
    def test_omitted_key_keeps_legacy_creation_semantics(self):
        self.assertNotEqual(self.session(key=None),self.session(key=None))
        self.assertEqual(self.store.one('SELECT COUNT(*) AS n FROM creation_receipts')['n'],0)
    def test_deleted_parent_tombstone_denies_recreation_until_receipt_expiry(self):
        sid=self.session();self.assertEqual(self.request('DELETE',f'/v1/sessions/{sid}',key=None).status_code,200)
        receipt=self.store.one('SELECT * FROM creation_receipts');self.assertIsNone(receipt['session_id'])
        response=self.request('POST','/v1/sessions',body={'title':'Fixture private title'})
        self.assertEqual(response.status_code,410,response.text);self.assertEqual(response.json()['error']['code'],'idempotency_resource_deleted')
        self.assertEqual(self.store.one('SELECT COUNT(*) AS n FROM sessions')['n'],0)
    def test_expired_24_hour_receipt_no_longer_guarantees_deduplication(self):
        first=self.session();self.store.execute('UPDATE creation_receipts SET expires=?',(time.time()-1,));second=self.session()
        self.assertNotEqual(first,second)
    def test_expired_content_or_retracted_membership_is_rechecked_before_replay(self):
        sid=self.session();self.store.execute('UPDATE sessions SET expires_at=? WHERE id=?',(time.time()-1,sid))
        self.assertEqual(self.request('POST','/v1/sessions',body={'title':'Fixture private title'}).status_code,410)
        self.store.execute("UPDATE memberships SET status='removed' WHERE user_id='user-a'")
        self.assertEqual(self.request('POST','/v1/sessions',body={'title':'Fixture private title'}).status_code,403)
    def test_key_header_is_strict_single_ascii_and_has_no_side_effects(self):
        for key in ['short','x'*129,'a'*16+'!','a b c d e f g h i']:
            response=self.request('POST','/v1/sessions',key=key,body={'title':'Fixture'})
            self.assertEqual(response.status_code,400,(key,response.text))
        async def duplicate():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url=ORIGIN,cookies={'cav_session':'cookie-a'}) as client:
                return await client.post('/v1/sessions',headers=[('Origin',ORIGIN),('X-CSRF-Token','csrf-a'),('Idempotency-Key',KEY),('idempotency-key',KEY)],json={'title':'Fixture'})
        self.assertEqual(self.loop.run_until_complete(duplicate()).status_code,400)
        self.assertEqual(self.store.one('SELECT COUNT(*) AS n FROM sessions')['n'],0)
    def test_replay_track_preserves_token_epoch_and_absolute_expiry_without_rebilling(self):
        sid=self.session();first=self.track(sid);self.assertEqual(first.status_code,201,first.text)
        first=first.json();row=self.store.one('SELECT * FROM tracks WHERE id=?',(first['track']['id'],))
        self.store.execute('UPDATE tracks SET token_expires=? WHERE id=?',(time.time()+65,row['id']))
        repeated=self.track(sid);self.assertEqual(repeated.status_code,201,repeated.text);data=repeated.json()
        self.assertEqual(data['track'],first['track']);self.assertEqual(data['stream_token'],first['stream_token'])
        self.assertLessEqual(data['expires_in'],65);self.assertGreater(data['expires_in'],0)
        self.assertEqual(repeated.headers['Idempotency-Replayed'],'true')
        self.assertEqual(self.store.one('SELECT COUNT(*) AS n FROM tracks')['n'],1)
        self.assertEqual(self.store.one('SELECT sample_count FROM usage WHERE session_id=?',(sid,))['sample_count'],0)
        metadata=json.dumps(self.store.all('SELECT * FROM creation_receipts'))
        for private in [KEY,'fixed-fixture','Fixture private title',first['stream_token'],'cookie-a']: self.assertNotIn(private,metadata)
    def test_track_conflicting_payload_rejects_without_new_track(self):
        sid=self.session();self.assertEqual(self.track(sid).status_code,201)
        response=self.request('POST',f'/v1/sessions/{sid}/tracks',body={'source_type':'tab','client_instance':'fixed-fixture'})
        self.assertEqual(response.status_code,409,response.text);self.assertEqual(self.store.one('SELECT COUNT(*) AS n FROM tracks')['n'],1)
    def test_track_active_ended_expired_or_renew_pending_is_not_replayed_or_replaced(self):
        for state in ('active','ended','expired','pending','reaped'):
            with self.subTest(state=state):
                sid=self.session(key='session-key-'+state+'-0000000000000001');first=self.track(sid,key='track-key-'+state+'-0000000000000001').json()
                if state in ('active','ended'):self.store.execute('UPDATE tracks SET state=?,lease_generation=1 WHERE id=?',(state,first['track']['id']))
                elif state=='expired':self.store.execute('UPDATE tracks SET token_expires=? WHERE id=?',(time.time()-1,first['track']['id']))
                elif state=='reaped':self.store.execute('UPDATE tracks SET last_seen=? WHERE id=?',(time.time()-60,first['track']['id']))
                else:self.store.execute('UPDATE tracks SET pending_token_hash=?,pending_token_expires=? WHERE id=?',(digest('fixture-pending'),time.time()+300,first['track']['id']))
                response=self.track(sid,key='track-key-'+state+'-0000000000000001');self.assertEqual(response.status_code,409,response.text)
                self.assertEqual(response.json()['error']['code'],'idempotency_result_unavailable')
                self.assertEqual(self.store.one('SELECT COUNT(*) AS n FROM tracks WHERE session_id=?',(sid,))['n'],1)
                self.store.execute("UPDATE tracks SET state='ended' WHERE session_id=?",(sid,))
    def test_track_replay_requires_original_credential_and_original_origin(self):
        sid=self.session();first=self.track(sid).json()
        self.store.execute('UPDATE auth_tokens SET hash=? WHERE hash=?',(digest('cookie-new'),digest('cookie-a')))
        async def another_credential():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url=ORIGIN,cookies={'cav_session':'cookie-new'})as client:
                return await client.post(f'/v1/sessions/{sid}/tracks',headers={'Origin':ORIGIN,'X-CSRF-Token':'csrf-a','Idempotency-Key':KEY},json={'source_type':'mic','client_instance':'fixed-fixture'})
        result=self.loop.run_until_complete(another_credential());self.assertEqual(result.status_code,403,result.text)
        self.assertEqual(self.store.one('SELECT token_hash FROM tracks WHERE id=?',(first['track']['id'],))['token_hash'],digest(first['stream_token']))
    def test_deleted_track_tombstone_cannot_create_a_second_reservation(self):
        sid=self.session();first=self.track(sid).json();self.store.execute('DELETE FROM tracks WHERE id=?',(first['track']['id'],))
        result=self.track(sid);self.assertEqual(result.status_code,410,result.text)
        self.assertEqual(self.store.one('SELECT COUNT(*) AS n FROM tracks')['n'],0)
    def test_parent_session_delete_returns_scoped_track_tombstone_not_generic_missing(self):
        sid=self.session();first=self.track(sid).json()
        self.store.execute("UPDATE tracks SET state='ended' WHERE id=?",(first["track"]["id"],))
        self.store.execute("UPDATE sessions SET state='idle' WHERE id=?",(sid,))
        self.assertEqual(self.request("DELETE",f"/v1/sessions/{sid}",key=None).status_code,200)
        result=self.track(sid);self.assertEqual(result.status_code,410,result.text)
        self.assertEqual(result.json()["error"]["code"],"idempotency_resource_deleted")
        foreign=self.track(sid,user="b");self.assertEqual(foreign.status_code,404,foreign.text)
        unknown=self.track(sid,key="unknown-operation-key-000000000001");self.assertEqual(unknown.status_code,404,unknown.text)
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM tracks")["n"],0)

    def test_receipt_capacity_failure_rolls_back_track_and_session_state_together(self):
        sid=self.session()
        before=self.store.one("SELECT state,version,started_at FROM sessions WHERE id=?",(sid,))
        with patch("services.api.idempotency.MAX_LIVE_RECEIPTS_PER_SCOPE",1):
            result=self.track(sid,key="another-operation-key-00000000000001")
        self.assertEqual(result.status_code,429,result.text)
        self.assertEqual(result.json()["error"]["code"],"idempotency_limit")
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM tracks")["n"],0)
        self.assertEqual(self.store.one("SELECT state,version,started_at FROM sessions WHERE id=?",(sid,)),before)
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM creation_receipts")["n"],1)

    def test_failed_provider_creates_no_receipt(self):
        sid=self.session();self.provider.ready=False;self.app.state.readiness.cached=None
        # Readiness cache is injectable; replace its bounded health query with explicit fixture.
        async def unavailable(): return {'ready':False,'profile':'fixture'}
        self.app.state.readiness.health=unavailable
        result=self.track(sid);self.assertEqual(result.status_code,503,result.text)
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM creation_receipts WHERE track_id IS NOT NULL")['n'],0)
        self.assertEqual(self.store.one('SELECT COUNT(*) AS n FROM tracks')['n'],0)
    def test_concurrent_retries_produce_one_session_and_one_track(self):
        barrier=threading.Barrier(4)
        def concurrent(path,body,key):
            loop=fixture.NoSocketLoop()
            try:barrier.wait(timeout=5);return loop.run_until_complete(self.send('POST',path,key=key,body=body))
            finally:loop.close()
        with ThreadPoolExecutor(max_workers=4)as pool:
            results=list(pool.map(lambda _:concurrent('/v1/sessions',{'title':'Concurrent fixture'},KEY),range(4)))
        self.assertTrue(all(r.status_code==201 for r in results),[r.text for r in results])
        ids={r.json()['session']['id'] for r in results};self.assertEqual(len(ids),1);sid=ids.pop()
        with ThreadPoolExecutor(max_workers=4)as pool:
            results=list(pool.map(lambda _:concurrent(f'/v1/sessions/{sid}/tracks',{'source_type':'mic','client_instance':'fixed-fixture'},KEY),range(4)))
        self.assertTrue(all(r.status_code==201 for r in results),[r.text for r in results])
        self.assertEqual(len({r.json()['track']['id'] for r in results}),1)
        self.assertEqual(len({r.json()['stream_token'] for r in results}),1)
        self.assertEqual(self.store.one('SELECT COUNT(*) AS n FROM tracks')['n'],1)
    def test_preflight_allows_header_but_origin_and_csrf_still_apply(self):
        result=self.request('OPTIONS','/v1/sessions',key=None,headers={'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'content-type,idempotency-key,x-csrf-token'})
        self.assertEqual(result.status_code,200,result.text);self.assertIn('Idempotency-Key',result.headers['access-control-allow-headers'])
        result=self.request('POST','/v1/sessions',body={'title':'Fixture'},headers={'X-CSRF-Token':'wrong'})
        self.assertEqual(result.status_code,403,result.text)

if __name__=='__main__': unittest.main()
