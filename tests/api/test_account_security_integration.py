"""No-listener account security integration with fixture password callbacks and mocked wires."""
import asyncio,importlib.util,json,sys,tempfile,threading,time,types,unittest
from pathlib import Path
from unittest.mock import patch
import httpx
import services.api.app as module
from services.api import create_app,Settings
from services.api.store import digest
from services.api.streaming import Connection
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('account_no_socket_fixture',ROOT/'tests/api/test_events.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
ORIGIN='http://127.0.0.1:18930';CLIENT='chrome-extension://fixture-client'
CURRENT='fixture-current-password';NEW='fixture-new-password-123'
class Provider:
 async def health(self):return {'ready':True,'profile':'fixture'}
 async def transcribe(self,*args):raise AssertionError('No inference needed')
 async def translate(self,*args):raise AssertionError('No inference needed')
class Wire:
 def __init__(self):self.events=[];self.closed=[]
 async def send_json(self,event):self.events.append(event)
 async def close(self,**kwargs):self.closed.append(kwargs)
class AccountIntegrationTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.loop=fixture.NoSocketLoop();self.addCleanup(self.loop.close)
  for name,callback in [('password_hash',lambda password:'fixture-hash:'+password),('password_verify',lambda password,encoded:encoded=='fixture-hash:'+password)]:
   patcher=patch.object(module,name,side_effect=callback);patcher.start();self.addCleanup(patcher.stop)
  self.app=create_app(Settings(db_path=str(Path(self.tmp.name)/'db'),client_origins=(CLIENT,)),provider=Provider())
  self.store=self.app.state.store;self.addCleanup(self.store.db.close)
  self.accounts={}
  for name in ('a','b'):
   result=self.req('POST','/v1/auth/register',body={'email':name+'@example.test','password':CURRENT,'display_name':'Fixture '+name},token=None)
   self.assertEqual(result.status_code,201,result.text);self.accounts[name]={**result.json(),'cookie':result.cookies.get('cav_session')}
 def req(self,method,path,*,body=None,token='a',bearer=None,headers=None):
  return self.loop.run_until_complete(self.send(method,path,body=body,token=token,bearer=bearer,headers=headers))
 async def send(self,method,path,*,body=None,token='a',bearer=None,headers=None):
  values={'Origin':CLIENT if bearer else ORIGIN};cookies={}
  if bearer:values['Authorization']='Bearer '+bearer
  elif token:
   auth=self.accounts[token];cookies={'cav_session':auth['cookie']};values['X-CSRF-Token']=auth['csrf']
  if headers:values.update(headers)
  async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url=ORIGIN,cookies=cookies)as client:return await client.request(method,path,headers=values,**({'json':body}if body is not None else{}))
 def seed(self):
  a=self.accounts['a'];b=self.accounts['b'];uid=a['user']['id'];tid=a['tenant']['id'];other=b['user']['id']
  self.store.execute("INSERT INTO auth_tokens(hash,user_id,kind,csrf,expires,active_tenant_id) VALUES(?,?,'bearer',NULL,?,?)",(digest('fixture-bearer-A'),uid,time.time()+600,tid))
  self.store.execute("INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,created,started_at,expires_at) VALUES('s',?,?,?,'meeting','yue-zh-CN',?,?,?)",(uid,tid,'private fixture',time.time(),time.time(),time.time()+600))
  self.store.execute("INSERT INTO usage VALUES('s',160)")
  for name,hash_value in [('a',digest(a['cookie'])),('bearer',digest('fixture-bearer-A')),('b',digest(b['cookie']))]:
   self.store.execute("INSERT INTO tracks(id,session_id,source_type,client_instance,state,epoch,lease_generation,last_seen,token_hash,token_expires,origin_scope,auth_hash,origin_value,pending_token_hash,pending_token_expires) VALUES(?,'s','mic','fixture','active',1,1,?,'fixture-stream',?,'web',?,?,'pending-fixture',?)",('track-'+name,time.time(),time.time()+300,hash_value,ORIGIN,time.time()+300))
  self.store.execute("INSERT INTO segments VALUES('seg','s','track-a',0,200,'fixture private source','fixture translation',2,1,1,'fixture','complete')")
  self.store.execute("INSERT INTO invites VALUES('invite-a','s',?,?,0)",(digest('fixture-invite-secret'),time.time()+600))
  self.store.execute("INSERT INTO viewer_grants VALUES(?,?,?)",(digest('fixture-viewer-grant'),'invite-a',time.time()+600))
  key=self.store.meter_key(tid,uid);self.store.execute('INSERT INTO usage_ledger VALUES(?,?,?)',(key,'2026-12-01',160))
  wire=Wire();track=self.store.one("SELECT * FROM tracks WHERE id='track-a'");context=Connection(wire,track,1);context.body_guard=lambda:self.app.state.streams.current(context);context.queue.put_nowait(object());self.app.state.streams.connections[track['id']]=context
  return context,wire,key
 def test_password_change_revokes_all_own_credentials_invites_and_tracks_but_preserves_other_user_and_data(self):
  context,wire,key=self.seed();old=self.accounts['a']['cookie']
  result=self.req('POST','/v1/auth/password',body={'current_password':CURRENT,'new_password':NEW})
  self.assertEqual(result.status_code,200,result.text);self.assertEqual(result.json(),{'ok':True,'requires_login':True,'revoked_credentials':2,'revoked_viewing_invites':1})
  self.assertEqual(self.req('GET','/v1/auth/me').status_code,401)
  self.assertEqual(self.req('GET','/v1/auth/me',token=None,bearer='fixture-bearer-A').status_code,401)
  self.assertEqual(self.req('GET','/v1/sessions/s',token=None,bearer='fixture-viewer-grant').status_code,401)
  self.assertEqual(self.req('GET','/v1/auth/me',token='b').status_code,200)
  self.assertTrue(context.superseded);self.assertTrue(context.ended.is_set());self.assertTrue(context.queue.empty());self.assertNotIn('track-a',self.app.state.streams.connections)
  for name in ('a','bearer'):
   row=self.store.one('SELECT state,lease_generation,pending_token_hash FROM tracks WHERE id=?',('track-'+name,));self.assertEqual(row,{'state':'ended','lease_generation':2,'pending_token_hash':None})
  self.assertEqual(self.store.one("SELECT state,lease_generation FROM tracks WHERE id='track-b'"),{'state':'active','lease_generation':1})
  self.assertEqual(self.store.one("SELECT source_text FROM segments WHERE id='seg'")['source_text'],'fixture private source')
  self.assertEqual(self.store.one('SELECT sample_count FROM usage_ledger WHERE meter_key=?',(key,))['sample_count'],160)
  self.assertEqual(self.req('POST','/v1/auth/login',body={'email':'a@example.test','password':CURRENT},token=None).status_code,401)
  self.assertEqual(self.req('POST','/v1/auth/login',body={'email':'a@example.test','password':NEW},token=None).status_code,200)
  audit=json.dumps(self.store.all('SELECT * FROM account_security_audit'))
  for secret in (CURRENT,NEW,old,'fixture-bearer-A','fixture private source'):self.assertNotIn(secret,audit)
 def test_revoke_all_does_not_change_password_and_does_not_erase_content(self):
  self.seed();encoded=self.store.one('SELECT password_hash FROM users WHERE id=?',(self.accounts['a']['user']['id'],))['password_hash']
  result=self.req('POST','/v1/auth/revoke-all',body={'current_password':CURRENT});self.assertEqual(result.status_code,200,result.text)
  self.assertEqual(self.store.one('SELECT password_hash FROM users WHERE id=?',(self.accounts['a']['user']['id'],))['password_hash'],encoded)
  self.assertEqual(self.req('POST','/v1/auth/login',token=None,body={'email':'a@example.test','password':CURRENT}).status_code,200)
  self.assertEqual(self.store.one('SELECT COUNT(*) AS n FROM sessions')['n'],1)
 def test_wrong_password_or_unchanged_password_keeps_current_identity_and_audit_untouched(self):
  for body,status in [({'current_password':'wrong password','new_password':NEW},403),({'current_password':CURRENT,'new_password':CURRENT},422)]:
   result=self.req('POST','/v1/auth/password',body=body);self.assertEqual(result.status_code,status,result.text)
   self.assertNotIn('wrong password',result.text);self.assertNotIn(CURRENT,result.text);self.assertEqual(self.req('GET','/v1/auth/me').status_code,200)
  self.assertEqual(self.store.one('SELECT COUNT(*) AS n FROM account_security_audit')['n'],0)
 def test_login_verification_started_before_revoke_all_cannot_issue_a_new_old_epoch_credential(self):
  service=self.app.state.account_security
  login_started=threading.Event();release=threading.Event()
  def verify(password,encoded):
   login_started.set();release.wait(5);return encoded=='fixture-hash:'+password
  async def exercise():
   with patch.object(module,'password_verify',side_effect=verify):
    pending=asyncio.create_task(self.send('POST','/v1/auth/login',token=None,body={'email':'a@example.test','password':CURRENT}))
    await asyncio.to_thread(lambda:self.assertTrue(login_started.wait(3)))
    result=await self.send('POST','/v1/auth/revoke-all',body={'current_password':CURRENT});self.assertEqual(result.status_code,200,result.text)
    release.set();return await pending
  try:result=self.loop.run_until_complete(asyncio.wait_for(exercise(),8))
  finally:release.set()
  self.assertEqual(result.status_code,401,result.text)
  self.assertEqual(self.store.one('SELECT COUNT(*) AS n FROM auth_tokens WHERE user_id=?',(self.accounts['a']['user']['id'],))['n'],0)
 def test_new_login_after_revocation_is_not_cleared_by_late_postcommit_cleanup(self):
  wait=asyncio.Event();started=asyncio.Event();original=self.app.state.streams.revoke_credentials
  async def slow_cleanup(credentials):started.set();await wait.wait();await original(credentials)
  async def exercise():
   with patch.object(self.app.state.streams,'revoke_credentials',side_effect=slow_cleanup):
    pending=asyncio.create_task(self.send('POST','/v1/auth/revoke-all',body={'current_password':CURRENT}));await asyncio.wait_for(started.wait(),3)
    login=await self.send('POST','/v1/auth/login',token=None,body={'email':'a@example.test','password':CURRENT});self.assertEqual(login.status_code,200,login.text)
    token=login.cookies.get('cav_session');wait.set();await pending;return token
  token=self.loop.run_until_complete(asyncio.wait_for(exercise(),8))
  self.assertIsNotNone(self.store.one('SELECT hash FROM auth_tokens WHERE hash=?',(digest(token),)))
 async def late_response_cookie_race(self,path,body,password,hook):
  wait=asyncio.Event();started=asyncio.Event();original=getattr(self.app.state.streams,hook)
  async def cleanup(*args,**kwargs):
   started.set();await asyncio.wait_for(wait.wait(),3);return await original(*args,**kwargs)
  async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url=ORIGIN)as client:
   client.cookies.set("cav_session",self.accounts["a"]["cookie"],domain="127.0.0.1",path="/")
   headers={"Origin":ORIGIN,"X-CSRF-Token":self.accounts["a"]["csrf"]}
   with patch.object(self.app.state.streams,hook,side_effect=cleanup):
    pending=asyncio.create_task(client.post(path,headers=headers,json=body))
    try:
     await asyncio.wait_for(started.wait(),3)
     login=await client.post("/v1/auth/login",headers={"Origin":ORIGIN},json={"email":"a@example.test","password":password})
     self.assertEqual(login.status_code,200,login.text);new_cookie=client.cookies.get("cav_session")
     self.assertNotEqual(new_cookie,self.accounts["a"]["cookie"])
     wait.set();old_response=await asyncio.wait_for(pending,3)
     self.assertEqual(old_response.status_code,200,old_response.text)
     self.assertEqual(client.cookies.get("cav_session"),new_cookie,"An old response must not clear a later login cookie")
     self.assertNotIn("set-cookie",old_response.headers)
     self.assertEqual((await client.get("/v1/auth/me")).status_code,200)
    finally:
     wait.set()
     if not pending.done():pending.cancel()
     await asyncio.gather(pending,return_exceptions=True)

 def test_late_revoke_all_response_does_not_delete_new_shared_cookie(self):
  self.loop.run_until_complete(self.late_response_cookie_race("/v1/auth/revoke-all",{"current_password":CURRENT},CURRENT,"revoke_credentials"))

 def test_late_password_change_response_does_not_delete_new_shared_cookie(self):
  self.loop.run_until_complete(self.late_response_cookie_race("/v1/auth/password",{"current_password":CURRENT,"new_password":NEW},NEW,"revoke_credentials"))

 def test_late_single_logout_response_does_not_delete_new_shared_cookie(self):
  self.loop.run_until_complete(self.late_response_cookie_race("/v1/auth/logout",{},CURRENT,"end_owner"))

 def test_removed_selected_workspace_member_can_still_secure_own_account(self):
  a=self.accounts['a'];self.store.execute("INSERT INTO tenants VALUES('team','Fixture team')")
  self.store.execute("INSERT INTO memberships VALUES('team',?,'member','removed',1,?)",(a['user']['id'],time.time()))
  self.store.execute("UPDATE auth_tokens SET active_tenant_id='team' WHERE hash=?",(digest(a['cookie']),))
  result=self.req('POST','/v1/auth/revoke-all',body={'current_password':CURRENT});self.assertEqual(result.status_code,200,result.text)
  self.assertEqual(self.req('GET','/v1/auth/me').status_code,401)

if __name__=='__main__':unittest.main()
