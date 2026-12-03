"""Same socket/lease gap fixtures only. Toy providers, SQLite memory and no-socket loop.
No real frames from a microphone, model, network listener, or native execution.
"""
import asyncio
import copy
from dataclasses import replace
import importlib.util
import json
from pathlib import Path
import unittest
from services.api.audio import HEADER
from services.api.same_lease_replay import ReplayWindow,ReplayError,ReplayDeferred
from services.api.settings import Settings
from services.api.store import digest
from services.api.streaming import ProtocolError
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('gap_online_no_socket_fixture',ROOT/'tests/api/test_online_pipeline.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
TOKEN='fixture-gap-stream-secret-000000000000'


def packet(seq=0,pts=0,count=320,epoch=3,value=0):
    import struct
    return HEADER.pack(b'CAV1',1,0,40,epoch,seq,pts,count,count*2,0)+struct.pack('<h',value)*count


class Socket:
    def __init__(self,origin):
        self.query_params={};self.headers={'origin':origin};self.inbox=asyncio.Queue();self.outbox=asyncio.Queue();self.events=[];self.closed=[];self.accepted=False
    async def accept(self):self.accepted=True
    async def receive(self):return await self.inbox.get()
    async def send_json(self,value):
        value=copy.deepcopy(value);self.events.append(value);await self.outbox.put(value)
    async def close(self,**kwargs):
        self.closed.append(kwargs);await self.inbox.put({'type':'websocket.disconnect'})
    async def text(self,value):await self.inbox.put({'type':'websocket.receive','text':json.dumps(value)})
    async def binary(self,value):await self.inbox.put({'type':'websocket.receive','bytes':value})
    async def until(self,kind):
        for _ in range(60):
            result=await asyncio.wait_for(self.outbox.get(),2)
            if result['type']==kind:return result
        raise AssertionError('Missing synthetic event '+kind)


class GapReplayIntegrationTests(unittest.TestCase):
    def setUp(self):
        fixture.PublicOnlineTests.setUp(self)
        self.manager.settings=replace(self.manager.settings,audio_gap_replay=True)
        self.ctx.gap_replay=ReplayWindow('tr',3,1)
        self.addCleanup(lambda:self.loop.run_until_complete(self.manager.close()))
    run_async=fixture.PublicOnlineTests.run_async
    def offer(self,seq,pts,**kwargs):return self.manager.accept_frame(self.ctx,packet(seq,pts,**kwargs))
    def gap(self):
        with self.assertRaises(ReplayDeferred)as captured:self.offer(2,640)
        return captured.exception.event
    def begin(self,request,through='2',end='960'):
        self.ctx.gap_replay.begin({'type':'audio.replay_begin','repair_id':request['repair_id'],'through_seq':through,'through_pts_end':end})
    def usage(self):return self.store.one("SELECT sample_count FROM usage WHERE session_id='s'")['sample_count']
    async def serve(self,*,enabled=True,opt=True):
        self.manager.settings=replace(self.manager.settings,inference_asr_mode='phrase',audio_gap_replay=enabled)
        self.manager.connections.clear();self.store.execute("UPDATE tracks SET token_hash=?,state='active',next_seq='0',next_pts='0'WHERE id='tr'",(digest(TOKEN),))
        wire=Socket(fixture.ORIGIN);task=self.manager.spawn(self.manager.serve(wire))
        auth={'type':'authenticate','protocol':1,'token':TOKEN}
        if opt:auth['audio_replay']='same-lease-v1'
        await wire.text(auth);ready=await wire.until('stream.ready');return wire,task,ready

    def test_01_future_frame_and_waiting_frames_are_not_queued_persisted_or_billed(self):
        self.offer(0,0);request=self.gap();self.assertEqual(request['expected_seq'],'1');self.assertEqual(request['expected_pts'],'320')
        self.assertEqual(self.usage(),320);self.assertEqual(self.ctx.queue.qsize(),1)
        with self.assertRaises(ReplayDeferred)as held:self.offer(1,320)
        self.assertIsNone(held.exception.event);self.assertEqual(self.usage(),320);self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM frames')['n'],1)

    def test_02_original_frames_replay_in_order_once_without_changing_epoch_generation_or_context(self):
        self.offer(0,0);request=self.gap();self.begin(request);handle=self.ctx.online_handle
        self.offer(1,320);self.assertIsNone(self.ctx.replay_complete)
        self.offer(2,640);complete=self.ctx.replay_complete
        self.assertEqual(complete['next_seq'],'3');self.assertEqual(complete['accepted_pts_end'],'960');self.assertEqual(complete['repair_id'],request['repair_id'])
        self.assertEqual(self.usage(),960);self.assertEqual(self.ctx.queue.qsize(),3);self.assertIs(self.ctx.online_handle,handle)
        self.assertEqual(self.ctx.generation,1);self.assertEqual(self.ctx.track['epoch'],3);self.assertFalse(self.ctx.gap_replay.active)

    def test_03_duplicate_before_and_during_repair_keeps_existing_checksum_and_single_billing(self):
        self.offer(0,0);request=self.gap();_,duplicate,seq,pts=self.offer(0,0)
        self.assertTrue(duplicate);self.assertEqual((seq,pts),(0,320));self.assertEqual(self.usage(),320)
        self.begin(request);self.offer(1,320);self.assertTrue(self.offer(1,320)[1]);self.offer(2,640)
        self.assertEqual(self.usage(),960);self.assertEqual(self.ctx.queue.qsize(),3)
        with self.assertRaises(ProtocolError)as caught:self.offer(1,320,value=1)
        self.assertEqual(caught.exception.code,'frame_conflict')

    def test_04_bad_target_pts_is_rejected_before_final_frame_commit_or_meter(self):
        self.offer(0,0);request=self.gap();self.begin(request,end='961');self.offer(1,320)
        with self.assertRaises(ProtocolError)as caught:self.offer(2,640)
        self.assertTrue(caught.exception.code.startswith('audio_replay_'));self.assertEqual(self.usage(),640)
        self.assertEqual(self.store.one("SELECT next_seq,next_pts FROM tracks WHERE id='tr'"),{'next_seq':'2','next_pts':'640'})

    def test_05_gap_does_not_waive_frame_epoch_hash_or_public_authority_checks(self):
        self.offer(0,0);request=self.gap();self.begin(request)
        with self.assertRaises(ProtocolError)as wrong:self.offer(1,320,epoch=4)
        self.assertEqual(wrong.exception.code,'epoch_mismatch')
        self.store.execute('DELETE FROM auth_tokens')
        with self.assertRaises(ProtocolError)as revoked:self.offer(1,320)
        self.assertEqual(revoked.exception.code,'auth_revoked');self.assertEqual(self.usage(),320)

    def test_06_lease_replacement_and_stream_expiry_cannot_use_retained_replay_metadata(self):
        self.offer(0,0);self.gap();self.store.execute("UPDATE tracks SET lease_generation=2 WHERE id='tr'")
        with self.assertRaises(ProtocolError)as wrong:self.offer(1,320)
        self.assertEqual(wrong.exception.code,'stale_lease')
        self.store.execute("UPDATE tracks SET lease_generation=1,token_expires=0 WHERE id='tr'")
        with self.assertRaises(ProtocolError)as expired:self.offer(1,320)
        self.assertEqual(expired.exception.code,'stream_token_expired');self.assertEqual(self.usage(),320)

    def test_07_queue_capacity_still_bounds_replay_admission(self):
        self.offer(0,0);request=self.gap();self.begin(request);self.ctx.queued_samples=32000
        with self.assertRaises(ProtocolError)as caught:self.offer(1,320)
        self.assertEqual(caught.exception.code,'queue_full');self.assertEqual(self.usage(),320)

    def test_08_legacy_gap_remains_terminal_and_flag_defaults_false(self):
        self.assertFalse(Settings().audio_gap_replay);self.ctx.gap_replay=None;self.offer(0,0)
        with self.assertRaises(ProtocolError)as caught:self.offer(2,640)
        self.assertEqual(caught.exception.code,'continuity_gap');self.assertEqual(self.usage(),320)
        for value in(1,'true',None):
            with self.assertRaises(ValueError):Settings(audio_gap_replay=value)

    def test_09_drain_and_security_revoke_clear_replay_state_before_await(self):
        async def exercise():
            self.offer(0,0);self.gap();self.manager.begin_drain(self.ctx)
            self.assertFalse(self.ctx.gap_replay.active);self.assertIsNone(self.ctx.replay_complete)
        self.run_async(exercise)

    def test_10_revoke_clears_waiting_repair_and_cancels_queued_content(self):
        async def exercise():
            self.offer(0,0);self.gap();await self.manager.revoke_connection(self.ctx,'auth_revoked')
            self.assertFalse(self.ctx.gap_replay.active);self.assertTrue(self.ctx.superseded);self.assertEqual(self.ctx.queue.qsize(),0)
            self.assertEqual(self.usage(),320)
        self.run_async(exercise)

    def test_11_live_online_pipeline_sees_only_contiguous_original_frames_once_and_finishes_original_handle(self):
        async def exercise():
            handle=self.provider.handle;seen=[]
            async def feed(frame):seen.append((frame.seq,frame.pts));return {'events':[]}
            handle.feed=feed
            self.offer(0,0);request=self.gap();self.begin(request);self.offer(1,320);self.offer(2,640)
            self.assertTrue(self.offer(1,320)[1]);self.manager.begin_drain(self.ctx);await self.manager.consume(self.ctx)
            self.assertEqual(seen,[(0,0),(1,320),(2,640)]);self.assertEqual(handle.finals,1);self.assertEqual(handle.cancelled,1)
            self.assertEqual(self.usage(),960);self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM segments')['n'],1)
        self.run_async(exercise)

    def test_12_served_negotiation_requires_client_opt_and_server_flag(self):
        async def exercise():
            for enabled,opt in((False,False),(False,True),(True,False),(True,True)):
                wire,task,ready=await self.serve(enabled=enabled,opt=opt)
                self.assertEqual('audio_replay'in ready,enabled and opt)
                await wire.text({'type':'end'});await wire.until('stream.ended');await task
        self.run_async(exercise)

    def test_13_served_replay_sends_ack_before_complete_and_preserves_sequence_and_usage(self):
        async def exercise():
            wire,task,ready=await self.serve();await wire.binary(packet(0,0));await wire.until('audio.ack')
            await wire.binary(packet(2,640));request=await wire.until('audio.replay_request')
            self.assertEqual(self.usage(),320)
            await wire.text({'type':'audio.replay_begin','repair_id':request['repair_id'],'through_seq':'2','through_pts_end':'960'})
            await wire.binary(packet(1,320));await wire.until('audio.ack');await wire.binary(packet(2,640))
            ack=await wire.until('audio.ack');complete=await wire.until('audio.replay_complete')
            self.assertEqual(ack['highest_contiguous_seq'],'2');self.assertEqual(complete['next_seq'],'3');self.assertEqual(complete['lease_generation'],ready['lease_generation']);self.assertEqual(self.usage(),960)
            await wire.text({'type':'end'});await wire.until('stream.ended');await task
        self.run_async(exercise)

    def test_14_unnegotiated_native_style_control_cannot_enter_repair(self):
        async def exercise():
            wire,task,_=await self.serve(opt=False);await wire.text({'type':'audio.replay_begin','repair_id':'bad','through_seq':'0','through_pts_end':'320'})
            error=await wire.until('error');self.assertEqual(error['code'],'audio_replay_unavailable');await task
            self.assertFalse(any(e['type'].startswith('audio.replay_')for e in wire.events))
        self.run_async(exercise)

    def test_15_end_during_gap_is_explicit_incomplete_not_false_drain_success(self):
        async def exercise():
            wire,task,_=await self.serve();await wire.binary(packet(1,320));await wire.until('audio.replay_request');await wire.text({'type':'end'})
            error=await wire.until('error');self.assertEqual(error['code'],'audio_replay_incomplete');await task
            self.assertFalse(any(e['type']=='stream.ended'for e in wire.events));self.assertEqual(self.usage(),0)
        self.run_async(exercise)

    def test_16_unknown_capability_extra_auth_field_and_bad_control_types_are_rejected(self):
        async def exercise():
            for extra in({'audio_replay':True},{'audio_replay':'future-v2'},{'audio_replay':'same-lease-v1','secret':'not accepted'}):
                self.manager.connections.clear();self.store.execute("UPDATE tracks SET token_hash=?,state='active'WHERE id='tr'",(digest(TOKEN),))
                wire=Socket(fixture.ORIGIN);task=self.manager.spawn(self.manager.serve(wire));await wire.text({'type':'authenticate','protocol':1,'token':TOKEN,**extra})
                error=await wire.until('error');self.assertEqual(error['code'],'authentication_required');await task
        self.run_async(exercise)

    def test_17_duplicate_frame_cannot_bypass_expired_repair_deadline_or_refresh_lease(self):
        now=[0.0];self.ctx.gap_replay=ReplayWindow('tr',3,1,clock=lambda:now[0])
        self.offer(0,0);self.gap();before=self.store.one("SELECT last_seen FROM tracks WHERE id='tr'")['last_seen']
        now[0]=2.0
        with self.assertRaises(ProtocolError)as caught:self.offer(0,0)
        self.assertEqual(caught.exception.code,'audio_replay_timeout')
        self.assertEqual(self.store.one("SELECT last_seen FROM tracks WHERE id='tr'")['last_seen'],before)
        self.assertEqual(self.usage(),320);self.assertEqual(self.ctx.queue.qsize(),1)

    def test_18_replay_controls_recheck_auth_and_deadline_after_send_lock_wait(self):
        async def exercise():
            now=[0.0];self.ctx.gap_replay=ReplayWindow('tr',3,1,clock=lambda:now[0])
            self.offer(0,0);request=self.gap()
            await self.ctx.send_lock.acquire();pending=asyncio.create_task(self.ctx.send(request));await asyncio.sleep(0)
            self.store.execute('DELETE FROM auth_tokens');self.ctx.send_lock.release();await pending
            self.assertFalse(any(e.get('type')=='audio.replay_request'for e in self.wire.events))
            # Independent guard is checked under the same lock before sending metadata.
            self.ctx.body_guard=lambda:True;self.ctx.replay_guard=lambda:False
            await self.ctx.send(request);self.assertEqual(self.wire.events,[])
            self.ctx.replay_guard=None
            await self.ctx.send_lock.acquire();pending=asyncio.create_task(self.ctx.send(request));await asyncio.sleep(0)
            now[0]=2.0;self.ctx.send_lock.release()
            with self.assertRaises(ProtocolError)as caught:await pending
            self.assertEqual(caught.exception.code,'audio_replay_timeout');self.assertEqual(self.wire.events,[])
        self.run_async(exercise)


if __name__=='__main__':unittest.main()
