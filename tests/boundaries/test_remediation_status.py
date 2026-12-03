"""Synthetic task-ledger closure tests; no product/install/native runtime."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from tooling import update_remediation_status as status


class RemediationStatusTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        for _,_,_,paths,_,_ in status.TASKS:
            for name in paths.split(';'):
                path=self.root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('fixture',encoding='utf-8')
        self.summary=self.root/'artifacts/code-check/summary.json';self.summary.parent.mkdir(parents=True,exist_ok=True)
        self.summary.write_text(json.dumps({'passed':True,'service_start_allowed':False,'executed_test_assertions':91}),encoding='utf-8')
        self.inventory=self.root/'artifacts/dependency-inventory.json'
        self.inventory.write_text(json.dumps({'conflicts':[]}),encoding='utf-8')

    def test_every_original_task_remains_unique_and_present(self):
        value=status.build_status(self.root)
        self.assertEqual(value['task_count'],30)
        self.assertEqual([row['id']for row in value['tasks']],[f'T{i:02d}'for i in range(1,31)])
        self.assertEqual(sum(value['state_counts'].values()),30)
        for row in value['tasks']:
            self.assertEqual(row['evidence_paths'],list(dict.fromkeys(row['evidence_paths'])))
        self.assertEqual(value,status.build_status(self.root))  # Dedup must not grow or erase evidence across builds.

    def test_partial_code_progress_never_becomes_runtime_or_objective_acceptance(self):
        value=status.build_status(self.root)
        self.assertIs(value['objective_complete'],False)
        self.assertEqual(value['product_requirements_accepted'],0)
        self.assertIs(value['actual_installation_executed'],False)
        self.assertIs(value['native_compilation_verified'],False)
        self.assertEqual(value['services_started'],0)
        for row in value['tasks']:
            self.assertEqual(row['product_acceptance'],'not_evaluated');self.assertIs(row['runtime_verified'],False)

    def test_export_task_tracks_source_entries_without_claiming_platform_acceptance(self):
        row=next(r for r in status.build_status(self.root)['tasks']if r['id']=='T08')
        self.assertIn('Android/iOS',row['code_delivery'])
        for text in ('Worker/侧栏导出','8MiB/32KiB','60秒票据/5秒许可','无新增downloads权限'):
            self.assertIn(text,row['code_delivery'])
        self.assertIn('扩展真实Chrome',row['remaining']);self.assertIn('SDK',row['remaining'])
        self.assertIn('提供者',row['remaining']);self.assertIn('不能称T08产品验收通过',row['remaining'])
        self.assertNotIn('全部完成',row['state'])
        self.assertIs(row['runtime_verified'],False)
        self.assertIn('contracts/extension-transcript-export-v1.md',row['evidence_paths'])

    def test_draft_task_is_partial_optional_volatile_not_model_stability_or_product_pass(self):
        row=next(r for r in status.build_status(self.root)["tasks"]if r["id"]=="T03")
        self.assertIn("部分",row["state"])
        self.assertIn("默认关闭",row["code_delivery"])
        self.assertIn("final优先",row["code_delivery"])
        self.assertIn("不进入历史/导出/计费",row["code_delivery"])
        for text in ("不等于模型确认stable", "原生草稿UI源码现已补", "四端编译", "不可抢占", "不能标产品完成"):
            self.assertIn(text,row["remaining"])
        self.assertEqual(row["product_acceptance"],"not_evaluated")
        self.assertIs(row["runtime_verified"],False)

    def test_native_content_progress_preserves_platform_and_legacy_bounds(self):
        row=next(r for r in status.build_status(self.root)["tasks"]if r["id"]=="T09")
        for text in ("Windows/macOS", "changed-only CAS", "409保留草稿", "不自动重试", "8MiB/15秒"):
            self.assertIn(text,row["code_delivery"])
        for text in ("扩展", "200行", "实际大历史", "not_built", "不能称T09"):
            self.assertIn(text,row["remaining"])
        self.assertIs(row["runtime_verified"],False)
        self.assertEqual(row["product_acceptance"],"not_evaluated")
        self.assertIn("contracts/desktop-transcript-content-v1.md",row["evidence_paths"])

    def test_mobile_content_delivery_records_budget_and_read_edit_separation_without_acceptance(self):
        row=next(r for r in status.build_status(self.root)["tasks"]if r["id"]=="T09")
        for text in ("Android/iOS", "owner+read", "额外edit", "64KiB", "8MiB", "后台/Start", "20Android+20iOS"):
            self.assertIn(text,row["code_delivery"])
        for path in ("contracts/mobile-transcript-content-v1.md", "tests/native/test_android_content.py", "tests/native/test_ios_content.py", "tests/api/test_mobile_content_contract.py"):
            self.assertIn(path,row["evidence_paths"])
        self.assertIs(row["runtime_verified"],False)
        self.assertEqual(row["product_acceptance"],"not_evaluated")
        self.assertIn("四端原生",row["remaining"])

    def test_extension_content_entry_does_not_claim_browser_acceptance(self):
        row=next(r for r in status.build_status(self.root)["tasks"]if r["id"]=="T09")
        for text in ("六端", "源码已补"):
            self.assertIn(text,row["state"])
        for text in ("Worker/侧栏历史", "load token", "64KiB请求/8MiB响应", "65项Node", "无新增权限或正文存储"):
            self.assertIn(text,row["code_delivery"])
        for text in ("有界历史分页已有六端源码", "真实Chrome", "not_built", "不能称T09"):
            self.assertIn(text,row["remaining"])
        self.assertIn("contracts/extension-transcript-content-v1.md",row["evidence_paths"])
        self.assertIs(row["runtime_verified"],False)
        self.assertEqual(row["product_acceptance"],"not_evaluated")

    def test_history_paging_progress_retains_conflict_and_runtime_limits(self):
        row=next(r for r in status.build_status(self.root)["tasks"]if r["id"]=="T09")
        for text in ("六端", "版本化分页源码已补"):
            self.assertIn(text,row["state"])
        for text in ("keyset", "各20条", "变化409不混页", "latest_human_edit", "翻页保草稿", "旧unpaged接口兼容"):
            self.assertIn(text,row["code_delivery"])
        for text in ("持续修订会冲突", "实际大历史", "not_built", "不能称T09"):
            self.assertIn(text,row["remaining"])
        for path in ("contracts/transcript-history-pages-v1.md", "services/api/history_pages.py", "tests/api/test_history_pages.py", "tests/boundaries/history-page-wire.test.mjs"):
            self.assertIn(path,row["evidence_paths"])
        self.assertIs(row["runtime_verified"],False)
        self.assertEqual(row["product_acceptance"],"not_evaluated")

    def test_gap_repair_is_same_connection_partial_not_disconnect_recovery(self):
        row=next(r for r in status.build_status(self.root)["tasks"]if r["id"]=="T04")
        self.assertIn("部分",row["state"])
        for text in ("默认关闭", "双向协商", "same-lease-v1", "2秒/100帧/32000", "原识别上下文", "不重复计费"):
            self.assertIn(text,row["code_delivery"])
        for text in ("断线重连", "跨进程/跨epoch", "原生四端", "not_built", "不能称T04已完成"):
            self.assertIn(text,row["remaining"])
        self.assertIn("contracts/same-lease-audio-replay-v1.md",row["evidence_paths"])
        self.assertIs(row["runtime_verified"],False)
        self.assertEqual(row["product_acceptance"],"not_evaluated")

    def test_session_management_preserves_organization_pagination_and_platform_gaps(self):
        row=next(r for r in status.build_status(self.root)["tasks"]if r["id"]=="T10")
        self.assertIn("会话级源码已补",row["state"])
        for text in ("会话owner", "future_segments", "1MiB", "64KiB", "保草稿", "不重试", "过期策略GET不读正文", "只读回执"):
            self.assertIn(text,row["code_delivery"])
        for text in ("组织成员", "tenant术语", "分页", "200行", "not_built", "不能称T10"):
            self.assertIn(text,row["remaining"])
        for path in ("contracts/session-management-v1.md", "tests/api/test_session_management_contract.py", "tests/boundaries/session-management-wire.test.mjs"):
            self.assertIn(path,row["evidence_paths"])
        self.assertIs(row["runtime_verified"],False)
        self.assertEqual(row["product_acceptance"],"not_evaluated")

    def test_login_inventory_is_not_physical_devices_or_full_identity_governance(self):
        row=next(r for r in status.build_status(self.root)["tasks"]if r["id"]=="T11")
        self.assertIn("登录凭据清单及定向撤销源码已补",row["state"])
        for text in ("随机登录ID", "50行keyset", "not_attested", "256KiB", "64KiB", "其他登录", "保护新登录", "不存储不重试"):
            self.assertIn(text,row["code_delivery"])
        for text in ("邀请接受", "密码找回", "账号/备份删除", "物理设备认证", "not_built", "不能称T11"):
            self.assertIn(text,row["remaining"])
        self.assertIn("contracts/login-inventory-v1.md",row["evidence_paths"])
        self.assertIs(row["runtime_verified"],False)
        self.assertEqual(row["product_acceptance"],"not_evaluated")

    def test_audio_profile_progress_is_output_format_not_complete_dsp_or_diagnosis(self):
        row=next(r for r in status.build_status(self.root)["tasks"]if r["id"]=="T05")
        self.assertIn("输出配置协商",row["state"])
        for text in ("cav1-pcm16le-mono16k-v1", "七字段", "ready/上传前", "旧客户端", "无自动降级", "reap后", "不修改DSP", "150新方法"):
            self.assertIn(text,row["code_delivery"])
        for text in ("not_capture_attestation", "神经VAD", "低频/弱语音", "原生未编译", "演练隔离", "preflight", "T05仍部分完成"):
            self.assertIn(text,row["remaining"])
        self.assertIn("contracts/audio-output-profile-v1.md",row["evidence_paths"])
        self.assertIs(row["runtime_verified"],False)
        self.assertEqual(row["product_acceptance"],"not_evaluated")

    def test_capture_admission_is_not_live_pause_handoff_or_audio_resume(self):
        row=next(r for r in status.build_status(self.root)["tasks"]if r["id"]=="T07")
        self.assertIn("新音轨准入暂停源码已补",row["state"])
        for text in ("独立版本", "owner/controller", "全部音轨ended", "不自动开源", "双重拦截", "103新方法", "不匹配投影前拒绝"):
            self.assertIn(text,row["code_delivery"])
        for text in ("new_tracks_only", "运行中暂停", "原生Pause/Resume", "交接", "Android", "权限弹窗", "not_built", "T07仍部分完成"):
            self.assertIn(text,row["remaining"])
        self.assertIn("contracts/capture-admission-gate-v1.md",row["evidence_paths"])
        self.assertIs(row["runtime_verified"],False)
        self.assertEqual(row["product_acceptance"],"not_evaluated")

    def test_native_gate_controls_remain_source_only_not_live_pause_or_platform_acceptance(self):
        row=next(r for r in status.build_status(self.root)["tasks"]if r["id"]=="T07")
        self.assertIn("六端停止后新音轨准入暂停源码已补",row["state"])
        for text in ("四端原生显式", "read+control", "128KiB/4096B", "恢复不授capture", "95新方法", "全部音轨ended", "controller仅read+control"):
            self.assertIn(text,row["code_delivery"])
        for text in ("运行中暂停", "四端编译", "交接", "权限弹窗", "not_built", "T07仍部分完成"):
            self.assertIn(text,row["remaining"])
        self.assertIn("contracts/native-capture-gate-controls-v1.md",row["evidence_paths"])
        self.assertIs(row["runtime_verified"],False)
        self.assertEqual(row["product_acceptance"],"not_evaluated")

    def test_desktop_event_change_detection_is_not_full_native_incremental_fanout(self):
        row=next(r for r in status.build_status(self.root)["tasks"]if r["id"]=="T15")
        self.assertIn("四端原生事件变更检测源码已补",row["state"])
        for text in ("8MiB/100事件/64", "signed64", "两阶段", "失败不跳游标", "不刷新采集授权", "62新方法"):
            self.assertIn(text,row["code_delivery"])
        for text in ("CHANGEDETECTION", "Android/iOS", "合并", "SSE/WS", "零游标", "功耗", "not_built", "T15仍部分完成"):
            self.assertIn(text,row["remaining"])
        self.assertIn("contracts/desktop-event-change-detection-v1.md",row["evidence_paths"])
        self.assertIs(row["runtime_verified"],False)
        self.assertEqual(row["product_acceptance"],"not_evaluated")

    def test_mobile_event_changes_do_not_claim_full_reducer_or_runtime_acceptance(self):
        row=next(r for r in status.build_status(self.root)["tasks"]if r["id"]=="T15")
        self.assertIn("四端原生事件变更检测源码已补",row["state"])
        for text in ("Android/iOS", "私有证明", "真实最终快照", "原子prepare", "57新方法", "无立即重试"):
            self.assertIn(text,row["code_delivery"])
        for text in ("增量合并/sharedSDK", "SSE/WS", "零游标", "功耗", "not_built", "T15仍部分完成"):
            self.assertIn(text,row["remaining"])
        self.assertIn("contracts/mobile-event-change-detection-v1.md",row["evidence_paths"])
        self.assertIs(row["runtime_verified"],False)
        self.assertEqual(row["product_acceptance"],"not_evaluated")

    def test_native_draft_display_is_not_stable_semantics_or_real_quality_acceptance(self):
        row=next(r for r in status.build_status(self.root)["tasks"]if r["id"]=="T03")
        self.assertIn("六端候选草稿显示部分源码已补",row["state"])
        for text in ("四端原生独立草稿集合", "source_revision", "字面前缀", "全部候选", "Stop", "partials OR drafts", "97新方法", "不新增模型请求"):
            self.assertIn(text,row["code_delivery"])
        for text in ("不等于模型确认stable", "原生草稿UI源码现已补", "四端编译", "不可抢占", "真实质量", "不能标产品完成"):
            self.assertIn(text,row["remaining"])
        self.assertIn("contracts/native-translation-drafts-v1.md",row["evidence_paths"])
        self.assertIs(row["runtime_verified"],False)
        self.assertEqual(row["product_acceptance"],"not_evaluated")

    def test_management_directory_pages_do_not_claim_six_client_paging_or_governance(self):
        row=next(r for r in status.build_status(self.root)["tasks"]if r["id"]=="T10")
        self.assertIn("Web成员/角色分页已补",row["state"])
        for text in ("20行当前页", "SHA目录pin", "只读快照", "过期判断不补写", "翻页保草稿", "显式Reload", "无隐藏重读", "68新方法"):
            self.assertIn(text,row["code_delivery"])
        for text in ("扩展/原生", "200行", "O(n)", "大目录性能", "未知已完成0天", "not_built", "不能称T10"):
            self.assertIn(text,row["remaining"])
        self.assertIn("contracts/management-directory-pages-v1.md",row["evidence_paths"])
        self.assertIs(row["runtime_verified"],False)
        self.assertEqual(row["product_acceptance"],"not_evaluated")

    def test_extension_role_pages_do_not_claim_native_paging_or_capability_lifetime_extension(self):
        row=next(r for r in status.build_status(self.root)["tasks"]if r["id"]=="T10")
        self.assertIn("扩展角色分页已补",row["state"])
        for text in ("扩展20行", "原始300秒", "相邻游标", "翻页保输入", "重新确认", "200行兼容", "不新增host权限", "60新方法"):
            self.assertIn(text,row["code_delivery"])
        for text in ("四端原生角色分页", "组织成员", "O(n)", "not_built", "不能称T10"):
            self.assertIn(text,row["remaining"])
        self.assertIn("contracts/extension-role-pages-v1.md",row["evidence_paths"])
        self.assertIs(row["runtime_verified"],False)
        self.assertEqual(row["product_acceptance"],"not_evaluated")

    def test_native_role_pages_complete_source_not_organization_or_platform_acceptance(self):
        row=next(r for r in status.build_status(self.root)["tasks"]if r["id"]=="T10")
        self.assertIn("六端角色分页源码齐备",row["state"])
        for text in ("四端原生20行", "先验当前基线", "原始300秒", "不虚构auth TTL", "复合键", "显式Reload", "90新方法"):
            self.assertIn(text,row["code_delivery"])
        for text in ("四端原生角色分页源码现已补", "未编译", "组织成员", "O(n)", "not_built", "不能称T10"):
            self.assertIn(text,row["remaining"])
        self.assertIn("contracts/native-role-pages-v1.md",row["evidence_paths"])
        self.assertIs(row["runtime_verified"],False)
        self.assertEqual(row["product_acceptance"],"not_evaluated")

    def test_handoff_and_role_deadline_corrections_never_upgrade_objective_or_runtime(self):
        value=status.build_status(self.root)
        handoff=next(r for r in value["tasks"]if r["id"]=="T30")
        role=next(r for r in value["tasks"]if r["id"]=="T10")
        for text in ("六份当前输入", "8个检查阶段", "4套测试计数", "非互斥分类", "20项", "--check只读", "不自动授权"):
            self.assertIn(text,handoff["code_delivery"])
        for text in ("本地cap期限修复", "派发前再次检查", "12项", "迟到只读回执", "不声称回滚"):
            self.assertIn(text,role["code_delivery"])
        self.assertIn("contracts/remediation-handoff-v1.md",handoff["evidence_paths"])
        self.assertIn("tests/native/test_android_role_deadlines.py",role["evidence_paths"])
        self.assertIs(value["objective_complete"],False)
        self.assertEqual(value["product_requirements_accepted"],0)
        self.assertIs(value["native_compilation_verified"],False)
        self.assertEqual(value["services_started"],0)

    def test_installer_task_retains_real_artifact_approval_and_installation_gap(self):
        row=next(r for r in status.build_status(self.root)['tasks']if r['id']=='T02')
        self.assertIn('默认只读',row['code_delivery'])
        self.assertIn('真实',row['remaining']);self.assertIn('未',row['remaining'])
        self.assertIn('安装',row['remaining'])

    def test_remaining_declaration_conflict_or_bad_code_check_refuses_delivery_status(self):
        self.inventory.write_text(json.dumps({'conflicts':[{'fixture':True}]}),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'remediation_conflicts_remain'):status.build_status(self.root)
        self.inventory.write_text(json.dumps({'conflicts':[]}),encoding='utf-8')
        self.summary.write_text(json.dumps({'passed':False,'service_start_allowed':False,'executed_test_assertions':91}),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'remediation_code_check_incomplete'):status.build_status(self.root)

    def test_missing_evidence_is_not_silently_counted_complete(self):
        path=self.root/status.TASKS[0][3].split(';')[0];path.unlink()
        with self.assertRaisesRegex(ValueError,'remediation_evidence_missing'):status.build_status(self.root)

    def test_json_markdown_and_current_summary_agree_without_state_accumulation(self):
        (self.root/'docs').mkdir(exist_ok=True)
        with redirect_stdout(io.StringIO()):first=status.main(self.root);second=status.main(self.root)
        self.assertEqual(first,second);self.assertEqual(first['code_check_assertions'],91)
        doc=json.loads((self.root/'docs/remediation-status.json').read_text(encoding='utf-8'))
        md=(self.root/'docs/remediation-status.md').read_text(encoding='utf-8')
        self.assertEqual(doc,second)
        self.assertEqual(len([line for line in md.splitlines()if line.startswith('| T')]),30)
        self.assertIn('objective_complete=false',md)


if __name__=='__main__':unittest.main()
