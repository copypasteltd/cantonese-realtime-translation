"""Public WS coroutine -> real HTTP adapter -> private ASGI with fake native only."""
import asyncio,copy,importlib.util,pathlib,sys,time,unittest
from unittest.mock import patch
import httpx
ROOT=pathlib.Path(__file__).resolve().parents[2]
WORKER=ROOT/'services/inference-worker'
if str(WORKER)not in sys.path:sys.path.insert(0,str(WORKER))
from inference_worker.app import create_app as worker_app
from inference_worker.config import Settings as WorkerSettings,ONLINE_PROVIDER,MT_PROVIDER,ONLINE_MODEL_PROFILE
from inference_worker.runtime import Runtime
from services.api.online_transport import OnlineTransport
from services.api import create_app,Settings
from services.api.store import digest
from services.api.audio import HEADER
spec=importlib.util.spec_from_file_location('full_online_nosocket',ROOT/'tests/api/test_events.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
ORIGIN='http://127.0.0.1:18930';KEY='fixture-private-key'
class Native:
 def __init__(self):self.count=0;self.closed=False
 def event(self,final=False):return dict(type='asr.final'if final else'asr.partial',segment_id='native_segment',revision=self.count+1 if final else self.count,source_revision=self.count+1 if final else self.count,start_ms=0,end_ms=self.count*20,source_text='fixture complete'if final else'fixture current '+str(self.count),is_final=final,model_profile_version=ONLINE_MODEL_PROFILE)
 def feed(self,pcm,pts):self.count+=1;return[self.event()]
 def finish(self):return[self.event(True)]if self.count else[]
 def close(self):self.closed=True
class Recognizer:
 def __init__(self):self.streams=[]
 def create_stream(self):
  native=Native();self.streams.append(native);return native
class Wire:
 def __init__(self,token,epoch,*,disconnect=False):
  self.headers={'origin':ORIGIN};self.query_params={};self.output=[];self.input=asyncio.Queue();self.closed=[];self.ready=asyncio.Event();self.partial=asyncio.Event();self.accepted=False
  self.input.put_nowait({'type':'websocket.receive','text':'{"type":"authenticate","protocol":1,"token":"'+token+'"}'})
  self.epoch=epoch;self.disconnect=disconnect
 async def accept(self):self.accepted=True
 async def receive(self):return await self.input.get()
 async def send_json(self,value):
  self.output.append(copy.deepcopy(value))
  if value['type']=='stream.ready':self.ready.set()
  if value['type']=='asr.partial':self.partial.set()
 async def close(self,**kwargs):self.closed.append(kwargs)
 def pcm(self,seq=0):self.input.put_nowait({'type':'websocket.receive','bytes':HEADER.pack(b'CAV1',1,0,40,self.epoch,seq,seq*320,320,640,0)+bytes(640)})
 def end(self):self.input.put_nowait({'type':'websocket.receive','text':'{"type":"end"}'})
class WorkerIntegrationTests(unittest.TestCase):
 def setUp(self):
  self.loop=fixture.NoSocketLoop();self.addCleanup(self.loop.close)
  self.runtime=Runtime(WorkerSettings(inference_key=KEY,asr_provider=ONLINE_PROVIDER,mt_provider=MT_PROVIDER));self.runtime.started=True;self.addCleanup(self.runtime.close)
  self.runtime.policy_report={'verified':True,'approval_expires_at':time.time()+600};self.runtime.policy_deadline=time.monotonic()+600
  self.native=Recognizer();self.runtime.asr=self.native;self.runtime.mt=object()
  private=worker_app(self.runtime.settings,runtime=self.runtime)
  settings=Settings(db_path=':memory:',inference_asr_mode='online',inference_enabled=True,inference_key=KEY)
  transport=OnlineTransport(settings,transport=httpx.ASGITransport(app=private))
  class Provider:
   async def health(inner):return {'ready':True,'profile':ONLINE_MODEL_PROFILE,'streaming_asr':True}
   async def open_online(inner,*args):return await transport.open(*args)
   async def translate(inner,text,**kwargs):
    self.assertTrue(self.store.one('SELECT id FROM segments WHERE source_text=? AND translated_text IS NULL',(text,)));return {'translated_text':'fixture translation'}
   async def transcribe(inner,*args):raise AssertionError('No Nano fallback')
  self.app=create_app(settings,provider=Provider());self.store=self.app.state.store;self.addCleanup(self.store.db.close);self.manager=self.app.state.streams
  now=time.time()
  with self.store.transaction()as db:
   db.execute("INSERT INTO tenants VALUES('t','fixture')");db.execute("INSERT INTO users VALUES('u','t','fixture@example.test','fixture','not-a-password')")
   db.execute("INSERT INTO auth_tokens(hash,user_id,kind,csrf,expires,active_tenant_id) VALUES(?,'u','cookie','fixture-csrf',?,'t')",(digest('fixture-auth'),now+600))
   db.execute("INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,created,started_at,expires_at) VALUES('s','u','t','fixture','conversation','yue-zh-CN',?,?,?)",(now,now,now+600));db.execute("INSERT INTO usage VALUES('s',0)")
   db.execute("INSERT INTO tracks(id,session_id,source_type,client_instance,state,epoch,last_seen,token_hash,token_expires,origin_scope,auth_hash,origin_value) VALUES('tr','s','mic','fixture','created',4,?,?,?,'web',?,?)",(now,digest('fixture-track-token-long-enough'),now+300,digest('fixture-auth'),ORIGIN))
  self.manager.access.initialize_personal('u','t')
 def exercise(self,coroutine):return self.loop.run_until_complete(asyncio.wait_for(coroutine,8))
 async def scenario(self,*,revoke=False,disconnect=False):
  wire=Wire('fixture-track-token-long-enough',4);task=asyncio.create_task(self.manager.serve(wire))
  try:
   await asyncio.wait_for(wire.ready.wait(),3);wire.pcm();await asyncio.wait_for(wire.partial.wait(),3)
   self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM segments')['n'],0)
   self.assertEqual(len(self.manager.partial_segments('s')),1)
   if revoke:
    self.store.execute('DELETE FROM auth_tokens');await self.manager.stop_admission(self.manager.connections['tr'],'auth_revoked')
   elif disconnect:wire.input.put_nowait({'type':'websocket.disconnect'})
   else:wire.end()
   await asyncio.wait_for(task,4)
   # Disconnect starts a graceful accepted-audio drain; explicitly collect its managed tasks.
   consumers=[t for t in self.manager.tasks if t is not self.manager.reaper]
   if consumers:await asyncio.wait_for(asyncio.gather(*consumers,return_exceptions=True),4)
   return wire
  finally:
   if not task.done():task.cancel();await asyncio.gather(task,return_exceptions=True)
   await self.manager.close()
 def test_public_handshake_audio_partial_final_translation_and_private_cleanup(self):
  wire=self.exercise(self.scenario())
  kinds=[e['type']for e in wire.output]
  for kind in('stream.ready','audio.ack','asr.partial','asr.final','translation.final','stream.ended'):self.assertIn(kind,kinds)
  self.assertLess(kinds.index('asr.final'),kinds.index('translation.final'))
  row=self.store.one('SELECT source_revision,revision,translated_text FROM segments');self.assertEqual(row,{'source_revision':2,'revision':3,'translated_text':'fixture translation'})
  self.assertEqual(self.store.one("SELECT sample_count FROM usage WHERE session_id='s'")['sample_count'],320)
  self.assertEqual(self.runtime.online_sessions.stats()['total'],0);self.assertTrue(self.native.streams[0].closed)
 def test_public_revocation_clears_volatile_partial_and_cancels_private_context(self):
  wire=self.exercise(self.scenario(revoke=True))
  self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM segments')['n'],0)
  self.assertFalse(any(e['type']=='asr.final'for e in wire.output));self.assertEqual(self.runtime.online_sessions.stats()['total'],0);self.assertTrue(self.native.streams[0].closed)
 def test_disconnect_drains_accepted_audio_but_cannot_resume_an_existing_online_timeline(self):
  self.exercise(self.scenario(disconnect=True));self.assertTrue(self.native.streams[0].closed)
  self.assertEqual(self.store.one("SELECT state FROM tracks WHERE id='tr'")['state'],'ended')
  self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM segments')['n'],1)
 def test_revoked_identity_during_private_open_closes_new_lease_without_ready_or_results(self):
  async def run():
   received=asyncio.Event();release=asyncio.Event();original=self.manager.provider.open_online
   async def delayed(*args):
    handle=await original(*args);received.set();await release.wait();return handle
   self.manager.provider.open_online=delayed
   wire=Wire('fixture-track-token-long-enough',4);task=asyncio.create_task(self.manager.serve(wire))
   try:
    await asyncio.wait_for(received.wait(),3);context=self.manager.connections['tr'];self.assertIsNone(context.worker)
    self.store.execute('DELETE FROM auth_tokens');await self.manager.revoke_connection(context,'auth_revoked')
    release.set();await asyncio.wait_for(task,3)
    self.assertFalse(any(e['type']=='stream.ready'for e in wire.output));self.assertEqual(self.runtime.online_sessions.stats()['total'],0);self.assertTrue(self.native.streams[0].closed)
    self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM segments')['n'],0)
   finally:
    release.set()
    if not task.done():task.cancel();await asyncio.gather(task,return_exceptions=True)
    await self.manager.close()
  self.exercise(run())
 def test_nonzero_online_timeline_rejects_resume_before_private_open(self):
  async def run():
   self.store.execute("UPDATE tracks SET next_seq='1',next_pts='320' WHERE id='tr'")
   wire=Wire('fixture-track-token-long-enough',4);await self.manager.serve(wire);await self.manager.close();return wire
  wire=self.exercise(run());self.assertEqual(self.native.streams,[]);self.assertEqual(wire.output[-1]['code'],'online_resume_unavailable')
 def test_auth_failed_handshake_never_opens_private_stream(self):
  async def run():
   wire=Wire('invalid-fixture-token-long-enough',4);await self.manager.serve(wire);await self.manager.close();return wire
  wire=self.exercise(run());self.assertEqual(self.native.streams,[]);self.assertEqual(wire.output[-1]['code'],'invalid_stream_token')
if __name__=='__main__':unittest.main()
