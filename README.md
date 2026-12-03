> Publication branch: **macos**. Canonical monorepo paths are retained; other apps/services are omitted. This is code-build-only, not a running/signed/accepted release. Root npm test, npm run build and check:all refer to the full main checkout and are NOT projection-wide validation commands. Use only targeted commands below; shared support/tests may still reference main-only targets.

```text
# Native SDK/toolchain builds remain unverified; inspect the app README and capabilities.
```

# macOS｜粤语实时字幕 · 0.36.0 源码基线

**简体中文** · [English](<README.en.md>)

独立 SwiftUI 麦克风 / 系统双轨客户端。此目录独占入口、权限、采集、协议适配和构建配置，不从其他 App 导入私有实现。

> **not_built / runtime-unverified：只有源码，没有已验收原生应用。** [能力声明](<apps/macos/capabilities.json>)和[实施状态](<docs/implementation-status.md>)不把源码检查当原生编译、JSON 解码器/UI/设备执行或粤语质量证据。0.36.0 是产品源码基线，不表示所有原生 bundle 版本都已更新；98项需求仍 **0项产品验收完成**。本次任务只允许额外的本地 NON-MODEL Web 页面演示，不授权本端 SDK/编译器/App、安装、音源或模型；此 README 编辑未执行任何这些操作。

## 仓库、发布与媒体

[main](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main>) · [docs](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/docs/docs>) · [Web](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/web/apps/web>) · [Extension](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/extension/apps/chrome-extension>) · [Windows](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/windows/apps/windows>) · [macOS](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/macos/apps/macos>) · [Android](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/android/apps/android>) · [iOS](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/ios/apps/ios>) · [server](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/server/services>)

目标 `git@github.com:copypasteltd/cantonese-realtime-translation.git`；组件分支和本地 worktree 按[官方发布流程](<docs/publishing/README.md>)从 main 生成，**不直接在组件分支手改代码**。发布器负责根 README 展示副本的链接重写，本文件按实际 App 路径链接。

[集中媒体索引](<docs/media/README.md>)是截图/视频的唯一证据入口；**本端原生界面捕获 PENDING**，不能拿 Web 演示或设计图当 WPF/SwiftUI/Android 运行截图。当前无已验证的 **DMG / notarized .app**；也没有跨端 EXE/DMG/APK/IPA 验收包。

## 架构与音源边界

原生 SwiftUI + Swift actors / URLSessionWebSocketTask，无 WebView 或第三方运行依赖。[工作区模型](<apps/macos/Sources/WorkspaceModel.swift>)独立编排权限/源/网络：macOS13+ 系统音用 ScreenCaptureKit capturesAudio；13/14 麦克风用独立 AVAudioEngine，15+ 可明确选择单独 SCK microphone 输出，15 API 有 availability guard。麦克风和系统音复选框源码默认均勾选，**仍须用户明确 Start**，登录/建会话/轮询不打开源；选中的各轨都 strict ready 后才开始采集。SCK 过滤依赖屏幕录制授权，但不注册、保存或上传屏幕图像输出；不改变默认播放设备或静音系统。

```text
SCK 系统音 / AVAudioEngine 或明确 SCK15mic → 每源 AVAudioConverter / mono /16k/PCM16LE → 独立 CAV1/WSS
  → 服务端逐请求核账号/租户/会话/音轨 → 显式获准 ASR/MT worker
  → 持久定稿 / 易失原文与草稿 → 授权 events + 实际 snapshot → 原生显示
```

[本地采集](<apps/macos/Sources/NativeCapture.swift>)与[转换器](<apps/macos/Sources/PCMConverter.swift>)每源保留 AVAudioConverter/尾段，20ms=320 样本包；不逐 buffer 创建 Task。超过250ms输入、非有限值、格式改变或>50ms源时间断裂拒绝，不假补静音。待发送+未 ACK 每轨≤12秒，in-flight≤2秒；4秒ready、15秒独立 watchdog、180秒drain 都只是源码边界。

音频始终来自**获授权访客客户端**；服务器不枚举、打开或代录声卡。ToDesk 只是远程操作，不是音源或本项目传输后端。本地诊断同样需要未来明确采集授权，丢弃 PCM、不分配网络轨；不是短回听、神经VAD或完整诊断系统。

## 源码入口

| 模块 | 路径 |
|---|---|
| 原生UI / API / 音轨 | [UI](<apps/macos/Sources/App.swift>) · [API](<apps/macos/Sources/NativeAPI.swift>) · [stream](<apps/macos/Sources/NativeStream.swift>) |
| 工作区与会话 | [目录模型](<apps/macos/Sources/WorkspaceDirectory.swift>) |
| 历史、人审、检索、导出 | [内容](<apps/macos/Sources/TranscriptContent.swift>) · [导出](<apps/macos/Sources/TranscriptExport.swift>) |
| 角色、术语、留存 | [管理模型](<apps/macos/Sources/SessionManagement.swift>) · [管理面板/模型](<apps/macos/Sources/SessionManagementModel.swift>) · [20行角色页](<apps/macos/Sources/RolePages.swift>) |
| 账户与准入 | [登录凭据清单](<apps/macos/Sources/LoginInventory.swift>) · [新轨准入门](<apps/macos/Sources/CaptureGate.swift>) |
| 字幕与同步 | [投影](<apps/macos/Sources/CaptionProjection.swift>) · [易失快译](<apps/macos/Sources/TranslationDraft.swift>) · [事件变更检测](<apps/macos/Sources/CaptionChangeFeed.swift>) |

## 用户流程与权限（未来独立获准运行）

1. 登录已授权 API origin；bearer 仅内存，密码不进入 URL/日志/持久偏好。生产 HTTPS/WSS、拒重定向/跨 origin ws_url、无 TLS 绕过。仅允许明确 loopback 的 HTTP/WS 开发例外。
2. 明确 Refresh/Pick/Select 工作区及已有会话，或有权创建会话。元数据列表各≤200行，无自动抢选；切换先清字幕/草稿/pending key并停源，再单次POST+实际GET对账，结果不明则 UNCERTAIN、禁建会话/轨道，需显式刷新。见[目录契约](<contracts/desktop-workspace-directory-v1.md>)。
3. viewer 只有 read；collector 是 read+capture；**controller 只有 read+control，不自动 capture**（额外collector grant单独计算）；org_admin 也不自动是会议owner/正文读者。owner管理及read/edit/export逐请求核验，界面按钮不是授权凭据。
4. 系统要求 macOS13+，需按系统提示授予麦克风与 Screen Recording。系统权限、源释放和网络状态分别显示；TCC/沙盒/撤权行为未在 macOS 真机运行。 Start 前 fresh GET 核完整scope、read/capture、状态/expiry、capture_paused与provider ready；配置协商通过前不上传。not_ready 必须拒绝，不用fixture字幕补位。
5. Stop 同步 seal 输入门、停止 AVAudioEngine tap 并发起 SCK stopCapture，随后 flush 尾段、ACK/end/drain。SCK 释放单独报告，未确认会阻止新 Start。关闭窗口不能承诺最终 drain，应先 Stop；macOS 保留其实际最终快照刷新及单飞等待，不假造尾段完成。 ACK只代表易失入口接纳，不代表ASR/翻译完成；尾段错误明确报未确认。续签/reauth仍在drain期间有效，不承诺无限会话或断线自动重连。
6. 内容/策略先 Load，再编辑、确认 Save；不在登录、渲染或字幕poll中自动读取策略/保存。Cancel不保证服务器回滚。换账号/工作区/会话、Stop、相关后台/关闭钩子先清私密scope再异步清理，旧nonce/generation不能清新账户或解锁后继操作。当前凭据401优先于普通cancel，403/404/410按当前资源清理而不误删新登录。

## 内容、导出与账户管理

- **历史/人工稿**：owner+read显式加载，Save另需edit；机器稿只读，人工 source/translation/reason分开，changed-only CAS。机器/人工历史各20行、独立前后游标、同片段pin，latest_human_edit独立供CAS；翻页保草稿，只替当前页，不累积所有历史。409/保存/不明或失败后冻结Save/翻页，显式Reload；初次兼容旧unpaged≤200行时无分页按钮。字面检索50行页。响应≤8MiB、请求≤64KiB；不是原生解析器/大历史性能验证。见[内容](<contracts/desktop-transcript-content-v1.md>)与[历史分页](<contracts/transcript-history-pages-v1.md>)。
- **导出**：显式 TXT/JSON/SRT/VTT × machine/reviewed，NSSavePanel 后重验 read+export/expiry，要求新的文件、匹配扩展名、无 alias/symlink 祖先且 volumeIsLocal==true；file:// 本身不证明物理本地。只声明用户选择文件的沙盒权限，不加全盘/下载目录权限。Data.write(withoutOverwriting) 不覆盖旧文件，失败可能留不完整新文件；其他同步软件仍可能另行复制。 fresh read+export、明确expiry、严格UTF8/MIME/length/X-Result-Version与独立payloadSHA；临时原文/快译/未保存人审不导出。取消/换scope销毁旧票据，已交付的副本不能召回，见[导出契约](<contracts/desktop-transcript-export-v1.md>)。
- **会话管理**：独立owner卡片提供角色授予/撤销、术语null继承/[]空覆盖、只读effective/hash/future_segments及留存0..365 CAS；mutation限制本地/服务器idle且全部轨道ended，完成会话不能改术语。每次使用实际loaded版本，poll不改草稿；管理JSON≤1MiB、15秒、实际保存JSON≤64KiB。保留到期策略metadata读取不要求正文GET，立即到期成功只保只读回执、清正文/export，不能把成功误报为失败。见[会话管理契约](<contracts/session-management-v1.md>)。
- **登录清单**：与SID无关的显式Load/Refresh/Next，≤50行；需当前密码确认，只撤所选credential及它的音轨，不撤其他登录/采集者/观看邀请。随机login ID不证明物理设备，旧创建时间可未知；错密码403不退出当前账户，不保存密码/重试体。改密/全账户撤销另见[API/Web账户能力](<contracts/account-security-v1.md>)，不是原生找回密码/SSO。见[登录清单](<contracts/login-inventory-v1.md>)。
- **新轨准入**：read+control独立卡片显式Load/确认/Save/Cancel，不需owner或model ready。仅idle/全部ended且未完成时暂停/恢复new_tracks_only；128KiB响应/4096B请求/15秒，独立≤300秒基线。写入派发与回执都失效旧capture缓存，fresh真实会话GET才重新核采集权；Resume不自动Start。成功/冲突/不明均需Reload，不是live pause、强停他人、handoff或无损恢复。见[原生准入契约](<contracts/native-capture-gate-controls-v1.md>)。

## 20行角色分页、原期限与CAS

实际角色卡固定 GET page_size=20，从after=0开始；只走已广告的Previous/Next及directory_version。完整scope、20行上限、整数GET revoked0/1（不同于POST布尔）、唯一user+role、递增cursor、pin/边界整页验证后才发布。旧200行解析函数仅兼容，不是失败降级或静默截断。

当前loaded对象/token、card、scope、原deadline与相邻边界在取消/换nonce/HTTP前先验证。翻页保user/role/grant-revoke及其他卡草稿；成功后以当前页同键新行重绑CAS，否则显式页外expected_version0（**0不证明目标不存在，仍可能409**），重新确认。目录hash不是行版本。失败、取消、冲突、不明与Save后保可复制文本，但Save/导航冻结至Reload；无自动GET/重试或乐观权限变化。

翻页**不延长原始最长300秒**，更早已知内容到期只会缩短。macOS 还按已有 bearer 到期收窄，并在 fresh GET 前捕获更早缓存内容到期；后来的较长期限不能抹掉原最小值。0.36 在角色 POST 真正派发前再次核期限，fresh 授权读取跨期就拒绝 POST，要求 Reload。 服务端凭据到期/401始终权威。合法派发后可能晚返回已提交的只读回执；保留该回执不恢复可用基线，也不代表回滚。 本地Cancel/expiry不能撤销已提交服务端写入。见[原生角色分页及0.36修正](<contracts/native-role-pages-v1.md>)；这些是源码/有限时钟参考，不是平台挂起/计时保证。

## 字幕、事件与传输边界

原生整份snapshot先严格验证后原子替换，durable/live分开；≤100tracks/10000durable/64partial，显示最新200定稿加标注临时原文。快译独立≤64行/每字段2000码点，13必需字段，绑定当前原文key/revision/time/literal-prefix，final优先；缺失/Stop/完成/整理清除。“机器快译 · 草稿 · 可修订”默认关闭，不是model stable，不进历史/检索/导出/游标/计费。

自动活跃轮询先读≤100事件/8MiB，初始/过窗/变化/易失投影/15秒metadata才实际GET；完整snapshot接受后才提交原cursor，quiet不刷新capture授权。这是变更检测，不是增量字幕reducer、完整SDK或SSE/WS fanout；zero-head/live仍可能全量。见[事件检测](<contracts/desktop-event-change-detection-v1.md>)、[字幕投影](<contracts/native-caption-projection-v1.md>)和[原生快译](<contracts/native-translation-drafts-v1.md>)。

CAV1为40字节大端头+PCM16LE单声道16k载荷，seq/PTS从0连续；authenticate请求cav1-pcm16le-mono16k-v1，exact ready descriptor之后才上传，不自动旧协议回退。ACK按epoch/seq/PTS核对、credit减掉水位后在途采样；ping约5秒、每轨renew/reauth，通常240秒续签，实际授权期限仍由服务器限制。 不支持跨连接/epoch/lease重连修复，原生不协商浏览器same-lease-v1。会话/轨道创建固定内存key仅显式重试、24小时失败关闭，重启丢失不猜新建。见[输出配置](<contracts/audio-output-profile-v1.md>)和[创建幂等](<contracts/creation-idempotency-v1.md>)。

## 隐私、存储与TTL

[隐私声明](<apps/macos/Info.plist>)与[沙盒权限](<apps/macos/permissions.entitlements>)限定源与网络能力；不更改系统音频设置。原生bearer、正文/人审草稿/role-page基线不进偏好文件、URL或日志，私密状态内存清理是尽力而为，非OS/JVM/Swift物理清零保证。合法PCM会上网并经过有界worker缓冲，服务端不持久原音录音对象，但定稿、修订、账户和metadata写SQLite。候选默认30天/可配0..365；**0天完成后60秒宽限、仍会落SQLite，不是纯RAM**。local_sqlite_content删除不覆盖WAL/空闲页、备份、对象存储或保存/提供者副本，也没有地区/法务/物理擦除保证。见[留存](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/retention.py>)与[整改状态](<docs/remediation-status.md>)。

## 构建（未来独立授权，本次未运行）

需要已具备 macOS、**Xcode16+/macOS15+ SDK**，部署目标仍为13；[SwiftPM 配置](<apps/macos/Package.swift>)声明 tools5.9/Swift5，无外部包。[打包脚本](<apps/macos/build.sh>)检查 Darwin/SDK，构建后装配 .app、复制隐私 plist/entitlements、只做本地 ad-hoc codesign 和 verify，不启动应用。未来独立获准后从仓库根：

```sh
cd apps/macos
swift test
swift build -c release
bash build.sh
```

[Swift 测试](<apps/macos/Tests/ProtocolTests.swift>)已编写但未运行。SwiftPM 可执行文件不等于签名 .app；脚本的 ad-hoc 签名也不是 Developer ID、公证、DMG 或商用发行。Intel/Apple Silicon 双架构与真实系统行为未验。

## 无原生工具链的源码检查

以下从**完整main仓库根**运行；组件分支仅保证投影内实际存在的目标，不具备跨客户端统一检查。命令已按脚本/测试源码核实，**此次文档修改未执行**、未把旧结果升级为新证据。Python需已有解释器，Node入口需已有Node22+，不安装任何依赖：

```sh
python -B apps/macos/check_static.py
python -X utf8 -B -m unittest discover -s tests/native -p "test_macos_*.py" -v
bash -n apps/macos/build.sh
```

入口：[check_static.py](<apps/macos/check_static.py>) · [role-page checks](<tests/native/test_macos_role_pages.py>) · [deadline checks](<tests/native/test_macos_role_deadlines.py>)。这些检查使用文本断言、合成JSON/PCM小夹具和独立Python oracle，**不运行C#/Swift/Kotlin、平台JSON库、native UI、网络、音源或模型**。完整统一基线参见[实施状态](<docs/implementation-status.md>)，不将历史计数当本次重跑。

## 仍需实施/验证

原生编译/依赖ABI、签名/公证/商店分发、真实权限/设备/保存提供者/网络、取消与后台时序、键盘/IME/读屏/布局、长时性能/能耗、真实粤语质量/P95都未验。组织成员同意/邀请、非Web tenant术语写入、完整工作区/会话分页和删除治理、完整事件分发/恢复、完整诊断/神经VAD与快慢质量分层仍未完成；不能把全部剩余归因于禁止运行。当前**无已验证DMG / notarized .app**，四原生目标not_built保持不变。

组件投影额外保留 `services/api/content.py`，仅作为既有源码契约检查读取的协议参考，并保留共享有限测试夹具；这不表示原生分支可部署服务端，完整服务端仍在 main/server。
