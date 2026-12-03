"""Supervisor admission tests. Stop at rejected preflight; no process/socket/model operation."""
import ast
import importlib.util
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

ROOT=Path(__file__).resolve().parents[2]
SPEC=importlib.util.spec_from_file_location('supervisor_fixture',ROOT/'tooling/run_local.py')
supervisor=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(supervisor)

class SupervisorModelGateTests(unittest.TestCase):
    def test_runtime_lock_precedes_config_or_any_side_effect(self):
        deny=Mock(side_effect=SystemExit('CODE BUILD ONLY'))
        policy=types.SimpleNamespace(require_runtime_authorization=deny)
        preflight=types.SimpleNamespace(read_model_config=Mock(),preflight_local_models=Mock())
        with patch.dict(sys.modules,{'runtime_policy':policy,'model_preflight':preflight}),patch.object(sys,'argv',['run_local.py','--with-models','--config','private-fixture.json']),patch.object(supervisor,'available')as available,patch.object(supervisor,'secret')as secret,patch.object(supervisor.subprocess,'Popen')as launch,patch.object(Path,'mkdir')as mkdir:
            with self.assertRaisesRegex(SystemExit,'CODE BUILD ONLY'):supervisor.main()
            preflight.read_model_config.assert_not_called();available.assert_not_called();secret.assert_not_called();launch.assert_not_called();mkdir.assert_not_called()
    def test_failed_policy_rejects_before_ports_keys_logs_directories_or_processes(self):
        for code in ['model_policy_pin_mismatch','model_approval_expired','model_purpose_denied','model_asset_mismatch']:
            error=ValueError('DO_NOT_LOG/private-model-or-credential');error.code=code
            preflight=types.SimpleNamespace(read_model_config=Mock(return_value={'fixture':'not-model-data'}),preflight_local_models=Mock(side_effect=error))
            policy=types.SimpleNamespace(require_runtime_authorization=Mock())
            with patch.dict(sys.modules,{'runtime_policy':policy,'model_preflight':preflight}),patch.object(sys,'argv',['run_local.py','--with-models','--config','private-fixture.json']),patch.object(supervisor,'available')as available,patch.object(supervisor,'secret')as secret,patch.object(supervisor.subprocess,'Popen')as launch,patch.object(Path,'mkdir')as mkdir,patch.object(Path,'open')as fileopen:
                with self.assertRaises(SystemExit)as failure:supervisor.main()
                self.assertEqual(str(failure.exception),code);self.assertNotIn('DO_NOT_LOG',str(failure.exception))
                available.assert_not_called();secret.assert_not_called();launch.assert_not_called();mkdir.assert_not_called();fileopen.assert_not_called()
                preflight.preflight_local_models.assert_called_once_with({'fixture':'not-model-data'})
    def test_expired_preflight_result_blocks_before_runtime_side_effects(self):
        for expires in (None,True,0,float("inf")):
            preflight=types.SimpleNamespace(read_model_config=Mock(return_value={}),preflight_local_models=Mock(return_value={"policy":{"approval_expires_at":expires}}))
            policy=types.SimpleNamespace(require_runtime_authorization=Mock())
            with patch.dict(sys.modules,{"runtime_policy":policy,"model_preflight":preflight}),patch.object(sys,"argv",["run_local.py","--with-models"]),patch.object(supervisor,"available")as available,patch.object(supervisor.subprocess,"Popen")as launch,patch.object(Path,"mkdir")as mkdir:
                with self.assertRaisesRegex(SystemExit,"model_approval_expired"):supervisor.main()
                available.assert_not_called();launch.assert_not_called();mkdir.assert_not_called()

    def test_readiness_wait_stops_on_expiry_and_bounds_probe_to_remaining_time(self):
        import contextlib
        clock=[0.0];probes=[]
        def opener(request,*,timeout):
            probes.append(timeout);clock[0]=2.0
            return contextlib.nullcontext(types.SimpleNamespace(status=503))
        with patch.object(supervisor.time,"time",side_effect=lambda:100+clock[0]),patch.object(supervisor.time,"monotonic",side_effect=lambda:clock[0]):
            with self.assertRaisesRegex(RuntimeError,"model_approval_expired"):
                supervisor.wait_translation_ready([],"fixture-only",{"approval_expires_at":101},1,opener=opener,sleeper=Mock(side_effect=AssertionError("No sleep after expiry")))
        self.assertEqual(probes,[1.0])

    def test_ready_response_does_not_override_an_expired_approval(self):
        import contextlib
        clock=[0.0]
        def opener(request,*,timeout):
            clock[0]=2.0;return contextlib.nullcontext(types.SimpleNamespace(status=200))
        with patch.object(supervisor.time,"time",side_effect=lambda:100+clock[0]),patch.object(supervisor.time,"monotonic",side_effect=lambda:clock[0]):
            with self.assertRaisesRegex(RuntimeError,"model_approval_expired"):
                supervisor.wait_translation_ready([],"fixture-only",{"approval_expires_at":101},1,opener=opener)

    def test_untrusted_exception_detail_is_never_rendered_as_public_code(self):
        preflight=types.SimpleNamespace(read_model_config=Mock(side_effect=RuntimeError('/private/key DO_NOT_LOG')),preflight_local_models=Mock())
        with patch.dict(sys.modules,{'runtime_policy':types.SimpleNamespace(require_runtime_authorization=Mock()),'model_preflight':preflight}),patch.object(sys,'argv',['run_local.py','--with-models']),patch.object(supervisor.subprocess,'Popen')as launch:
            with self.assertRaises(SystemExit)as failure:supervisor.main()
            self.assertEqual(str(failure.exception),'model_policy_invalid');launch.assert_not_called();preflight.preflight_local_models.assert_not_called()
    def test_static_admission_order_and_policy_env_handoff_are_explicit(self):
        source=(ROOT/'tooling/run_local.py').read_text(encoding='utf-8');tree=ast.parse(source)
        main=next(node for node in tree.body if isinstance(node,ast.FunctionDef)and node.name=='main')
        calls=[node for node in ast.walk(main)if isinstance(node,ast.Call)]
        at=lambda text:min(node.lineno for node in calls if ast.get_source_segment(source,node).startswith(text))
        self.assertLess(at('require_runtime_authorization('),at('preflight_local_models('))
        self.assertLess(at('preflight_local_models('),at('RUNTIME.mkdir('))
        self.assertLess(at('preflight_local_models('),at('available('))
        self.assertLess(at('preflight_local_models('),at('subprocess.Popen('))
        self.assertIn("env.update(verified['worker_env'])",source)
        self.assertIn("cfg=verified['paths']",source)
        self.assertNotIn("cfg=json.loads(Path(args.config)",source)

if __name__=='__main__':unittest.main()
