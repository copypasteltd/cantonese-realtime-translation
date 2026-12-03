"""Read-only inventory of assistant-owned subtitle services; never launches a service."""
from pathlib import Path
import json,time
import psutil
ROOT=Path(__file__).resolve().parents[1]
PROJECT=str(ROOT.parent).lower()
PORTS={18780,18830,18831,18832,18833,18834,18930,18931,18932}
rows=[];denied=0
for p in psutil.process_iter(["pid","ppid","name","cmdline","memory_info","create_time"]):
 try:
  d=p.info;name=(d["name"] or "").lower();args=d["cmdline"] or [];cmd=" ".join(args).lower()
  relevant=(name in {"llama-server.exe","cloudflared.exe"}) or (name in {"python.exe","pythonw.exe","node.exe"} and PROJECT in cmd)
  if relevant:
   rows.append({"pid":d["pid"],"ppid":d["ppid"],"name":d["name"],"rss_mb":round(d["memory_info"].rss/1048576,1) if d["memory_info"] else None,"created_at":d["create_time"],"project_command":PROJECT in cmd,"is_this_check":str(Path(__file__).name).lower() in cmd,"service_tags":[x for x in ["run_local.py","run.py","inference_worker","services.api","cloudflare_public_proxy","cloudflared","llama-server","18930","18931","18932","18830","18831","18832"] if x in cmd]})
 except (psutil.NoSuchProcess,psutil.AccessDenied):denied+=1
listeners=[]
try:
 for c in psutil.net_connections(kind="tcp"):
  if c.status==psutil.CONN_LISTEN and c.laddr.port in PORTS:listeners.append({"port":c.laddr.port,"address":c.laddr.ip,"pid":c.pid})
except psutil.AccessDenied:listeners=[{"coverage":"permission_denied"}]
mem=psutil.virtual_memory()
report={"checked_at":time.time(),"related_processes":rows,"tracked_listeners":listeners,"inaccessible_processes":denied,"available_memory_gib":round(mem.available/1073741824,2)}
print(json.dumps(report,ensure_ascii=False,indent=2))
