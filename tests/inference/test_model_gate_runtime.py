"""Runtime policy admission tests: fake verifiers/loaders only, never real model weights."""
import asyncio
import json
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

WORKER_ROOT=Path(__file__).resolve().parents[2]/'services/inference-worker'
if str(WORKER_ROOT) not in sys.path: sys.path.insert(0,str(WORKER_ROOT))
from inference_worker.config import Settings,ASR_PROVIDER,MT_PROVIDER,MODEL_PROFILE
from inference_worker.runtime import Runtime
from inference_worker.asset_bindings import configuration_bindings,ASR_REQUIRED_FILES

class RuntimeModelGateTests(unittest.IsolatedAsyncioTestCase):
    def settings(self,**kwargs):
        return Settings(inference_key='fixture-only-key',asr_provider=ASR_PROVIDER,mt_provider=MT_PROVIDER,**kwargs)
    def policy(self,**kwargs):
        return {'verified':True,'manifest_sha256':'a'*64,'approval_sha256':'b'*64,
                'approval_expires_at':time.time()+600,'profile':MODEL_PROFILE,'purpose':'local-evaluation',
                'asset_count':9,'total_bytes':99,'roles':['asr','mt','runtime'],**kwargs}
    async def test_missing_policy_blocks_before_any_loader_or_upstream_probe(self):
        runtime=Runtime(self.settings());self.addCleanup(runtime.close)
        with patch('inference_worker.runtime.verify_configuration',side_effect=ValueError('private/path secret'))as policy,patch('inference_worker.runtime.SherpaNanoASR.load')as asr,patch('inference_worker.runtime.OpenAICompatibleMT.load')as mt:
            await runtime.start();policy.assert_called_once();asr.assert_not_called();mt.assert_not_called()
        health=runtime.health();self.assertFalse(health['ready']);self.assertFalse(health['model_policy']['verified'])
        self.assertEqual(health['model_policy']['status'],'model_policy_invalid')
        for secret in ['private/path','fixture-only-key','secret']:self.assertNotIn(secret,json.dumps(health))
    async def test_verification_precedes_both_loaders_and_reports_only_safe_metadata(self):
        order=[];runtime=Runtime(self.settings());self.addCleanup(runtime.close)
        def verify(settings):order.append('policy');return self.policy()
        def load_asr(settings):order.append('asr');return Mock()
        def load_mt(settings):order.append('mt');return Mock()
        with patch('inference_worker.runtime.verify_configuration',side_effect=verify),patch('inference_worker.runtime.SherpaNanoASR.load',side_effect=load_asr),patch('inference_worker.runtime.OpenAICompatibleMT.load',side_effect=load_mt):
            await runtime.start()
        self.assertEqual(order,['policy','asr','mt']);self.assertTrue(runtime.health()['ready'])
        self.assertEqual(set(runtime.health()['model_policy']),{'verified','status','purpose','manifest_sha256'})
    async def test_disabled_config_never_even_opens_policy_or_loaders(self):
        runtime=Runtime(Settings(inference_key='fixture-only'));self.addCleanup(runtime.close)
        with patch('inference_worker.runtime.verify_configuration')as gate,patch('inference_worker.runtime.SherpaNanoASR.load')as asr,patch('inference_worker.runtime.OpenAICompatibleMT.load')as mt:
            await runtime.start();gate.assert_not_called();asr.assert_not_called();mt.assert_not_called()
        self.assertEqual(runtime.health()['model_policy']['status'],'disabled')
    async def test_expiry_refuses_previously_loaded_provider_and_clock_rollback_cannot_extend_it(self):
        runtime=Runtime(self.settings());self.addCleanup(runtime.close)
        with patch('inference_worker.runtime.verify_configuration',return_value=self.policy()),patch('inference_worker.runtime.SherpaNanoASR.load',return_value=Mock()),patch('inference_worker.runtime.OpenAICompatibleMT.load',return_value=Mock()):await runtime.start()
        self.assertTrue(runtime.asr_ready);self.assertTrue(runtime.mt_ready)
        # Independent monotonic deadline still closes admission if UTC clock is moved backwards.
        runtime.policy_deadline=time.monotonic()-1
        with patch('inference_worker.runtime.time.time',return_value=1):
            self.assertFalse(runtime.asr_ready);self.assertFalse(runtime.mt_ready)
        self.assertEqual(runtime.health()['model_policy']['status'],'model_approval_expired')
    async def test_policy_expiring_during_asr_load_never_starts_mt_load(self):
        runtime=Runtime(self.settings());self.addCleanup(runtime.close)
        def first(_):runtime.policy_deadline=time.monotonic()-1;return Mock()
        with patch('inference_worker.runtime.verify_configuration',return_value=self.policy()),patch('inference_worker.runtime.SherpaNanoASR.load',side_effect=first),patch('inference_worker.runtime.OpenAICompatibleMT.load')as mt:
            await runtime.start();mt.assert_not_called()
        self.assertFalse(runtime.health()['ready'])
    async def test_expired_or_unverified_verifier_result_never_loads(self):
        for policy in [self.policy(verified=False),self.policy(approval_expires_at=time.time()-1),self.policy(approval_expires_at=True),self.policy(approval_expires_at=float('inf'))]:
            runtime=Runtime(self.settings())
            try:
                with patch('inference_worker.runtime.verify_configuration',return_value=policy),patch('inference_worker.runtime.SherpaNanoASR.load')as asr,patch('inference_worker.runtime.OpenAICompatibleMT.load')as mt:
                    await runtime.start();asr.assert_not_called();mt.assert_not_called()
                self.assertFalse(runtime.health()['ready'])
            finally:runtime.close()
    async def test_binding_builder_does_not_open_models_and_rejects_unattested_remote_provider(self):
        root=str(Path(__file__).resolve().parent)
        settings=self.settings(model_dir=root,mt_base_url='http://127.0.0.1:18932',mt_model_path=str(Path(root)/'fixture.gguf'),mt_runtime_path=str(Path(root)/'fixture-runtime.exe'))
        with patch.object(Path,'open',side_effect=AssertionError('Must not read model files here')):
            bindings=configuration_bindings(settings)
        self.assertEqual(set(bindings),{'asr','mt','runtime'});self.assertEqual(bindings['asr']['required'],list(ASR_REQUIRED_FILES))
        from dataclasses import replace
        from inference_worker.model_policy import ModelPolicyError
        for origin in ['https://external.example.test','http://127.0.0.1:18932?token=secret','https://key@localhost:18932']:
            with self.assertRaises(ModelPolicyError):configuration_bindings(replace(settings,mt_base_url=origin))
    async def test_environment_policy_pins_do_not_turn_into_runtime_permission(self):
        settings=Settings.from_env({'CANTO_MODEL_MANIFEST':'private/manifest','CANTO_MODEL_MANIFEST_SHA256':'a'*64,'CANTO_MODEL_APPROVAL':'private/approval','CANTO_MODEL_APPROVAL_SHA256':'b'*64,'CANTO_MODEL_PURPOSE':'commercial-service'})
        self.assertEqual(settings.asr_provider,'disabled');self.assertEqual(settings.mt_provider,'disabled')
        self.assertEqual(settings.model_purpose,'commercial-service')
        self.assertNotIn('private/',repr(settings))
        self.assertEqual(settings.policy_timeout_seconds,120)
        self.assertTrue(Settings.from_env({'CANTO_POLICY_TIMEOUT_SECONDS':'nan'}).config_error)

if __name__=='__main__':unittest.main()
