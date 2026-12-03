"""Workspace switch ASGI fixtures: memory DB/no-socket loop, no models or listeners."""
import asyncio,copy,importlib.util,pathlib,time,unittest
from unittest.mock import patch
import httpx
from services.api import create_app,Settings
from services.api.store import digest
from services.api.streaming import Connection
ROOT=pathlib.Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('switch_isolation_no_socket',ROOT/'tests/api/test_events.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)

class Provider:
 async def health(self):return {'ready':True,'profile':'explicit-fixture'}
 async def transcribe(self,*args):raise AssertionError('No model calls')
 async def translate(self,*args):raise AssertionError('No model calls')
class Wire:
 def __init__(self):self.events=[];self.closed=[]
 async def send_json(self,event):self.events.append(copy.deepcopy(event))
 async def close(self,**fields):self.closed.append(fields)

class WorkspaceSwitchIsolationTests(unittest.TestCase):
 def setUp(self):
  self.loop=fixture.NoSocketLoop();self.addCleanup(self.loop.close)
  self.app=create_app(Settings(db_path=':memory:',allow_native_clients=True),provider=Provider())
  self.store=self.app.state.store;self.addCleanup(self.store.db.close);self.manager=self.app.state.streams
  self.contexts={};now=time.time()
  with self.store.transaction()as db:
   for tid in ('team','home','third','peer-home'):db.execute('INSERT INTO tenants VALUES(?,?)',(tid,'Fixture '+tid))
   for user,home in (('u','home'),('peer','peer-home')):
    db.execute('INSERT INTO users VALUES(?,?,?,?,?)',(user,home,user+'@example.test','Fixture '+user,'not-a-password'))
    db.execute("INSERT INTO memberships VALUES(?,?,'org_admin','active',1,?)",(home,user,now))
    db.execute("INSERT INTO memberships VALUES('team',?,'member','active',1,?)",(user,now))
   db.execute("INSERT INTO memberships VALUES('third','u','member','active',1,?)",(now,))
   for token,user in (('a1','u'),('a2','u'),('peer1','peer')):
    db.execute("INSERT INTO auth_tokens(hash,user_id,kind,csrf,expires,active_tenant_id) VALUES(?,?,'bearer',NULL,?,'team')",(digest('fixture-'+token),user,now+600))
   for sid in ('s1','s2','s3','s4'):
    db.execute("INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,created,started_at,expires_at) VALUES(?,'u','team',?,'conversation','yue-zh-CN',?,?,?)",(sid,'Private fixture '+sid,now,now,now+600))
    db.execute('INSERT INTO usage VALUES(?,160)',(sid,))
   db.execute("INSERT INTO session_roles VALUES('s2','peer','collector',0,1,?)",(now,))
   for track,sid,token,state in (('active-a1','s1','a1','active'),('active-a2','s1','a2','active'),('active-peer','s2','peer1','active'),('reserved-a1','s3','a1','created'),('reserved-a2','s4','a2','created')):
    db.execute("INSERT INTO tracks(id,session_id,source_type,client_instance,state,epoch,lease_generation,last_seen,token_hash,token_expires,origin_scope,auth_hash,origin_value,pending_token_hash,pending_token_expires) VALUES(?,?,'mic','fixture',?,1,1,?,?,?,'native',?,'','fixture-pending',?)",(track,sid,state,now,digest('stream-'+track),now+300,digest('fixture-'+token),now+300))
   db.execute("INSERT INTO segments VALUES('segment','s1','active-a1',0,10,'private source','private translation',2,1,1,'fixture','complete')")
   db.execute("INSERT INTO invites VALUES('invite','s1',?,?,0)",(digest('fixture-invite'),now+600))
  for track in ('active-a1','active-a2','active-peer'):
   wire=Wire();row=self.store.one('SELECT * FROM tracks WHERE id=?',(track,));context=Connection(wire,row,1)
   context.body_guard=lambda c=context:self.manager.current(c)
   context.queue.put_nowait(object());context.phrases.put_nowait(object());context.translations.put_nowait(object())
   context.online_partial={'session_id':row['session_id'],'track_id':track,'source_text':'temporary fixture'}
   self.manager.connections[track]=context;self.contexts[track]=context
 async def send(self,method,path,token='a1',**kwargs):
  async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://127.0.0.1:18930')as client:
   return await client.request(method,path,headers={'Authorization':'Bearer fixture-'+token},**kwargs)
 def request(self,*args,**kwargs):return self.loop.run_until_complete(asyncio.wait_for(self.send(*args,**kwargs),5))
 def test_switch_revokes_only_presenting_credential_and_reservations(self):
  result=self.request('POST','/v1/workspaces/home/select',json={});self.assertEqual(result.status_code,200,result.text)
  self.assertEqual(result.json()['tenant']['id'],'home')
  for track in ('active-a1','reserved-a1'):
   row=self.store.one('SELECT state,lease_generation,pending_token_hash FROM tracks WHERE id=?',(track,))
   self.assertEqual(row['state'],'ended');self.assertEqual(row['lease_generation'],2)
  own=self.contexts['active-a1'];self.assertTrue(own.superseded);self.assertTrue(own.ended.is_set());self.assertIsNone(own.online_partial)
  self.assertTrue(own.queue.empty());self.assertTrue(own.phrases.empty());self.assertTrue(own.translations.empty())
  for track in ('active-a2','active-peer'):
   row=self.store.one('SELECT state,lease_generation FROM tracks WHERE id=?',(track,))
   self.assertEqual(row,{'state':'active','lease_generation':1});self.assertFalse(self.contexts[track].superseded)
  self.assertEqual(self.store.one("SELECT state FROM tracks WHERE id='reserved-a2'")['state'],'created')
  tokens=self.store.all('SELECT active_tenant_id FROM auth_tokens WHERE hash=?',(digest('fixture-a2'),));self.assertEqual(tokens[0]['active_tenant_id'],'team')
  self.assertEqual(self.store.one("SELECT source_text FROM segments WHERE id='segment'")['source_text'],'private source')
  self.assertEqual(self.store.one("SELECT revoked FROM invites WHERE id='invite'")['revoked'],0)
  self.assertEqual(self.store.one("SELECT sample_count FROM usage WHERE session_id='s1'")['sample_count'],160)
 def test_after_switch_old_workspace_reads_deny_but_peer_credentials_still_read(self):
  self.request('POST','/v1/workspaces/home/select',json={})
  self.assertEqual(self.request('GET','/v1/sessions/s1').status_code,404)
  self.assertEqual(self.request('GET','/v1/sessions/s1',token='a2').status_code,200)
  self.assertEqual(self.request('GET','/v1/sessions/s2',token='peer1').status_code,200)
  self.assertEqual(self.request('GET','/v1/sessions').json()['sessions'],[])
 def test_unknown_or_nonmember_workspace_does_not_cut_current_sources(self):
  for target in ('unknown','peer-home'):
   result=self.request('POST','/v1/workspaces/'+target+'/select',json={});self.assertEqual(result.status_code,404,result.text)
  self.assertEqual(self.store.one('SELECT active_tenant_id FROM auth_tokens WHERE hash=?',(digest('fixture-a1'),))['active_tenant_id'],'team')
  self.assertFalse(self.contexts['active-a1'].superseded);self.assertEqual(self.store.one("SELECT state FROM tracks WHERE id='reserved-a1'")['state'],'created')
 def test_get_reconciliation_reports_committed_switch_after_response_loss(self):
  # Simulate a caller discarding a successful POST reply. No second POST is sent.
  self.assertEqual(self.request('POST','/v1/workspaces/home/select',json={}).status_code,200)
  result=self.request('GET','/v1/workspaces');self.assertEqual(result.json()['active_tenant_id'],'home')
  self.assertEqual(self.store.one("SELECT COUNT(*)AS n FROM access_audit WHERE action='workspace.switched'")['n'],1)
 def test_later_switch_during_cleanup_wins_without_touching_another_credential(self):
  entered=asyncio.Event();release=asyncio.Event();original=self.manager.stop_admission
  async def delayed(context,code):entered.set();await asyncio.wait_for(release.wait(),3);await original(context,code)
  async def exercise():
   with patch.object(self.manager,'stop_admission',side_effect=delayed):
    pending=asyncio.create_task(self.send('POST','/v1/workspaces/home/select',json={}))
    try:
     await asyncio.wait_for(entered.wait(),3)
     self.app.state.access.switch(digest('fixture-a1'),'u','third')
     release.set();response=await asyncio.wait_for(pending,3)
     self.assertEqual(response.status_code,200,response.text);self.assertEqual(response.json()['tenant']['id'],'third')
    finally:
     release.set()
     if not pending.done():pending.cancel()
     await asyncio.gather(pending,return_exceptions=True)
  self.loop.run_until_complete(exercise())
  self.assertEqual(self.request('GET','/v1/workspaces').json()['active_tenant_id'],'third')
  self.assertFalse(self.contexts['active-a2'].superseded)
 def test_revoked_credential_during_cleanup_cannot_return_a_current_identity(self):
  original=self.manager.stop_admission
  async def revoke(context,code):
   await original(context,code);self.store.execute('DELETE FROM auth_tokens WHERE hash=?',(digest('fixture-a1'),))
  with patch.object(self.manager,'stop_admission',side_effect=revoke):
   result=self.request('POST','/v1/workspaces/home/select',json={})
  self.assertEqual(result.status_code,401,result.text);self.assertNotIn('private source',result.text)

if __name__=='__main__':unittest.main()
