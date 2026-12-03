# 粤语实时字幕与翻译

**面向访客音源的六端字幕工程 · Cantonese → 简体中文 · 源码基线 0.36.0**

**简体中文** | [English](<README.en.md>)

[端与分支](#端与分支) · [架构](#架构与音频边界) · [源码快速开始](#源码快速开始不启动服务) · [演示与媒体](#演示与媒体) · [更新记录](<CHANGELOG.md>) · [实施状态](<docs/implementation-status.md>)

> **这是可审阅的产品源码，不是已验收的成品。** 0.36.0 历史代码检查记录为 **3052 项测试断言通过**；它不是本次文档/发布修改后的最新检查结果。98 项需求中，**产品验收完成 0 项**。Windows、macOS、Android、iOS 全部 **NOT BUILT / `not_built`**，没有已交付并验证的 EXE、DMG、APK 或 IPA。
>
> 默认仍为 **CODE BUILD ONLY**。本次仓库发布任务的例外仅允许临时、回环、内存数据库、**禁用模型**的 Web/API 页面演示与媒体采集；不允许麦克风、标签页或系统音频采集，不允许模型、原生 App、SDK/编译器安装、原生编译、Docker 或 WSL。环境开关不是人的授权，也不是模型资产/用途批准。

## 项目解决什么问题

让**经过授权的访客客户端**把自己的音源发送到受控会话，再把粤语识别结果和中文翻译投影到字幕工作台。工程将采集、授权、传输、识别、翻译、人工修订和留存分开，不把“接口存在”“模拟测试通过”或“页面上有字幕”当成真实语音质量证据。

| 能力方向 | 已有源码 | 不应据此推导 |
| --- | --- | --- |
| 六个独立客户端 | Web、Chrome 扩展、Windows、macOS、Android、iOS 各自拥有入口、权限、采集与构建配置 | 六端已安装、已编译或通过真机验收 |
| 会话与管理 | 个人/团队工作区、membership、会话角色、登录撤销、术语、留存、历史、人审 CAS、检索与导出 | 完整企业身份、组织治理、支付或生产后台 |
| 有界音频链路 | CAV1、ACK 信用、短租约续签、容量与撤权检查 | ACK 等于识别完成、持久音频或无损恢复 |
| 分句 / 在线基础 | 默认 Nano 分句；显式在线适配、易失原文 partial 与可选快译草稿 | 已有获准且验证过的粤语在线模型、稳定语义或 P95 保证 |
| 可追溯交付 | 契约、98 项需求台账、T01–T30 整改、离线评估及来源校验工具 | 完整合规审计、签名发布、模型/软件许可认证 |

**管理界面就在同一个 Web 工作台内。** 账号、团队/会话、角色、术语、留存和字幕管理调用同一 API；没有另一个已经完成的独立生产 Admin App。

## 端与分支

单一目标仓库：[copypasteltd/cantonese-realtime-translation](<https://github.com/copypasteltd/cantonese-realtime-translation>)。`main` 是完整、规范源码；其他分支是由规范树重建的文档/组件投影，不是九套独立演进的产品。下列分支链接是导航目标，**不是远端已推送的证明**；实际 OID 以显式发布后的 `verify` 结果为准。

| 分支 | 规范路径 / 说明 | 验证边界 |
| --- | --- | --- |
| [main](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main>) | [完整工程](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main>) | 源码集成基线 |
| [docs](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/docs>) | [docs](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/docs>)、[contracts](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/contracts>) | 需求、契约、架构与证据 |
| [web](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/web>) | [apps/web](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/apps/web>) | 静态构建；真实音源/模型验收未完成 |
| [extension](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/extension>) | [apps/chrome-extension](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/apps/chrome-extension>) | MV3 源码/静态包；页面 harness 不等于实际 Chrome 扩展 |
| [windows](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/windows>) | [apps/windows](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/apps/windows>) | WPF / NAudio 源码；**NOT BUILT** |
| [macos](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/macos>) | [apps/macos](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/apps/macos>) | SwiftUI / ScreenCaptureKit / AVAudioEngine 源码；**NOT BUILT** |
| [android](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/android>) | [apps/android](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/apps/android>) | Kotlin / AudioRecord / 前台服务源码；**NOT BUILT** |
| [ios](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/ios>) | [apps/ios](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/apps/ios>) | SwiftUI / AVAudioSession / AVAudioEngine 源码；**NOT BUILT** |
| [server](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/server>) | [services/api](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/services/api>)、[services/inference-worker](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/services/inference-worker>) | 单进程 SQLite API 与私有 worker；默认推理禁用 |

投影保留 `apps/<app>`、`services/*` 等规范路径；本地 worktree 为 `.worktrees/<branch>`。组件分支只使用该端已记录的定向命令，不能假定包含其他客户端或支持全仓检查。各 App 不跨端导入私有源码；通用 JavaScript 逻辑仅来自 [packages](<packages/>)，原生协议适配器则各自实现并接受源码/参考检查。

## 架构与音频边界

```mermaid
flowchart LR
  Visitor["授权访客 / 明确 Start"] --> Client["Web · 扩展 · 四端原生源码"]
  Client --> PCM["客户端转换<br/>PCM16LE / mono / 16 kHz"]
  PCM -->|CAV1 / WS 或 WSS / scoped grant| API["API<br/>身份 · 租户 · 会话 · 音轨 · 信用"]
  Workbench["同一 Web 工作台<br/>字幕 + 管理面板"] -->|授权 REST / 事件轮询| API
  API --> DB[("SQLite<br/>定稿 / 历史 / 策略 / 唯一采样计量")]
  API -->|私有回环 / X-Inference-Key| Worker["Inference worker<br/>默认 disabled"]
  Worker --> ASR["显式批准的 ASR<br/>分句 或 opt-in online"]
  Worker --> MT["显式批准的回环 MT 服务<br/>独立启动与门禁"]
  API -->|定稿 + 独立易失投影| Workbench
```

架构详图与可维护图源由[架构文档](<docs/architecture/README.md>)集中维护；精确接口以 [API 契约](<contracts/api-v1.md>)、[公共在线链路](<contracts/public-online-pipeline-v1.md>)及[模型资产门禁](<contracts/model-asset-policy-v1.md>)为准。

- **音频只来自访客客户端。** 服务器不打开或枚举声卡，不采集服务器麦克风，不通过 ToDesk/远程桌面把服务器声音冒充访客声音。原生采集能力目前仅有源码，不是已运行的能力证明。
- CAV1 使用 **40 字节头**和 PCM16LE、单声道、16 kHz；每帧最多 3200 个采样，完整二进制消息最多 6440 字节。序号与 PTS 在 JSON 中用十进制字符串；首帧从 0 开始，严格连续与字节去重。
- 客户端先取得会话/音轨授权，再在 WS/WSS 内认证；生产 HTTPS/WSS、证书和部署仍待完成。本地 HTTP/WS 演示不证明 TLS。凭据不放在查询 URL、日志或 localStorage。
- ACK 是**剩余绝对信用**：最多 **32000 个采样 / 2 秒**，不是不断相加的令牌。它只确认易失入口接纳，不确认识别完成或崩溃后可恢复。
- 流令牌默认 **300 秒**；共享客户端按实际 TTL 的 80% 计划续签，满 300 秒约为 **240 秒**。先 REST 领取 pending token，再在原连接内确认；单独领取不会延长连接，也不能复活到期/撤销授权。会话墙钟及音轨时间线上限 **7200 秒**。
- Stop 先停止本地源，再发送 end 并有界 drain；安全撤权则清队列、失效旧 writer，抑制迟到私密结果。会话准入暂停只在全部音轨结束后拒绝**新音轨**；恢复仍需明确新建音轨，不是运行中暂停或接力续录。
- [可选短缺口补帧](<contracts/same-lease-audio-replay-v1.md>)默认关闭，需双向协商且仅限同连接、同租约、同 epoch：最多 **2 秒 / 100 帧 / 32000 采样**、每连接 3 次。**不是断线重连恢复、跨进程恢复或无损保证。**

## 字幕、权限与数据

### 识别与翻译

默认路径为 Nano **离线分句 CPU ASR**，不是原生流式识别；能量门控也不是神经 VAD。在线路径必须显式选择匹配的已批准 worker/profile 并获得正向 ready，未配置时不伪造字幕、partial 或就绪状态。原文 final 先持久提交，再做句尾翻译；翻译失败保留原文。

[快译草稿](<contracts/draft-translation-v1.md>)另行 opt-in，默认关闭。重复前缀/最大等待是**候选启发式**，不是模型保证的 stable span，也不是经过验证的快/质量双模型体系。草稿带“机器快译草稿·可修订”标签；原文 partial 和翻译草稿独立于定稿，Stop、定稿、改写或撤权后清除，**不进入历史、检索、人工稿、导出或计费**。没有真实粤语模型质量、端到端延迟/P95 或长时吞吐保证。

### 权限与工作流

必须选择当前租户并具备有效 membership；组织管理员不自动拥有成员会话正文。会话 owner 管理内容/角色/导出；viewer 只读，collector 为 read+capture，**controller 为 read+control，不包含 capture**。邀请观看授权不赋予上传、导出、编辑、续签或控制权。切账号/工作区/会话或撤权时，各端按 scope 清理私密状态；服务器仍是最终权限边界。

- 机器历史不可覆盖；人工稿为追加式 CAS。支持 literal 检索与 machine/reviewed TXT、JSON、SRT、VTT 明确导出，时间码是片段边界而非逐词对齐。
- 六端已有[版本化历史分页](<contracts/transcript-history-pages-v1.md>)和会话角色分页源码；角色每页 **20 行**。目录 pin 与行 CAS 不同，翻页不刷新原始加载期限；冲突 **409**、不确定保存或成功保存后都需要明确 **Reload/Load**，不自动重试覆盖。保留草稿不等于保留可写授权。0.36 修正 Android/macOS 角色 POST 派发前的原期限复核。
- 术语有租户继承/会话覆盖、50 条/4000 字符预算，固定在后续片段上下文；不会回写已提交历史。非 Web 组织成员编辑、租户术语写入、完整工作区/会话目录分页与组织治理仍未齐。

### 留存不是“零落盘”

默认 30 天仅为 pilot 候选，可配置 0..365 天。**0 天表示会话完成后 60 秒宽限，不是 RAM-only、立即擦盘或无 SQLite 写入。** 过期后拒绝正文读取/事件/历史/检索/导出/音频准入；owner 仍可读取有限留存策略元数据。删除回执只覆盖 `local_sqlite_content` 逻辑删除，不保证 WAL/free pages、备份、已另存文件、对象存储或供应商副本被擦除。默认不持久保存原始录音。

唯一接纳采样用于伪名化日聚合计量；删除会话不删除该聚合账本。它不是匿名化、付款发票或已完成的账户删除政策。参与者同意、区域/供应商治理、训练 opt-in、备份删除、完整审计、SSO/密码找回/账号删除与正式支付仍有未完成工作。

## 源码快速开始（不启动服务）

需要 **Node.js ≥22、Python ≥3.12**。下面在 `main` 完整源码根目录执行；不会因此授予安装、模型或音频权限。Web/扩展无第三方前端依赖或远程运行脚本；Python 检查仍需事先准备好的适配环境。

```text
git clone git@github.com:copypasteltd/cantonese-realtime-translation.git
cd cantonese-realtime-translation
node --version
python --version

# 默认只读：输出精确锁计划，不创建环境、不执行 pip
python -B tooling/bootstrap_environment.py --profile control
python -B tooling/bootstrap_environment.py --profile inference

# 已有隔离 Python 测试环境时：静态构建 + 无监听测试
node tooling/code-check.mjs
```

统一检查默认使用已有的 `.venv/Scripts/python.exe`（Windows）或 `.venv/bin/python`；可通过 `CANTO_PYTHON` 指定已有解释器。它会生成本地静态构建和检查输出，但不启动 API、浏览器、模型或声卡。分别执行可用：

```text
node tooling/build.mjs
node tooling/check-workspace.mjs
python -B tooling/run_python_tests.py
```

依赖依据：[基础锁](<requirements.lock>)、[推理锁](<requirements-inference.lock>)与[离线安装契约](<contracts/offline-install-plan-v1.md>)。**不提供未经核验的 `pip install` 捷径。** 真实安装需另行明确许可、匹配 Windows amd64 / CPython 3.12 的 operator-reviewed 本地 wheels、独立清单摘要与逐文件 hash；模板是 pending，不是批准。现有 exact pins/接口检查不证明 ABI、CVE、许可证或真实模型兼容。

本次发布整合检查：**3098 项通过**（903 Node + 2179 Python + 9 Windows 源码 + 7 macOS 源码），生成于 **2026-12-03T02:28:21.409Z**。新增发布工具 16 项和非模型演示边界 8 项均纳入；未执行模型、录音或原生编译。当前摘要见[检查结果](<artifacts/code-check/summary.json>)。

## 正式 Release

[下载 v0.36.1](<https://github.com/copypasteltd/cantonese-realtime-translation/releases/tag/v0.36.1>)提供源码、Web 静态构建、Chrome 扩展解压包及 SHA-256 清单；具体资产和安装／核验步骤见[正式发布指南](<docs/releases/RELEASE.md>)。Windows／macOS／Android／iOS 不包含已编译安装包，模型和运行凭据不随包发布。发布状态以 Release 页面及 Actions 的实际结果为准。 **已验证发布成功**：Actions通过，六份附件实际下载与本地构建摘要一致，见[发布收据](<docs/releases/v0.36.1-verification.json>)。

## 演示与媒体

页面截图、录制与来源说明集中在[媒体索引](<docs/media/README.md>)；未完成或未核验项目应保留 pending，不虚构图片、录像或提交号。Web 与管理面板来自同一实际工作台页面；扩展侧栏若使用 harness，必须标为 **mock Chrome / 非实际 MV3 扩展**。四端原生没有实际运行画面，不能用设计稿充当 App 截图。所有示例字幕均为明确的合成演示文本，不是识别、翻译或质量证据。

**真实页面预览：4× 加速，仅本地合成演示，非模型结果。**

![Web 管理区域实际录屏 GIF](<docs/media/gifs/web-admin-demo.gif>)

![扩展管理 UI harness；非实际 MV3 扩展](<docs/media/gifs/extension-harness-demo.gif>)


本次[专用演示工具](<tooling/demo_site.py>)使用内存数据库、硬禁用 provider、仅回环端口 18780；需要已有的 Web 与扩展静态构建，不自行构建。实际入口已由协调者确认：

```text
# 仅本次明确授权的非模型演示；先在进程环境设置 CANTO_DEMO_AUTHORIZED=1
python -X utf8 -B -m tooling.demo_site --authorized-demo --host 127.0.0.1 --port 18780
```

这不是普通产品 runtime/model 启动入口。双门禁只防误启，不扩大授权；禁止点击 Start 开启采集或自动启动真实模型。录制结束应停止自有演示/录制并关闭不用的任务页签。命令文本不证明媒体已录制或获验收，实际素材以媒体索引为准。

真正运行 API/worker 是另一件事：需新的明确运行要求与 `CANTO_RUNTIME_AUTHORIZED=1` 防误启锁；选择 `phrase`/`online` 是模式配置，不是权限或资产批准。默认 disabled 必须保持 `not_ready` 并拒绝转录。启用模型还需两个独立固定摘要文档、匹配 profile/purpose、未到期批准与只读资产校验；详见 [API](<services/api/README.md>)、[worker](<services/inference-worker/README.md>)。本次非模型页面演示不授权执行这些步骤。

## 证据与当前缺口

0.36.0 历史检查报告生成于 **2026-12-02T22:10:29.137Z**，记录 Node 903 + Python 2133 + Windows 源码 9 + macOS 源码 7 = **3052**。见[历史摘要](<artifacts/code-check/summary.json>)及[实施状态](<docs/implementation-status.md>)。其中原生项目测试是源码/参考 oracle，ASGI 是无监听夹具；不是 native 编译、用户麦克风、TLS、模型、浏览器外观或商店证据。**本次文档/媒体/发布后的检查应另行记录，不能复用该计数冒充最新结果。**

[98 项需求台账](<docs/implementation-ledger.md>)保持产品 accepted **0**；[T01–T30 整改](<docs/remediation-status.md>)整体未完成。剩余不只有“等待运行”：还包括真实稳定语义/模型分层、DSP/分层诊断、断线与跨进程恢复、完整事件分发、组织治理、供应链/密钥策略、HA/告警、身份恢复/删除、质量测量和签名发行。离线评估只分析明确输入 JSON，不自动判断产品或发布通过。

## 手动更新与单远端发布

1. 只在 `main` 修改规范源码；同时更新中英文 README、[中文更新记录](<CHANGELOG.md>)/[English changelog](<CHANGELOG.en.md>)、相关契约和[媒体来源清单](<docs/media/publication-manifest.json>)。媒体需核验来源、hash 与可公开/无个人数据声明。
2. 在完整规范树执行适用检查，记录本次实际结果与限制，再用发布工具生成计划；审核源文件/敏感排除与九个投影。不要手工让组件分支漂移。
3. 显式 apply 重建本地投影/worktree；作者为 `carzygod <carzyg@outlook.com>`。实际推送仍需明确任务授权；本次用户请求仅授权指定单远端仓库。
4. 显式 push 后 verify 比对九个远端分支 OID；不得 force、改写无关分支或把本地提交当远端成功。后续更新仍为手动、明确触发，**没有未来自动后台同步承诺**。

[发布工具](<tooling/publish_repository.py>)的工作流（CLI 已由工具负责人确认；执行结果须另行核验）：

```text
python tooling/publish_repository.py plan --output .publication/plan.json
python tooling/publish_repository.py apply --message "docs: prepare bilingual repository publication" --plan .publication/plan.json --author-name carzygod --author-email carzyg@outlook.com
python tooling/publish_repository.py push
python tooling/publish_repository.py verify
```

默认远端为 `git@github.com:copypasteltd/cantonese-realtime-translation.git`；`--root`/`--remote` 为子命令前的全局选项。只有已审核媒体与来源清单齐备时，才在相关调用的子命令前加入 `--include-media`。`plan` 不改源码或 Git refs（`--output` 仅写本地计划），`apply` 本地执行，`push` 为九分支原子非 force 推送，`verify` 核对远端 OID。不要把这些命令文本或待发布计划当作推送收据。

## 许可证与商用边界

**项目许可证尚未由维护者决定；不要推定 MIT、Apache 或其他开源授权。** 代码、依赖、模型权重和模型用途的许可是不同事项。可见源码、依赖摘要或技术门禁不授予模型商用权；需审阅确切工件、归属要求与用途，再由有权者作出批准。
