# Web 工作台｜粤语实时字幕 · v0.36.1

**简体中文** · [English](<README.en.md>)

在同一个 HTML/CSS/ESM 工作台采集获准的浏览器麦克风、观看双语字幕并管理会话。

![Web 工作台显示合成双语字幕](<docs/media/screenshots/web-workbench.png>)

真实 Web 页面截图；使用内存合成数据的 NON-MODEL 演示，非 ASR 识别结果。

[下载 v0.36.1](<https://github.com/copypasteltd/cantonese-realtime-translation/releases/tag/v0.36.1>) · [画廊](<docs/media/README.md>) · [构建](<#构建与源码检查>) · [权限](<#真实数据流与权限>) · [实施状态](<docs/implementation-status.md>)

**状态：** 已发布源码与静态构建；真实音源、模型质量和生产部署尚未验收。

## 工作台内的管理界面

![工作台内的术语与留存管理控件](<docs/media/screenshots/admin-overview.png>)

真实 Web 控件与合成数据；管理功能就在同一个工作台内。

![工作台内的成员与会话角色目录页](<docs/media/screenshots/admin-role-page-1.png>)

角色页中的账号为合成数据；展示页面渲染，不代表 ASR 或生产权限验收。

![使用内存合成数据的 Web 管理演示](<docs/media/gifs/web-admin-demo.gif>)

无声 NON-MODEL 预览，4× 加速；来源与录制边界见画廊。

## 真实数据流与权限

```text
访客明确开始 → 浏览器麦克风 → AudioWorklet / 单声道 16 kHz PCM16LE
  → CAV1 + WSS → API 验证账号/租户/会话/音轨 → 显式配置的识别/翻译 worker
  → 持久定稿 + 易失原文/快译草稿 → 授权快照/事件轮询 → 工作台或只读观看页
```

音频来自**被授权访客的客户端**；服务器不打开、枚举或代录声卡。ToDesk 只是远程操作工具，不是音源、传输协议或本项目的采集后端。Web 当前只有麦克风路径，没有桌面会议全系统音频；浏览器标签页声音请查看独立扩展，桌面 loopback 属于原生端。

| 角色 | 会话能力（仍由服务端逐请求核验） |
|---|---|
| owner | 会话所有者权限；内容管理、编辑、导出仍使用对应能力检查 |
| viewer | read，只读 |
| collector | read + capture，只上传自己获准的音轨 |
| controller | read + control，**不自带 capture**；若另有 collector 授权则单独计算 |
| org_admin | 工作区管理身份，不自动获得会议正文、采集或 owner 权限 |

普通账号使用同源 HttpOnly Cookie 与内存 CSRF。只读 `/view` 清除邀请 fragment 后兑换内存 grant，移除采集/管理控制，不加载工作区或导出；邀请不放入请求 URL 或日志。默认服务端仍为 phrase 分句；online、partial 和快译必须由实际获准且 ready 的配置提供，not_ready 拒绝采集而不是伪造字幕。

## 源码地图

本端独占前端实现，不依赖其他 App 的私有源码或远程前端脚本。

| 路径 | 职责 |
|---|---|
| [工作台入口](<apps/web/src/app.mjs>)、[页面](<apps/web/src/index.html>)、[样式](<apps/web/src/styles.css>) | 登录/观看/会话、采集编排与各管理面板挂载 |
| [采集状态机](<apps/web/src/core.mjs>)、[音轨准备](<apps/web/src/capture-stream.mjs>) | 同步停源、scope 隔离、绑定 SID/TID 的续签和有界 drain |
| [API](<apps/web/src/api.mjs>) | 同源 /v1、CSRF、只读 grant、15 秒超时及外部取消 |
| [管理请求](<apps/web/src/management-client.mjs>)、[管理面板](<apps/web/src/management-panel.mjs>)、[目录页模型](<apps/web/src/management-directory-pages.mjs>) | 工作区、成员/角色、术语、留存；显式加载与 CAS |
| [字幕管理](<apps/web/src/transcript-manager.mjs>)、[历史页模型](<apps/web/src/history-page.mjs>) | 机器只读、人工草稿、历史分页、字面检索、导出 |
| [账户安全](<apps/web/src/account-security.mjs>)、[登录清单](<apps/web/src/login-inventory.mjs>)、[准入控制](<apps/web/src/capture-gate.mjs>) | 改密/全部登录撤销、指定凭据撤销、停止后新轨准入 |
| [共享音频](<packages/audio/README.md>)、[流客户端](<packages/stream-client/src/stream-client.mjs>)、[会话状态](<packages/session-state/README.md>) | 共享协议能力，协调构建分别复制到各 App，不跨 App 导入 |

## 使用步骤

1. 在已授权的同源 HTTPS Web/API 中登录。工作区、已有会话和创建动作都受服务端权限限制；不是打开 HTML 文件即可运行。
2. 明确选择工作区和会话；切工作区先停本地源、清旧字幕/草稿，再以服务端 selected workspace 对账。对账不明时不继续创建或采集。
3. 仅在 read + capture、未过期、准入未暂停且 provider ready 时，明确点击开始并处理浏览器麦克风许可。物理准备可能先于 stream.ready，但**配置协商完成前不得上传 PCM**。
4. 观察真实授权返回的定稿、标注的临时原文/快译草稿以及处理后 PCM 数值。数值电平不等于有效语音、权限成功或识别质量。
5. **Stop 先停物理音源**，再 flush、等待已发送音频 ACK、end/stream.ended 和有界 drain（默认 180 秒）。ACK 仅代表易失入口接纳，不等于 ASR/MT 完成；失败需核对服务器，不声称尾段无损。
6. 管理、历史、检索、导出都由明确按钮触发。先 Load/Reload，再修改与确认 Save；409、失败不明或已消费基线后须显式 Reload，不自动重试/覆盖。Cancel 取消客户端后续工作，**不回滚已提交的服务端写入**。
7. 退出、切身份/会话、pagehide 或撤权清旧私密状态并停自有源。403/404/410 不能当成“离线继续保留正文”；普通网络失败可提示旧显示，不能恢复过期权限。

## 内容与管理：当前已有的源码

- **工作区/成员/角色**：创建及切换工作区、使用现有 user ID 管理 membership；成员同意/验证邀请不因此完成。成员和会话角色目录每页 20 行，Previous/Next 绑定目录 pin，整页验证后替换当前页；翻页保输入，Save 使用行版本而非目录 hash。目录变化 409 要求 Load，不混页或后台重读。见[目录契约](<contracts/management-directory-pages-v1.md>)。
- **字幕历史与人工稿**：机器/人工历史各 20 行独立前后游标，同片段版本 pin；latest_human_edit 独立作为 CAS 基线。翻页保留原文/翻译/reason 草稿，保存仅变化字段，不覆写机器稿。字面检索每页 50 行。兼容初次旧 unpaged ≤200 行响应时无分页控件；持续修订可反复要求 Reload。见[历史分页](<contracts/transcript-history-pages-v1.md>)。
- **术语/留存**：tenant 术语读/管理员写，session 术语 owner 写；≤50 对、每字段 ≤80 字符、总计 ≤4000，null 继承、[] 空覆盖，作用于后续段而不重写历史。留存 0..365 天以已加载版本 CAS 保存；idle 且所有轨道 ended 才能更改。Web 的活动会话术语变更还需明确 allow_active。
- **导出**：TXT/JSON/SRT/VTT × machine/reviewed 使用授权一致快照与 X-Result-Version；未保存人工草稿、临时原文和快译草稿不进入导出。保存副本不受服务端 TTL 召回。
- **账户/准入**：改密、全部登录撤销及指定登录撤销需当前密码/确认；登录清单 50 行替换页，随机登录 ID 不是物理设备证明。read + control 用户可 Load/确认暂停或恢复**新轨准入**，只限 idle/全部 ended；不是运行中暂停、强停他人或无损续接。所有成功/冲突/不明写入后重新 Load，Resume 不自动开始采集。见[账户安全](<contracts/account-security-v1.md>)、[登录清单](<contracts/login-inventory-v1.md>)、[准入门](<contracts/capture-admission-gate-v1.md>)。

## 同步、草稿与恢复限制

首次快照后每秒轮询 ≤100 个授权事件，60 秒/1000 事件窗口外显式 resync；15 秒及明确 mutation 后补元数据，≤10000 段，不是 SSE/WS fanout。临时原文与“机器快译 · 草稿 · 可修订”独立易失显示，final 优先，不写历史/编辑/导出/计费。快译默认关闭，启发式共同前缀不是模型确认的语义 stable，真实粤语质量/P95 尚未验收。

输出协商固定为 cav1-pcm16le-mono16k-v1，16 kHz 是输出格式而非硬件采样率证明。数值诊断最多 4 秒/64000 样本/256 条标量记录、不保存诊断 PCM、不回听原音。same-lease-v1 补帧默认关闭，仅协商后同连接/轨道/epoch/lease，≤2 秒/100 帧、每连接 3 次；不是断线/跨进程/30 秒无损恢复。会话/音轨创建仅用户显式重试同内存操作键，24 小时后拒绝猜建；刷新会丢键，不承诺跨重启 exactly-once。见[诊断](<contracts/numeric-input-diagnostics-v1.md>)、[快译](<contracts/draft-translation-v1.md>)、[音频配置](<contracts/audio-output-profile-v1.md>)、[补帧](<contracts/same-lease-audio-replay-v1.md>)与[创建幂等](<contracts/creation-idempotency-v1.md>)。

## 隐私、存储与 TTL

正文、人工草稿、邀请 grant 与 CSRF 不写 localStorage；身份/工作区/会话的 generation、请求序号和取消阻止旧结果写回新账号。原音未作为录音对象持久保存，但合法上传的 PCM 会经过网络和有界服务端处理缓冲，不能称为“音频从不离开设备”。持久定稿、人工历史、账户/元数据由服务器 SQLite 管理。候选留存默认 30 天、可配 0..365；**0 天仍写 SQLite，完成后 60 秒宽限，不是纯 RAM 或即时物理擦除**。local_sqlite_content 删除不涵盖 WAL/空闲页、备份、对象存储或已下载副本；地区、法务、供应商和完整删除治理未完成。见[留存实现](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/retention.py>)和[整改清单](<docs/remediation-status.md>)。

## 构建与源码检查

需要已有 **Node.js 22+**；[根配置](<package.json>)比[App 本地配置](<apps/web/package.json>)的旧 Node 20 声明更严格。下面均从仓库根执行，不启动服务或浏览器：

```sh
node tooling/build.mjs --app web
node --test tests/web/*.test.mjs
node tooling/code-check.mjs
```

[协调构建](<tooling/build.mjs>)调用[本端构建器](<apps/web/build.mjs>)并分别复制共享模块到 `apps/web/dist`；单跑本端复制器不足以补齐首次 shared。统一检查在完整 main 检出运行，组件投影缺少其他客户端；它会重建静态文件并运行源码/mock 套件，Python 检查需已有项目依赖。源码/mock 结果不代表浏览器或模型质量验收。

运行须由 API 同源提供页面，配置 HTTPS/WSS、安全 Origin 与实际获准且 ready 的 provider；file:// 或独立静态服务器不足以运行。图示 NON-MODEL 演示使用合成数据，不代表真实采集或推理。

## 未完成与不作的承诺

截图覆盖已录制的演示页面；完整布局、375px/键盘/读屏/下载、真实音源/声学、粤语 ASR/MT 质量与长时性能尚未验证；未完成神经 VAD/完整诊断/短回听、完整组织邀请与企业身份、账号备份删除、SSE/WS 分发、完整恢复或商用部署。源码包不是已发布网站或可用安装包；四原生端仍无经验证的 EXE/DMG/APK/IPA。以[实施状态](<docs/implementation-status.md>)及[98 项需求台账](<docs/implementation-ledger.md>)为准，不把“有源码”写成“已验收”。

## 仓库与分支

[main](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main>) · [docs](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/docs/docs>) · [Web](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/web/apps/web>) · [扩展](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/extension/apps/chrome-extension>) · [Windows](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/windows/apps/windows>) · [macOS](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/macos/apps/macos>) · [Android](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/android/apps/android>) · [iOS](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/ios/apps/ios>) · [server](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/server/services>)

组件分支通过[官方发布流程](<docs/publishing/README.md>)从 main 生成，不直接手改；发布器负责根 README 展示副本的相对链接重写。


<details>
<summary>分支维护与定向检查</summary>

> Publication branch: **web**. Canonical monorepo paths are retained; other apps/services are omitted. This is code-build-only, not a running/signed/accepted release. Root npm test, npm run build and check:all refer to the full main checkout and are NOT projection-wide validation commands. Use only targeted commands below; shared support/tests may still reference main-only targets.

```text
node tooling/build.mjs --app web
node --test tests/web/*.test.mjs
```

</details>
