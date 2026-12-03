"""Pure source contract: per-stage gate matches the private local worker, no service import."""
from pathlib import Path
import ast,unittest
ROOT=Path(__file__).resolve().parents[2]
class CapacityContract(unittest.TestCase):
 def test_single_worker_stage_limit(self):
  tree=ast.parse((ROOT/"services/api/streaming.py").read_text(encoding="utf-8"))
  found={}
  for node in ast.walk(tree):
   if isinstance(node,ast.Assign) and isinstance(node.value,ast.Call) and isinstance(node.value.func,ast.Attribute) and node.value.func.attr=="Semaphore":
    for target in node.targets:
     if isinstance(target,ast.Attribute) and target.attr in ("asr_slots","mt_slots"):found[target.attr]=ast.literal_eval(node.value.args[0])
  self.assertEqual(found,{"asr_slots":1,"mt_slots":1})
if __name__=="__main__":unittest.main(verbosity=2)
