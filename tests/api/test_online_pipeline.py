"""Public online pipeline tests: temporary DB, no sockets/model/device/lifespan."""
import asyncio,copy,importlib.util,json,pathlib,time,unittest
import httpx
from services.api import create_app,Settings
from services.api.store import digest
from services.api.audio import HEADER
from services.api.streaming import Connection
from services.api.online_pipeline import OnlineTrackPipeline,PROFILE
ROOT=pathlib.Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('online_no_socket_fixture',ROOT/'tests/api/test_events.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
ORIGIN='http://127.0.0.1:18930'
def packet(seq=0,pts=0,count=320,epoch=3):return HEADER.pack(b'CAV1',1,0,40,epoch,seq,pts,count,count*2,0)+bytes(count*2)
def event(revision=1,final=False,segment='native1',start=0,end=20):
 return dict(type='asr.final'if final else'asr.partial',session_id='s',track_id='tr',epoch=3,segment_id=segment,revision=revision,source_revision=revision,is_final=final,start_ms=start,end_ms=end,source_text='fixture final'if final else'fixture partial',model_profile_version=PROFILE)
class Wire:
 def __init__(self):self.events=[];self.closed=[]
 async def send_json(self,event):self.events.append(copy.deepcopy(event))
 async def close(self,**kwargs):self.closed.append(kwargs)
class Handle:
 def __init__(self):self.cancelled=0;self.feeds=0;self.finals=0;self.gate=None;self.entered=None
 async def feed(self,frame):
  self.feeds+=1
  if self.entered:self.entered.set()
  if self.gate:await self.gate.wait()
  return {'events':[event()], 'next_seq':str(frame.seq+1),'accepted_pts_end':str(frame.pts+frame.sample_count),'duplicate':False}
 async def finish(self):self.finals+=1;return {'events':[event(2,True)],'next_seq':'1','accepted_pts_end':'320','duplicate':False,'ended':True}
 async def cancel(self):self.cancelled+=1
class Provider:
 def __init__(self):self.translations=[];self.handle=Handle()
 async def health(self):return {'ready':True,'profile':PROFILE,'streaming_asr':True}
 async def open_online(self,*args):return self.handle
 async def transcribe(self,*args):raise AssertionError('Online must never call phrase ASR')
 async def translate(self,text,*,terminology=None):self.translations.append((text,terminology));return {'translated_text':'fixture translated'}
class PublicOnlineTests(unittest.TestCase):
 def setUp(self):
  self.loop=fixture.NoSocketLoop();self.addCleanup(self.loop.close);self.provider=Provider()
  self.app=create_app(Settings(db_path=':memory:',inference_asr_mode='online'),provider=self.provider)
  self.store=self.app.state.store;self.addCleanup(self.store.db.close);self.manager=self.app.state.streams
  now=time.time();auth=digest('fixture-auth')
  with self.store.transaction()as db:
   db.execute('INSERT INTO tenants VALUES(?,?)',('t','fixture'))
   db.execute('INSERT INTO users VALUES(?,?,?,?,?)',('u','t','fixture@example.test','fixture','not-a-login-hash'))
   db.execute('INSERT INTO auth_tokens(hash,user_id,kind,csrf,expires,active_tenant_id) VALUES(?,?,?,?,?,?)',(auth,'u','cookie','fixture-csrf',now+600,'t'))
   db.execute('INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,created,started_at,expires_at) VALUES(?,?,?,?,?,?,?,?,?)',('s','u','t','fixture','conversation','yue-zh-CN',now,now,now+600))
   db.execute('INSERT INTO usage VALUES(?,0)',('s',))
   db.execute("INSERT INTO tracks(id,session_id,source_type,client_instance,state,epoch,lease_generation,last_seen,token_hash,token_expires,origin_scope,auth_hash,origin_value) VALUES(?,?,?,?,'active',3,1,?,?,?,'web',?,?)",('tr','s','mic','fixture',now,'fixture-token',now+300,auth,ORIGIN))
  self.manager.access.initialize_personal('u','t');self.wire=Wire()
  self.ctx=Connection(self.wire,self.store.one("SELECT * FROM tracks WHERE id='tr'"),1,online_mode=True,online_handle=self.provider.handle)
  self.ctx.body_guard=lambda:self.manager.current(self.ctx);self.manager.connections['tr']=self.ctx
  self.pipeline=OnlineTrackPipeline(self.manager,self.ctx)
 def run_async(self,fn):return self.loop.run_until_complete(asyncio.wait_for(fn(),5))
 async def request(self,path,*,viewer=None):
  headers={'Origin':ORIGIN};cookies={'cav_session':'fixture-auth'}
  if viewer:headers['Authorization']='Bearer '+viewer;cookies={}
  async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url=ORIGIN,headers=headers,cookies=cookies)as client:return await client.get(path)
 def test_partial_is_volatile_projection_not_history_events_export_or_billing(self):
  async def exercise():
   await self.pipeline.publish([event()]);self.assertEqual(self.manager.partial_segments('s')[0]['source_text'],'fixture partial')
   for table in('segments','transcript_history'):self.assertEqual(self.store.one('SELECT COUNT(*) AS n FROM '+table)['n'],0)
   self.assertEqual(self.provider.translations,[]);self.assertEqual(self.store.one("SELECT sample_count FROM usage WHERE session_id='s'")['sample_count'],0)
   snapshot=await self.request('/v1/sessions/s');self.assertEqual(snapshot.json()['segments'],[]);self.assertEqual(len(snapshot.json()['partial_segments']),1)
   envelope=(await self.request('/v1/sessions/s/events')).json();self.assertEqual(len(envelope['partial_segments']),1)
   cursor=envelope['cursor'];polled=(await self.request('/v1/sessions/s/events?after='+cursor)).json();self.assertEqual(polled['cursor'],cursor);self.assertEqual(polled['events'],[]);self.assertEqual(len(polled['partial_segments']),1)
   export=await self.request('/v1/sessions/s/export?format=json');self.assertNotIn('fixture partial',export.text)
  self.run_async(exercise)
 def test_final_commits_before_mt_and_uses_next_revision_not_fixed_two(self):
  async def exercise():
   await self.pipeline.publish([event(7)]);await self.pipeline.publish([event(8,True)])
   row=self.store.one('SELECT * FROM segments');self.assertEqual(row['source_revision'],8);self.assertEqual(row['revision'],8);self.assertIsNone(row['translated_text']);self.assertEqual(self.manager.partial_segments('s'),[])
   self.assertEqual(self.provider.translations,[]);queued=self.ctx.translations.get_nowait();self.ctx.translations.task_done()
   await self.manager.translate_phrase(self.ctx,queued)
   row=self.store.one('SELECT * FROM segments');self.assertEqual(row['revision'],9);self.assertEqual(row['source_revision'],8);self.assertEqual(row['translated_text'],'fixture translated')
   self.assertEqual([e['type']for e in self.wire.events],['asr.partial','asr.final','translation.final'])
  self.run_async(exercise)
 def test_polling_viewer_partial_has_no_owner_usage_client_or_private_lease(self):
  async def exercise():
   self.store.execute("INSERT INTO invites VALUES('i','s','fixture-invite',?,0)",(time.time()+600,));self.store.execute("INSERT INTO viewer_grants VALUES(?,'i',?)",(digest('fixture-viewer'),time.time()+600))
   await self.pipeline.publish([event()]);response=await self.request('/v1/sessions/s/events',viewer='fixture-viewer');self.assertEqual(response.status_code,200,response.text)
   body=response.json();self.assertEqual(len(body['partial_segments']),1)
   for secret in('owner_id','tenant_id','client_instance','usage','lease_token','X-Stream-Lease'):self.assertNotIn(secret,json.dumps(body))
   self.store.execute("UPDATE invites SET revoked=1 WHERE id='i'");self.assertEqual((await self.request('/v1/sessions/s/events',viewer='fixture-viewer')).status_code,401)
  self.run_async(exercise)
 def test_normal_end_finishes_native_then_translates_and_closes_private_lease(self):
  async def exercise():
   self.manager.accept_frame(self.ctx,packet());self.manager.begin_drain(self.ctx)
   await self.manager.consume(self.ctx)
   self.assertEqual(self.provider.handle.feeds,1);self.assertEqual(self.provider.handle.finals,1);self.assertEqual(self.provider.handle.cancelled,1)
   self.assertEqual(self.ctx.queued_samples,0);self.assertTrue(self.ctx.ended.is_set());self.assertIsNone(self.ctx.online_partial)
   self.assertEqual(self.store.one('SELECT translated_text FROM segments')['translated_text'],'fixture translated')
   self.assertEqual(self.wire.events[-1]['type'],'stream.ended')
  self.run_async(exercise)
 def test_revocation_during_feed_cancels_remote_clears_partial_and_discards_late_output(self):
  async def exercise():
   await self.pipeline.publish([event()]);handle=self.provider.handle;handle.gate=asyncio.Event();handle.entered=asyncio.Event()
   self.manager.accept_frame(self.ctx,packet());self.ctx.worker=self.manager.spawn(self.manager.consume(self.ctx));await handle.entered.wait()
   self.store.execute('DELETE FROM auth_tokens');await self.manager.revoke_connection(self.ctx,'auth_revoked')
   self.assertEqual(handle.cancelled,1);self.assertEqual(self.manager.partial_segments('s'),[]);self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM segments')['n'],0);self.assertTrue(self.ctx.superseded)
  self.run_async(exercise)
 def test_invalid_revision_does_not_commit_or_send_an_extra_partial(self):
  async def exercise():
   await self.pipeline.publish([event(3)])
   with self.assertRaisesRegex(ValueError,'revision'):await self.pipeline.publish([event(2)])
   self.assertEqual(len(self.wire.events),1);self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM segments')['n'],0)
  self.run_async(exercise)
 def test_decreasing_end_with_newer_revision_never_shortens_the_active_segment(self):
  async def exercise():
   await self.pipeline.publish([event(1,end=40)])
   with self.assertRaisesRegex(ValueError,"revision"):await self.pipeline.publish([event(2,True,end=20)])
   self.assertEqual(len(self.wire.events),1);self.assertEqual(self.store.one("SELECT COUNT(*)AS n FROM segments")["n"],0)
  self.run_async(exercise)
 def test_final_only_mt_backpressure_keeps_source_and_advances_its_revision(self):
  async def exercise():
   for _ in range(3):self.ctx.translations.put_nowait({'fixture':True})
   await self.pipeline.publish([event(5,True)])
   row=self.store.one('SELECT revision,source_revision,translation_state FROM segments');self.assertEqual(row,{'revision':6,'source_revision':5,'translation_state':'skipped_backpressure'})
   self.assertEqual(self.provider.translations,[]);self.assertEqual(self.manager.partial_segments('s'),[])
  self.run_async(exercise)
 def test_capability_is_explicit_mode_and_requires_positive_online_health(self):
  async def exercise():
   body=(await self.request('/v1/capabilities')).json();self.assertTrue(body['streaming_asr']);self.assertTrue(body['partial_captions']);self.assertFalse(body['phrase_based_asr'])
   self.provider.health=lambda:asyncio.sleep(0,result={'ready':True,'profile':'phrase-fixture'});self.app.state.readiness.invalidate()
   body=(await self.request('/v1/capabilities')).json();self.assertFalse(body['streaming_asr']);self.assertFalse(body['partial_captions']);self.assertFalse(body['provider_ready'])
  self.run_async(exercise)
if __name__=='__main__':unittest.main()
