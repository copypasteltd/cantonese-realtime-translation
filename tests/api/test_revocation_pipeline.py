"""Revocation tests use memory SQLite and a no-socket loop, never real providers."""
import asyncio,importlib.util,pathlib,time,unittest
from services.api.access import WorkspaceAccess
from services.api.settings import Settings
from services.api.store import Store,digest
from services.api.streaming import StreamManager,Connection
ROOT=pathlib.Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('revoke_loop_fixture',ROOT/'tests/api/test_events.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
class Wire:
 def __init__(self):self.events=[];self.closed=[]
 async def send_json(self,event):self.events.append(event)
 async def close(self,**kw):self.closed.append(kw)
class Provider:
 async def transcribe(self,*args):return {'source_text':'fixture source','model_profile_version':'fixture-v1'}
 async def translate(self,*args,**kw):return {'translated_text':'fixture translation'}
class PipelineRevocationTests(unittest.TestCase):
 def setUp(self):
  self.loop=fixture.NoSocketLoop();self.addCleanup(self.loop.close)
  self.store=Store(':memory:');self.addCleanup(self.store.db.close);self.access=WorkspaceAccess(self.store)
  now=time.time();auth=digest('fixture-auth')
  with self.store.transaction()as db:
   db.execute('INSERT INTO tenants VALUES(?,?)',('t','fixture'))
   db.execute('INSERT INTO users VALUES(?,?,?,?,?)',('u','t','fixture@example.test','fixture','not-a-login-hash'))
   db.execute('INSERT INTO auth_tokens(hash,user_id,kind,csrf,expires,active_tenant_id) VALUES(?,?,?,?,?,?)',(auth,'u','cookie','fixture-csrf',now+600,'t'))
   db.execute('INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,created,started_at) VALUES(?,?,?,?,?,?,?,?)',('s','u','t','fixture','conversation','yue-zh-CN',now,now))
   db.execute("INSERT INTO tracks(id,session_id,source_type,client_instance,state,epoch,lease_generation,last_seen,token_hash,token_expires,origin_scope,auth_hash,origin_value) VALUES(?,?,?,?,'active',1,1,?,?,?,'web',?,?)",('tr','s','mic','fixture',now,'fixture-token',now+300,auth,'http://127.0.0.1:18930'))
  self.access.initialize_personal('u','t')
  self.provider=Provider();self.manager=StreamManager(self.store,Settings(db_path=':memory:'),self.provider);self.manager.access=self.access
  self.wire=Wire();self.ctx=Connection(self.wire,self.store.one("SELECT * FROM tracks WHERE id='tr'"),1)
  self.ctx.body_guard=lambda:self.manager.current(self.ctx);self.manager.connections['tr']=self.ctx
 def run_async(self,fn):return self.loop.run_until_complete(fn())
 def event(self):return {'source_text':'fixture source','segment_id':'seg','source_revision':1,'revision':1,'track_id':'tr','session_id':'s'}
 def seed(self):self.store.execute('INSERT INTO segments VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',('seg','s','tr',0,200,'fixture source',None,1,1,1,'fixture-v1','pending'))
 def test_revocation_blocks_late_asr_result_and_clears_pending_queues(self):
  async def exercise():
   started=asyncio.Event();release=asyncio.Event()
   async def delayed(*args):started.set();await release.wait();return {'source_text':'late private fixture','model_profile_version':'fixture-v1'}
   self.provider.transcribe=delayed
   task=asyncio.create_task(self.manager.publish_phrase(self.ctx,(bytes(6400),0,200)))
   await started.wait();self.ctx.queue.put_nowait(object());self.ctx.phrases.put_nowait(('pending',));self.ctx.translations.put_nowait(self.event())
   self.store.execute('DELETE FROM auth_tokens')
   # task is intentionally not registered as a worker: emulate an uncancellable remote result.
   await self.manager.stop_admission(self.ctx,'auth_revoked');release.set();await task
   self.assertEqual(self.store.one('SELECT COUNT(*) AS n FROM segments')['n'],0)
   self.assertTrue(self.ctx.superseded);self.assertTrue(self.ctx.ended.is_set())
   self.assertTrue(all(q.empty() for q in (self.ctx.queue,self.ctx.phrases,self.ctx.translations)))
   self.assertFalse(any('source_text' in e for e in self.wire.events));self.assertEqual(self.wire.closed[-1]['code'],4403)
  self.run_async(exercise)
 def test_revocation_blocks_late_translation_without_overwriting_existing_source(self):
  self.seed()
  async def exercise():
   started=asyncio.Event();release=asyncio.Event()
   async def delayed(*args,**kw):started.set();await release.wait();return {'translated_text':'late private fixture'}
   self.provider.translate=delayed
   task=asyncio.create_task(self.manager.translate_phrase(self.ctx,self.event()));await started.wait()
   await self.manager.stop_admission(self.ctx,'workspace_changed');release.set();await task
   row=self.store.one("SELECT * FROM segments WHERE id='seg'");self.assertEqual(row['source_text'],'fixture source');self.assertIsNone(row['translated_text'])
   self.assertFalse(any(e.get('type')=='translation.final' for e in self.wire.events))
  self.run_async(exercise)
 def test_registered_asr_worker_cancelled_and_writer_generation_invalidated(self):
  async def exercise():
   started=asyncio.Event()
   async def delayed(*args):started.set();await asyncio.Event().wait()
   self.provider.transcribe=delayed
   task=asyncio.create_task(self.manager.publish_phrase(self.ctx,(bytes(6400),0,200)));self.ctx.asr_worker=task;await started.wait()
   await self.manager.stop_admission(self.ctx,'auth_revoked')
   self.assertTrue(task.cancelled());row=self.store.one("SELECT state,lease_generation FROM tracks WHERE id='tr'")
   self.assertEqual(row['state'],'ended');self.assertEqual(row['lease_generation'],2);self.assertNotIn('tr',self.manager.connections)
  self.run_async(exercise)
 def test_queued_sender_rechecks_revocation_after_obtaining_send_lock(self):
  async def exercise():
   await self.ctx.send_lock.acquire();task=asyncio.create_task(self.ctx.send({'type':'asr.final','source_text':'fixture private'}));await asyncio.sleep(0)
   self.ctx.superseded=True;self.ctx.send_lock.release();await task;self.assertEqual(self.wire.events,[])
  self.run_async(exercise)
 def test_normal_end_remains_graceful_and_can_finish_accepted_phrase(self):
  async def exercise():
   self.manager.begin_drain(self.ctx);self.assertFalse(self.ctx.superseded);self.assertTrue(self.manager.current(self.ctx))
   await self.manager.publish_phrase(self.ctx,(bytes(6400),0,200));event=self.ctx.translations.get_nowait();await self.manager.translate_phrase(self.ctx,event)
   row=self.store.one('SELECT source_text,translated_text FROM segments');self.assertEqual(row['translated_text'],'fixture translation')
   self.assertTrue(any(e.get('type')=='asr.final' for e in self.wire.events));self.assertTrue(any(e.get('type')=='translation.final' for e in self.wire.events))
  self.run_async(exercise)
 def test_membership_removed_during_await_is_checked_even_before_reaper(self):
  async def exercise():
   started=asyncio.Event();release=asyncio.Event()
   async def delayed(*args):started.set();await release.wait();return {'source_text':'fixture removed','model_profile_version':'fixture-v1'}
   self.provider.transcribe=delayed
   task=asyncio.create_task(self.manager.publish_phrase(self.ctx,(bytes(6400),0,200)));await started.wait()
   self.store.execute("UPDATE memberships SET status='removed' WHERE user_id='u'");release.set();await task
   self.assertFalse(self.manager.current(self.ctx));self.assertEqual(self.store.one('SELECT COUNT(*) AS n FROM segments')['n'],0)
  self.run_async(exercise)
if __name__=='__main__':unittest.main(verbosity=2)
