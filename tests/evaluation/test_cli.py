"""Read-only offline CLI on tiny synthetic files; no model/audio/service execution."""
import ast
from contextlib import redirect_stdout,redirect_stderr
import copy
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
if str(HERE)not in sys.path:sys.path.insert(0,str(HERE))
from fixtures import reference,results
from tooling import evaluate_offline as cli
from tooling.offline_evaluation.input_files import EvaluationInputError
from tooling.offline_evaluation.report import evaluate
ROOT=HERE.parents[1]


class OfflineCLITests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.ref=self.root/'fixture-reference.json';self.run=self.root/'fixture-results.json'
        self.ref.write_text(json.dumps(reference(),ensure_ascii=False),encoding='utf-8')
        self.run.write_text(json.dumps(results(),ensure_ascii=False),encoding='utf-8')
        self.args=['--reference',str(self.ref),'--results',str(self.run)]

    def call(self,args=None):
        out=io.StringIO();err=io.StringIO()
        with redirect_stdout(out),redirect_stderr(err):
            code=cli.main(self.args if args is None else args)
        return code,out.getvalue(),err.getvalue()

    def test_full_cli_is_deterministic_read_only_and_commits_raw_file_digests(self):
        import hashlib
        before={path:path.read_bytes()for path in (self.ref,self.run)}
        first=self.call();second=self.call()
        self.assertEqual(first,second);code,out,err=first
        self.assertEqual(code,0,err);self.assertEqual(err,'')
        report=json.loads(out)
        expected=evaluate(reference(),results())
        for key,value in expected.items():self.assertEqual(report[key],value,key)
        self.assertEqual(report['reference_file_sha256'],hashlib.sha256(before[self.ref]).hexdigest())
        self.assertEqual(report['results_file_sha256'],hashlib.sha256(before[self.run]).hexdigest())
        self.assertEqual({path:path.read_bytes()for path in before},before)
        self.assertEqual({p.name for p in self.root.iterdir()},{self.ref.name,self.run.name})

    def test_missing_unknown_or_abbreviated_arguments_never_echo_input(self):
        for args in ([],['--reference','private-path'],['--unknown','private-api-token'],['--ref',str(self.ref),'--results',str(self.run)],self.args+['--split','secret-split']):
            code,out,err=self.call(args)
            self.assertEqual(code,2);self.assertEqual(out,'')
            self.assertEqual(json.loads(err),{'error':'eval_input_invalid','product_acceptance':'not_evaluated'})
            self.assertNotIn(str(self.root),err)
            self.assertNotIn('private-api-token',err)

    def test_relative_path_fails_before_reading_any_document(self):
        code,out,err=self.call(['--reference','relative.json','--results',str(self.run)])
        self.assertEqual(code,2);self.assertEqual(out,'');self.assertEqual(json.loads(err)['error'],'eval_input_unsafe')

    def test_invalid_input_or_schema_never_outputs_partial_success_report(self):
        for raw in ('{"source_text":"secret-input"}', '{"x":NaN}', '[]'):
            self.ref.write_text(raw,encoding='utf-8')
            code,out,err=self.call();self.assertEqual(code,2);self.assertEqual(out,'')
            self.assertNotIn('secret-input',err);self.assertEqual(json.loads(err)['product_acceptance'],'not_evaluated')

    def test_split_selection_is_explicit_and_still_validates_every_input(self):
        code,out,err=self.call(self.args+['--split','development'])
        self.assertEqual(code,0,err);self.assertEqual(json.loads(out)['scope']['selected_items'],1)
        code,out,err=self.call(self.args+['--split','all'])
        self.assertEqual(code,0,err);self.assertEqual(json.loads(out)['scope']['selected_items'],4)
        ref=reference();ref['items'][3]['speaker_id']=ref['items'][0]['speaker_id']
        self.ref.write_text(json.dumps(ref),encoding='utf-8')
        code,out,err=self.call(self.args+['--split','holdout'])
        self.assertEqual(code,2);self.assertEqual(out,'');self.assertEqual(json.loads(err)['error'],'eval_split_leakage')

    def test_content_ids_reviewers_and_machine_labels_are_not_rendered(self):
        code,out,err=self.call();self.assertEqual(code,0,err)
        for value in ('fixture_private_dataset','fixture_private_run','fixture_private_translation','fixture_speaker',
                      'fixture_source','fixture_reviewer','fixture_private_network','fixture_private_hardware',str(self.root)):
            self.assertNotIn(value,out+err)
        report=json.loads(out);self.assertEqual(report['phase'],'offline-analysis-only')
        self.assertEqual(report['evidence_kind'],'synthetic');self.assertEqual(report['release_gate'],'not_evaluated')

    def test_untrusted_exception_text_or_code_cannot_escape_fixed_error_boundary(self):
        class Untrusted(ValueError):
            code=['not','hashable']
        for failure in (RuntimeError('private-source private-key'),Untrusted('private-source')):
            with patch.object(cli,'read_document',side_effect=failure):
                code,out,err=self.call()
            self.assertEqual(code,2);self.assertEqual(out,'')
            self.assertEqual(json.loads(err)['error'],'eval_input_invalid')
            self.assertNotIn('private',err)

    def test_known_input_failure_has_code_only_and_no_exception_chain_in_output(self):
        with patch.object(cli,'read_document',side_effect=EvaluationInputError('eval_input_changed')):
            code,out,err=self.call()
        self.assertEqual(code,2);self.assertEqual(out,'');self.assertEqual(json.loads(err)['error'],'eval_input_changed')
        self.assertNotIn('Traceback',err)

    def test_no_argument_opens_no_files_and_import_does_not_construct_a_service(self):
        with patch.object(cli,'read_document')as read:
            code,out,err=self.call([])
        read.assert_not_called();self.assertEqual(code,2);self.assertEqual(out,'')
        source=(ROOT/'tooling/evaluate_offline.py').read_text(encoding='utf-8')
        self.assertIn('if __name__ == "__main__":',source)
        for word in ('create_app(', 'Popen(', 'subprocess.', 'sherpa_onnx', 'AudioContext', 'socket.'):
            self.assertNotIn(word,source)

    def test_scoring_and_schema_modules_have_no_acquisition_dependencies(self):
        forbidden={'socket','subprocess','requests','httpx','numpy','sherpa_onnx','torch','uvicorn','fastapi','sounddevice'}
        for name in ('metrics','schema','report'):
            tree=ast.parse((ROOT/'tooling/offline_evaluation'/ (name+'.py')).read_text(encoding='utf-8'))
            modules={a.name.split('.')[0]for node in ast.walk(tree)if isinstance(node,ast.Import)for a in node.names}
            modules|={node.module.split('.')[0]for node in ast.walk(tree)if isinstance(node,ast.ImportFrom)and node.module}
            self.assertFalse(modules&forbidden,name)


if __name__=='__main__':unittest.main()
