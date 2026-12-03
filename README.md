> Publication branch: **ios**. Canonical monorepo paths are retained; other apps/services are omitted. This is code-build-only, not a running/signed/accepted release. Root npm test, npm run build and check:all refer to the full main checkout and are NOT projection-wide validation commands. Use only targeted commands below; shared support/tests may still reference main-only targets.

```text
# Native SDK/toolchain builds remain unverified; inspect the app README and capabilities.
```

# iOS｜粤语实时字幕 · 0.36.0 源码基线

**简体中文** · [English](<README.en.md>)

独立 SwiftUI 麦克风客户端。此目录独占入口、权限、采集、协议适配和构建配置，不从其他 App 导入私有实现。

> **not_built / runtime-unverified：只有源码，没有已验收原生应用。** [能力声明](<apps/ios/capabilities.json>)和[实施状态](<docs/implementation-status.md>)不把源码检查当原生编译、JSON 解码器/UI/设备执行或粤语质量证据。0.36.0 是产品源码基线，不表示所有原生 bundle 版本都已更新；98项需求仍 **0项产品验收完成**。本次任务只允许额外的本地 NON-MODEL Web 页面演示，不授权本端 SDK/编译器/App、安装、音源或模型；此 README 编辑未执行任何这些操作。

## 仓库、发布与媒体

[main](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main>) · [docs](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/docs/docs>) · [Web](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/web/apps/web>) · [Extension](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/extension/apps/chrome-extension>) · [Windows](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/windows/apps/windows>) · [macOS](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/macos/apps/macos>) · [Android](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/android/apps/android>) · [iOS](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/ios/apps/ios>) · [server](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/server/services>)

目标 `git@github.com:copypasteltd/cantonese-realtime-translation.git`；组件分支和本地 worktree 按[官方发布流程](<docs/publishing/README.md>)从 main 生成，**不直接在组件分支手改代码**。发布器负责根 README 展示副本的链接重写，本文件按实际 App 路径链接。

[集中媒体索引](<docs/media/README.md>)是截图/视频的唯一证据入口；**本端原生界面捕获 PENDING**，不能拿 Web 演示或设计图当 WPF/SwiftUI/Android 运行截图。当前无已验证的 **IPA / signed device app**；也没有跨端 EXE/DMG/APK/IPA 验收包。

## 架构与音源边界

原生 SwiftUI、NativeAPI/NativeTrack actor、URLSessionWebSocketTask，无 WebView 或第三方运行依赖。[采集](<apps/ios/Sources/NativeCapture.swift>)用 AVAudioSession/AVAudioEngine 与 AVAudioConverter 将硬件输入转为单声道16k PCM16，并显式序列化LE；转换同步在 tap 中，无每buffer Task；[PCMIngress](<apps/ios/Sources/PCMIngress.swift>)提供有界单drain交接。**仅应用麦克风，无电话/跨 App 系统录音、ReplayKit 或后台音频 entitlement**。

```text
明确 Start / iOS 麦克风许可 → AVAudioEngine / AVAudioConverter → PCMIngress → NativeTrack actor / CAV1/WSS
  → 服务端逐请求核账号/租户/会话/音轨 → 显式获准 ASR/MT worker
  → 持久定稿 / 易失原文与草稿 → 授权 events + 实际 snapshot → 原生显示
```

独立 API/account/session 与启动 generation 阻止迟到许可/连接/返回写入新身份。上传前先 fresh snapshot 核 read/capture/expiry/provider，再分配 mic 轨并 strict ready 后启动源。正常包≤100ms、in-flight≤2秒、总队列/在途/mailbox≤12秒，溢出停源而非中间丢帧。

音频始终来自**获授权访客客户端**；服务器不枚举、打开或代录声卡。ToDesk 只是远程操作，不是音源或本项目传输后端。本地诊断同样需要未来明确采集授权，丢弃 PCM、不分配网络轨；不是短回听、神经VAD或完整诊断系统。

## 源码入口

| 模块 | 路径 |
|---|---|
| 原生UI / API / 音轨 | [UI](<apps/ios/Sources/App.swift>) · [API](<apps/ios/Sources/NativeAPI.swift>) · [stream](<apps/ios/Sources/NativeTrack.swift>) |
| 工作区与会话 | [目录模型](<apps/ios/Sources/WorkspaceDirectory.swift>) |
| 历史、人审、检索、导出 | [内容](<apps/ios/Sources/TranscriptContent.swift>) · [导出](<apps/ios/Sources/TranscriptExport.swift>) |
| 角色、术语、留存 | [管理模型](<apps/ios/Sources/SessionManagement.swift>) · [管理面板/模型](<apps/ios/Sources/SessionManagementModel.swift>) · [20行角色页](<apps/ios/Sources/RolePages.swift>) |
| 账户与准入 | [登录凭据清单](<apps/ios/Sources/LoginInventory.swift>) · [新轨准入门](<apps/ios/Sources/CaptureGate.swift>) |
| 字幕与同步 | [投影](<apps/ios/Sources/CaptionProjection.swift>) · [易失快译](<apps/ios/Sources/TranslationDraft.swift>) · [事件变更检测](<apps/ios/Sources/CaptionChangeFeed.swift>) |

## 用户流程与权限（未来独立获准运行）

1. 登录已授权 API origin；bearer 仅内存，密码不进入 URL/日志/持久偏好。生产 HTTPS/WSS、拒重定向/跨 origin ws_url、无 TLS 绕过。HTTP/WS 仅 DEBUG 且明确 loopback；手机 loopback 是手机本身，不是 PC，当前没有配置 adb reverse 或隧道。
2. 明确 Refresh/Pick/Select 工作区及已有会话，或有权创建会话。元数据列表各≤200行，无自动抢选；切换先清字幕/草稿/pending key并停源，再单次POST+实际GET对账，结果不明则 UNCERTAIN、禁建会话/轨道，需显式刷新。见[目录契约](<contracts/mobile-workspace-directory-v1.md>)。
3. viewer 只有 read；collector 是 read+capture；**controller 只有 read+control，不自动 capture**（额外collector grant单独计算）；org_admin 也不自动是会议owner/正文读者。owner管理及read/edit/export逐请求核验，界面按钮不是授权凭据。
4. 部署 iOS16+，明确麦克风许可；active/stopping/busy 期间禁止切工作区。interruption/background/disappearance 关闭源并清私密投影，不提供后台继续录音能力。权限拒绝或转换失败无模拟音频 fallback。 Start 前 fresh GET 核完整scope、read/capture、状态/expiry、capture_paused与provider ready；配置协商通过前不上传。not_ready 必须拒绝，不用fixture字幕补位。
5. Stop 先释放 tap/engine/麦克风，交出合法短尾、排空 PCMIngress/队列，等 ACK→end→stream.ended（最长180秒）再关socket。系统杀进程/强退不保证尾段完成，应使用授权服务器快照核对。 ACK只代表易失入口接纳，不代表ASR/翻译完成；尾段错误明确报未确认。续签/reauth仍在drain期间有效，不承诺无限会话或断线自动重连。
6. 内容/策略先 Load，再编辑、确认 Save；不在登录、渲染或字幕poll中自动读取策略/保存。Cancel不保证服务器回滚。换账号/工作区/会话、Stop、相关后台/关闭钩子先清私密scope再异步清理，旧nonce/generation不能清新账户或解锁后继操作。当前凭据401优先于普通cancel，403/404/410按当前资源清理而不误删新登录。

## 内容、导出与账户管理

- **历史/人工稿**：owner+read显式加载，Save另需edit；机器稿只读，人工 source/translation/reason分开，changed-only CAS。机器/人工历史各20行、独立前后游标、同片段pin，latest_human_edit独立供CAS；翻页保草稿，只替当前页，不累积所有历史。409/保存/不明或失败后冻结Save/翻页，显式Reload；初次兼容旧unpaged≤200行时无分页按钮。字面检索50行页。响应≤8MiB、请求≤64KiB；不是原生解析器/大历史性能验证。见[内容](<contracts/mobile-transcript-content-v1.md>)与[历史分页](<contracts/transcript-history-pages-v1.md>)。
- **导出**：Prepare 只在内存准备。显式 Save 与 fresh 授权后才在应用 UUID cache 写8MiB有界、complete-protection临时文件供 UIDocumentPicker(forExporting:asCopy:)；MainActor 在 actor 返回后、picker 初始化前再验原ticket/expiry。完成/取消/后台尽力清自身缓存，15分钟 lazy TTL 只在后续动作扫，不保证后台准时删除。系统提供者可为 cloud，初始化 handoff 后已复制内容不能召回，目标重名/覆盖由系统UI决定，不能宣称仅本地或绝不覆盖。 fresh read+export、明确expiry、严格UTF8/MIME/length/X-Result-Version与独立payloadSHA；临时原文/快译/未保存人审不导出。取消/换scope销毁旧票据，已交付的副本不能召回，见[导出契约](<contracts/mobile-transcript-export-v1.md>)。
- **会话管理**：独立owner卡片提供角色授予/撤销、术语null继承/[]空覆盖、只读effective/hash/future_segments及留存0..365 CAS；mutation限制本地/服务器idle且全部轨道ended，完成会话不能改术语。每次使用实际loaded版本，poll不改草稿；管理JSON≤1MiB、15秒、实际保存JSON≤64KiB。保留到期策略metadata读取不要求正文GET，立即到期成功只保只读回执、清正文/export，不能把成功误报为失败。见[会话管理契约](<contracts/session-management-v1.md>)。
- **登录清单**：与SID无关的显式Load/Refresh/Next，≤50行；需当前密码确认，只撤所选credential及它的音轨，不撤其他登录/采集者/观看邀请。随机login ID不证明物理设备，旧创建时间可未知；错密码403不退出当前账户，不保存密码/重试体。改密/全账户撤销另见[API/Web账户能力](<contracts/account-security-v1.md>)，不是原生找回密码/SSO。见[登录清单](<contracts/login-inventory-v1.md>)。
- **新轨准入**：read+control独立卡片显式Load/确认/Save/Cancel，不需owner或model ready。仅idle/全部ended且未完成时暂停/恢复new_tracks_only；128KiB响应/4096B请求/15秒，独立≤300秒基线。写入派发与回执都失效旧capture缓存，fresh真实会话GET才重新核采集权；Resume不自动Start。成功/冲突/不明均需Reload，不是live pause、强停他人、handoff或无损恢复。见[原生准入契约](<contracts/native-capture-gate-controls-v1.md>)。

## 20行角色分页、原期限与CAS

实际角色卡固定 GET page_size=20，从after=0开始；只走已广告的Previous/Next及directory_version。完整scope、20行上限、整数GET revoked0/1（不同于POST布尔）、唯一user+role、递增cursor、pin/边界整页验证后才发布。旧200行解析函数仅兼容，不是失败降级或静默截断。

当前loaded对象/token、card、scope、原deadline与相邻边界在取消/换nonce/HTTP前先验证。翻页保user/role/grant-revoke及其他卡草稿；成功后以当前页同键新行重绑CAS，否则显式页外expected_version0（**0不证明目标不存在，仍可能409**），重新确认。目录hash不是行版本。失败、取消、冲突、不明与Save后保可复制文本，但Save/导航冻结至Reload；无自动GET/重试或乐观权限变化。

翻页**不延长原始最长300秒**，更早已知内容到期只会缩短。iOS 角色基线期限传入 actor/UI 与回执，保原始300秒及更早内容到期；没有本地 bearer TTL 字段就不宣称其已本地收窄。 服务端凭据到期/401始终权威。iOS 保持已有更严格的 fresh 后过期结果拒绝，可能提示不明；不能把其他端可保留的晚到只读回执写成六端共同结果承诺。 本地Cancel/expiry不能撤销已提交服务端写入。见[原生角色分页及0.36修正](<contracts/native-role-pages-v1.md>)；这些是源码/有限时钟参考，不是平台挂起/计时保证。

## 字幕、事件与传输边界

原生整份snapshot先严格验证后原子替换，durable/live分开；≤100tracks/10000durable/64partial，显示最新200定稿加标注临时原文。快译独立≤64行/每字段2000码点，13必需字段，绑定当前原文key/revision/time/literal-prefix，final优先；缺失/Stop/完成/整理清除。“机器快译 · 草稿 · 可修订”默认关闭，不是model stable，不进历史/检索/导出/游标/计费。

自动活跃轮询先读≤100事件/8MiB，初始/过窗/变化/易失投影/15秒metadata才实际GET；完整snapshot接受后才提交原cursor，quiet不刷新capture授权。这是变更检测，不是增量字幕reducer、完整SDK或SSE/WS fanout；zero-head/live仍可能全量。见[事件检测](<contracts/mobile-event-change-detection-v1.md>)、[字幕投影](<contracts/native-caption-projection-v1.md>)和[原生快译](<contracts/native-translation-drafts-v1.md>)。

CAV1为40字节大端头+PCM16LE单声道16k载荷，seq/PTS从0连续；authenticate请求cav1-pcm16le-mono16k-v1，exact ready descriptor之后才上传，不自动旧协议回退。ACK按epoch/seq/PTS核对、credit减掉水位后在途采样；ping约5秒、每轨renew/reauth，通常240秒续签，实际授权期限仍由服务器限制。 不支持跨连接/epoch/lease重连修复，原生不协商浏览器same-lease-v1。会话/轨道创建固定内存key仅显式重试、24小时失败关闭，重启丢失不猜新建。见[输出配置](<contracts/audio-output-profile-v1.md>)和[创建幂等](<contracts/creation-idempotency-v1.md>)。

## 隐私、存储与TTL

[隐私与 ATS 配置](<apps/ios/Info.plist>)限定源与网络能力；不更改系统音频设置。原生bearer、正文/人审草稿/role-page基线不进偏好文件、URL或日志，私密状态内存清理是尽力而为，非OS/JVM/Swift物理清零保证。合法PCM会上网并经过有界worker缓冲，服务端不持久原音录音对象，但定稿、修订、账户和metadata写SQLite。候选默认30天/可配0..365；**0天完成后60秒宽限、仍会落SQLite，不是纯RAM**。local_sqlite_content删除不覆盖WAL/空闲页、备份、对象存储或保存/提供者副本，也没有地区/法务/物理擦除保证。见[留存](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/retention.py>)与[整改状态](<docs/remediation-status.md>)。

## 构建（未来独立授权，本次未运行）

需要已有 macOS、Xcode/iOS Simulator SDK 与 XcodeGen。[project.yml](<apps/ios/project.yml>)声明 iOS16.0、Swift5、Automatic signing、iPhone+iPad；[脚本](<apps/ios/build.sh>)生成独立工程并构建未签名 Debug simulator，不启动 App、不安装工具。未来独立获准后从仓库根：

```sh
bash apps/ios/build.sh
```

脚本实际生成 CantoneseCaptionIOS.xcodeproj 并执行 xcodebuild 的 iphonesimulator build / CODE_SIGNING_ALLOWED=NO；不导出 IPA，不是 archive/export 或设备签名。没有 XCTest target/native 测试脚本；下列仅 Node/Python 源码检查。设备部署需要另行配置 signing team 与授权，当前未尝试。

## 无原生工具链的源码检查

以下从**完整main仓库根**运行；组件分支仅保证投影内实际存在的目标，不具备跨客户端统一检查。命令已按脚本/测试源码核实，**此次文档修改未执行**、未把旧结果升级为新证据。Python需已有解释器，Node入口需已有Node22+，不安装任何依赖：

```sh
node --test apps/ios/static-contract.test.mjs
python -X utf8 -B -m unittest discover -s tests/native -p "test_ios_*.py" -v
```

入口：[Node source checks](<apps/ios/static-contract.test.mjs>) · [role pages](<tests/native/test_ios_role_pages.py>) · [export checks](<tests/native/test_ios_export.py>)。这些检查使用文本断言、合成JSON/PCM小夹具和独立Python oracle，**不运行C#/Swift/Kotlin、平台JSON库、native UI、网络、音源或模型**。完整统一基线参见[实施状态](<docs/implementation-status.md>)，不将历史计数当本次重跑。

## 仍需实施/验证

原生编译/依赖ABI、签名/公证/商店分发、真实权限/设备/保存提供者/网络、取消与后台时序、键盘/IME/读屏/布局、长时性能/能耗、真实粤语质量/P95都未验。组织成员同意/邀请、非Web tenant术语写入、完整工作区/会话分页和删除治理、完整事件分发/恢复、完整诊断/神经VAD与快慢质量分层仍未完成；不能把全部剩余归因于禁止运行。当前**无已验证IPA / signed device app**，四原生目标not_built保持不变。

组件投影额外保留 `services/api/content.py`，仅作为既有源码契约检查读取的协议参考，并保留共享有限测试夹具；这不表示原生分支可部署服务端，完整服务端仍在 main/server。
