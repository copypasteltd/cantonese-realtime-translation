"""Pure import and AST tests: not service or model execution."""
import ast,importlib.util,os,pathlib,unittest
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('runtime_policy',ROOT/'tooling/runtime_policy.py');policy=importlib.util.module_from_spec(spec);spec.loader.exec_module(policy)
class RuntimeLockTests(unittest.TestCase):
 def test_default_denies_service_start_without_user_phase_unlock(self):
  with patch.dict(os.environ,{},clear=True):
   with self.assertRaisesRegex(SystemExit,'CODE BUILD ONLY'):policy.require_runtime_authorization()
 def test_authorization_is_explicit_not_truthy(self):
  for value in ['true','yes','0','']:
   with patch.dict(os.environ,{'CANTO_RUNTIME_AUTHORIZED':value},clear=True):
    with self.assertRaises(SystemExit):policy.require_runtime_authorization()
 def test_correct_flag_has_no_side_effect(self):
  with patch.dict(os.environ,{'CANTO_RUNTIME_AUTHORIZED':'1'},clear=True):self.assertIsNone(policy.require_runtime_authorization())
 def test_inference_cli_checks_before_uvicorn_run(self):
  t=ast.parse((ROOT/'services/inference-worker/run.py').read_text())
  main=next(n for n in t.body if isinstance(n,ast.FunctionDef) and n.name=='main')
  self.assertIn('CANTO_RUNTIME_AUTHORIZED',ast.get_source_segment((ROOT/'services/inference-worker/run.py').read_text(),main))
if __name__=='__main__':unittest.main(verbosity=2)
