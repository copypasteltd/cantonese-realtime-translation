"""Discover whole unittest suites; never start listeners or load production models."""
from pathlib import Path
import subprocess,sys,json,os,re
ROOT=Path(__file__).resolve().parents[1]
PRIVATE_INPUT_DIRS={"evaluation-data","evaluation-inputs","corpora",".wheelhouse"}
suites=sorted({p.parent for p in (ROOT/"tests").glob("**/test_*.py") if not any(part.lower() in PRIVATE_INPUT_DIRS for part in p.relative_to(ROOT).parts)})
if not suites:raise SystemExit("No Python test suites discovered")
results=[]
for suite in suites:
 print("\n=== "+str(suite.relative_to(ROOT))+" ===",flush=True)
 process=subprocess.run([sys.executable,"-X","utf8","-B","-m","unittest","discover","-s",str(suite),"-p","test_*.py","-v"],cwd=ROOT,env={**os.environ,"PYTHONPATH":str(ROOT),"PYTHONUTF8":"1"},capture_output=True,text=True,encoding="utf-8",errors="replace")
 print(process.stdout,end="");print(process.stderr,end="",file=sys.stderr)
 counts=re.findall(r"Ran (\d+) tests?",process.stdout+process.stderr)
 count=int(counts[-1]) if counts else 0
 results.append({"suite":str(suite.relative_to(ROOT)),"tests":count,"exit_code":process.returncode,"passed":process.returncode==0 and count>0})
print(json.dumps({"suites":results,"total_tests":sum(x["tests"] for x in results),"failed":[x["suite"] for x in results if not x["passed"]]},ensure_ascii=False))
raise SystemExit(any(not x["passed"] for x in results))
