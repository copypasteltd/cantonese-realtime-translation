"""Draft MT with toy providers, memory SQLite and no-socket ASGI; no models/listeners."""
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
from services.api.streaming import Connection
from services.api.online_pipeline import OnlineTrackPipeline,PROFILE
from services.api.draft_translation import DraftTranslation

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('draft_no_socket_loop',ROOT/'tests/api/test_events.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
ORIGIN='http://127.0.0.1:18930'


def partial(revision=1,text='甲乙丙丁戊己庚辛壬癸',segment='native',final=False):
    return {'session_id':'session','track_id':'track','epoch':3,'segment_id':segment,'source_revision':revision,
            'revision':revision,'start_ms':0,'end_ms':2000,'source_text':text,'translated_text':None,
            'is_final':final,'model_profile_version':PROFILE,'type':'asr.final'if final else'asr.partial'}


class Wire:
    def __init__(self):self.events=[]
    async def send_json(self,value):self.events.append(dict(value))
    async def close(self,**kwargs):pass


class Provider:
    def __init__(self):self.calls=[];self.entered=None;self.release=None;self.failure=False;self.result='合成快译'
    async def health(self):return {'ready':True,'profile':PROFILE,'streaming_asr':True,'partial_captions':True}
    async def translate(self,text,*,terminology=None):
        self.calls.append((text,terminology))
        if self.entered:self.entered.set()
        if self.release:await asyncio.wait_for(self.release.wait(),3)
        if self.failure:raise ValueError('private provider error text')
        return {'translated_text':self.result}


class DraftTranslationTests(unittest.TestCase):
    def setUp(self):
        self.loop=fixture.NoSocketLoop();self.addCleanup(self.loop.close)
        self.provider=Provider();self.app=create_app(Settings(db_path=':memory:',inference_asr_mode='online',online_draft_translation=True),provider=self.provider)
        self.store=self.app.state.store;self.addCleanup(self.store.db.close);self.manager=self.app.state.streams
        now=time.time();auth=digest('fixture-draft-auth')
        with self.store.transaction()as db:
            db.execute("INSERT INTO tenants VALUES('tenant','Synthetic')")
            db.execute("INSERT INTO users VALUES('owner','tenant','owner@example.test','Fixture','not-a-password')")
            db.execute("INSERT INTO auth_tokens(hash,user_id,kind,csrf,expires,active_tenant_id)VALUES(?,'owner','cookie','fixture-csrf',?,'tenant')",(auth,now+600))
            db.execute("INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,created,started_at,expires_at)VALUES('session','owner','tenant','Fixture','conversation','yue-zh-CN',?,?,?)",(now,now,now+600))
            db.execute("INSERT INTO usage VALUES('session',0)")
            db.execute("INSERT INTO tracks(id,session_id,source_type,client_instance,state,epoch,lease_generation,last_seen,token_hash,token_expires,origin_scope,auth_hash,origin_value)VALUES('track','session','mic','fixture','active',3,1,?,'fixture-stream',?,'web',?,?)",(now,now+300,auth,ORIGIN))
        self.manager.access.initialize_personal('owner','tenant');self.wire=Wire()
        self.context=Connection(self.wire,self.store.one("SELECT*FROM tracks WHERE id='track'"),1,online_mode=True)
        self.context.body_guard=lambda:self.manager.current(self.context);self.manager.connections['track']=self.context
        self.pipeline=OnlineTrackPipeline(self.manager,self.context);self.scheduler=self.pipeline.drafts
        self.clock=0;self.scheduler.clock=lambda:self.clock/1000
        self.addCleanup(lambda:self.loop.run_until_complete(self.manager.close()))

    def run_async(self,fn):return self.loop.run_until_complete(asyncio.wait_for(fn(),5))
    async def observe(self,revision=1,text='甲乙丙丁戊己庚辛壬癸'):
        await self.pipeline.publish([partial(revision,text)])
        # Use caller-controlled polling instead of actual timer delay in deterministic fixtures.
        task=self.scheduler.poller
        if task:task.cancel();await asyncio.gather(task,return_exceptions=True)
        self.scheduler.poller=None
    async def offer(self):
        self.clock+=1500
        result=await self.scheduler.poll_once()
        if self.scheduler.job:await asyncio.wait_for(asyncio.shield(self.scheduler.job),3)
        return result
    async def request(self,path,*,viewer=False):
        headers={'Origin':ORIGIN};cookies={'cav_session':'fixture-draft-auth'}
        if viewer:headers['Authorization']='Bearer fixture-viewer';cookies={}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url=ORIGIN,headers=headers,cookies=cookies)as client:return await client.get(path)

    def test_draft_is_separate_volatile_projection_with_no_history_cursor_or_billing(self):
        async def exercise():
            await self.observe();before=self.store.one("SELECT version FROM sessions WHERE id='session'")['version']
            self.assertTrue(await self.offer());rows=self.manager.translation_drafts('session')
            self.assertEqual(len(rows),1);row=rows[0]
            self.assertEqual(row['kind'],'translation-draft');self.assertFalse(row['is_final']);self.assertEqual(row['source_basis'],'max-wait')
            self.assertNotIn('cursor',row);self.assertNotIn('event_id',row)
            self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM segments')['n'],0)
            self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM transcript_history')['n'],0)
            self.assertEqual(self.store.one("SELECT version FROM sessions WHERE id='session'")['version'],before)
            self.assertEqual(self.store.one("SELECT sample_count FROM usage WHERE session_id='session'")['sample_count'],0)
            self.assertIsNone(self.context.online_partial['translated_text']);self.assertEqual(self.wire.events[-1]['type'],'translation.partial')
        self.run_async(exercise)

    def test_short_text_and_disabled_flag_cannot_translate_or_invent_stable_source(self):
        async def exercise():
            await self.observe(text='短');self.assertFalse(await self.offer());self.assertEqual(self.provider.calls,[])
            settings=Settings(db_path=':memory:',inference_asr_mode='online')
            self.assertFalse(settings.online_draft_translation)
            class Manager:
                def __init__(self):self.settings=settings
            other=OnlineTrackPipeline(Manager(),self.context);self.assertIsNone(other.drafts)
        self.run_async(exercise)

    def test_new_revision_clears_visible_draft_and_discards_old_translation_result(self):
        async def exercise():
            self.provider.entered=asyncio.Event();self.provider.release=asyncio.Event()
            await self.observe();self.clock=1500;self.assertTrue(await self.scheduler.poll_once())
            await asyncio.wait_for(self.provider.entered.wait(),2)
            await self.observe(2,'改写甲乙丙丁戊己庚辛')
            self.assertEqual(self.manager.translation_drafts('session'),[])
            self.provider.release.set();await self.scheduler.job
            self.assertEqual(self.manager.translation_drafts('session'),[])
            self.assertFalse(any(e['type']=='translation.partial'for e in self.wire.events))
        self.run_async(exercise)

    def test_final_commits_and_clears_draft_before_final_translation_then_uses_successor_revision(self):
        async def exercise():
            await self.observe();await self.offer();self.assertTrue(self.context.online_draft)
            await self.pipeline.publish([partial(2,final=True)])
            self.assertIsNone(self.context.online_draft);self.assertIsNone(self.context.online_partial)
            row=self.store.one('SELECT*FROM segments');self.assertEqual(row['source_revision'],2);self.assertIsNone(row['translated_text'])
            event=self.context.translations.get_nowait();self.context.translations.task_done()
            await self.manager.translate_phrase(self.context,event)
            row=self.store.one('SELECT*FROM segments');self.assertEqual(row['revision'],3);self.assertEqual(row['translation_state'],'complete')
            self.assertEqual(self.wire.events[-1]['type'],'translation.final')
        self.run_async(exercise)

    def test_final_during_running_draft_keeps_slot_until_provider_finishes_and_never_publishes_late_draft(self):
        async def exercise():
            self.provider.entered=asyncio.Event();self.provider.release=asyncio.Event()
            await self.observe();self.clock=1500;await self.scheduler.poll_once();await self.provider.entered.wait()
            await self.pipeline.publish([partial(2,final=True)]);self.assertTrue(self.manager.mt_slots.locked())
            event=self.context.translations.get_nowait();self.context.translations.task_done()
            task=self.manager.spawn(self.manager.translate_phrase(self.context,event))
            self.assertEqual(len(self.provider.calls),1)
            self.provider.release.set();await self.scheduler.job;await task
            self.assertEqual(len(self.provider.calls),2)
            self.assertFalse(any(e['type']=='translation.partial'for e in self.wire.events))
            self.assertEqual(self.store.one('SELECT translation_state FROM segments')['translation_state'],'complete')
        self.run_async(exercise)

    def test_busy_slot_waiting_final_and_any_queued_final_skip_draft_without_new_queue(self):
        async def exercise():
            for kind in ('slot','waiter','queue'):
                self.scheduler.clear();await self.observe(self.pipeline.active_revision+1)
                self.clock+=1500
                if kind=='slot':await self.manager.mt_slots.acquire()
                if kind=='waiter':self.manager.final_mt_waiters=1
                if kind=='queue':self.context.translations.put_nowait({'fixture':True})
                self.assertFalse(await self.scheduler.poll_once());self.assertEqual(self.provider.calls,[])
                if kind=='slot':self.manager.mt_slots.release()
                if kind=='waiter':self.manager.final_mt_waiters=0
                if kind=='queue':self.context.translations.get_nowait();self.context.translations.task_done()
        self.run_async(exercise)

    def test_revocation_during_draft_suppresses_content_and_clears_private_projection(self):
        async def exercise():
            self.provider.entered=asyncio.Event();self.provider.release=asyncio.Event()
            await self.observe();self.clock=1500;await self.scheduler.poll_once();await self.provider.entered.wait()
            self.store.execute('DELETE FROM auth_tokens');await self.manager.revoke_connection(self.context,'auth_revoked')
            self.assertIsNone(self.context.online_draft);self.assertTrue(self.manager.mt_slots.locked())
            self.provider.release.set();await self.scheduler.job
            self.assertFalse(any(e['type']=='translation.partial'for e in self.wire.events))
            self.assertFalse(self.manager.mt_slots.locked())
        self.run_async(exercise)

    def test_end_and_close_stop_optional_drafts_not_final_drain(self):
        async def exercise():
            await self.observe();await self.offer();self.manager.begin_drain(self.context)
            self.assertTrue(self.scheduler.closed);self.assertIsNone(self.context.online_draft)
            self.assertEqual(self.manager.translation_drafts('session'),[])
            self.assertFalse(await self.scheduler.poll_once())
        self.run_async(exercise)

    def test_provider_failure_empty_or_invalid_unicode_never_marks_durable_translation_failed(self):
        async def exercise():
            for result in ('',' \n','bad\u200btext','\ud800', 'x'*2001):
                self.scheduler.clear();await self.observe(self.pipeline.active_revision+1);self.provider.result=result
                await self.offer();self.assertIsNone(self.context.online_draft)
            self.scheduler.clear();await self.observe(self.pipeline.active_revision+1);self.provider.failure=True
            await self.offer();self.assertIsNone(self.context.online_draft)
            self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM segments')['n'],0)
        self.run_async(exercise)

    def test_late_provider_beyond_publish_budget_is_discarded_but_call_was_not_falsely_preempted(self):
        async def exercise():
            self.provider.entered=asyncio.Event();self.provider.release=asyncio.Event()
            await self.observe();self.clock=1500;await self.scheduler.poll_once();await self.provider.entered.wait()
            self.clock+=2001;self.assertTrue(self.manager.mt_slots.locked());self.provider.release.set();await self.scheduler.job
            self.assertIsNone(self.context.online_draft);self.assertFalse(self.manager.mt_slots.locked())
        self.run_async(exercise)

    def test_waiting_send_lock_rechecks_draft_revision_after_source_rewrite(self):
        async def exercise():
            await self.observe();await self.context.send_lock.acquire();self.clock=1500;await self.scheduler.poll_once()
            # Signal actual coroutine progress via its stored projection, no sleeps/polling.
            for _ in range(4):await asyncio.sleep(0)
            self.assertIsNotNone(self.context.online_draft)
            self.assertFalse(self.manager.mt_slots.locked())  # Slow sending cannot hold MT capacity.
            self.context.online_partial={**self.context.online_partial,'source_revision':2,'source_text':'改写原文甲乙丙丁戊己'}
            self.context.send_lock.release();await self.scheduler.job
            self.assertFalse(any(e['type']=='translation.partial'for e in self.wire.events))
        self.run_async(exercise)

    def test_polling_owner_and_viewer_receive_drafts_without_cursor_movement_or_private_terms(self):
        async def exercise():
            await self.observe();before=(await self.request('/v1/sessions/session/events')).json()['cursor']
            await self.offer()
            body=(await self.request('/v1/sessions/session/events?after='+before)).json()
            self.assertEqual(body['cursor'],before);self.assertEqual(body['events'],[]);self.assertEqual(len(body['translation_drafts']),1)
            self.store.execute("INSERT INTO invites VALUES('invite','session','fixture-invite',?,0)",(time.time()+600,))
            self.store.execute("INSERT INTO viewer_grants VALUES(?,'invite',?)",(digest('fixture-viewer'),time.time()+600))
            watched=(await self.request('/v1/sessions/session',viewer=True)).json()
            self.assertEqual(len(watched['translation_drafts']),1)
            for private in ('owner_id','tenant_id','client_instance','terminology','lease_token'):
                self.assertNotIn(private,json.dumps(watched['translation_drafts']))
        self.run_async(exercise)

    def test_legacy_and_versioned_exports_never_include_draft_text_or_projection(self):
        async def exercise():
            await self.observe();await self.offer()
            for path in ('/v1/sessions/session/export?format=json', '/v1/sessions/session/transcript/export?format=json&edition=machine',
                         '/v1/sessions/session/transcript/export?format=txt&edition=reviewed'):
                reply=await self.request(path);self.assertEqual(reply.status_code,200,reply.text)
                self.assertNotIn('合成快译',reply.text);self.assertNotIn('translation_drafts',reply.text)
        self.run_async(exercise)

    def test_unnegotiated_native_writer_keeps_snapshot_projection_but_receives_no_new_ws_event(self):
        async def exercise():
            self.context.track["origin_scope"]="client";self.context.track["origin_value"]=""
            self.store.execute("UPDATE tracks SET origin_scope='client',origin_value=''WHERE id='track'")
            await self.observe();await self.offer()
            self.assertEqual(len(self.manager.translation_drafts("session")),1)
            self.assertFalse(any(e["type"]=="translation.partial"for e in self.wire.events))
        self.run_async(exercise)

    def test_old_segment_result_cannot_publish_in_a_new_segment_and_terms_are_captured(self):
        async def exercise():
            self.provider.entered=asyncio.Event();self.provider.release=asyncio.Event()
            await self.observe()
            terms={"entries":[{"source":"fixture term","target":"fixture target"}],"version":1,"content_hash":"a"*64}
            self.scheduler.terminology=terms
            self.clock=1500;await self.scheduler.poll_once();await self.provider.entered.wait()
            terms["entries"][0]["target"]="mutated"
            await self.pipeline.publish([partial(2,final=True)])
            self.context.translations.get_nowait();self.context.translations.task_done()
            next_source=partial(1,text="下一段甲乙丙丁戊己庚辛",segment="next-native");next_source["start_ms"]=2000;next_source["end_ms"]=3000
            await self.pipeline.publish([next_source])
            if self.scheduler.poller:self.scheduler.poller.cancel();await asyncio.gather(self.scheduler.poller,return_exceptions=True)
            self.provider.release.set();await self.scheduler.job
            self.assertIsNone(self.context.online_draft)
            self.assertEqual(self.provider.calls[0][1]["entries"][0]["target"],"fixture target")
            self.assertEqual(self.store.one("SELECT COUNT(*)AS n FROM segments")["n"],1)
        self.run_async(exercise)

    def test_busy_capacity_does_not_refund_more_than_four_candidate_attempts(self):
        async def exercise():
            await self.manager.mt_slots.acquire()
            try:
                for revision in range(1,12):
                    await self.observe(revision,"甲乙丙丁戊己庚辛"+"壬癸"*revision)
                    self.clock+=1500
                    self.assertFalse(await self.scheduler.poll_once())
                self.assertEqual(self.scheduler.gate.attempts,4);self.assertTrue(self.scheduler.gate.exhausted)
                self.assertEqual(self.provider.calls,[])
            finally:self.manager.mt_slots.release()
        self.run_async(exercise)

    def test_rejected_optional_observation_cannot_refund_spent_candidate_budget(self):
        async def exercise():
            await self.manager.mt_slots.acquire()
            try:
                for revision in range(1,6):
                    await self.observe(revision,"甲乙丙丁戊己庚辛"+"壬癸"*revision)
                    self.clock+=1500;await self.scheduler.poll_once()
                self.assertEqual(self.scheduler.gate.attempts,4)
                for revision in range(6,12):
                    await self.observe(revision,"无效\u200b候选甲乙丙丁戊己庚辛")
                    self.assertIsNone(self.scheduler.poller)
                    self.assertEqual(self.scheduler.gate.attempts,4)
                await self.observe(12,"恢复原文甲乙丙丁戊己庚辛壬癸")
                self.clock+=1500;self.assertFalse(await self.scheduler.poll_once())
                self.assertEqual(self.provider.calls,[])
            finally:self.manager.mt_slots.release()
        self.run_async(exercise)

    def test_capability_requires_explicit_flag_and_ready_online_mode(self):
        async def exercise():
            body=(await self.request('/v1/capabilities')).json();self.assertTrue(body['draft_translation'])
            self.provider.health=lambda:asyncio.sleep(0,result={'ready':False});self.app.state.readiness.invalidate()
            self.assertFalse((await self.request('/v1/capabilities')).json()['draft_translation'])
            with self.assertRaises(ValueError):Settings(online_draft_translation=True)
            with self.assertRaises(ValueError):Settings(inference_asr_mode='online',online_draft_translation=1)
        self.run_async(exercise)


if __name__=='__main__':unittest.main()
