# 更新记录

**简体中文** | [English](<CHANGELOG.en.md>) · [项目首页](<README.md>)

本记录从既有源码说明、[0.36.0 实施状态](<docs/implementation-status.md>)与[整改台账](<docs/remediation-status.md>)整理。下列版本是**内部源码基线**，不代表已经存在的 GitHub tag、商店版本、二进制发行或远端提交历史。未核验的发布日期/commit 不补写。项目许可证尚未决定，不推定 MIT/Apache。

## README 图文展示更新（不改变已发布资产）

- 中英文首页将真实截图总览前移到第7行，直接展示工作台、登录、内置管理、审校与操作GIF；下载、上手步骤、各端与文档入口重新分层。
- 六端README加入对应PNG及明确caption；新增四端源码界面示意和总览，图内永久标注NOT BUILT／NOT A RUNNING APP，不作为实机或模型证据。媒体清单从12份扩展为18份，原始截图／录屏保持原字节。
- 组件分支的工程提示与定向检查命令移至文末折叠区，保留源码使用边界并避免遮挡首屏画面。 同时兼容Git2.35的工作树清单格式，拒绝无法无歧义解析的引用路径；发布器17项回归通过。
- 文档及服务说明同步校正当前v0.36.1状态、旧扩展版本和待采集描述；不移动Release标签，不覆盖公开资产。

## v0.36.1 发布工作流修复

- 修复托管任务将需要本地 Python／ASGI 环境的 wire suites 误当纯 JavaScript 测试运行的问题。托管构建保留无需业务依赖的共享／Web／扩展回归和标准库发布测试；本地完整套件证据独立记录。
- v0.36.0 首轮构建未通过，未发布正式 Release；保留原 tag。新的产品、扩展和包版本统一0.36.1，不删除／强推旧标签或覆盖资产。
- 构建与使用说明见[v0.36.1中英说明](<docs/releases/v0.36.1.md>)；不改变原生not_built与模型默认禁用边界。

## v0.36.0 正式源码／Web／扩展 Release

- 扩展 manifest 版本统一为0.36.0。新增固定提交快照的可复现构建、六份资产的离线校验与限定仓库发布工具。
- GitHub Actions 先以只读权限构建／测试，再以仓库内置短期令牌上传草稿，全部资产摘要匹配后转正式非 prerelease；现有 tag／不同资产不覆盖。
- [中英发布说明](<docs/releases/v0.36.0.md>)与[构建及验证指南](<docs/releases/RELEASE.md>)说明源码、Web静态包、扩展解压包及原生not_built边界；状态以远端Release／Actions为准。

## 发布准备（未另增产品版本）

- 本次整合：**3076 项检查通过**，包含发布工具16项和非模型演示8项新增测试；12份实际页面媒体已按SHA256登记，双语README与九分支离线计划通过。实际提交/远端状态见[发布记录](<docs/releases/0.36.0-publication.md>)；原生NOT BUILT与产品accepted0不变。

- 为首次单仓库源码发布整理中文主 README、等量英文镜像、服务说明、分支/路径导航、架构与媒体来源入口，以及本双语更新记录；产品代码基线保持 **0.36.0**。
- 目标只有 `git@github.com:copypasteltd/cantonese-realtime-translation.git`；分支为 main、docs、web、extension、windows、macos、android、ios、server。main 规范源、其他分支手动重建投影/worktree，作者 `carzygod <carzyg@outlook.com>`。CLI/更新流程见[项目首页](<README.md>)；必须显式 plan/apply/push/verify，非 force。**准备文档不是远端已推送、OID 已匹配的收据。**
- [媒体索引](<docs/media/README.md>)与来源清单只记录实际核验素材。允许的临时回环、内存、硬禁用 provider 页面演示不含采集/模型；合成字幕非识别证据。扩展 harness 必须标 mock Chrome、非真实 MV3；原生未运行，不使用虚构 App 图片。未完成素材保留 pending。
- 默认 CODE BUILD ONLY；此次例外不授权音频、模型、native App、SDK/编译器安装、原生编译、Docker/WSL。实际 runtime flag、ASR 模式、模型资产/用途审批和人的授权彼此不同。
- 0.36.0 历史 **3052**（903 Node + 2133 Python + 9 Windows 源码 + 7 macOS 源码）仅作原基线证据，**不宣称本次文档/媒体/发布后的最新检查已通过**。四原生端 **NOT BUILT**，无已验证 EXE/DMG/APK/IPA，98 项需求产品验收 **0**，T01–T30 整体未完成。

## 0.36.0 · 角色期限一致性与证据交接

- Android/macOS 在角色 POST 真正派发前重新检查原始加载期限；保留已知更早内容到期最小值，避免 fresh 授权读取跨期后继续写。合法派发后的迟到只读回执不恢复可写基线，仍需 Reload；不是服务端鉴权/CAS 绕过或客户端回滚保证。
- 新增[证据绑定交接工具](<contracts/remediation-handoff-v1.md>)，检查六份输入、8 检查阶段、4 套计数、官方台账重建及映射文件 hash，保留全部 30 整改事项、98 需求 accepted0。它不自动授权、执行或判整体完成。
- [历史检查报告](<artifacts/code-check/summary.json>)生成于 **2026-12-02T22:10:29.137Z**，总计 **3052** 项。Node 模拟/无监听 ASGI/小资产与合成评估/原生源码及参考 oracle 不是用户麦克风、真实模型、native 编译、TLS、浏览器外观、质量/P95 或生产验收。

## 0.35.0 · 四端原生角色分页源码

Windows/macOS/Android/iOS 补[严格 20 行角色页](<contracts/native-role-pages-v1.md>)、明确 Previous/Next、相邻游标与完整 scope 校验，复制原始期限、保输入并按当前行复合键重绑 CAS。六端角色分页**源码**齐备，不等于组织成员/工作区/会话目录全分页；原生未编译/真机验收。

## 0.34.0 · 扩展角色分页源码

[扩展侧栏与 Worker](<contracts/extension-role-pages-v1.md>)补 20 行会话角色页和显式相邻导航；轮换加载 token 不延长原始 300 秒/auth/content 期限，保输入、成功后重新确认，失败/保存后 Reload。仅 mock Chrome/DOM 证据，无实际 MV3 安装或性能验收。

## 0.33.0 · 服务端与 Web 目录分页

[成员/角色目录](<contracts/management-directory-pages-v1.md>)新增 opt-in 版本绑定只读分页，20 行、canonical 游标、目录 pin 和同一授权快照。Web 明确翻页与保存后重新加载，409 拒混页；O(n) hash 的准入预算不是大目录 SLO，不是完整组织治理。

## 0.32.0 · 四端原生快译草稿投影

[独立草稿模型/显示](<contracts/native-translation-drafts-v1.md>)绑定当前原文 revision、时间与字面前缀，定稿优先，Stop/撤权清理，不入历史/导出/计费。仍为未编译源码；不是稳定语义、真实快/质量模型分层或质量认证。

## 0.31.0 · 移动事件变更检测

[Android/iOS 事件读取](<contracts/mobile-event-change-detection-v1.md>)以授权事件决定是否重新读取真实快照，保 Stop/后台操作归属、权限拒绝优先级与最终快照。不做完整事件增量合并/SDK/fanout，原生运行未验。

## 0.30.0 · 桌面事件变更检测

[Windows/macOS 变更检测](<contracts/desktop-event-change-detection-v1.md>)允许静默事件页不重读全文，需刷新时仍走真实快照，失败不提前提交游标。不是所有场景带宽/能耗收益，也不是原生编译或分发性能证据。

## 0.29.0 · 四端原生准入控制源码

[原生专用控制](<contracts/native-capture-gate-controls-v1.md>)补明确 Load/动作/确认/Save/Cancel、独立有界接口与恢复后真实授权读取屏障。只控制停止后新音轨准入，不授予 capture，不自动重新开源；原生仍 NOT BUILT。

## 0.28.0 · Stop-first 新音轨准入门

[独立版本化 gate](<contracts/capture-admission-gate-v1.md>)在全部音轨结束后由 read+control 用户暂停/恢复新轨准入，Web/扩展有显式入口，原生补读取/Start 拒绝保护。不是运行中暂停、强停 peer、接力或无损续录；controller 没有 capture。

## 0.27.0 · 版本化输出音频 profile

[六端格式协商](<contracts/audio-output-profile-v1.md>)请求 `cav1-pcm16le-mono16k-v1`，严格七字段 ready descriptor，缺失/不匹配拒绝上传；附只读实际处理链说明。不证明声卡采集、完整 DSP、神经 VAD、声学质量或原生编译。

## 0.26.0 · 登录凭据清单与指定撤销

[六端账户入口](<contracts/login-inventory-v1.md>)补 50 行 keyset 登录清单与当前密码确认的目标撤销，只停止该凭据音轨，保其他登录/collector/邀请。随机登录 ID 不是物理设备认证；密码找回、账号删除、MFA/SSO 仍未完成。

## 0.25.0 · 非 Web 会话管理源码

[扩展和四端原生](<contracts/session-management-v1.md>)补会话 owner 角色、术语继承/覆盖、留存 CAS 与到期元数据读取；成功/冲突/不确定均需明确 Reload，不自动重试。不是非 Web 组织成员/tenant 术语治理。0 天是完成后 60 秒宽限，不是 RAM-only 或物理擦除。

## 0.24.0 · 默认关闭的同租约补帧

[双向协商短缺口重放](<contracts/same-lease-audio-replay-v1.md>)仅同连接/lease/epoch、最多 2 秒/100 帧/32000 采样、每连接 3 次，复用原缓存并唯一计量。不是重连、30 秒、跨进程/epoch 恢复或持久/无损保证；原生未接该能力。

## 0.23.0 · 版本化历史分页

[六端历史页](<contracts/transcript-history-pages-v1.md>)补机器/人工各 20 行 keyset、history_version、独立 latest_human_edit 基线与翻页草稿保护；变化 409 拒混页。不是历史冻结快照或持续修订/大型数据性能验收。

## 0.22.0 · 扩展字幕内容管理源码

[独立 Worker/侧栏](<contracts/extension-transcript-content-v1.md>)补 owner 历史、人审 CAS、literal 检索、scope/撤权清理与有界传输。六端内容入口源码齐备不等于真实 Chrome/原生编辑器、权限、键盘或后台验收。

## 0.21.0 · 移动字幕内容源码

[Android/iOS 内容入口](<contracts/mobile-transcript-content-v1.md>)补历史、人审 CAS 与 literal 检索；64KiB 编码保存预算、fresh owner/read 与保存 edit 分离、后台/Start 清理。Kotlin/Swift 源码/参考测试不替代编译或真机。

## 0.20.0 · 桌面字幕内容源码

[Windows/macOS 内容入口](<contracts/desktop-transcript-content-v1.md>)补 owner 历史、人审追加式 CAS 与 literal 检索，冲突保草稿且需 Reload，当前权限拒绝先于普通取消。两端未编译，非真实编辑/保存证据。

## 0.19.0 · 扩展明确导出与保存

[Worker/侧栏导出](<contracts/extension-transcript-export-v1.md>)补 machine/reviewed TXT/JSON/SRT/VTT、8MiB 有界下载/分块、短期票据、保存前重授权与一次销毁；无新增 downloads 权限。不证明实际 Chrome 保存/Worker 休眠/文件系统撤回。

## 0.18.0 · 可选易失快译草稿

[重复前缀/最大等待候选](<contracts/draft-translation-v1.md>)仅显式 online + 单独开关，默认关闭；Web/扩展标可修订，原文 partial 不直接变定稿翻译。final 优先、草稿不入历史/导出/计费；启发式不是稳定语义，已运行 provider 不可抢占，真实质量/P95 未验。

## 0.17.0 · 精确声明、离线计划与移动导出

- 按既有锁精确对齐 websockets 17.4、sherpa-onnx/core 2.0.3；不是放宽范围、升级锁或实际 native ABI/模型/网络兼容认证。
- [bootstrap 默认只读计划](<contracts/offline-install-plan-v1.md>)与明确 execute/hash 工件门禁，真实已审 wheels/安装尚未执行；[源码来源校验](<contracts/source-provenance-v1.md>)不等于完整 runtime SBOM、许可/CVE 或签名认证。
- [移动受控导出](<contracts/mobile-transcript-export-v1.md>)与系统提供者保存源码补齐，并修正追踪旧结论；无原生编译/实际文件提供者验收。

## 早期基线

0.17 之前的独立六端路径、访客采集/协议基础、API/私有 worker、默认分句/显式在线基础、内容/权限/留存与静态检查作为既有源码继承；本记录不为未逐项重建的早期版本编造日期、发行号或 Git 提交。详查[需求目录](<docs/requirements/>)、[API 契约](<contracts/api-v1.md>)及[实施状态](<docs/implementation-status.md>)，而不是从源码存在推断已发布成品。
