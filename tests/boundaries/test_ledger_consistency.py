"""Ledger text/shape regressions using stdlib and isolated synthetic file trees.

No product module, service, model, native parser, browser or SDK is executed.
The temporary source markers are existence fixtures, not implementation evidence.
"""
import ast
from collections import Counter
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
from types import ModuleType
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
GENERATOR = ROOT / 'tooling/update_implementation_ledger.py'
SOURCE = GENERATOR.read_text(encoding='utf-8')
GROUPS = {'CAP': 10, 'SES': 8, 'LANG': 5, 'RT': 7, 'UI': 4, 'EXT': 5,
          'DSK': 4, 'MOB': 4, 'INT': 1, 'API': 8, 'AUTH': 6, 'DATA': 6,
          'MOD': 5, 'OPS': 5, 'SEC': 5, 'BILL': 5, 'PACK': 5, 'QA': 5}
QA_IDS = tuple(f'QA-{number:03}' for number in range(1, 6))


def load_generator():
    module = ModuleType('ledger_under_test')
    module.__file__ = str(GENERATOR)
    exec(compile(SOURCE, str(GENERATOR), 'exec'), module.__dict__)
    return module


class LedgerConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.ledger = load_generator()
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.requirements = [
            {'id': f'{group}-{number:03}', 'module': group,
             'title': f'fixture {group}-{number:03}', 'priority': 'P0', 'release': 'R1'}
            for group, size in GROUPS.items() for number in range(1, size + 1)
        ]
        self.requirements_file = self.root / 'docs/requirements/requirements.json'
        self.summary_file = self.root / 'artifacts/code-check/summary.json'
        for _, paths, _ in self.ledger.build_mappings().values():
            for name in paths:
                target = self.root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text('synthetic existence fixture\n', encoding='utf-8')
        self.requirements_file.parent.mkdir(parents=True, exist_ok=True)
        self.write_requirements(self.requirements)
        self.write_summary(241)

    def write_requirements(self, requirements):
        self.requirements_file.write_text(json.dumps(requirements), encoding='utf-8')

    def write_summary(self, count):
        self.summary_file.write_text(json.dumps({'executed_test_assertions': count}), encoding='utf-8')

    def output(self):
        return self.ledger.build_ledger(self.root)

    def row(self, requirement_id):
        return next(row for row in self.output()['requirements'] if row['id'] == requirement_id)

    def assert_text(self, row, expected, forbidden=()):
        for text in expected:
            self.assertIn(text, row['remaining'])
        for text in forbidden:
            self.assertNotIn(text, row['remaining'])

    def test_import_has_no_file_read_write_or_cli_output(self):
        with patch.object(Path, 'read_text', side_effect=AssertionError('import read')), \
                patch.object(Path, 'write_text', side_effect=AssertionError('import write')), \
                redirect_stdout(io.StringIO()) as printed:
            module = load_generator()
        self.assertEqual(printed.getvalue(), '')
        self.assertTrue(callable(module.build_rows))
        imports = {node.module.split('.')[0] for node in ast.walk(ast.parse(SOURCE))
                   if isinstance(node, ast.ImportFrom)}
        imports.update(alias.name.split('.')[0] for node in ast.walk(ast.parse(SOURCE))
                       if isinstance(node, ast.Import) for alias in node.names)
        self.assertLessEqual(imports, {'pathlib', 'collections', 'json'})

    def test_exactly_98_unique_rows_preserve_requirement_fields_and_status_counts(self):
        output = self.output()
        rows = output['requirements']
        self.assertEqual(output['total_requirements'], 98)
        self.assertEqual(len(rows), 98)
        self.assertEqual(len({row['id'] for row in rows}), 98)
        self.assertEqual([row['id'] for row in rows], [r['id'] for r in self.requirements])
        self.assertEqual(output['code_status_counts'], dict(Counter(row['code_status'] for row in rows)))
        self.assertEqual(sum(output['code_status_counts'].values()), 98)
        for requirement, row in zip(self.requirements, rows):
            self.assertEqual({key: row[key] for key in requirement}, requirement)

    def test_duplicate_missing_and_unknown_requirement_ids_are_rejected(self):
        duplicate = self.requirements + [self.requirements[0]]
        replacement = [{**r, 'id': 'UNKNOWN-001'} if i == 0 else r
                       for i, r in enumerate(self.requirements)]
        for requirements in (duplicate, self.requirements[:-1], replacement):
            with self.subTest(ids=[r['id'] for r in requirements]):
                self.write_requirements(requirements)
                with self.assertRaises(AssertionError):
                    self.output()

    def test_all_final_source_paths_exist_in_repository_and_temporary_root(self):
        for row in self.output()['requirements']:
            for name in row['source_paths']:
                with self.subTest(requirement=row['id'], path=name):
                    self.assertFalse(Path(name).is_absolute())
                    self.assertNotIn('..', Path(name).parts)
                    self.assertTrue((ROOT / name).is_file(), name)
                    self.assertTrue((self.root / name).is_file(), name)

    def test_missing_source_evidence_prevents_any_output_write(self):
        missing = self.root / 'services/api/access.py'
        missing.unlink()
        with self.assertRaisesRegex(AssertionError, 'services/api/access.py'):
            self.ledger.main(self.root)
        self.assertFalse((self.root / 'docs/implementation-ledger.json').exists())
        self.assertFalse((self.root / 'docs/implementation-ledger.md').exists())

    def test_rt001_has_online_partial_final_and_uncompiled_four_native_projections(self):
        row = self.row('RT-001')
        self.assertEqual(row['code_status'], '部分实现')
        self.assert_text(row, ('显式online', 'volatilepartial', 'durablefinal', '四端原生partial投影已有源码',
                               '未编译', '未获准/验证实际粤语模型', '无损恢复与产品验收仍未完成'),
                         ('无稳定前缀快译、原生partial', '公共streaming_asr与partial_captions仍false', 'partial尚未接'))
        self.assertIn('services/api/online_pipeline.py', row['source_paths'])
        for name in ('apps/windows/Native/CaptionProjection.cs', 'apps/macos/Sources/CaptionProjection.swift',
                     'apps/android/app/src/main/java/local/cantonese/caption/CaptionProjection.kt',
                     'apps/ios/Sources/CaptionProjection.swift'):
            self.assertIn(name, row['source_paths'])

    def test_rt002_optional_candidate_drafts_are_partial_not_model_stability_or_acceptance(self):
        row = self.row('RT-002')
        self.assertEqual(row['code_status'], '部分实现')
        self.assert_text(row, ('观察前缀/最大等待候选快译', '默认关闭', 'final优先', '易失translation_drafts',
                               '默认phrase或未ready', '显式online且profile/ready能力匹配时可为true',
                               '不是模型确认stable', '原生草稿UI源码现已补', '四端编译', '不能标产品验收通过'),
                         ('capabilities明确streaming_asr=false、partial_captions=false', '稳定前缀快译仍未实现，现有online仅final-only MT'))
        self.assertIn('services/api/app.py', row['source_paths'])
        self.assertIn('services/inference-worker/inference_worker/runtime.py', row['source_paths'])

    def test_rt003_preserves_history_cas_and_real_degradation_limit(self):
        row = self.row('RT-003')
        self.assertEqual(row['code_status'], '代码及模拟测试覆盖')
        self.assert_text(row, ('ASR先commit', 'MT队列隔离/失败保source', '机器历史', '人工稿append-only CAS已实现',
                               '真实故障降级体验', '待验证或完成'),
                         ('人工稿历史与持续增量版本仍待实现',))
        self.assertIn('services/api/content.py', row['source_paths'])
        self.assertIn('tests/api/test_content.py', row['source_paths'])

    def test_auth002_and_004_recognize_membership_and_independent_roles(self):
        for requirement_id in ('AUTH-002', 'AUTH-004'):
            with self.subTest(requirement_id=requirement_id):
                row = self.row(requirement_id)
                self.assertEqual(row['code_status'], '部分实现')
                self.assert_text(row, ('membership', 'viewer/collector/controller', '撤成员/角色',
                                       '完整PRD授权状态机', '企业身份', '邀请接受', '全端恢复'),
                                 ('未实现多成员membership', '未实现独立controller/collector'))
                self.assertIn('services/api/access.py', row['source_paths'])
                self.assertIn('services/api/workspaces.py', row['source_paths'])

    def test_session_rows_recognize_existing_roles_but_keep_state_and_recovery_gaps(self):
        for requirement_id in ('SES-001', 'SES-002', 'SES-004', 'SES-006', 'SES-008'):
            with self.subTest(requirement_id=requirement_id):
                row = self.row(requirement_id)
                self.assertEqual(row['code_status'], '部分实现')
                self.assert_text(row, ('membership', 'viewer/collector/controller', '资源scope及撤权',
                                       '完整PRD状态机', '企业组织策略/邀请接受', '全端恢复仍未完成', '没有断线自动窗口重放'),
                                 ('个人owner租户隔离', '不是完整多成员/组织角色与PRD状态机'))
                self.assertIn('services/api/access.py', row['source_paths'])
                self.assertIn('services/api/workspaces.py', row['source_paths'])

    def test_mod005_does_not_deny_mod004_operator_gate_or_claim_approval(self):
        row = self.row('MOD-005')
        self.assertEqual(row['code_status'], '未实现')
        self.assert_text(row, ('MOD-004已有本地operator审批登记', '资产pin/用途/license与到期校验门禁',
                               '不等于法务或商用批准', '外部供应商处理/保留策略与获准自动降级仍未实现'),
                         ('法务门禁已编程', '尚无商用审批登记'))
        self.assertIn('services/inference-worker/inference_worker/model_policy.py', row['source_paths'])
        self.assertEqual(self.row('MOD-004')['code_status'], '部分实现')

    def test_qa004_005_use_current_summary_once_and_keep_runtime_status(self):
        self.write_summary(6023)
        rows = {row['id']: row for row in self.output()['requirements']}
        for requirement_id in QA_IDS:
            row = rows[requirement_id]
            self.assertEqual(row['remaining'].count('代码阶段6023项纯单测/源码断言'), 1)
            self.assertEqual(row['remaining'].count('代码阶段'), 1)
            self.assertNotIn('187项', row['remaining'])
            self.assertNotIn('1267项', row['remaining'])
        for requirement_id in ('QA-004', 'QA-005'):
            self.assertEqual(rows[requirement_id]['code_status'], '待运行验证')
            self.assertIn('真机会议', rows[requirement_id]['remaining'])
            self.assertIn('生产发布验收仍待完成', rows[requirement_id]['remaining'])

    def test_summary_is_read_once_per_build_and_rebuild_uses_new_count(self):
        original = Path.read_text
        reads = []
        def tracked_read(path, *args, **kwargs):
            if path == self.summary_file:
                reads.append(path)
            return original(path, *args, **kwargs)
        with patch.object(Path, 'read_text', tracked_read):
            first = self.output()
        self.assertEqual(reads, [self.summary_file])
        self.write_summary(8329)
        second = self.output()
        for row in second['requirements']:
            if row['id'] in QA_IDS:
                self.assertIn('代码阶段8329项', row['remaining'])
                self.assertNotIn('代码阶段241项', row['remaining'])
        self.assertIn('代码阶段241项', next(r for r in first['requirements'] if r['id'] == 'QA-004')['remaining'])

    def test_invalid_summary_counts_never_invent_or_duplicate_a_count(self):
        for count in (None, True, False, -1, 2.5, '241'):
            with self.subTest(count=count):
                self.write_summary(count)
                for row in self.output()['requirements']:
                    if row['id'] in QA_IDS:
                        self.assertNotIn('代码阶段', row['remaining'])
        self.write_summary(0)
        self.assertIn('代码阶段0项', self.row('QA-004')['remaining'])

    def test_json_and_markdown_outputs_match_rows_without_upgrading_acceptance(self):
        with redirect_stdout(io.StringIO()) as printed:
            output = self.ledger.main(self.root)
        saved = json.loads((self.root / 'docs/implementation-ledger.json').read_text(encoding='utf-8'))
        markdown = (self.root / 'docs/implementation-ledger.md').read_text(encoding='utf-8')
        self.assertEqual(saved, output)
        self.assertEqual(json.loads(printed.getvalue())['accepted'], 0)
        self.assertEqual(output['product_requirements_accepted'], 0)
        self.assertEqual(markdown, self.ledger.render_markdown(output['requirements']))
        self.assertEqual(len([line for line in markdown.splitlines() if line.startswith('| ')]) - 1, 98)
        self.assertNotIn('187项', markdown)
        for row in output['requirements']:
            self.assertEqual(row['acceptance_status'], '未完成产品验收')
            self.assertEqual(row['runtime_validation'], '未获授权；保持关闭')
            self.assertEqual(markdown.count('| ' + row['id'] + ' |'), 1)
            self.assertIn(row['remaining'], markdown)
            for name in row['source_paths']:
                self.assertIn('[' + name + '](<../' + name + '>)', markdown)

    def test_pure_rebuild_is_fresh_and_keeps_unrelated_feature_evidence(self):
        first = self.output()
        self.assertFalse((self.root / 'docs/implementation-ledger.json').exists())
        self.assertFalse((self.root / 'docs/implementation-ledger.md').exists())
        first['requirements'][0]['source_paths'].clear()
        first['requirements'][0]['remaining'] = 'mutated by caller'
        second = self.output()
        self.assertTrue(second['requirements'][0]['source_paths'])
        self.assertNotEqual(second['requirements'][0]['remaining'], 'mutated by caller')
        rows = {row['id']: row for row in second['requirements']}
        for requirement_id, path in {
            'AUTH-003': 'contracts/mobile-workspace-directory-v1.md',
            'UI-003': 'contracts/desktop-transcript-export-v1.md',
            'CAP-003': 'contracts/numeric-input-diagnostics-v1.md',
            'LANG-003': 'services/api/glossary.py',
            'API-001': 'contracts/creation-idempotency-v1.md',
            'PACK-001': 'contracts/source-provenance-v1.md',
            'QA-001': 'contracts/offline-evaluation-v1.md',
        }.items():
            self.assertIn(path, rows[requirement_id]['source_paths'])
        self.assertEqual(rows['CAP-009']['code_status'], '未实现')
        for requirement_id in ('DSK-001', 'MOB-001'):
            self.assertEqual(rows[requirement_id]['code_status'], '源码未编译')


if __name__ == '__main__':
    unittest.main(verbosity=2)
