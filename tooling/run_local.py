"""Independent local pilot process supervisor. No prototype imports, no sound device APIs.
Default: authenticated control plane only, inference unavailable.
--with-models explicitly opts into read-only model paths from --config JSON.
"""
from pathlib import Path
import argparse,atexit,json,os,secrets,socket,subprocess,sys,time,signal,math
ROOT=Path(__file__).resolve().parents[1]
RUNTIME=ROOT/'.runtime'

def available(port):
    with socket.socket() as sock:
        try:sock.bind(('127.0.0.1',port))
        except OSError:raise SystemExit(f'Port {port} is in use; existing processes are not stopped.')

def secret(name):
    p=RUNTIME/name
    if not p.exists():p.write_text(secrets.token_urlsafe(48),encoding='utf-8')
    return p.read_text(encoding='utf-8').strip()

def policy_remaining(policy,deadline):
    """UTC and monotonic bounds; no IO. Caller stops its own children on failure."""
    remaining=min(policy["approval_expires_at"]-time.time(),deadline-time.monotonic())
    if not math.isfinite(remaining) or remaining<=0:raise RuntimeError("model_approval_expired")
    return remaining

def wait_translation_ready(children,mt_key,policy,policy_deadline,*,opener=None,sleeper=None):
    """Future readiness wait. Tests inject the opener/sleeper; never starts a child."""
    import urllib.request,urllib.error
    opener=urllib.request.urlopen if opener is None else opener
    sleeper=time.sleep if sleeper is None else sleeper
    deadline=time.monotonic()+300
    while time.monotonic()<deadline:
        remaining=policy_remaining(policy,policy_deadline)
        if any(c.poll() is not None for c in children):raise RuntimeError("translation_process_exited")
        try:
            req=urllib.request.Request("http://127.0.0.1:18932/health",headers={"Authorization":"Bearer "+mt_key})
            with opener(req,timeout=max(0.001,min(2,remaining,deadline-time.monotonic()))) as res:
                policy_remaining(policy,policy_deadline)
                if res.status==200:return
        except (OSError,urllib.error.URLError):pass
        remaining=policy_remaining(policy,policy_deadline)
        sleeper(min(.5,remaining))
    raise RuntimeError("translation_readiness_timeout")

def main():
    from runtime_policy import require_runtime_authorization
    require_runtime_authorization()
    parser=argparse.ArgumentParser();parser.add_argument('--with-models',action='store_true');parser.add_argument('--config',default=str(ROOT/'config/local-models.json'));args=parser.parse_args()
    verified=None;policy_deadline=None
    if args.with_models:
        # Admission must finish BEFORE ports, secret files, logs or child processes.
        from model_preflight import read_model_config,preflight_local_models
        try:
            verified=preflight_local_models(read_model_config(args.config))
            expires=verified["policy"].get("approval_expires_at")
            if type(expires) not in (int,float) or not math.isfinite(expires) or expires<=time.time():
                raise SystemExit("model_approval_expired")
            policy_deadline=time.monotonic()+max(0,expires-time.time())
        except Exception as error:
            code=getattr(error,'code','model_policy_invalid')
            safe={'model_policy_missing','model_policy_invalid','model_policy_pin_mismatch','model_approval_rejected','model_purpose_denied','model_approval_expired','model_asset_missing','model_asset_mismatch','model_asset_unsafe','model_asset_changed','model_policy_deadline','invalid_model_config'}
            raise SystemExit(code if code in safe else 'model_policy_invalid') from None
    if not (ROOT/'apps/web/dist/index.html').is_file():raise SystemExit('Build apps/web first: node tooling/build.mjs')
    RUNTIME.mkdir(exist_ok=True);available(18930)
    env=os.environ.copy();env['PYTHONUTF8']='1';env['PYTHONPATH']=str(ROOT)
    env.update(CAV_API_DB=str(ROOT/'.data/pilot.sqlite3'),CAV_API_HOST='127.0.0.1',CAV_API_PORT='18930',CAV_API_ALLOWED_HOSTS='127.0.0.1:18930,localhost:18930',CAV_WEB_ORIGINS='http://127.0.0.1:18930,http://localhost:18930',CAV_WEBDIST=str(ROOT/'apps/web/dist'))
    children=[];logs=[]
    def stop():
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
                try:child.wait(8)
                except subprocess.TimeoutExpired:child.kill();child.wait()
        for log in logs:log.close()
    atexit.register(stop)
    def interrupted(*_):raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,interrupted);signal.signal(signal.SIGINT,interrupted)
    def launch(name,command,child_env):
        if verified:policy_remaining(verified["policy"],policy_deadline)
        log=(RUNTIME/(name+'.log')).open('a',encoding='utf-8');logs.append(log)
        child=subprocess.Popen(command,cwd=ROOT,env=child_env,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0));children.append(child)
        print(name+' started pid='+str(child.pid),flush=True);return child
    try:
        if args.with_models:
            cfg=verified['paths']
            env.update(verified['worker_env'])
            available(18931);available(18932)
            mt_key=secret('mt.key');inf_key=secret('inference.key')
            env.update(CAV_ASR_MODE='phrase',CANTO_API_INFERENCE_ENABLED='1',CAV_INFERENCE_URL='http://127.0.0.1:18931',CAV_INFERENCE_KEY=inf_key,CANTO_INFERENCE_KEY=inf_key,CANTO_ASR_PROVIDER='sherpa-onnx-funasr-nano',CANTO_ASR_MODEL_DIR=str(Path(cfg['asr_model_dir'])),CANTO_MT_PROVIDER='openai-compatible',CANTO_MT_BASE_URL='http://127.0.0.1:18932',CANTO_MT_KEY=mt_key,CANTO_LOAD_TIMEOUT_SECONDS='600')
            launch('translation',[cfg['llama_server'],'-m',cfg['translation_model'],'--host','127.0.0.1','--port','18932','--api-key-file',str(RUNTIME/'mt.key'),'-ngl','0','-c','2048','-np','1','-t','5','--threads-batch','5','--jinja'],env)
            # Inference startup probes MT and loads ASR; model readiness remains observable via /health.
            wait_translation_ready(children,mt_key,verified["policy"],policy_deadline)
            inf_env={**env,'PYTHONPATH':str(ROOT/'services/inference-worker')+os.pathsep+str(ROOT)}
            launch('inference',[sys.executable,'-m','uvicorn','inference_worker.app:create_app','--factory','--host','127.0.0.1','--port','18931','--no-access-log'],inf_env)
        else:
            env['CAV_ASR_MODE']='phrase'
            env['CANTO_API_INFERENCE_ENABLED']='0'
            env['CANTO_ASR_PROVIDER']=env['CANTO_MT_PROVIDER']='disabled'
        api=launch('api',[sys.executable,'-m','uvicorn','services.api.app:create_app','--factory','--host','127.0.0.1','--port','18930','--no-access-log'],env)
        print('PRODUCT_URL http://127.0.0.1:18930',flush=True)
        print('Mode: '+('real local phrase-based models (not streaming ASR)' if args.with_models else 'control plane only; transcription disabled'),flush=True)
        (RUNTIME/'running.json').write_text(json.dumps({'manager_pid':os.getpid(),'child_pids':[p.pid for p in children],'url':'http://127.0.0.1:18930','with_models':args.with_models}),encoding='utf-8')
        while True:
            if verified:policy_remaining(verified["policy"],policy_deadline)
            for child in children:
                if child.poll() is not None:raise RuntimeError('A product component exited; inspect .runtime logs')
            time.sleep(1)
    except KeyboardInterrupt:print('Stopping only product pilot children',flush=True)
    finally:stop()

if __name__=='__main__':main()
