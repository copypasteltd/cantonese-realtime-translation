"""Directory scope races in no-socket ASGI; fake readiness, temporary-memory DB only."""
import asyncio,importlib.util,pathlib,time,unittest
from unittest.mock import patch
import httpx
from services.api import create_app,Settings
from services.api.store import digest
ROOT=pathlib.Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('directory_no_socket',ROOT/'tests/api/test_events.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
ORIGIN='http://127.0.0.1:18930'
class Provider:
 async def health(self):return {'ready':True,'profile':'fixture'}
 async def transcribe(self,*args):raise AssertionError('No audio')
 async def translate(self,*args):raise AssertionError('No translation')
class DirectoryScopeTests(unittest.TestCase):
 def setUp(self):
  self.loop=fixture.NoSocketLoop();self.addCleanup(self.loop.close)
  self.app=create_app(Settings(db_path=':memory:'),provider=Provider());self.store=self.app.state.store;self.addCleanup(self.store.db.close)
  now=time.time()
  with self.store.transaction()as db:
   for tenant in ('team','home'):db.execute('INSERT INTO tenants VALUES(?,?)',(tenant,'fixture '+tenant))
   db.execute("INSERT INTO users VALUES('owner','team','owner@example.test','Owner','not-a-password')")
   db.execute("INSERT INTO users VALUES('reader','home','reader@example.test','Reader','not-a-password')")
   db.execute("INSERT INTO memberships VALUES('team','owner','org_admin','active',1,?)",(now,))
   db.execute("INSERT INTO memberships VALUES('home','reader','org_admin','active',1,?)",(now,))
   db.execute("INSERT INTO memberships VALUES('team','reader','member','active',1,?)",(now,))
   db.execute("INSERT INTO auth_tokens(hash,user_id,kind,csrf,expires,active_tenant_id) VALUES(?,'reader','cookie','fixture-csrf',?,'team')",(digest('fixture-reader-token'),now+600))
   for index in range(2):
    sid='s'+str(index)
    db.execute("INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,created,expires_at) VALUES(?,'owner','team',?,'meeting','yue-zh-CN',?,?)",(sid,'private-title-'+sid,now-index,now+600))
    db.execute('INSERT INTO usage VALUES(?,0)',(sid,))
    db.execute("INSERT INTO session_roles VALUES(?,'reader','viewer',0,1,?)",(sid,now))
 def request(self,path='/v1/sessions'):
  async def send():
   async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url=ORIGIN,cookies={'cav_session':'fixture-reader-token'})as client:
    return await client.get(path,headers={'Origin':ORIGIN})
  return self.loop.run_until_complete(asyncio.wait_for(send(),4))
 def on_second_snapshot(self,mutation):
  count=0
  async def health():
   nonlocal count
   count+=1
   if count==2:mutation()
   await asyncio.sleep(0)
   return {'ready':True,'profile':'fixture'}
  return patch.object(self.app.state.readiness,'health',side_effect=health)
 def test_revoked_earlier_role_during_later_snapshot_is_not_returned(self):
  with self.on_second_snapshot(lambda:self.store.execute("UPDATE session_roles SET revoked=1 WHERE session_id='s0' AND user_id='reader'")):
   result=self.request()
  self.assertEqual(result.status_code,200,result.text)
  self.assertEqual([s['id']for s in result.json()['sessions']],['s1'])
  self.assertNotIn('private-title-s0',result.text)
 def test_current_membership_removal_during_later_snapshot_denies_whole_directory(self):
  with self.on_second_snapshot(lambda:self.store.execute("UPDATE memberships SET status='removed' WHERE user_id='reader' AND tenant_id='team'")):
   result=self.request()
  self.assertEqual(result.status_code,403,result.text)
  self.assertNotIn('private-title',result.text)
 def test_same_credential_workspace_change_does_not_return_old_workspace_rows(self):
  with self.on_second_snapshot(lambda:self.store.execute("UPDATE auth_tokens SET active_tenant_id='home' WHERE hash=?",(digest('fixture-reader-token'),))):
   result=self.request()
  self.assertEqual(result.status_code,403,result.text);self.assertNotIn('private-title',result.text)
 def test_revoked_credential_during_later_snapshot_denies_whole_directory(self):
  with self.on_second_snapshot(lambda:self.store.execute('DELETE FROM auth_tokens')):
   result=self.request()
  self.assertEqual(result.status_code,401,result.text);self.assertNotIn('private-title',result.text)
 def test_expired_earlier_content_during_later_snapshot_is_filtered(self):
  with self.on_second_snapshot(lambda:self.store.execute("UPDATE sessions SET expires_at=? WHERE id='s0'",(time.time()-1,))):
   result=self.request()
  self.assertEqual(result.status_code,200,result.text);self.assertEqual([s['id']for s in result.json()['sessions']],['s1']);self.assertNotIn('private-title-s0',result.text)
 def test_permission_change_is_reprojected_at_response_not_cached_in_first_row(self):
  self.store.execute("INSERT INTO session_roles VALUES('s0','reader','collector',0,1,?)",(time.time(),))
  with self.on_second_snapshot(lambda:self.store.execute("UPDATE session_roles SET revoked=1 WHERE session_id='s0' AND role='collector'")):
   result=self.request()
  self.assertEqual(result.status_code,200,result.text);row=next(s for s in result.json()['sessions']if s['id']=='s0')
  self.assertFalse(row['permissions']['capture']);self.assertTrue(row['permissions']['read'])
  self.assertNotIn('owner_id',row);self.assertNotIn('tenant_id',row);self.assertNotIn('usage',row)
 def test_removed_selected_workspace_recovery_get_reports_home_without_a_switch(self):
  self.store.execute("UPDATE memberships SET status='removed' WHERE user_id='reader' AND tenant_id='team'")
  before=self.store.one('SELECT active_tenant_id FROM auth_tokens')['active_tenant_id']
  result=self.request('/v1/workspaces');self.assertEqual(result.status_code,200,result.text)
  self.assertEqual(result.json()['active_tenant_id'],'home');self.assertEqual([r['id']for r in result.json()['workspaces']],['home'])
  self.assertEqual(self.store.one('SELECT active_tenant_id FROM auth_tokens')['active_tenant_id'],before)
if __name__=='__main__':unittest.main()
