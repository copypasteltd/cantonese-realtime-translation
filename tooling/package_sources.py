"""Build code-baseline archives. Never starts services, models, browsers, SDKs or devices."""
from pathlib import Path
import hashlib,io,json,os,stat,sys,tempfile,zipfile
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT)not in sys.path:sys.path.insert(0,str(ROOT))
from tooling.supply_chain.archive import build_source_archive,zip_bytes
from tooling.supply_chain.source_files import SourceInputError,read_regular_bytes
from tooling.dependency_inventory import build_inventory,canonical_bytes
OUT=ROOT/'artifacts/packages'
BASELINE_VERSION='0.36.0'
IGNORE={'.git','.venv','.runtime','.data','__pycache__','node_modules','dist','build','bin','obj','.gradle','.build','evaluation-data','evaluation-inputs','corpora','.wheelhouse'}
ALLOWED={'apps','packages','services','contracts','docs','tests','tooling'}
ROOT_FILES={'README.md','AGENTS.md','package.json','.gitignore','.gitattributes','.env.example','requirements.txt','requirements.lock','requirements-inference.lock'}
FORBIDDEN_EXT={'.key','.pem','.sqlite3','.sqlite','.db','.gguf','.onnx','.pyc','.wav','.mp3','.mp4','.zip','.whl'}

def sources():
 for current,dirs,files in os.walk(ROOT):
  dirs[:]=[d for d in dirs if d.lower() not in IGNORE and not (Path(current)/d).is_symlink() and not (hasattr(Path(current)/d,'is_junction') and (Path(current)/d).is_junction()) and (Path(current)!=ROOT or d in ALLOWED|{'config'})]
  for name in files:
   p=Path(current)/name;relative=p.relative_to(ROOT)
   if p.is_symlink() or p.suffix.lower() in FORBIDDEN_EXT|{'.p12','.pfx','.jks','.keystore','.kdbx'}:continue
   if name.lower().startswith('.env') and name.lower()!='.env.example':continue
   if name.lower() in {'local-models.json','model-assets.json','model-approval.json','evaluation-reference.json','evaluation-results.json','python-artifacts.control.json','python-artifacts.inference.json'} or name.lower().endswith(('-wal','-shm','.log')):continue
   if len(relative.parts)==1:
    if name in ROOT_FILES:yield p
   elif relative.parts[0] in ALLOWED:yield p
   elif relative.parts[0]=='config' and name.endswith('.example.json'):yield p
 # Only the sanitized check summary is included, never runtime artifacts or logs.
 report=ROOT/'artifacts/code-check/summary.json'
 evidence=json.loads(read_regular_bytes(ROOT,'artifacts/code-check/summary.json').decode('utf-8'))
 if evidence['passed'] is not True or evidence['service_start_allowed'] is not False:raise AssertionError('code evidence unavailable')
 yield report

def _output_directory():
 if not OUT.is_absolute()or str(OUT).startswith(('\\\\','//'))or '..'in OUT.parts:raise SourceInputError('source_input_unsafe')
 current=Path(OUT.anchor)
 for part in ('',*OUT.parts[1:]):
  if part:current=current/part
  try:info=current.lstat()
  except FileNotFoundError:
   # The parent was checked before creating this one missing component.
   current.mkdir();info=current.lstat()
  if not stat.S_ISDIR(info.st_mode)or stat.S_ISLNK(info.st_mode)or(getattr(info,'st_file_attributes',0)&0x400):raise SourceInputError('source_input_unsafe')

def _publish(name,payload):
 if type(name)is not str or '/'in name or '\\'in name or ':'in name or name in {'','.','..'}:raise SourceInputError('source_input_unsafe')
 _output_directory()
 target=OUT/name
 if target.exists()or target.is_symlink():
  info=target.lstat()
  if not stat.S_ISREG(info.st_mode)or stat.S_ISLNK(info.st_mode)or(getattr(info,'st_file_attributes',0)&0x400):raise SourceInputError('source_input_unsafe')
 fd,temp=tempfile.mkstemp(prefix='.canto-code-',suffix='.tmp',dir=OUT)
 try:
  with os.fdopen(fd,'wb')as stream:stream.write(payload);stream.flush();os.fsync(stream.fileno())
  os.replace(temp,target)
 finally:
  try:os.unlink(temp)
  except FileNotFoundError:pass

def main():
 from tooling.supply_chain.verify import verify_archive_bytes
 source=sorted(sources());assert source
 files={p.relative_to(ROOT).as_posix():read_regular_bytes(ROOT,p.relative_to(ROOT).as_posix())for p in source}
 inventory=read_regular_bytes(ROOT,'artifacts/dependency-inventory.json')
 assert inventory==canonical_bytes(build_inventory(ROOT)),'dependency inventory is stale'
 files['artifacts/dependency-inventory.json']=inventory
 assert json.loads(files['package.json'])['version']==BASELINE_VERSION
 source_blob=build_source_archive(files,BASELINE_VERSION)
 verified=verify_archive_bytes(source_blob)
 blobs={'canto-product-'+BASELINE_VERSION+'-code-baseline.zip':source_blob}
 for app in ['web','chrome-extension']:
  dist=ROOT/'apps'/app/'dist';assert(dist/'shared/protocol.mjs').is_file()
  contents={}
  for p in sorted(dist.rglob('*')):
   assert not p.is_symlink()and(not hasattr(p,'is_junction')or not p.is_junction())
   assert p.resolve().is_relative_to(dist.resolve())
   if p.is_file():contents[app+'/'+p.relative_to(dist).as_posix()]=read_regular_bytes(ROOT,p.relative_to(ROOT).as_posix())
  contents[app+'/CODE_BUILD_ONLY.txt']=b'Static code artifact. Not a verified microphone, model runtime, signed release or store-accepted product.\n'
  blobs['canto-'+app+'-'+BASELINE_VERSION+'-static-code.zip']=zip_bytes(contents)
 archives=[]
 for filename,blob in blobs.items():
  with zipfile.ZipFile(io.BytesIO(blob))as z:
   names=z.namelist();assert len(names)==len(set(names));assert z.testzip()is None
   for name in names:
    parts=name.lower().split('/')
    assert not any(part in {'.runtime','.data','.venv','.git','node_modules','__pycache__','evaluation-data','evaluation-inputs','corpora','.wheelhouse'}for part in parts)
    assert not name.lower().endswith(('local-models.json','model-assets.json','model-approval.json','evaluation-reference.json','evaluation-results.json','python-artifacts.control.json','python-artifacts.inference.json','.key','.pem','.p12','.pfx','.jks','.keystore','.kdbx','.sqlite3','.sqlite','.db','-wal','-shm','.gguf','.onnx'))
    assert not any(part.startswith('.env')and part!='.env.example'for part in parts)
  archives.append({'path':'artifacts/packages/'+filename,'bytes':len(blob),'sha256':hashlib.sha256(blob).hexdigest(),'entries':len(names)})
 result={'version':BASELINE_VERSION,'source_files':len(files),'phase':'code-build-only','archives':archives,
         'provenance_verification':verified,'deterministic_zip_metadata':True,
         'excludes':'runtime data, auth accounts, real config, keys, models, corpora, caches, virtualenv, original prototype and live service artifacts'}
 # Validate all payloads before replacing any deliverable. Files publish atomically, not as a multi-file transaction.
 for filename,blob in blobs.items():_publish(filename,blob)
 _publish('manifest.json',canonical_bytes(result))
 print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
