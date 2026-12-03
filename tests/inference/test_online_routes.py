"""Private online ASR route fixtures. No listeners, models or devices."""
import json,struct,sys,time,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import httpx
WORKER=Path(__file__).resolve().parents[2]/'services/inference-worker'
if str(WORKER) not in sys.path:sys.path.insert(0,str(WORKER))
from inference_worker.app import create_app
from inference_worker.config import Settings,ONLINE_PROVIDER,ONLINE_MODEL_PROFILE,MODEL_PROFILE,MT_PROVIDER
from inference_worker.runtime import Runtime
from inference_worker.asset_bindings import configuration_bindings,ONLINE_REQUIRED_FILES
KEY='fixture-private-inference-key'
HEADERS={'X-Inference-Key':KEY}
def frame(epoch=7,seq=0,pts=0,count=320):
    return struct.pack('!4sBBHIQQIII',b'CAV1',1,0,40,epoch,seq,pts,count,count*2,0)+bytes(count*2)
class FakeStream:
    def __init__(self):self.fed=[];self.closed=False;self.finishes=0
    def event(self,final=False):
        return dict(type='asr.final' if final else 'asr.partial',segment_id='fixture-segment',revision=2 if final else 1,source_revision=2 if final else 1,start_ms=0,end_ms=20,source_text='fixture final' if final else 'fixture partial',is_final=final,model_profile_version=ONLINE_MODEL_PROFILE)
    def feed(self,pcm,pts):self.fed.append((pcm,pts));return [self.event()]
    def finish(self):self.finishes+=1;return [self.event(True)]
    def close(self):self.closed=True
class FakeOnline:
    def __init__(self):self.streams=[]
    def create_stream(self):
        stream=FakeStream();self.streams.append(stream);return stream
class OnlineBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.settings=Settings(inference_key=KEY,asr_provider=ONLINE_PROVIDER,mt_provider=MT_PROVIDER)
        self.runtime=Runtime(self.settings);self.runtime.started=True
        self.runtime.policy_report={'verified':True,'approval_expires_at':time.time()+600,'manifest_sha256':'a'*64}
        self.runtime.policy_deadline=time.monotonic()+600;self.runtime.policy_status='verified'
        self.provider=FakeOnline();self.runtime.asr=self.provider;self.runtime.asr_status='ready'
        self.runtime.mt=SimpleNamespace(translate=lambda text:'fixture translation');self.runtime.mt_status='ready'
        self.app=create_app(self.settings,runtime=self.runtime)
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://private-worker.test')
    async def asyncTearDown(self):
        await self.client.aclose();self.runtime.close()
    async def open(self,session='session',track='track'):
        response=await self.client.post('/v1/asr-streams',headers=HEADERS,json=dict(session_id=session,track_id=track,epoch=7))
        self.assertEqual(response.status_code,201,response.text);return response.json()
    def headers(self,token):return {**HEADERS,'X-Stream-Lease':token,'Content-Type':'application/octet-stream'}
    async def test_distinct_online_health_and_phrase_endpoint_disabled(self):
        value=(await self.client.get('/health')).json()
        self.assertTrue(value['ready']);self.assertEqual(value['profile'],ONLINE_MODEL_PROFILE)
        self.assertTrue(value['capabilities']['streaming_asr']);self.assertFalse(value['capabilities']['phrase_asr'])
        response=await self.client.post('/v1/transcribe?start_ms=0&end_ms=20',headers={**HEADERS,'Content-Type':'application/octet-stream'},content=bytes(640))
        self.assertEqual(response.status_code,503);self.assertFalse(self.provider.streams)
    async def test_auth_origin_query_and_duplicate_key_fail_before_creation(self):
        variants=[({},401),({'X-Inference-Key':'bad'},401),({**HEADERS,'Origin':'https://evil.invalid'},403),([('X-Inference-Key',KEY),('X-Inference-Key',KEY)],401)]
        for headers,status in variants:
            response=await self.client.post('/v1/asr-streams',headers=headers,json=dict(session_id='s',track_id='t',epoch=7))
            self.assertEqual(response.status_code,status,response.text)
        response=await self.client.post('/v1/asr-streams?token=hidden-value',headers=HEADERS,json=dict(session_id='s',track_id='t',epoch=7))
        self.assertEqual(response.status_code,422);self.assertNotIn('hidden-value',response.text);self.assertFalse(self.provider.streams)
    async def test_feed_replay_finish_and_cancel(self):
        lease=await self.open();url='/v1/asr-streams/'+lease['stream_id'];token=lease['lease_token']
        for _ in range(2):
            response=await self.client.post(url+'/audio',headers=self.headers(token),content=frame())
            self.assertEqual(response.status_code,200,response.text);self.assertEqual(response.json()['events'][0]['type'],'asr.partial')
        self.assertEqual(len(self.provider.streams[0].fed),1)
        for _ in range(2):
            response=await self.client.post(url+'/finish',headers={**HEADERS,'X-Stream-Lease':token},json={})
            self.assertEqual(response.status_code,200,response.text);self.assertTrue(response.json()['ended']);self.assertEqual(response.json()['events'][0]['type'],'asr.final')
        self.assertEqual(self.provider.streams[0].finishes,1)
        response=await self.client.delete(url,headers={**HEADERS,'X-Stream-Lease':token})
        self.assertEqual(response.status_code,200,response.text);self.assertTrue(self.provider.streams[0].closed)
    async def test_bad_lease_does_not_reach_native(self):
        a=await self.open('s1','t1');b=await self.open('s2','t2')
        headers=[HEADERS,self.headers('x'*43),self.headers(b['lease_token']),[('X-Inference-Key',KEY),('X-Stream-Lease',a['lease_token']),('X-Stream-Lease',a['lease_token'])]]
        for values in headers:
            response=await self.client.post('/v1/asr-streams/'+a['stream_id']+'/audio',headers=values,content=frame())
            self.assertEqual(response.status_code,404,response.text)
        self.assertTrue(all(not stream.fed for stream in self.provider.streams))
    async def test_control_exact_bounded_json(self):
        raw_values=[b'{"session_id":"s","track_id":"t","epoch":7,"epoch":8}',b'{"session_id":"s","track_id":"t","epoch":NaN}',b'[]',b'{"session_id":"s","track_id":"t","epoch":true}',b'{"session_id":"s","track_id":"t","epoch":7,"model":"other"}']
        for raw in raw_values:
            response=await self.client.post('/v1/asr-streams',headers={**HEADERS,'Content-Type':'application/json'},content=raw)
            self.assertEqual(response.status_code,422,response.text)
        response=await self.client.post('/v1/asr-streams',headers={**HEADERS,'Content-Type':'application/json'},content=b'x'*2049)
        self.assertEqual(response.status_code,413);self.assertFalse(self.provider.streams)
    async def test_frame_limits_and_format(self):
        lease=await self.open();url='/v1/asr-streams/'+lease['stream_id']+'/audio';headers=self.headers(lease['lease_token'])
        for content,status in [(b'x'*6441,413),(b'CAV1',400),(frame(count=3200),200)]:
            response=await self.client.post(url,headers=headers,content=content);self.assertEqual(response.status_code,status,response.text)
        response=await self.client.post(url,headers={**headers,'Content-Type':'audio/wav'},content=frame())
        self.assertEqual(response.status_code,415);self.assertEqual(len(self.provider.streams[0].fed),1)
    async def test_expiry_during_upload_denies_native_cancel_remains_possible(self):
        import inference_worker.app as boundary
        lease=await self.open();url='/v1/asr-streams/'+lease['stream_id']
        async def expired(*args):self.runtime.policy_deadline=time.monotonic()-1;return frame()
        with patch.object(boundary,'_body',side_effect=expired):
            guarded=create_app(self.settings,runtime=self.runtime)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=guarded),base_url='http://private-worker.test')as client:
                response=await client.post(url+'/audio',headers=self.headers(lease['lease_token']),content=frame())
        self.assertEqual(response.status_code,503,response.text);self.assertFalse(self.provider.streams[0].fed)
        response=await self.client.delete(url,headers={**HEADERS,'X-Stream-Lease':lease['lease_token']})
        self.assertIn(response.status_code,(200,404),response.text);self.assertTrue(self.provider.streams[0].closed)
    async def test_online_policy_assets_are_not_nano_assets(self):
        root=str(Path(__file__).resolve().parent)
        bindings=configuration_bindings(Settings(asr_provider=ONLINE_PROVIDER,model_dir=root))
        self.assertEqual(bindings,{'asr':{'root':root,'required':list(ONLINE_REQUIRED_FILES)}})
        self.assertNotEqual(self.runtime.asr_profile,MODEL_PROFILE)
if __name__=='__main__':unittest.main()
