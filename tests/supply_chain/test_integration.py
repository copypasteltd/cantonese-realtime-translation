"""Synthetic source-inventory/archive integration, not installed or signed evidence."""
import ast
from contextlib import redirect_stdout,redirect_stderr
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
if str(HERE)not in sys.path:sys.path.insert(0,str(HERE))
from fixtures import documents,source_files,archive
from tooling import dependency_inventory as inventory
from tooling import verify_source_archive as verify_cli
from tooling.supply_chain.archive import build_source_archive,PackageBuildError
from tooling.supply_chain.verify import verify_archive_bytes,ArchiveVerificationError
from tooling.supply_chain.source_files import SourceInputError
ROOT=HERE.parents[1]


class SupplyChainIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);(self.root/'artifacts').mkdir()
        for name,text in documents().items():
            path=self.root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text,encoding='utf-8',newline='\n')

    def call(self,function,args):
        out=io.StringIO();err=io.StringIO()
        with redirect_stdout(out),redirect_stderr(err):code=function(args)
        return code,out.getvalue(),err.getvalue()

    def test_source_archive_builds_and_verifies_all_fixed_declaration_hashes(self):
        blob=archive();result=verify_archive_bytes(blob,hashlib.sha256(blob).hexdigest())
        self.assertTrue(result['verified']);self.assertEqual(result['source_files'],len(source_files()))
        self.assertFalse(result['authenticity_verified']);self.assertFalse(result['license_verified'])
        self.assertFalse(result['native_build_verified']);self.assertEqual(result['product_acceptance'],'not_evaluated')

    def test_reordered_inputs_produce_identical_source_zip_bytes(self):
        files=source_files()
        self.assertEqual(build_source_archive(files,'0.0.1'),build_source_archive(dict(reversed(list(files.items()))),'0.0.1'))
        changed={**files,'README.md':b'changed source'}
        self.assertNotEqual(build_source_archive(files,'0.0.1'),build_source_archive(changed,'0.0.1'))

    def test_inventory_roundtrip_check_is_fixed_and_stale_source_fails(self):
        with patch.object(inventory,'ROOT',self.root):
            code,out,err=self.call(inventory.main,[]);self.assertEqual(code,0,err)
            self.assertEqual(json.loads(out)['source_files'],18)
            old=(self.root/inventory.OUTPUT).read_bytes()
            code,out,err=self.call(inventory.main,['--check']);self.assertEqual(code,0,err)
            (self.root/'requirements.txt').write_text('fastapi>=0.2,<1\n',encoding='utf-8')
            code,out,err=self.call(inventory.main,['--check']);self.assertEqual(code,2);self.assertEqual(out,'')
            self.assertEqual(json.loads(err)['error'],'source_input_changed')
            self.assertEqual((self.root/inventory.OUTPUT).read_bytes(),old)

    def test_actual_declarations_are_exactly_aligned_without_mutating_inputs(self):
        from tooling.supply_chain.declarations import MANIFEST_PATHS
        before={p:(ROOT/p).read_bytes()for p in MANIFEST_PATHS}
        result=inventory.build_inventory(ROOT)
        self.assertEqual(len(result['files']),18)
        self.assertEqual(result['conflicts'],[])
        by_source={(row['source_path'],row['name']):row for row in result['components']}
        self.assertEqual(by_source[('services/api/requirements.txt','websockets')]['requirement'],'==17.4')
        for name in ('sherpa-onnx','sherpa-onnx-core'):
            self.assertEqual(by_source[('services/inference-worker/requirements.txt',name)]['requirement'],'==2.0.3')
        self.assertTrue(all(value is False for value in result['verification'].values()))
        for path,payload in before.items():self.assertEqual((ROOT/path).read_bytes(),payload)

    def test_archive_cli_no_extract_and_expected_digest_is_used(self):
        path=self.root/'fixture.zip';blob=archive();path.write_bytes(blob)
        code,out,err=self.call(verify_cli.main,['--archive',str(path),'--sha256',hashlib.sha256(blob).hexdigest()])
        self.assertEqual(code,0,err);self.assertTrue(json.loads(out)['verified'])
        self.assertFalse((self.root/'product').exists())
        code,out,err=self.call(verify_cli.main,['--archive',str(path),'--sha256','0'*64])
        self.assertEqual(code,2);self.assertEqual(out,'');self.assertEqual(json.loads(err)['error'],'package_digest')
        self.assertEqual(path.read_bytes(),blob)

    def test_missing_arguments_and_bad_options_are_path_free(self):
        for function,args in ((inventory.main,['--private','secret-value']), (verify_cli.main,[]),
                              (verify_cli.main,['--arch','private-path'])):
            code,out,err=self.call(function,args);self.assertEqual(code,2);self.assertEqual(out,'')
            self.assertNotIn('secret-value',err);self.assertNotIn('private-path',err);self.assertNotIn('Traceback',err)

    def test_archive_input_relative_path_and_model_extension_are_rejected(self):
        for path in ('relative.zip',str(self.root/'model.onnx'),str(self.root/'..'/'bad.zip')):
            code,out,err=self.call(verify_cli.main,['--archive',path])
            self.assertEqual(code,2);self.assertEqual(out,'');self.assertEqual(json.loads(err)['error'],'source_input_unsafe')

    def test_partial_fixed_catalog_and_unsafe_output_links_do_not_publish(self):
        (self.root/'requirements.lock').unlink()
        with self.assertRaises(SourceInputError):inventory.build_inventory(self.root)
        output=self.root/inventory.OUTPUT;target=self.root/'outside.json';target.write_text('{}',encoding='utf-8')
        try:output.symlink_to(target)
        except(OSError,NotImplementedError):self.skipTest('Temporary symlinks unavailable')
        with self.assertRaises(SourceInputError):inventory.write_inventory(self.root,{})
        self.assertEqual(target.read_text(encoding='utf-8'),'{}')

    def test_evidence_upgrades_and_version_mismatch_are_rejected(self):
        files=source_files()
        for flag in ('service_start_allowed','model_load_allowed','browser_start_allowed','native_compilation_verified'):
            value=json.loads(files['artifacts/code-check/summary.json']);value[flag]=True
            changed={**files,'artifacts/code-check/summary.json':inventory.canonical_bytes(value)}
            with self.assertRaises(ArchiveVerificationError):verify_archive_bytes(build_source_archive(changed,'0.0.1'))
        with self.assertRaises(ArchiveVerificationError):verify_archive_bytes(build_source_archive(files,'0.0.2'))

    def test_stale_inventory_cannot_be_hidden_by_recomputed_archive_manifest(self):
        files=source_files();files['requirements.txt']=b'fastapi>=0.4,<1\n'
        with self.assertRaises(ArchiveVerificationError)as failure:verify_archive_bytes(build_source_archive(files,'0.0.1'))
        self.assertEqual(failure.exception.code,'package_evidence')

    def test_imports_never_resolve_or_restore_installed_dependencies(self):
        forbidden={'requests','httpx','pip','subprocess','socket','fastapi','torch','sherpa_onnx','importlib.metadata'}
        for module in ('archive','declarations','source_files','verify'):
            tree=ast.parse((ROOT/'tooling/supply_chain'/ (module+'.py')).read_text(encoding='utf-8'))
            names={a.name for node in ast.walk(tree)if isinstance(node,ast.Import)for a in node.names}
            names|={node.module for node in ast.walk(tree)if isinstance(node,ast.ImportFrom)}
            self.assertFalse(names&forbidden,module)


if __name__=='__main__':unittest.main()
