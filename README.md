> Publication branch: **extension**. Canonical monorepo paths are retained; other apps/services are omitted. This is code-build-only, not a running/signed/accepted release. Root npm test, npm run build and check:all refer to the full main checkout and are NOT projection-wide validation commands. Use only targeted commands below; shared support/tests may still reference main-only targets.

```text
node tooling/build.mjs --app chrome-extension
node --test tests/extension/*.test.mjs
```

# Chrome 扩展｜粤语实时字幕 · 0.36.0 源码基线

**简体中文** · [English](<README.en.md>)

Chrome116+ Manifest V3 独立客户端：原生 side panel + module service worker + USER_MEDIA offscreen document，采集当前获准浏览器标签页和/或麦克风，分别上传两条音轨。**不是 Web 工作台的注入脚本，也不能采集桌面 Zoom/Teams/微信会议或全系统声音。**

> **源码与静态包，不是已加载/已发布扩展。** [实施状态](<docs/implementation-status.md>)以0.36.0为代码基线，98项需求仍0项产品验收；[manifest](<apps/chrome-extension/src/manifest.json>)里的0.11.0是现存扩展包版本，不把它改写成已经发布0.36。既有Chrome/DOM mock不是实际Chrome、权限、SW休眠、声音或模型证据。本次授权仅本地内存 NON-MODEL Web演示，不包括加载真实扩展、采集、推理、原生SDK/App/编译或安装；此README编辑没有执行这些动作。

## 仓库、分支与媒体

[main](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main>) · [docs](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/docs/docs>) · [Web](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/web/apps/web>) · [Extension](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/extension/apps/chrome-extension>) · [Windows](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/windows/apps/windows>) · [macOS](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/macos/apps/macos>) · [Android](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/android/apps/android>) · [iOS](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/ios/apps/ios>) · [server](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/server/services>)

发布目标 `git@github.com:copypasteltd/cantonese-realtime-translation.git`。组件分支与本地worktree通过[官方发布流程](<docs/publishing/README.md>)从main生成，**不在组件分支直接手改代码**；发布器重写根README展示副本的相对链接，保留实际App源路径。

[集中媒体索引](<docs/media/README.md>)统一记录截图/录屏及公开边界；**真实扩展加载与原生媒体 PENDING**，不能拿网页演示截图当已加载MV3或本地App证据。没有Chrome Web Store发行/签名/审核结论，也没有本端可宣称已验收的安装包。

## 架构与真实数据流

```text
用户工具栏手势选定tab / 侧栏独立mic许可
  → offscreen准备MediaStream与tab回放 → Worker fresh权限/track创建
  → offscreen各轨ready后启动AudioWorklet → PCM16LE mono16k → CAV1/WSS
  → API核账号/租户/会话/音轨 → 显式获准ASR/MT worker
  → 授权snapshot/events → Worker固定消息 → 侧栏定稿/临时原文/草稿
```

Worker持有REST账号能力；offscreen直接持所分配的stream token、共享音频/流客户端、WSS与独立到期/停止逻辑，**不是Worker把原音代理到服务器**。侧栏不持账号bearer、不提供任意URL/API代理。所有可执行代码随包，无CDN远程脚本；共享模块按端复制，不跨App导入。

音频只来自**获授权访客客户端**，服务器不枚举/打开/代录声卡。ToDesk是远程操作工具，不是音频来源或传输后端。tab音与mic是各最多一个、独立轨道，不混成同一音源；tab音恢复播放，**mic永不自回放**。系统音/桌面会议请看对应原生端，不把tabCapture说成通用会议SDK。

## 源码入口

| 路径 | 职责 |
|---|---|
| [manifest](<apps/chrome-extension/src/manifest.json>)、[service worker入口](<apps/chrome-extension/src/service-worker.mjs>)、[Worker控制器](<apps/chrome-extension/src/worker-core.mjs>) | MV3权限、登录/目录/固定API、当前scope与停止编排 |
| [消息边界](<apps/chrome-extension/src/messages.mjs>)、[配置](<apps/chrome-extension/src/config.mjs>) | exact sender、字段/ID/cursor白名单、origin/stream URL约束 |
| [侧栏](<apps/chrome-extension/src/sidepanel.mjs>)、[HTML](<apps/chrome-extension/src/sidepanel.html>)、[CSS](<apps/chrome-extension/src/sidepanel.css>) | 显式许可/Start/Stop、选目录、字幕与独立管理面板 |
| [offscreen入口](<apps/chrome-extension/src/offscreen.mjs>)、[音频与传输](<apps/chrome-extension/src/offscreen-core.mjs>) | prepare/attach、MediaStream、tab回放、worklet、WSS/续签/drain |
| [字幕feed](<apps/chrome-extension/src/caption-feed.mjs>)、[投影](<apps/chrome-extension/src/caption-state.mjs>) | 授权增量轮询、持久/易失分离、迟到scope隔离 |
| [内容Worker](<apps/chrome-extension/src/transcript-content.mjs>)、[内容面板](<apps/chrome-extension/src/content-panel.mjs>) | 历史、人工CAS与literal检索 |
| [导出Worker](<apps/chrome-extension/src/transcript-export.mjs>)、[导出面板](<apps/chrome-extension/src/export-panel.mjs>) | 有界receipt/分块传输与显式保存 |
| [会话管理](<apps/chrome-extension/src/session-management.mjs>)、[管理面板](<apps/chrome-extension/src/management-panel.mjs>)、[角色页](<apps/chrome-extension/src/role-pages.mjs>) | 角色、session术语、留存与20行pin分页 |
| [登录清单](<apps/chrome-extension/src/login-inventory.mjs>)、[准入门](<apps/chrome-extension/src/capture-gate.mjs>) | 指定credential撤销与stop-first new_tracks_only |

## 权限、登录与存储

- manifest仅默认tabCapture/offscreen/storage/sidePanel；无content script、debugger、默认host_permissions或外部消息入口。optional HTTP(S)通配**不是已经授予的全站访问**。用户“授权此地址”只请求所填host pattern，应用还精确绑定scheme/host/port。
- 后端生产须HTTPS/WSS，严格拒绝URL凭据/query/跨origin流地址。将来加载扩展后，运营者须把Chrome实际分配的完整extension origin/id加入CAV_CLIENT_ORIGINS精确名单，不能通配；当前未加载也未配置实际ID。
- bearer只由Worker使用并保存在TRUSTED_CONTEXTS的chrome.storage.session；不传给侧栏/offscreen，不进URL/log/storage.local。非敏感backend地址可在storage.local保存。RUN的音轨/状态元数据不等于保存原音/正文。
- viewer仅read，collector为read+capture，**controller仅read+control、不自带capture**；org_admin不自动拥有会话正文/owner内容管理。多角色取实际服务端授权，不能靠UI传入permissions。
- 链接到Web只是安全noopener/noreferrer、无token、明确点击的另一个入口；普通Web需独立Cookie登录，管理在Web工作台内，不存在独立admin站。扩展已有session管理/内容源码，但非Web组织成员与tenant术语写入仍未齐。

## 使用步骤（需未来独立扩展/采集运行授权）

1. 在已有Node22+环境构建完整静态包；将来获准后在Chrome116+开发者模式加载对应dist，而不是本说明已加载。检查所分配ID并由运营者配置精确Origin；没有自动安装或商店发行。
2. 输入HTTPS backend并明确授权此地址，登录已有账号。Refresh/Pick/Select工作区/会话，或有权创建；切scope先停本地来源、清旧字幕/标题草稿，再GET对账服务端选定workspace。结果不明不猜建。
3. 工具栏手势才允许tabCapture.getMediaStreamId，tab须仍活跃。mic在可见侧栏独立用户手势许可，临时探测流随即stop；不因登录/选择会话偷偷开始采集。
4. fresh GET重新核read/capture/expiry/state/provider与capture_paused，再分轨创建。offscreen.prepare可持流/恢复tab回放，但不启动worklet；attach在各轨strict ready与exact cav1-pcm16le-mono16k-v1协商后才生成/上传PCM。硬件采样率和AEC/NS/AGC实际效果未知，不把输出16k等同硬件证明。
5. 看授权真实字幕/标记草稿与分轨数值观察。not_ready须拒绝，不生成演示字幕。数值最多4秒/64000样本/256标量、无诊断PCM保存/上传；电平不是语音、权限或硬件故障诊断，也不自动重启。
6. **Stop同步释放物理轨**，flush后等待真实有界end/drain（默认180秒），再关socket/offscreen；迟到许可/连接不能重回capturing。共享collector只结束自己的轨，不complete他人会话；仅owned且本次由扩展创建且确认drain的会话才可自动complete。drain失败/创建不明保待处理，不伪装完成。
7. **关侧栏不会自动停offscreen**；请点Stop。tab关闭/源中断/权限撤回/上传失败/登录过期会停。SW重启核runtime contexts与session/track/source，只有匹配capturing可继续；孤儿/prepared/过期释放，不偷偷重采。offscreen到期计时不依赖侧栏常开。
8. 内容/策略Load→编辑/确认Save。Cancel/关闭/切scope只阻止后续本地工作，**不能保证已派发POST回滚或撤回已交付文件**。当前401先清匹配credential，资源403/404/410清当前私密scope，旧身份不能清新登录；409/不明写入需显式Reload，不后台重试。

## 内容、角色与策略

- **历史/人工CAS/检索**：owner+read前后fresh核验，保存额外edit。机器/人工历史各20行、独立前后游标、同片段pin与latest_human_edit基线；翻页保source/translation/reason草稿，Save只发变化字段、不覆写机器稿。历史变化409锁Save/翻页直至Reload；旧unpaged初次≤200行只兼容无分页，不再声称所有历史限200。检索每页50行。内容JSON≤8MiB/12秒、保存JSON≤64KiB，load token仅内存最多5分钟；正文/草稿/token不进status/storage/offscreen/log。见[内容](<contracts/extension-transcript-content-v1.md>)与[历史页](<contracts/transcript-history-pages-v1.md>)。
- **会话管理**：owner显式roles/glossary/retention卡，JSON≤1MiB/12秒、保存≤64KiB；本地/服务器idle且所有轨ended才mutation。session术语null继承、[]空覆盖，≤50对/80字符字段/4000总计，effective/hash只读、future_segments不重写历史；留存0..365以自身loaded版本CAS。到期policy metadata读取不依赖正文；立即到期成功保只读receipt、清caption/content/export，不追加正文GET误报保存失败。见[会话管理](<contracts/session-management-v1.md>)。
- **角色20行分页**：整页scope/pin/整数GET revoked/递增cursor验证，Previous/Next仅当前load token广告相邻边；成功轮换token但不延长原始300秒/auth/content最小期限。翻页保user/role/action与其他草稿，当前页同键重绑行CAS；页外expected_version0仍可能409，不是不存在证明。成功后重新确认，失败或Save冻结导航/Save直至Reload；旧token/cancel/timer不能清后继，普通poll不加载policy。新侧栏必须有合法paged元数据，不降级旧200行，见[扩展角色分页](<contracts/extension-role-pages-v1.md>)。
- **登录凭据**：与SID无关的显式50行Load/Refresh/Next，当前密码确认仅撤指定credential及其轨；不撤其他login/collector/invite。随机login ID不是认证设备；密码不进状态/重试/storage/log，编码临时内存不等于物理清零。错密码403不清账户，成功/冲突/不明后需Refresh，见[登录清单](<contracts/login-inventory-v1.md>)。
- **新轨准入**：read+control（非仅owner）显式Load/确认Pause/Resume；仅idle/全部ended的未完成会话。独立gate CAS，成功/409/不明均Reload；不延长时长/留存，不自动Start，不强停现有源，不声称live pause/handoff。见[准入门](<contracts/capture-admission-gate-v1.md>)。

## 导出与显式保存

TXT/JSON/SRT/VTT × machine/reviewed，fresh read+export/明确expiry与完整账号/租户/SID绑定。Worker一份≤8MiB、60秒内存receipt；≤5秒permit，32KiB顺序base64块，完整UTF8/MIME/length/version与SHA校验后最终fresh commit销毁receipt。正文不进storage/status/offscreen，无新增downloads/clipboard权限。

Save手势内支持时同步打开showSaveFilePicker，最终授权后写入；否则明确警告BlobURL/anchor由浏览器控制目录/命名/覆盖/手势阻止。Cancel尽力abort writer/revoke BlobURL，不能召回提供者已接受字节，不承诺local-only、原子新文件或无覆盖。未保存人审、partial和快译草稿不导出。见[扩展导出契约](<contracts/extension-transcript-export-v1.md>)；真实浏览器保存、SW睡眠/消息和提供者行为未验。

## 同步、恢复与隐私限制

每秒授权poll≤100事件，60秒/1000事件窗外显式snapshot resync；15秒及明确mutation补metadata，≤10000段、侧栏显示最近100段。不是SSE/WS fanout。临时原文与“机器快译 · 草稿 · 可修订”render-only，final优先、空投影清旧值、不影响durable/cursor/history/usage。快译默认关闭，启发式共同前缀不等于model stable；真实粤语质量/P95未验。

CAV1/ACK/credit/续签/drain共享实现中，ACK是易失入口接纳而不是ASR/MT完成。same-lease-v1默认关闭，协商后只修同连接/track/epoch/lease≤2秒/100帧、最多3次；不含断线/30秒/跨进程无损恢复。创建仅用户显式重试同内存key，24小时后拒绝猜建。创建结果不明只存RUN标记不存key/body/token；SW重启丢key后creation_recovery_required，Stop不误complete，需先核对服务端资源。见[补帧](<contracts/same-lease-audio-replay-v1.md>)、[创建幂等](<contracts/creation-idempotency-v1.md>)、[数值诊断](<contracts/numeric-input-diagnostics-v1.md>)、[草稿](<contracts/draft-translation-v1.md>)与[输出配置](<contracts/audio-output-profile-v1.md>)。

合法PCM会经网络和有界worker缓冲，不能称为设备内离线处理；服务端不保存原音录音对象，但SQLite保存定稿/修订/账户/metadata。默认候选30天、可配0..365；**0天仍写SQLite且完成后60秒宽限，不是纯RAM**。local_sqlite_content删除不涵盖WAL/空闲页/备份/对象存储/下载或提供者副本；地区、法务、完整删除治理未齐。见[留存](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/retention.py>)与[整改状态](<docs/remediation-status.md>)。

## 构建与纯源码测试（命令已读配置，本次未执行）

预备已有Node22+；无npm安装或远程脚本步骤。从仓库根：

```sh
node tooling/build.mjs --app chrome-extension
node --test tests/extension/*.test.mjs
```

[协调构建](<tooling/build.mjs>)先调[本端构建](<apps/chrome-extension/build.mjs>)复制src到`apps/chrome-extension/dist`，再独立发布共享audio/protocol/stream/session-state等；单跑本端copier不足以补齐clean build的shared。manifest不等于独立package.json；包无CDN，缺shared时拒采。

完整main检出可另运行统一源码检查（组件投影没有跨客户端全套代码，不能承诺可跑check-all）：

```sh
node tooling/code-check.mjs
```

[扩展测试](<tests/extension>)使用mock Chrome/MediaStream/WebAudio/strict DOM，证明范围仅源码逻辑与夹具，不是真实扩展已加载。此文档轮未执行上述命令，历史测试计数及未完成项以[实施状态](<docs/implementation-status.md>)为准。未来加载/运行需独立授权；当前NON-MODEL Web演示不扩大为tab/mic采集许可。

## 已知缺口

真实Chrome许可/回放/回声、SW休眠恢复、键盘/IME/读屏/响应布局、文件提供者/下载、实际网络与粤语ASR/MT/长时质量未验。完整组织成员邀请/同意、tenant术语写入、工作区/会话全分页、删除治理、神经VAD/短回听/完整分层诊断、完整事件fanout/跨连接恢复及商店发行仍未完。四原生端仍not_built，无已验证EXE/DMG/APK/IPA，不用静态扩展ZIP冒充真实端到端产品验收。
