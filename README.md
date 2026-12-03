# API · 会话、授权与字幕内容

**独立回环工作区 pilot · 0.36.1 · 默认推理禁用**

**简体中文** | [English](<README.en.md>) · [项目首页](<README.md>) · [worker](<services/inference-worker/README.md>) · [API 契约](<contracts/api-v1.md>)

![实际Web管理页](<docs/media/screenshots/admin-role-page-1.png>)

*服务驱动的实际 Web 管理界面，来自 NON-MODEL 演示；不是独立 API GUI，也不是生产运行证明。*

> **单进程 SQLite 工作区 pilot**，字幕与管理共享 Web 工作台。0.36.1 [Release 已公开](<https://github.com/copypasteltd/cantonese-realtime-translation/releases/tag/v0.36.1>)，含 6 项资产；当前源码检查 **3098 项断言**。产品验收 **0/98**，四端原生 **NOT BUILT**；生产 SaaS、企业 SSO 与 HA 尚未完成。

## 职责与边界

[应用工厂](<services/api/app.py>)装配账户/租户 membership、会话 scope、音轨、观看邀请、术语、留存、内容历史/人审、检索/导出与事件轮询。导入工厂不启动 listener；显式测试 provider 只由测试注入，生产环境没有 MockProvider 开关。

**音频来自经过授权的访客客户端**；服务端不打开/枚举声卡、不录服务器麦克风，也不借 ToDesk/远程桌面声音代替访客音源。不导入 prototype 或 App 私有代码。私有推理 worker 与 MT 服务独立，默认不启动。

默认 **CODE BUILD ONLY**。持久 API、worker、音频、模型/真实 provider、原生 App、SDK 安装或编译均需明确授权；禁止 Docker/WSL/虚拟化。非模型页面演示仅限临时回环服务、内存数据库与页面媒体，不授予采集或推理权限。

## 源码检查与未来入口

在完整工程根目录，使用已经配置好的 **Python ≥3.12**；全仓前端/检查入口另需 **Node.js ≥22**。不要为阅读文档自动安装依赖。依据[基础锁](<requirements.lock>)、[服务声明](<services/api/requirements.txt>)和[离线安装契约](<contracts/offline-install-plan-v1.md>)，真实安装只允许在另行授权后使用精确、已审本地 wheel 工件及其独立摘要。模板不是许可；无普通 `pip install` 快捷承诺。

```text
# 无监听端口、临时 SQLite、显式夹具 provider；不启动模型
python -B -m unittest discover -s tests/api -p "test_*.py" -v

# 仅 main 完整树：静态构建及无服务测试的统一入口
node tooling/code-check.mjs
```

以下为**明确运行授权后**的实际入口：

```text
# 先由操作员在进程环境中设置 CANTO_RUNTIME_AUTHORIZED=1
# 推理默认关闭；可显式保持 CANTO_API_INFERENCE_ENABLED=0
python -B -m services.api
```

[模块入口](<services/api/__main__.py>)在缺少精确 `CANTO_RUNTIME_AUTHORIZED=1` 时先退出；一个 Uvicorn worker，默认 **127.0.0.1:18930**，拒绝非回环 bind。环境 flag 只是防误启锁，既不是人的运行许可，也不是 ASR 模式或模型资产批准。`CAV_WEBDIST` 可挂载已构建 Web 静态目录，`/view` 使用同一壳；不启动另一个生产后台。

<details>
<summary>非模型页面演示工具与媒体来源</summary>

[专用演示工具](<tooling/demo_site.py>)使用内存数据库，硬禁用 provider 并拒绝采集准入；普通 API 使用持久 SQLite。演示仍需明确授权与已有 Web/扩展静态构建：在进程环境设置 `CANTO_DEMO_AUTHORIZED=1`，从工程根目录执行 `python -X utf8 -B -m tooling.demo_site --authorized-demo --host 127.0.0.1 --port 18780`。工具不构建 App；合成正文不是识别/翻译结果，命令不是媒体证据，来源见[媒体索引](<docs/media/README.md>)。

</details>

## 环境配置

以[不可变 Settings](<services/api/settings.py>)为准；无自动 dotenv 发现或公网上线模式。

| 环境变量 | 默认值 / 约束 |
| --- | --- |
| `CAV_API_DB` | `services/api/data/pilot.sqlite3`；普通 API 是持久 SQLite，不是 RAM-only |
| `CAV_API_HOST` / `CAV_API_PORT` | `127.0.0.1` / `18930`；仅回环 |
| `CAV_API_ALLOWED_HOSTS` | 默认精确 bind authority，含端口；逗号分隔精确值，无通配/后缀匹配 |
| `CAV_WEB_ORIGINS` | `http://127.0.0.1:18930`；精确序列化 Origin |
| `CAV_CLIENT_ORIGINS` | 空；扩展/其他客户端另行配置精确 Origin |
| `CAV_ALLOW_NATIVE_CLIENTS` | `0`；显式 `1` 只允许无 Origin bearer，绝不允许无 Origin cookie |
| `CAV_COOKIE_SECURE` | `0` 仅适于本地 HTTP；未来 HTTPS 需 `1`，不自动配置 TLS |
| `CAV_LOCAL_PILOT_REGISTRATION` | `1`；个人租户本地注册，不是 verified public signup |
| `CAV_MAX_CONCURRENT_TRACKS` | `8`，可配 1..64；created/active/draining 均占容量 |
| `CAV_MAX_OWNER_TRACKS` | `2`，可配 1..16；同上传者跨工作区/会话；单会话仍最多 2 轨 |
| `CAV_MAX_SESSION_SECONDS` | `7200`，可配 1..7200；首轨起墙钟与每轨时间线 |
| `CAV_READINESS_CACHE_SECONDS` | `2`，大于 0 且最多 5 秒 |
| `CANTO_API_INFERENCE_ENABLED` | `0`；接受旧别名 `CAV_INFERENCE_ENABLED` |
| `CAV_INFERENCE_URL` | `http://127.0.0.1:18931`；精确回环 origin，无凭据/查询/fragment |
| `CAV_INFERENCE_KEY` | 启用推理时必需；仅私有服务头，不回显/记录 |
| `CAV_ASR_MODE` | `phrase`；`online` 需明确匹配已批准且正向 ready 的 online worker |
| `CAV_ONLINE_DRAFT_TRANSLATION` | `0`；另行启用的在线候选快译，不是稳定语义/质量门 |
| `CAV_AUDIO_GAP_REPLAY` | `0`；只有启用且客户端正向协商才补帧 |
| `CAV_WEBDIST` | 未设；可选已构建 Web 根目录 |

Settings 内固定默认：cookie 12 小时、client bearer 1 小时、viewer 15 分钟、stream token 300 秒，HTTP body 读取 5 秒、terminal drain 180 秒。部分测试可缩短 Settings 内 TTL；这些不是新的环境变量。队列、semaphore 与 readiness 都是进程内状态，不是分布式容量保证。

## Readiness：可访问不等于可转录

- `GET /health` 返回 `ok`、`status`、`provider_ready`；`ok:true` 仅表示接口可响应。默认应是 `status:"not_ready"` / `provider_ready:false`。
- `GET /v1/capabilities` 返回实际 provider/profile、模式和限额。Disabled provider 始终未 ready，创建音轨返回 **503 `inference_not_ready`**，不回填假字幕。
- [有限缓存](<services/api/providers.py>)是 single-flight，miss 等真实健康结果，失败覆盖为 false；观察到 ASR 失败会失效 ready。没有 stale-while-error。成功观察最多可能老于当前配置 TTL，不保证下一次推理成功。
- ASR 经私有 `X-Inference-Key` 转发 PCM16LE/16k/mono 到 `/v1/transcribe`；MT 转发 source JSON 到 `/v1/translate`。HTTP 客户端 `trust_env=False`，不继承代理；本次源码/夹具检查不是真实 provider 请求。
- Enabled worker 还需[两个独立固定摘要文档与用途批准](<contracts/model-asset-policy-v1.md>)、精确资产/hash、profile、未过期批准；技术校验不是法务商用认证。缺失或失效保持 not_ready。

## 身份、工作区与角色

[授权模块](<services/api/access.py>)在每次读写复核当前凭据、**selected tenant + active membership** 和 session scope。组织管理员不自动获得成员会话内容；非 owner 投影去掉用量、client_instance、owner/tenant ID 和原始人审作者元数据。

| 会话角色 | 权限边界 |
| --- | --- |
| owner | 隐含 owner 权利，管理角色/内容/导出/删除；不经角色表授予 |
| viewer | read；不能上传、编辑、导出、续签或控制 |
| collector | read + capture；仅自己的原始凭据/Origin 绑定音轨可上传/续签 |
| controller | read + control；可完成会话/控制新轨准入，**没有 capture** |
| 邀请 viewer | 独立限定会话 grant；不能借邀请换取账户/管理权限 |

密码 salted scrypt N=16384/r=8/p=1，最短 12 字符。cookie 为 HttpOnly/SameSite=Strict；cookie 写入需精确 Web Origin + `X-CSRF-Token`。bearer 写入需配置 client Origin，或显式 native 无 Origin 模式。令牌以 hash 存 SQLite，不放查询 URL、日志或 localStorage。

**撤销的范围不同：** 普通 logout 只撤当前登录凭据，但停止该用户所有 created/active 自有轨，不误停同会话他人的 collector；其他独立登录仍有效。指定登录撤销仅停止绑定该凭据的轨，保其他登录与邀请；清单不是物理设备认证。改密/revoke-all 需当前密码，撤全工作区本人凭据、音轨与本人 owned 会话观看邀请，保同伴和正文。安全响应不发迟到 Cookie 删除头，防误删后继登录。详见[账户安全](<contracts/account-security-v1.md>)和[登录清单](<contracts/login-inventory-v1.md>)。

HTTP/WS 的 Host 必须单值、精确含端口；Origin 同样精确，localhost 和 127.0.0.1 不自动互认。CORS 不绕过 Host。JSON body 最大 **65536 字节**，有限读取时间、UTF-8/identity encoding、深度≤32，拒绝重复键、NaN/Infinity、额外字段和类型强转。错误固定为 `{error:{code,message,retryable}}`，不回显提交值、异常或秘密。[安全中间件](<services/api/security.py>)设置 no-store、nosniff、no-referrer、DENY 以及 self-only CSP，不含 unsafe-inline/unsafe-eval；实际浏览器兼容仍需授权验证。

## 音轨传输与停止

完整[协议契约](<contracts/api-v1.md>)；实际[流管理](<services/api/streaming.py>)。

1. 明确创建会话/音轨并获得短期 grant；首次连接内 authenticate 最多 5 秒。生产 WSS 与证书未部署验收，本地 WS 不证明 TLS。CAV1 头 **40 字节**，PCM16LE/mono/16k，采样数 1..3200；最大完整消息 **6440 字节**，控制 JSON 独立限 **2048 UTF-8 字节**。seq/PTS 为字符串，epoch、连续性、uint64 溢出与重复字节均检查。
2. 信用是 ACK 水位下**最多 32000 采样 / 2 秒的绝对剩余额度**，不是可累加令牌。ACK durability 为 `volatile-realtime-buffer`，不承诺 ASR 完成或重启可恢复。唯一接纳采样与 receipt 同事务计量，重复帧不重复计费。
3. 令牌默认 **300 秒**；共享客户端按实际 TTL 80% 续签，满 TTL 约 **240 秒**。`POST .../tracks/{tid}/renew {}` 必须同原始凭据 hash/Origin、当前租约与权限。只签 pending replacement 不延长连接；原 WS `reauthenticate` 后收到 `stream.reauthenticated` 才生效，不改 epoch/generation、不复活过期授权。重连的新租约不等于识别上下文恢复。
4. Stop 先停本地源，再 end/drain；普通到期可能有界完成已接纳工作。安全撤权则失效 generation、清/取消队列并抑制迟到结果，不向已撤权连接 drain 私密结果。底层 native 模型线程可能继续占槽直至真正完成，不能声称已杀计算。
5. session 是 idle/live/draining + completed，不是完整未来状态机。默认全局 8、同 owner 2、同会话 2 轨；created reservation 和 draining 占容量。原子准入与时长上限 7200 秒；无心跳回收≤15 秒。

[默认关闭的补帧](<contracts/same-lease-audio-replay-v1.md>)仅同连接/租约/epoch 正向协商后使用原缓存，最多 **2 秒 / 100 帧 / 32000 采样**、每连接 3 次。不是断线、30 秒、跨进程或跨 epoch 恢复，不是无损保证，四端原生未接该补帧能力。

[Stop-first 准入门](<services/api/capture_gate.py>)由 read+control 使用独立 CAS；全部轨结束且 idle/incomplete 后才暂停/恢复**新音轨**。不强停 peer、不延长留存/时长、不改 session state；恢复后仍须新 Start 与真实授权读取。六端有源码，原生未编译；不是运行中暂停/交接。

## 分句、在线与快译

默认 `phrase`：10ms RMS 能量窗，至少 200ms speech，700ms 静默或 12 秒切句，**不是神经 VAD/流式解码**。phrase queue 3、MT queue 3；每轨各 1 worker、全局 ASR/MT semaphore 各 1，两个阶段可以并行。拥塞有界，MT 拥塞保原文并标 skipped_backpressure；final 原文先提交，翻译失败不抹原文。

显式 `online` 使用[独立 transport](<services/api/online_transport.py>)/[pipeline](<services/api/online_pipeline.py>)和获准私有在线 worker；无自动 Nano fallback/retry。partial 仅易失 per-track 投影；不写 durable cursor、历史、检索、人审、导出或计费。final 以实际 source_revision 提交，再做 MT。非零 seq/PTS 不能靠新的 recognizer 续接。现有本地 supervisor/preflight 仍只配置 Nano phrase；没有自动在线部署或已选定/批准/测试过的粤语在线模型。

[快译候选](<services/api/draft_candidates.py>)/[调度](<services/api/draft_translation.py>)需显式 online + 独立开关，按重复前缀/最大等待，每段最多 4 次、至少间隔 1 秒，只竞争空闲 MT，final 等待优先。**已运行调用不可抢占**，final 仍可能等待。草稿独立绑定原文 revision/prefix，fixed“机器快译草稿·可修订”标签，rewrite/final/Stop/revoke 清除，不入历史/导出/用量；未协商 native WS 不收到新增控制，四端已有独立 snapshot-only 草稿显示源码但未编译。它不是 stable span、快/质量模型分层或质量/P95 验收。

## 内容与管理契约

- [内容](<services/api/content.py>)：owner 机器/人工历史、append-only 人审 CAS、literal 检索；machine/reviewed TXT/JSON/SRT/VTT 读取同一快照，最多 10000 段，`X-Result-Version` 绑定结果。旧 TXT/JSON export 兼容；字幕时间码非 word alignment。
- [历史分页](<services/api/history_pages.py>)：机器/人工每页 1..20，history_version + canonical keyset，latest_human_edit 独立基线；变化 **409** 不混页。六端源码已接，真实大历史与持续修订体验未验。
- [目录分页](<services/api/management_pages.py>)：members/roles opt-in 1..20，Web 明确 Previous/Next；六端角色 UI 使用 20 行。目录 pin 不是行 CAS/权限。保存成功、冲突、不确定结果或页失败后明确 Reload，不隐藏重读/自动重试；翻页保输入、不延长原始期限，0.36 Android/macOS POST 前复核该期限。pin 每页 O(n)，100000 行/32MiB 扫描和 1MiB 响应仅准入预算，不是 SLO。
- [术语](<services/api/glossary.py>)：tenant/session 版本、继承/空覆盖、50 条/4000 字符；段入队固定，作为不可信 user JSON 传 MT，不是系统指令。保存只影响 future segments。
- [事件](<services/api/events.py>)：授权轮询，60 秒/1000 事件窗口、每页≤100；过窗用 snapshot resync。Web/扩展每秒读取、15 秒补元数据；原生只做事件变更触发真实快照，不是完整增量合并。不是 SSE/WS fanout。目录整批返回前再次授权，后续 await 中撤权的早行不能泄漏旧正文。
- [创建幂等](<services/api/idempotency.py>)：24 小时 user/tenant/route/body 绑定，hash-only receipt/删除墓碑；仅原始未连接 created track 可恢复同 token 与剩余 TTL。固定内存键、无自动重试；不是全时间 exactly-once、支付保证或跨重启客户端恢复。

Web 管理在原工作台内；扩展与四端原生有会话 owner 角色/术语/留存源码。非 Web 组织成员管理、tenant 术语写入、完整工作区/会话目录分页、邀请同意与完整删除治理仍未齐。原生 **NOT BUILT**，harness 不证明实际 Chrome MV3、权限、保存或编辑器验收。

## 留存、删除与计量

[留存](<services/api/retention.py>)默认 30 天候选，可配 0..365；**0 天为完成后 60 秒宽限，不是纯 RAM/零 SQLite/立即物理擦除**。过期拒绝正文、events、历史、检索、导出、术语和音频准入；owner 的有限 retention 元数据可在到期后读取，不构成正文授权。缩短旧会话留存可能立即到期，成功回执须清正文而不是误报保存失败。

删除级联本地正文、历史、邀请、角色/会话术语；创建幂等的 hash-only 删除墓碑在其 24 小时窗口内保留，不重新创建正文。删除回执仅 `local_sqlite_content`，不覆盖 WAL/free pages、备份、已下载文件、对象存储或供应商副本。默认不持久原音。[Store](<services/api/store.py>)单独的用量 ledger 保留 owner+tenant 派生 hash/UTC 日/聚合唯一采样，不含标题、正文或原音，删会话不删聚合。它是伪名化而非匿名化，不是付款账单；账户/聚合删除、保留政策和财务对账未完成。

## 证据与运维缺口

当前[保留检查报告](<artifacts/code-check/summary.json>)为 **3098** 项断言（Node 903 + Python 2179 + Windows 源码 9 + macOS 源码 7），生成于 **2026-12-03T02:43:31.299Z（UTC）**。无监听 ASGI、临时 SQLite、mock WS/provider 和源码断言仅验证合同；本次文档编辑未重跑测试。[发布核验](<docs/releases/v0.36.1-verification.json>)记录 0.36.1 已公开及 6 项资产的下载摘要。既有 Starlette/httpx 弃用 warning 不通过临时装包掩盖。

尚无生产 HTTPS/WSS/证书、verified signup/密码找回/SSO、完整组织策略、区域/备份擦除、持久音频恢复、分布式 worker/HA、完整不可篡改审计、真实 CPU/GPU 容量、Cantonese 质量或 P95 认证。许可证未决定，模型许可不继承软件包许可。见[实施状态](<docs/implementation-status.md>)、[T01–T30](<docs/remediation-status.md>)、[更新记录](<CHANGELOG.md>)；产品验收保持 **0/98**。


<details>
<summary>分支维护与定向检查</summary>

> Publication branch: **server**. Canonical monorepo paths are retained; other apps/services are omitted. This is code-build-only, not a running/signed/accepted release. Root npm test, npm run build and check:all refer to the full main checkout and are NOT projection-wide validation commands. Use only targeted commands below; shared support/tests may still reference main-only targets.

```text
python -B -m unittest discover -s tests/api -p test_*.py
```

</details>
