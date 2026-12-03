"""Plan by default; explicitly authorized offline exact/hash installation only.

This module never installs at import. Current CODE BUILD ONLY checks run with
injected runners; real execution requires --execute AND CANTO_INSTALL_AUTHORIZED.
It never starts a product service, downloads packages or resolves dependencies.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import tempfile

# Even an ordinary invocation without -B must not create project bytecode before consent.
sys.dont_write_bytecode = True

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT)not in sys.path:sys.path.insert(0,str(ROOT))
from tooling.supply_chain.install_plan import InstallPlanError,LOCKS,plan,validate_manifest,hashed_requirements
from tooling.supply_chain.source_files import read_regular_bytes,_chain,_metadata,_same_handle,_linked


class BootstrapError(ValueError):
    def __init__(self,code='bootstrap_invalid'):
        allowed={'bootstrap_invalid','bootstrap_not_authorized','bootstrap_target_mismatch','bootstrap_manifest_digest','bootstrap_declaration_conflict','bootstrap_artifact_invalid','bootstrap_artifact_changed','bootstrap_path_unsafe','bootstrap_execution_failed'}
        self.code=code if type(code)is str and code in allowed else'bootstrap_invalid'
        super().__init__(self.code)


def _json(raw):
    def unique(pairs):
        value={}
        for key,item in pairs:
            if key in value:raise BootstrapError()
            value[key]=item
        return value
    try:
        from tooling.offline_evaluation.input_files import _depth
        text=raw.decode('utf-8','strict');_depth(text)
        return json.loads(text,object_pairs_hook=unique,parse_constant=lambda _:(_ for _ in()).throw(ValueError()))
    except (ValueError,TypeError,UnicodeError,RecursionError):raise BootstrapError()from None


def lock_documents(root):
    return {name:read_regular_bytes(root,name,max_bytes=128*1024).decode('utf-8','strict')for name in LOCKS}


def _safe_directory(path,*,create=False):
    path=Path(path)
    if not path.is_absolute()or str(path).startswith(('\\\\','//'))or '..'in path.parts:raise BootstrapError('bootstrap_path_unsafe')
    current=Path(path.anchor)
    for part in ('',*path.parts[1:]):
        if part:current=current/part
        try:info=current.lstat()
        except FileNotFoundError:
            if not create:raise BootstrapError('bootstrap_path_unsafe')from None
            current.mkdir();info=current.lstat()
        if not stat.S_ISDIR(info.st_mode)or _linked(info):raise BootstrapError('bootstrap_path_unsafe')


def verified_wheel(root,profile,row,*,destination=None):
    """Stable regular-file hash check; optionally copy the identical stream privately."""
    source=Path(root)/'.wheelhouse'/profile/row['filename']
    before=_chain(source)
    if before[-1].st_size!=row['bytes']:raise BootstrapError('bootstrap_artifact_invalid')
    fd=os.open(source,os.O_RDONLY|getattr(os,'O_BINARY',0)|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0))
    output=None
    try:
        opened=os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode)or _linked(opened)or not _same_handle(before[-1],opened):raise BootstrapError('bootstrap_artifact_changed')
        if destination is not None:
            _safe_directory(Path(destination).parent)
            output=open(destination,'xb')
        count=0;digest=hashlib.sha256()
        with os.fdopen(fd,'rb',closefd=False)as stream:
            while True:
                block=stream.read(1024*1024)
                if not block:break
                count+=len(block)
                if count>row['bytes']:raise BootstrapError('bootstrap_artifact_changed')
                digest.update(block)
                if output:output.write(block)
        after_fd=os.fstat(fd)
        after=_chain(source)
        if (_metadata(opened)!=_metadata(after_fd)or _metadata(before[-1])!=_metadata(after[-1])
                or not _same_handle(after[-1],after_fd)or len(after)!=len(before)
                or any((a.st_dev,a.st_ino,a.st_mode,getattr(a,'st_file_attributes',0))!=(b.st_dev,b.st_ino,b.st_mode,getattr(b,'st_file_attributes',0))for a,b in zip(before,after))):
            raise BootstrapError('bootstrap_artifact_changed')
        if count!=row['bytes']or digest.hexdigest()!=row['sha256']:raise BootstrapError('bootstrap_artifact_invalid')
        if output:output.flush();os.fsync(output.fileno())
    finally:
        if output:output.close()
        os.close(fd)


def execute_offline(root,profile,manifest_sha256,*,environment=None,runner=None,target=None):
    """No mkdir, write, child or wheel read until explicit authorization is checked."""
    environment=os.environ if environment is None else environment
    if environment.get('CANTO_INSTALL_AUTHORIZED')!='1':raise BootstrapError('bootstrap_not_authorized')
    if type(profile)is not str or profile not in {'control','inference'}:raise BootstrapError()
    actual=target or (sys.platform,platform.machine().lower(),sys.version_info[:2])
    if actual[0]!='win32'or actual[1]not in {'amd64','x86_64'}or tuple(actual[2])!=(3,12):raise BootstrapError('bootstrap_target_mismatch')
    if type(manifest_sha256)is not str or len(manifest_sha256)!=64 or any(c not in'0123456789abcdef'for c in manifest_sha256):raise BootstrapError('bootstrap_manifest_digest')
    root=Path(root);_safe_directory(root)
    documents=lock_documents(root)
    from tooling.dependency_inventory import build_inventory
    inventory=build_inventory(root)
    if inventory['conflicts']or any(row.get('code')in {'missing_pin','ambiguous_lock_pin'}for row in inventory['diagnostics']):raise BootstrapError('bootstrap_declaration_conflict')
    raw=read_regular_bytes(root,'config/python-artifacts.'+profile+'.json',max_bytes=1024*1024)
    if hashlib.sha256(raw).hexdigest()!=manifest_sha256:raise BootstrapError('bootstrap_manifest_digest')
    wheels=validate_manifest(_json(raw),documents,profile)
    _safe_directory(root/'.wheelhouse'/profile)
    # Verify every approved original artifact before creating any environment/output.
    for row in wheels:verified_wheel(root,profile,row)
    base=root/'.runtime'/'locked-environments';_safe_directory(base,create=True)
    working=Path(tempfile.mkdtemp(prefix=profile+'-',dir=base))
    succeeded=False
    try:
        staged=working/'wheels';staged.mkdir()
        for row in wheels:verified_wheel(root,profile,row,destination=staged/row['filename'])
        # Direct local wheel references leave no package-index/name-discovery candidates.
        requirements=working/'requirements.hashed.txt'
        hash_lines=hashed_requirements(wheels).splitlines()
        hashes={line.split('==',1)[0]:line.rsplit(' --hash=sha256:',1)[1]for line in hash_lines}
        requirements.write_text('\n'.join(row['name']+' @ '+(staged/row['filename']).as_uri()+' --hash=sha256:'+hashes[row['name']]for row in wheels)+'\n',encoding='utf-8',newline='\n')
        venv=working/'venv';python=venv/'Scripts/python.exe'
        run=subprocess.run if runner is None else runner
        # Suppress ambient pip config/proxy/index/injectable site packages. No resolver or source build.
        child={key:value for key,value in environment.items()if key.upper()in {'SYSTEMROOT','WINDIR','TEMP','TMP','PATH'}}
        child.update({'PIP_CONFIG_FILE':os.devnull,'PIP_NO_INDEX':'1','PIP_DISABLE_PIP_VERSION_CHECK':'1',
                      'PYTHONNOUSERSITE':'1','PYTHONDONTWRITEBYTECODE':'1'})
        commands=[[sys.executable,'-I','-m','venv',str(venv)],
                  [str(python),'-I','-m','pip','--isolated','install','--no-index','--no-deps','--require-hashes',
                   '--only-binary=:all:','--no-cache-dir','--disable-pip-version-check','-r',str(requirements)],
                  [str(python),'-I','-m','pip','--isolated','check']]
        def evidence_current():
            if lock_documents(root)!=documents or build_inventory(root)!=inventory:
                raise BootstrapError('bootstrap_artifact_changed')
            if read_regular_bytes(root,'config/python-artifacts.'+profile+'.json',max_bytes=1024*1024)!=raw:
                raise BootstrapError('bootstrap_artifact_changed')
        for command in commands:
            evidence_current()
            result=run(command,cwd=root,env=child,capture_output=True,timeout=300,check=False)
            if getattr(result,'returncode',None)!=0:raise BootstrapError('bootstrap_execution_failed')
        # Recheck approved evidence and staged artifact bytes; no uncertain success on drift.
        evidence_current()
        for row in wheels:
            # The private stage is immutable-by-convention, verified again before declaring completion.
            content=staged/row['filename']
            if content.is_symlink()or content.stat().st_size!=row['bytes']:raise BootstrapError('bootstrap_artifact_changed')
            with content.open('rb')as stream:
                digest=hashlib.file_digest(stream,'sha256').hexdigest()
            if digest!=row['sha256']:raise BootstrapError('bootstrap_artifact_changed')
        succeeded=True
        # Installing packages is not importing the app, loading a model or authenticating wheel origin.
        return {'phase':'offline-install-complete','profile':profile,'environment_relative_path':working.relative_to(root).as_posix(),
                'packages':len(wheels),'network_fallback_enabled':False,'resolver_enabled':False,'pip_check':True,
                'dependency_source':'verified-local-wheel-files','package_code_side_effects_verified':False,
                'native_or_product_runtime_verified':False,'license_verified':False,'product_acceptance':'not_evaluated'}
    except (OSError,subprocess.SubprocessError):raise BootstrapError('bootstrap_execution_failed')from None
    finally:
        if not succeeded:
            # Remove only this mkdtemp-owned tree; never existing environments or source input wheels.
            if working.parent==base and working.name.startswith(profile+'-')and not working.is_symlink():shutil.rmtree(working,ignore_errors=True)


class _Arguments(argparse.ArgumentParser):
    def error(self,message):raise BootstrapError()


def main(argv=None):
    try:
        parser=_Arguments(description='Default read-only exact-version plan. --execute requires separate explicit offline installation consent.',allow_abbrev=False)
        parser.add_argument('--profile',choices=('control','inference'),default='control')
        parser.add_argument('--execute',action='store_true')
        parser.add_argument('--manifest-sha256')
        args=parser.parse_args(argv)
        if args.execute:result=execute_offline(ROOT,args.profile,args.manifest_sha256)
        else:result=plan(lock_documents(ROOT),args.profile)
        print(json.dumps(result,ensure_ascii=False,sort_keys=True,indent=2));return 0
    except Exception as failure:
        allowed={'bootstrap_invalid','bootstrap_not_authorized','bootstrap_target_mismatch','bootstrap_manifest_digest','bootstrap_declaration_conflict','bootstrap_artifact_invalid','bootstrap_artifact_changed','bootstrap_path_unsafe','bootstrap_execution_failed',
                 'install_plan_invalid','install_lock_invalid','install_lock_conflict','install_manifest_invalid','install_manifest_pending','install_manifest_stale','install_artifacts_incomplete','install_target_mismatch','install_budget',
                 'source_input_invalid','source_input_unsafe','source_input_changed','source_input_budget'}
        code=getattr(failure,'code',None)
        if type(code)is not str or code not in allowed:code='bootstrap_invalid'
        print(json.dumps({'error':code,'product_acceptance':'not_evaluated'}),file=sys.stderr);return 2


if __name__=='__main__':raise SystemExit(main())
