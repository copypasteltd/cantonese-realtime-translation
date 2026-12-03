"""Exact offline plan fixtures; runners are fakes, never pip/venv/native code."""
from contextlib import redirect_stdout,redirect_stderr
from copy import deepcopy
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from tooling.supply_chain.install_plan import InstallPlanError,exact_packages,plan,validate_manifest,hashed_requirements
from tooling import bootstrap_environment as bootstrap
HERE=Path(__file__).resolve().parent
if str(HERE)not in sys.path:sys.path.insert(0,str(HERE))
from fixtures import documents as inventory_documents


def locks():return {'requirements.lock':'alpha==1.2.3\n','requirements-inference.lock':'-r requirements.lock\nbeta_pkg==2.0\n'}
def manifest(profile='control'):
    docs=locks();names=exact_packages(docs,profile)
    return {'schema_version':1,'approval':'operator-reviewed','target':{'os':'windows','arch':'amd64','python':'cp312'},
            'lock_sha256':{p:hashlib.sha256(t.encode()).hexdigest()for p,t in docs.items()},
            'wheels':[{'name':n,'version':v,'filename':n.replace('-','_')+'-'+v+'-py3-none-any.whl',
                       'bytes':len(('fixture-'+n).encode()),'sha256':hashlib.sha256(('fixture-'+n).encode()).hexdigest()}for n,v in names.items()]}


class InstallPlanTests(unittest.TestCase):
    def test_exact_profile_and_base_include_are_deterministic(self):
        data=locks();copy=deepcopy(data)
        self.assertEqual(exact_packages(data,'control'),{'alpha':'1.2.3'})
        self.assertEqual(exact_packages(data,'inference'),{'alpha':'1.2.3','beta-pkg':'2.0'})
        self.assertEqual(plan(data),plan(dict(reversed(list(data.items())))))
        self.assertEqual(data,copy);self.assertFalse(plan(data)['install_ready'])
        self.assertFalse(plan(data)['network_fallback']);self.assertFalse(plan(data)['artifact_bytes_verified'])

    def test_ranges_urls_markers_options_duplicates_and_unsafe_includes_reject(self):
        for line in ('alpha>=1','alpha @ https://secret.test/a.whl','-e .','--index-url https://secret.test','alpha==1; os_name=="nt"','alpha==1\nAlpha==2','alpha[extra]==1','alpha==1.2rc1','alpha==1\n-r private.lock'):
            data=locks();data['requirements.lock']=line
            with self.subTest(line=line),self.assertRaises(InstallPlanError)as error:exact_packages(data,'control')
            self.assertNotIn('secret.test',str(error.exception))
        data=locks();data['requirements-inference.lock']='-r ../private.lock\nbeta==2'
        with self.assertRaises(InstallPlanError):exact_packages(data,'inference')

    def test_conflicting_cross_lock_and_nonexact_input_shape_reject(self):
        data=locks();data['requirements-inference.lock']+='alpha==8\n'
        with self.assertRaises(InstallPlanError):exact_packages(data,'inference')
        for data in ({},[],{**locks(),'extra':'x'}):
            with self.assertRaises(InstallPlanError):exact_packages(data,'control')

    def test_pending_stale_or_mismatched_target_is_not_approved(self):
        for key,value in [('approval','pending'),('schema_version',True),('target',{'os':'linux','arch':'amd64','python':'cp312'})]:
            doc=manifest();doc[key]=value
            with self.assertRaises(InstallPlanError):validate_manifest(doc,locks(),'control')
        doc=manifest();doc['lock_sha256']['requirements.lock']='a'*64
        with self.assertRaises(InstallPlanError)as error:validate_manifest(doc,locks(),'control')
        self.assertEqual(error.exception.code,'install_manifest_stale')

    def test_exact_wheel_set_prevents_missing_extra_duplicate_and_wrong_version(self):
        doc=manifest('inference')
        for change in ('missing','duplicate','version','extra'):
            value=deepcopy(doc)
            if change=='missing':value['wheels'].pop()
            if change=='duplicate':value['wheels'].append(deepcopy(value['wheels'][0]))
            if change=='version':value['wheels'][0]['version']='9.0'
            if change=='extra':value['wheels'].append({'name':'extra','version':'1','filename':'extra-1-py3-none-any.whl','bytes':1,'sha256':'a'*64})
            with self.subTest(change=change),self.assertRaises(InstallPlanError):validate_manifest(value,locks(),'inference')

    def test_wheel_paths_tags_numeric_sizes_and_hashes_are_strict(self):
        for key,bad in [('filename','../alpha-1.2.3-py3-none-any.whl'),('filename','alpha-1.2.3-cp311-cp311-win_amd64.whl'),
                        ('filename','alpha-1.2.3-cp312-cp312-manylinux_x86_64.whl'),('bytes',True),('bytes',0),('bytes',512*1024*1024+1),('sha256','0'*64),('sha256','A'*64)]:
            doc=manifest();doc['wheels'][0][key]=bad
            with self.subTest(key=key,bad=bad),self.assertRaises(InstallPlanError):validate_manifest(doc,locks(),'control')

    def test_validated_hash_requirements_have_no_relative_include_or_resolver_text(self):
        doc=manifest('inference');before=deepcopy(doc)
        rows=validate_manifest(doc,locks(),'inference');text=hashed_requirements(rows)
        self.assertEqual(len(text.splitlines()),2)
        self.assertIn('alpha==1.2.3 --hash=sha256:',text)
        self.assertIn('beta-pkg==2.0 --hash=sha256:',text)
        self.assertNotIn('-r ',text);self.assertEqual(doc,before)
        for row in rows:
            changed=[{**row,'sha256':'private-secret'}]
            with self.assertRaises(InstallPlanError)as error:hashed_requirements(changed)
            self.assertNotIn('private-secret',str(error.exception))


class OfflineBootstrapTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        for name,text in inventory_documents().items():
            path=self.root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text,encoding='utf-8',newline='\n')
        for name,text in locks().items():(self.root/name).write_text(text,encoding='utf-8',newline='\n')
        # Every declared direct dependency is now in the tiny synthetic exact lock.
        for name in ('requirements.txt','services/api/requirements.txt','services/inference-worker/requirements.txt'):
            (self.root/name).write_text('alpha==1.2.3\n',encoding='utf-8')
        self.doc=manifest();self.raw=(json.dumps(self.doc,sort_keys=True)+'\n').encode()
        path=self.root/'config/python-artifacts.control.json';path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(self.raw)
        self.pin=hashlib.sha256(self.raw).hexdigest()
        self.wheels=self.root/'.wheelhouse/control';self.wheels.mkdir(parents=True)
        for row in self.doc['wheels']:(self.wheels/row['filename']).write_bytes(('fixture-'+row['name']).encode())
        self.commands=[]

    def runner(self,command,**kwargs):
        from types import SimpleNamespace
        self.commands.append((command,kwargs))
        return SimpleNamespace(returncode=0)

    def execute(self,**kwargs):
        return bootstrap.execute_offline(self.root,'control',self.pin,environment={'CANTO_INSTALL_AUTHORIZED':'1','PYTHONPATH':'private-injection','PIP_INDEX_URL':'https://private'},runner=self.runner,target=('win32','amd64',(3,12)),**kwargs)

    def call(self,args):
        stdout=io.StringIO();stderr=io.StringIO()
        with patch.object(bootstrap,'ROOT',self.root),redirect_stdout(stdout),redirect_stderr(stderr):code=bootstrap.main(args)
        return code,stdout.getvalue(),stderr.getvalue()

    def test_default_plan_never_installs_creates_runtime_or_imports_packages(self):
        with patch.object(bootstrap.subprocess,'run',side_effect=AssertionError('No child')):
            code,out,error=self.call([])
        self.assertEqual(code,0,error);value=json.loads(out)
        self.assertEqual(value['phase'],'offline-install-plan');self.assertFalse(value['install_ready'])
        self.assertFalse((self.root/'.runtime').exists());self.assertEqual(value['packages'],[{'name':'alpha','version':'1.2.3'}])

    def test_execution_without_authorization_has_zero_reads_writes_or_children(self):
        with patch.object(bootstrap,'lock_documents',side_effect=AssertionError('No reads')):
            with self.assertRaises(bootstrap.BootstrapError)as error:bootstrap.execute_offline(self.root,'control',self.pin,environment={},runner=self.runner)
        self.assertEqual(error.exception.code,'bootstrap_not_authorized');self.assertEqual(self.commands,[])
        self.assertFalse((self.root/'.runtime').exists())

    def test_digest_target_missing_or_changed_wheel_fail_before_mkdir(self):
        with self.assertRaises(bootstrap.BootstrapError):bootstrap.execute_offline(self.root,'control','0'*64,environment={'CANTO_INSTALL_AUTHORIZED':'1'},target=('win32','amd64',(3,12)),runner=self.runner)
        file=self.wheels/self.doc['wheels'][0]['filename'];file.write_bytes(b'changed')
        with self.assertRaises(bootstrap.BootstrapError):self.execute()
        self.assertEqual(self.commands,[]);self.assertFalse((self.root/'.runtime').exists())

    def test_fake_execute_uses_only_exact_hash_offline_no_deps_and_isolated_config(self):
        result=self.execute()
        self.assertEqual(result['phase'],'offline-install-complete');self.assertFalse(result['native_or_product_runtime_verified'])
        self.assertEqual(len(self.commands),3)
        pip=self.commands[1][0]
        for arg in ('-I','--isolated','--no-index','--no-deps','--require-hashes','--only-binary=:all:','--no-cache-dir'):self.assertIn(arg,pip)
        self.assertNotIn('--find-links',pip)
        self.assertNotIn('PYTHONPATH',self.commands[1][1]['env']);self.assertNotIn('PIP_INDEX_URL',self.commands[1][1]['env'])
        folder=self.root/result['environment_relative_path']
        self.assertTrue(folder.is_dir());self.assertIn('--hash=sha256:',(folder/'requirements.hashed.txt').read_text(encoding='utf-8'))
        self.assertEqual((folder/'wheels'/self.doc['wheels'][0]['filename']).read_bytes(),b'fixture-alpha')

    def test_failure_cleans_only_its_new_tree_and_preserves_existing_environment(self):
        from types import SimpleNamespace
        base=self.root/'.runtime/locked-environments';existing=base/'existing';existing.mkdir(parents=True);(existing/'keep').write_bytes(b'keep')
        def failed(*args,**kwargs):return SimpleNamespace(returncode=1)
        with self.assertRaises(bootstrap.BootstrapError):
            bootstrap.execute_offline(self.root,'control',self.pin,environment={'CANTO_INSTALL_AUTHORIZED':'1'},runner=failed,target=('win32','amd64',(3,12)))
        self.assertEqual((existing/'keep').read_bytes(),b'keep');self.assertEqual([p.name for p in base.iterdir()],['existing'])

    def test_lock_drift_during_fake_child_is_rejected_and_new_environment_removed(self):
        from types import SimpleNamespace
        def drift(command,**kwargs):
            (self.root/'requirements.lock').write_text('alpha==1.2.4\n',encoding='utf-8')
            return SimpleNamespace(returncode=0)
        with self.assertRaises(bootstrap.BootstrapError)as error:
            bootstrap.execute_offline(self.root,'control',self.pin,environment={'CANTO_INSTALL_AUTHORIZED':'1'},runner=drift,target=('win32','amd64',(3,12)))
        self.assertEqual(error.exception.code,'bootstrap_artifact_changed')
        self.assertEqual(list((self.root/'.runtime/locked-environments').iterdir()),[])

    def test_declaration_drift_without_lock_change_prevents_success_and_preserves_old_environment(self):
        from types import SimpleNamespace
        old=self.root/'.runtime/locked-environments/previous';old.mkdir(parents=True);(old/'keep').write_bytes(b'keep')
        def changed_declaration(command,**kwargs):
            (self.root/'services/api/requirements.txt').write_text('alpha==9.0\n',encoding='utf-8')
            return SimpleNamespace(returncode=0)
        with self.assertRaises(bootstrap.BootstrapError)as error:
            bootstrap.execute_offline(self.root,'control',self.pin,environment={'CANTO_INSTALL_AUTHORIZED':'1'},runner=changed_declaration,target=('win32','amd64',(3,12)))
        self.assertEqual(error.exception.code,'bootstrap_artifact_changed')
        self.assertEqual((old/'keep').read_bytes(),b'keep')
        self.assertEqual([p.name for p in old.parent.iterdir()],['previous'])

    def test_plain_python_cold_cache_plan_and_unauthorized_execute_create_no_project_cache(self):
        import subprocess
        import shutil
        original=Path(__file__).resolve().parents[2]
        cold=self.root/'cold-entry';cold.mkdir()
        for relative in ('tooling/bootstrap_environment.py','tooling/supply_chain/install_plan.py','tooling/supply_chain/source_files.py'):
            dest=cold/relative;dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(original/relative,dest)
        for name,text in locks().items():(cold/name).write_text(text,encoding='utf-8')
        environment={k:v for k,v in os.environ.items()if k not in {'PYTHONDONTWRITEBYTECODE','CANTO_INSTALL_AUTHORIZED','PYTHONPATH'}}
        for args,expected in (([],0),(['--execute'],2)):
            result=subprocess.run([sys.executable,'-I',str(cold/'tooling/bootstrap_environment.py'),*args],cwd=cold,env=environment,capture_output=True,text=True,timeout=15)
            self.assertEqual(result.returncode,expected,result.stderr)
            self.assertEqual(list(cold.rglob('__pycache__')),[])
            self.assertFalse((cold/'.runtime').exists())
            if expected==2:self.assertEqual(json.loads(result.stderr)['error'],'bootstrap_not_authorized')

    def test_missing_or_abbreviated_arguments_use_fixed_nonsecret_errors(self):
        for args in (['--secret','private-token'],['--prof','control'],['--profile','private-input']):
            code,out,error=self.call(args);self.assertEqual(code,2);self.assertEqual(out,'')
            self.assertEqual(json.loads(error)['error'],'bootstrap_invalid');self.assertNotIn('private',error)

    def test_linked_wheel_is_rejected_before_any_child_or_runtime_write(self):
        file=self.wheels/self.doc['wheels'][0]['filename'];file.unlink()
        target=self.root/'outside.whl';target.write_bytes(b'fixture-alpha')
        try:file.symlink_to(target)
        except(OSError,NotImplementedError):self.skipTest('Temporary symlink unavailable')
        with self.assertRaises(ValueError):self.execute()
        self.assertFalse((self.root/'.runtime').exists());self.assertEqual(self.commands,[])


if __name__=='__main__':unittest.main()
