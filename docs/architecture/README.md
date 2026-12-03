# 架构：六端独立、服务端授权、定稿与临时投影分离

[English](<README.en.md>) · [文档导航](<../README.md>) · [实施状态](<../implementation-status.md>)

> 本页说明 **0.36.0 实际源码和契约**，不是已部署架构、性能承诺或六端验收。四端原生仍 not_built；默认模型 disabled。当前任务的 NON-MODEL 页面演示不改变这些边界。全部 T01–T30 保留，98 项需求产品验收数仍为 0。

## 1. 所有权与部署边界

| 层 | 独立所有权 | 不能推导的结论 |
| --- | --- | --- |
| 六个 App | 各自入口、许可声明、采集、配置、构建与输出 | 某端 build 不代表另一端已 build；共享向量不代表原生编译成功 |
| 共享 packages | CAV1、音频基础、流客户端与会话状态；根构建器分别发布到 Web／扩展 | 不允许 App 互相 import 私有源码、权限或 dist |
| API | 身份／当前租户、会话／音轨授权、SQLite 内容、计量及有限编排 | 单进程本地 pilot，不是完整 SaaS、分布式 HA 或完整 PRD 状态机 |
| 私有 inference worker | 独立 ASR／MT 适配、固定资产与用途审批、容量限制 | 不访问声卡，不自动下载／猜选／复制模型，不以 mock 替代未就绪 provider |
| 已选 MT 上游 | 显式配置并经现有本地资产政策允许的服务 | worker 不自动启动它；远端服务资产认证与生产治理未实现 |

main 上的代码入口：[六端 apps](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/apps>)、[共享 packages](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/packages>)、[API](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/app.py>)、[推理 worker](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/inference-worker/README.md>)、[根构建器](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/build.mjs>)。

## 2. 源码数据流

~~~mermaid
flowchart TB
  subgraph Clients[访客客户端：明确许可与 Start]
    W[Web：mic / 独立只读 viewer]
    E[Chrome MV3：tab 与独立 mic]
    N[Windows：选定 WASAPI mic / render]
    M[macOS：AVAudioEngine / ScreenCaptureKit]
    A[Android：AudioRecord mic / 前台服务]
    I[iOS：AVAudioEngine mic]
  end
  S[共享协议 / 音频基础 / 流客户端 / 状态]
  S -. 构建时分别发布 .-> W
  S -. 构建时分别发布 .-> E
  W --> G
  E --> G
  N --> G
  M --> G
  A --> G
  I --> G
  G[API：身份 + 当前 tenant + 会话权限 + 短期音轨 grant]
  G --> F[CAV1 / WSS：授权、格式、seq/PTS、credit]
  F --> P[phrase 或显式 approved online ASR]
  P --> D[(SQLite：定稿 / 历史 / 人审 / 有界事件 / 用量)]
  P -. online partial，仅内存 .-> V[可替换临时投影]
  D --> T[独立 MT 阶段：定稿翻译]
  T --> D
  V -. 默认关闭的候选快译 .-> Q[独立可修订 translation_drafts]
  D --> R[授权快照 / events / 历史 / 检索 / 受控导出]
  V --> R
  Q --> R
  R --> Clients
~~~

图中 ASR／MT 是源码路径，不表示当前加载模型或正在运行。服务器只处理已授权客户端上传的数据，绝不打开或枚举服务器音频设备。Web 只读 viewer 不经过采集路径；Windows 的 render-loopback 不是按会议进程隔离，移动端也不具备通话／跨 App 通用采集。

## 3. 音频与短期 grant

根据 [CAV1 实现](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/packages/protocol/src/protocol.mjs>)和 [API 契约](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/api-v1.md>)：

| 项目 | 源码约束 |
| --- | --- |
| 输出 | 有符号 PCM16 little-endian、mono、16000 Hz |
| 帧头 | 恰为 40 字节，网络大端；CAV1、v1、flags0、epoch u32、seq u64、pts_samples u64、sample_count、payload_length、reserved0 |
| 完整二进制消息 | 1..3200 samples，最多 200 ms／6440 字节；ready.max_batch_ms 仍为 100，具体客户端常规帧可更短 |
| 时间轴 | 首帧 seq=0／PTS=0，严格连续；JSON seq／PTS 用十进制字符串，不能丢入浮点数 |
| 输出配置 | 六端请求 cav1-pcm16le-mono16k-v1，校验精确七字段 descriptor 后才 ready／上传；配置协商不证明设备、真实采样率或声学质量 |
| grant | 音轨创建／续签的实际有效秒数为正且不超过 300；必须处理 299 等实际剩余值，不能强制恰等于 300 |
| 握手 | 精确 Host／Origin 与首条 authenticate；身份绑定在音轨、原始凭据摘要、用户、tenant 和原始 Origin 上；不把 token 放 URL／日志／localStorage |
| 流量 | ready 的 2 秒 credit 是 ACK 水位下的绝对剩余额度，不是每个 ACK 叠加 token；有界缓存及重复帧去重 |
| ACK | volatile-realtime-buffer 接纳，不是模型完成、磁盘音频持久化或进程崩溃后可恢复 |

续签先通过原凭据／原 Origin 的 REST 得到 pending token，再在**同一 WSS**发送 reauthenticate 并接收确认；仅调用 REST 不延长运行流。不复活过期／已撤销 grant；同连接续签不换 epoch／租约 generation。远程音频要求 WSS，loopback WS 仅用于明确允许的本地开发，不代表生产 TLS 已验。

[当前上传鉴权](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/streaming.py>)反复检查实际凭据有效性、active_tenant、membership／capture、内容到期与租约；“创建时有权限”不能替代“现在有权限”。换 workspace 使该凭据的旧 writer 失效，不误停同会议其他人的 collector。正常 Stop 先停源，再有界 flush／ACK／end／drain；安全撤权则使 generation 失效、取消队列并抑制迟到私密结果，不能把正常 drain 语义用于撤权。

## 4. phrase、online 与默认关闭选项

- **默认 phrase：** Nano 离线分句适配；API 的能量分段不等于神经 VAD／连续解码。ASR 定稿先提交，再进入独立 MT；翻译失败保留原文。
- **显式 online：** 只有 CAV_ASR_MODE=online 且匹配的已获准 profile／worker 正向 ready 才宣告 streaming_asr／partial_captions。无自动 Nano fallback；尚无实际获准并验证的粤语在线模型、质量或 P95 结论。
- **可选快译：** CAV_ONLINE_DRAFT_TRANSLATION 默认 0，需显式 online。观察前缀／最大等待只是候选启发式，不是模型确认的 stable 语义。每段至多四次、间隔至少一秒，使用独立易失草稿；定稿优先，已运行 provider 不保证可抢占。
- **可选重放：** CAV_AUDIO_GAP_REPLAY 默认 0，浏览器请求并得到同租约协商后才生效；同 socket／track／epoch／lease 与原识别上下文中最多 100 帧／32000 samples／2 秒、每连接最多三次。不是断线、跨进程、30 秒窗口、原生端或无损恢复保证。

worker 默认 ASR／MT 都 disabled，缺 key、审批、依赖或真实 ready 就返回 not_ready，不能造字幕演示。私有阶段各一个实际工作槽，HTTP 超时／取消不代表原生模型线程已停止；槽位保留到线程真正完成。参见 [worker 配置](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/inference-worker/inference_worker/config.py>)、[公共 online](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/public-online-pipeline-v1.md>)、[draft](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/draft-translation-v1.md>)、[replay](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/same-lease-audio-replay-v1.md>)。

## 5. 数据域：不要把临时字当历史

| 域 | 存储／版本 | 对用户的承诺边界 |
| --- | --- | --- |
| 机器定稿 | SQLite 与 append-only 机器历史；source revision 和后续翻译 revision 分离 | ASR 先 commit；MT 不覆盖新的 source；是可导出内容，不是已验证识别质量 |
| 人工修订 | 独立 human_edit_version，changed-only CAS、append-only 历史 | 不改写机器稿；409 保留可复制草稿并明确 Reload，无自动覆盖 |
| partial_segments | 当前 track 的内存 replace-only 投影 | 缺失／空即清、已知 final 优先；不入历史／搜索／人工稿／导出／持久游标／计费 |
| translation_drafts | 独立临时集合，绑定当前原文 revision、时间与字面前缀 | 固定“机器快译／草稿／可修订”标签；rewrite／final／Stop／撤权清除；不入持久内容域 |
| 事件游标 | 授权有界轮询，60 秒／1000 事件窗口 | 过窗明确 snapshot resync，不是 SSE／WS fanout 或音频恢复；普通瞬态失败不必有持久事件 |
| 唯一接纳采样用量 | 收据与伪名 UTC 日聚合账本 | 不重复计量相同帧；不是成功识别、财务账单或完整支付／补偿系统；删会话不删聚合 |

Web／扩展消费有界增量，四端原生用事件变更触发真实快照；quiet 不是新的采集授权。所有客户端的身份／workspace／session 变更必须先清私密投影并使旧回调失效。客户端取消不保证撤回服务器已提交 mutation 或召回已下载副本。

### 历史、字面检索、导出与留存

六端有显式内容入口源码：机器／人审历史分别 20 行 keyset 分页，携带同 segment 的历史 pin 与独立游标；pin 改变返回 409，保草稿、明确 Reload，不混页。owner 字面检索不是正则全文智能检索。导出为 TXT／JSON／SRT／VTT × machine／reviewed，基于一致快照与 X-Result-Version；未保存人审草稿、partial 与快译草稿不导出，字幕时间码不是逐词对齐。

非 Web 端有受控下载／显式保存源码，受实际字节预算、格式／摘要、当前权限与 scope 检查约束；原生保存／提供者及真实 Chrome 下载行为尚未平台验收。默认 30 天留存是 pilot 候选；0 天是完成后 60 秒 TTL，不是纯 RAM／零磁盘。删除回执仅 local_sqlite_content 逻辑删除，不涵盖物理 WAL、备份、下载副本、模型资产或云区域治理。

依据：[内容契约](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/content-workspaces-v1.md>)、[历史分页](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/transcript-history-pages-v1.md>)、[原生草稿](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/native-translation-drafts-v1.md>)。

## 6. 角色、当前租户与管理表单

| 角色／凭据 | 能力 | 不包含 |
| --- | --- | --- |
| Session owner（仍须 active membership／当前 tenant） | 会话读、capture、control；角色／术语／内容编辑、导出和删除按各路由约束 | 不能绕过到期、状态、版本、容量或模型 ready |
| viewer 成员 | 会话 read | 不采集、控制、编辑或导出 |
| collector 成员 | read + capture，自己的 credential-bound track | 不因采集成为 owner；Stop 不 complete 别人会议 |
| controller 成员 | read + control | 不因控制可上传、编辑或导出 |
| org_admin | workspace 成员管理／tenant 术语写入 | 不自动得到成员会议正文或 owner 权限 |
| 邀请 viewer grant | 独立受限会话快照／事件读取 | 无 workspace 目录、track、renew、export 或 mutation |

[Access 实现](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/access.py>)和服务端当前权限是边界，UI 显隐不是授权。Web 使用 HttpOnly／SameSite Cookie 与内存 CSRF；扩展 bearer 只留 Worker／TRUSTED_CONTEXTS session；原生 bearer 只在内存。精确 Origin、Host、当前 tenant 与每次读写重授权保持独立。登录凭据 ID 不是认证物理设备；SSO／verified signup／密码找回／账号删除仍未完成。

### 管理角色分页与期限（0.33–0.36）

1. Web 成员／角色、扩展及四原生 session-role 卡都显式 Load／Previous／Next；只保存当前 **20 行**，不自动随轮询／输入读取，不累积访问过的所有页。成员治理并非已跨六端齐备。
2. after 是 canonical safe-decimal 字符串，directory_version 是一致性 pin；Previous 到 0 仍带 pin。整页 scope／行／游标验证后才替换，目录变更 409 要明确 Reload，不混页。服务端 pin 每页 O(n)，100000 行／32 MiB scan／1 MiB response 是准入限额，不是性能 SLO。
3. 行 CAS 与目录 pin 不同：保存使用**当前页同 user+role 行**的版本；新／页外目标用 expected_version=0，**0 不证明不存在**，需要先定位／加载，已存在页外行可以正常冲突。
4. 翻页保留用户／角色／动作及其他卡草稿；成功新页重绑当前行、重置确认。失败、冲突、保存成功或结果不明后按契约阻止继续 Save／导航，直到明确 Reload；不隐藏 GET，不自动重发 POST，不乐观改权限。
5. 扩展和原生的 loaded capability 维持**最初最长 300 秒**及更早已知 content 到期；翻页轮换 token／对象不续期。扩展另受 auth 到期；macOS 使用原有 bearer 到期，其他原生不虚构本地 auth TTL。当前服务端 401 始终有最终权威。
6. 0.36 在 Android／macOS fresh 授权 GET 后、角色 POST 真正派发前再核原期限，保更早已知 expiry。合法期限内派发的 POST 仍可能晚到／已提交；有效只读回执可保留并要求 Reload，**不是服务器回滚保证**，也不把各端回执期限策略说成完全相同。

依据：[管理页](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/management-directory-pages-v1.md>)、[扩展页](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/extension-role-pages-v1.md>)、[原生页](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/native-role-pages-v1.md>)与 [0.36 实施说明](<../implementation-status.md>)。

## 7. 运行许可、安全默认值与剩余工作

[API Settings](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/settings.py>)强制 loopback bind、精确 origins／hosts；默认 inference、online draft、gap replay 与 native no-Origin 放行均关闭。[示例环境](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/.env.example>)不含真实密钥。[启动入口](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/__main__.py>)的 CANTO_RUNTIME_AUTHORIZED=1 只防误启动，不授予录音／模型／演示权限。模型还需双文档独立摘要、指定用途／profile、绑定资产与未到期审批；这些技术检查也不替代法务商用许可。

源码仍缺或未验证：完整组织治理／邀请同意、稳定语义／模型分层与真实粤语质量、原生编译／设备／签名／商店、真实会议／声学／弱网／长期性能、完整状态机／SDK／fanout／断线跨进程恢复、支付对账、备份／账号删除、生产 TLS／KMS／告警／HA、完整 SBOM／CVE／许可证审查。以 [T01–T30](<../remediation-status.md>)和[98 项台账](<../implementation-ledger.md>)逐项继续，不批量升级状态，不把全部剩余工作归因于“禁止运行”。

本页图表仅 Markdown／Mermaid 源码说明，未为此运行浏览器、导出图片、启动服务、采集音频、读取模型或调用原生工具链。
