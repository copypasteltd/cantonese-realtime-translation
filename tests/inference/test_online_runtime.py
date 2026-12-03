"""Online profile selection and public/worker isolation with mocked providers only."""
import asyncio
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
import httpx
ROOT=Path(__file__).resolve().parents[2]
WORKER=ROOT/'services/inference-worker'
if str(WORKER)not in sys.path:sys.path.insert(0,str(WORKER))
from inference_worker.config import Settings,ASR_PROVIDER,ONLINE_PROVIDER,MT_PROVIDER,ONLINE_MODEL_PROFILE
from inference_worker.runtime import Runtime
from services.api.settings import Settings as PublicSettings
from services.api.providers import InferenceProvider

class OnlineRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_online_selection_calls_only_online_loader_after_policy(self):
        settings=Settings(inference_key='fixture-only',asr_provider=ONLINE_PROVIDER,mt_provider=MT_PROVIDER)
        runtime=Runtime(settings);self.addCleanup(runtime.close)
        order=[]
        def policy(_):order.append('policy');return {'verified':True,'approval_expires_at':time.time()+600,'manifest_sha256':'a'*64}
        def online(_):order.append('online');return Mock()
        def mt(_):order.append('mt');return Mock()
        with patch('inference_worker.runtime.verify_configuration',side_effect=policy),patch('inference_worker.runtime.SherpaOnlineASR.load',side_effect=online),patch('inference_worker.runtime.SherpaNanoASR.load')as nano,patch('inference_worker.runtime.OpenAICompatibleMT.load',side_effect=mt):
            await runtime.start();nano.assert_not_called()
        self.assertEqual(order,['policy','online','mt']);self.assertTrue(runtime.online_asr_ready);self.assertFalse(runtime.asr_ready)
        health=runtime.health();self.assertTrue(health['ready']);self.assertEqual(health['profile'],ONLINE_MODEL_PROFILE);self.assertTrue(health['capabilities']['partial_captions'])
        runtime.policy_deadline=time.monotonic()-1
        self.assertFalse(runtime.health()['capabilities']['streaming_asr']);self.assertFalse(runtime.health()['ready'])
    async def test_missing_online_policy_never_selects_nano_as_fallback(self):
        runtime=Runtime(Settings(inference_key='fixture-only',asr_provider=ONLINE_PROVIDER));self.addCleanup(runtime.close)
        with patch('inference_worker.runtime.verify_configuration',side_effect=ValueError('unapproved')),patch('inference_worker.runtime.SherpaOnlineASR.load')as online,patch('inference_worker.runtime.SherpaNanoASR.load')as nano:
            await runtime.start();online.assert_not_called();nano.assert_not_called()
        self.assertFalse(runtime.online_asr_ready);self.assertFalse(runtime.asr_ready)
    async def test_public_phrase_mode_does_not_admit_private_online_provider(self):
        response={'ready':True,'profile':ONLINE_MODEL_PROFILE,'capabilities':{'streaming_asr':True}}
        original=httpx.AsyncClient
        def factory(**kwargs):
            self.assertFalse(kwargs['trust_env'])
            return original(**kwargs,transport=httpx.MockTransport(lambda request:httpx.Response(200,json=response)))
        provider=InferenceProvider(PublicSettings(inference_enabled=True,inference_key='fixture-only'))
        with patch('services.api.providers.httpx.AsyncClient',side_effect=factory):
            health=await provider.health()
        self.assertFalse(health['ready']);self.assertEqual(health['profile'],ONLINE_MODEL_PROFILE)
    async def test_public_phrase_pipeline_remains_compatible_with_prior_health_contract(self):
        original=httpx.AsyncClient
        def factory(**kwargs):return original(**kwargs,transport=httpx.MockTransport(lambda request:httpx.Response(200,json={'ready':True,'profile':'phrase-fixture','capabilities':{'streaming_asr':False}})))
        provider=InferenceProvider(PublicSettings(inference_enabled=True,inference_key='fixture-only'))
        with patch('services.api.providers.httpx.AsyncClient',side_effect=factory):
            self.assertEqual(await provider.health(),{'ready':True,'profile':'phrase-fixture'})
if __name__=='__main__':unittest.main()
