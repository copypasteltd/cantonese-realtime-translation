"""Cross-module in-process ASGI: temporary DB, explicit fake provider, no lifespan/network."""
import asyncio,importlib.util,pathlib,tempfile,time,types,unittest
from unittest.mock import patch
import httpx
from services.api import create_app,Settings
ROOT=pathlib.Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('no_socket_fixture',ROOT/'tests/api/test_events.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
ORIGIN='http://127.0.0.1:18930'
class FixtureProvider:
 def __init__(self):self.terms=[]
 async def health(self):return {'ready':True,'profile':'explicit-fixture'}
 async def transcribe(self,pcm,start,end):return {'source_text':'fixture original','model_profile_version':'fixture'}
 async def translate(self,text,*,terminology=None):self.terms.append(terminology);return {'translated_text':'fixture translated'}
class IntegrationTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.provider=FixtureProvider();self.app=create_app(Settings(db_path=str(pathlib.Path(self.tmp.name)/'db')),provider=self.provider)
  self.store=self.app.state.store;self.addCleanup(self.store.db.close)
  self.loop=fixture.NoSocketLoop();self.addCleanup(self.loop.close);self.accounts={}
  for name in ('a','b','c'):
   r=self.req(name,'POST','/v1/auth/register',False,json={'email':name+'@example.test','password':'test-only-passphrase-123','display_name':'fixture-'+name})
   self.assertEqual(r.status_code,201,r.text);self.accounts[name]={**r.json(),'token':r.cookies.get('cav_session')}
 def req(self,name,method,path,auth=True,**kwargs):
  async def send():
   headers={'Origin':ORIGIN,**kwargs.pop('headers',{})};cookies={}
   if auth:
    a=self.accounts[name];cookies={'cav_session':a['token']};headers['X-CSRF-Token']=a['csrf']
   async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url=ORIGIN,cookies=cookies)as client:return await client.request(method,path,headers=headers,**kwargs)
  return self.loop.run_until_complete(send())
 def create_session(self,name='a'):
  r=self.req(name,'POST','/v1/sessions',json={'title':'Fixture only'});self.assertEqual(r.status_code,201,r.text);return r.json()['session']['id']
 def select(self,name,tid):
  r=self.req(name,'POST',f'/v1/workspaces/{tid}/select',json={});self.assertEqual(r.status_code,200,r.text)
 def team(self):
  r=self.req('a','POST','/v1/workspaces',json={'name':'Fixture team'});self.assertEqual(r.status_code,201,r.text);tid=r.json()['workspace']['id']
  for n in ('b','c'):
   r=self.req('a','POST',f'/v1/workspaces/{tid}/members',json={'user_id':self.accounts[n]['user']['id'],'role':'member','expected_version':0});self.assertEqual(r.status_code,200,r.text)
  for n in ('a','b','c'):self.select(n,tid)
  return tid
 def role(self,sid,n,role,version=0,revoked=False):
  return self.req('a','POST',f'/v1/sessions/{sid}/roles',json={'user_id':self.accounts[n]['user']['id'],'role':role,'expected_version':version,'revoked':revoked})
 def track(self,sid,n='a'):
  r=self.req(n,'POST',f'/v1/sessions/{sid}/tracks',json={'source_type':'mic','client_instance':n+'-local'});self.assertEqual(r.status_code,201,r.text);return r.json()
 def seed(self,sid):
  self.store.execute("INSERT INTO tracks(id,session_id,source_type,client_instance,state,epoch,last_seen,token_hash,token_expires,origin_scope) VALUES(?,?,'mic','private-device','ended',1,0,?,0,'web')",('track-'+sid,sid,'hash-'+sid))
  self.store.execute('INSERT INTO segments VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',('segment-'+sid,sid,'track-'+sid,100,900,'fixture original','fixture translated',2,1,1,'fixture-v1','complete'))
  return 'segment-'+sid
 def test_admin_does_not_implicitly_read_member_content(self):
  tid=self.team();sid=self.create_session('b')
  self.assertEqual(self.req('a','GET',f'/v1/sessions/{sid}').status_code,404)
  self.assertEqual(self.req('a','GET',f'/v1/sessions/{sid}/events').status_code,404)
  self.assertEqual(self.req('b','GET',f'/v1/workspaces/{tid}/members').status_code,404)
  self.assertEqual(self.req('b','GET','/v1/sessions').json()['sessions'][0]['id'],sid)
 def test_viewer_projection_and_readonly(self):
  self.team();sid=self.create_session();seg=self.seed(sid);self.assertEqual(self.role(sid,'b','viewer').status_code,200)
  r=self.req('b','GET',f'/v1/sessions/{sid}');self.assertEqual(r.status_code,200,r.text);d=r.json()
  for key in ('owner_id','tenant_id','usage'):self.assertNotIn(key,d)
  self.assertNotIn('client_instance',d['tracks'][0]);self.assertFalse(d['permissions']['capture']);self.assertEqual(d['segments'][0]['translated_text'],'fixture translated')
  for p in [f'/v1/sessions/{sid}/export',f'/v1/sessions/{sid}/segments/{seg}/history']:
   self.assertIn(self.req('b','GET',p).status_code,(403,404))
  self.assertEqual(self.req('b','DELETE',f'/v1/sessions/{sid}').status_code,404)
  self.assertNotIn('usage',self.req('b','GET',f'/v1/sessions/{sid}/events').json()['snapshot'])
 def test_collector_controller_split_and_renew(self):
  self.team();sid=self.create_session();self.assertEqual(self.role(sid,'b','collector').status_code,200)
  grant=self.track(sid,'b');row=self.store.one('SELECT * FROM tracks WHERE id=?',(grant['track']['id'],));self.assertIsNone(self.app.state.streams.authorization_problem(row))
  self.assertEqual(self.req('b','POST',f'/v1/sessions/{sid}/tracks/{row["id"]}/renew',json={}).status_code,200)
  v=self.req('a','GET',f'/v1/sessions/{sid}').json()['version'];self.assertEqual(self.req('b','POST',f'/v1/sessions/{sid}/complete',json={'expected_version':v}).status_code,404)
  self.assertEqual(self.role(sid,'c','controller').status_code,200)
  self.assertEqual(self.req('c','POST',f'/v1/sessions/{sid}/tracks',json={'source_type':'mic','client_instance':'x'}).status_code,404)
  self.assertEqual(self.req('c','POST',f'/v1/sessions/{sid}/complete',json={'expected_version':v}).status_code,200)
 def test_removed_member_revoked_and_can_recover_personal_workspace(self):
  tid=self.team();sid=self.create_session();self.role(sid,'b','collector');g=self.track(sid,'b')
  r=self.req('a','POST',f'/v1/workspaces/{tid}/members',json={'user_id':self.accounts['b']['user']['id'],'role':'removed','expected_version':1});self.assertEqual(r.status_code,200,r.text)
  row=self.store.one('SELECT * FROM tracks WHERE id=?',(g['track']['id'],));self.assertEqual(self.app.state.streams.authorization_problem(row),'auth_revoked')
  self.assertEqual(self.req('b','GET',f'/v1/sessions/{sid}').status_code,403);self.assertEqual(self.req('b','GET','/v1/workspaces').status_code,200)
  self.select('b',self.accounts['b']['tenant']['id']);self.assertEqual(self.req('b','GET',f'/v1/sessions/{sid}').status_code,404)
 def test_role_cas_last_admin_and_scope_switch_reservation(self):
  tid=self.team();sid=self.create_session();self.role(sid,'b','collector');self.assertEqual(self.role(sid,'b','collector').status_code,409)
  r=self.req('a','POST',f'/v1/workspaces/{tid}/members',json={'user_id':self.accounts['a']['user']['id'],'role':'removed','expected_version':1});self.assertEqual(r.status_code,422,r.text)
  g=self.track(sid,'b');self.select('b',self.accounts['b']['tenant']['id']);self.assertEqual(self.store.one('SELECT state FROM tracks WHERE id=?',(g['track']['id'],))['state'],'ended')
 def test_expiry_gates_all_content_and_delete_cascades_not_usage(self):
  sid=self.create_session();seg=self.seed(sid)
  self.assertEqual(self.req('a','POST',f'/v1/sessions/{sid}/glossary',json={'expected_version':0,'entries':[{'source':'fixture','target':'term'}]}).status_code,200)
  self.assertEqual(self.req('a','POST',f'/v1/sessions/{sid}/segments/{seg}/edits',json={'expected_edit_version':0,'translated_text':'reviewed'}).status_code,201)
  self.store.execute('UPDATE sessions SET expires_at=? WHERE id=?',(time.time()-1,sid))
  for p in [f'/v1/sessions/{sid}',f'/v1/sessions/{sid}/events',f'/v1/sessions/{sid}/export',f'/v1/sessions/{sid}/transcript/export',f'/v1/sessions/{sid}/search?q=fixture',f'/v1/sessions/{sid}/segments/{seg}/history',f'/v1/sessions/{sid}/glossary']:
   r=self.req('a','GET',p);self.assertEqual(r.status_code,410,(p,r.text))
  self.assertEqual(self.req('a','GET',f'/v1/sessions/{sid}/retention').status_code,200)
  key=self.store.meter_key(self.accounts['a']['tenant']['id'],self.accounts['a']['user']['id']);self.store.execute('INSERT INTO usage_ledger VALUES(?,?,?)',(key,'2026-12-01',160))
  r=self.req('a','DELETE',f'/v1/sessions/{sid}');self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['receipt']['deletion_scope'],'local_sqlite_content')
  for table in ('segments','human_edits','transcript_history','session_term_sets','segment_term_context','session_events','session_roles'):
   self.assertEqual(self.store.one(f'SELECT COUNT(*) AS n FROM {table} WHERE session_id=?',(sid,))['n'],0,table)
  self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM glossary_versions WHERE scope='session' AND scope_id=?",(sid,))['n'],0)
  self.assertEqual(self.store.one('SELECT sample_count FROM usage_ledger WHERE meter_key=?',(key,))['sample_count'],160)
 def test_zero_day_is_completion_ttl_not_ram(self):
  sid=self.create_session();v=self.req('a','GET',f'/v1/sessions/{sid}').json()['version']
  r=self.req('a','POST',f'/v1/sessions/{sid}/retention',json={'retention_days':0,'expected_version':v});self.assertEqual(r.status_code,200,r.text)
  v=self.req('a','GET',f'/v1/sessions/{sid}').json()['version'];self.assertEqual(self.req('a','POST',f'/v1/sessions/{sid}/complete',json={'expected_version':v}).status_code,200)
  row=self.store.one('SELECT expires_at,retention_completed_at FROM sessions WHERE id=?',(sid,));self.assertAlmostEqual(row['expires_at']-row['retention_completed_at'],60)
 def test_terms_fixed_per_phrase_and_not_returned_in_public_event(self):
  sid=self.create_session();seg=self.seed(sid);self.store.execute('DELETE FROM segments WHERE id=?',(seg,));entries=[{'source':'fixture','target':'first'}]
  self.assertEqual(self.req('a','POST',f'/v1/sessions/{sid}/glossary',json={'expected_version':0,'entries':entries}).status_code,200)
  manager=self.app.state.streams;sent=[]
  async def send(e):sent.append(e)
  ctx=types.SimpleNamespace(track={'id':'track-'+sid,'session_id':sid},generation=0,superseded=False,ending=False,phrases=asyncio.Queue(3),translations=asyncio.Queue(3),send=send)
  self.loop.run_until_complete(manager.enqueue_phrase(ctx,(bytes(6400),100,300)));phrase=ctx.phrases.get_nowait()
  self.assertEqual(self.req('a','POST',f'/v1/sessions/{sid}/glossary',json={'expected_version':1,'entries':[{'source':'fixture','target':'second'}]}).status_code,200)
  with patch.object(manager,'current',return_value=True):
   self.loop.run_until_complete(manager.publish_phrase(ctx,phrase));self.loop.run_until_complete(manager.translate_phrase(ctx,ctx.translations.get_nowait()))
  self.assertEqual(self.provider.terms[-1]['entries'],entries);self.assertNotIn('terminology',sent[-1]);self.assertEqual(sent[-1]['type'],'translation.final')
  self.assertEqual(self.req('a','GET',f'/v1/sessions/{sid}').json()['segments'][0]['term_profile_version'],'tenant0/session1')
 def test_logout_stops_only_presenting_users_tracks_not_team_peers(self):
  self.team();sid=self.create_session();self.role(sid,'b','collector');a=self.track(sid,'a');b=self.track(sid,'b')
  self.assertEqual(self.req('a','POST','/v1/auth/logout',json={}).status_code,200)
  self.assertEqual(self.store.one('SELECT state FROM tracks WHERE id=?',(a['track']['id'],))['state'],'ended')
  self.assertEqual(self.store.one('SELECT state FROM tracks WHERE id=?',(b['track']['id'],))['state'],'created')
if __name__=='__main__':unittest.main(verbosity=2)
