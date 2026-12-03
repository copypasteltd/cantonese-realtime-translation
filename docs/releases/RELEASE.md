# v0.36.1 资产下载、使用与发布指南

[English](<RELEASE.en.md>) · [发布正文（中英）](<v0.36.1.md>) · [发布记录](<README.md>) · [文档导航](<../README.md>)

**范围：源码 + Web 静态构建 + Chrome 扩展静态包。** v0.36.1 是普通、非 prerelease 的 GitHub Release 目标；核验资产前保持 draft，核验后才公开为 regular Release。本指南与发布正文已就绪；实际 tag OID、Actions 结果、上传及远端下载校验由发布负责人记录，不能从命令文本推导完成。

## 选择与核对下载

唯一目标为 [copypasteltd/cantonese-realtime-translation](<https://github.com/copypasteltd/cantonese-realtime-translation>) 的 [v0.36.1 Release](<https://github.com/copypasteltd/cantonese-realtime-translation/releases/tag/v0.36.1>)。链接是目标导航，draft 阶段可能不可公开访问。下载同一 Release 的以下六个附件；GitHub 自动提供的 Source code 链接不等同于这里有清单约束的源码附件。

| 资产 | 内容与使用边界 |
| --- | --- |
| `canto-product-0.36.1-source.zip` | 精确 Git 快照的规范源码，文件直接位于 ZIP 根，无外层工程目录；需现有 Node/Python 环境 |
| `canto-web-0.36.1.zip` | 包根 index.html + 页面/ESM + shared；静态文件，不是独立 API 或网站部署 |
| `canto-chrome-extension-0.36.1.zip` | 包根 manifest.json + 模块 + shared；Chrome 116+、MV3、版本 0.36.1，供未来 Load unpacked |
| `release-manifest.json` | 版本、固定源提交、构建范围和资产摘要；核对源码 OID/版本及四端 not_built |
| `SHA256SUMS` | 附件字节完整性校验；不是签名 |
| `RELEASE-NOTES.md` | 与仓库[中英发布正文](<v0.36.1.md>)逐字节一致 |

三个 ZIP 另含 RELEASE-INFO.json，记录固定源提交、tag、版本以及 not_built/not_evaluated 边界。包内没有模型、密钥、用户/账号数据库、原始录音或已装环境。Windows/macOS/Android/iOS 全部 **not_built**；源码中有原生工程不表示交付了 EXE/DMG/APK/IPA。扩展包是未签名的解压目录，不是 CRX、商店上架或权限验收。

将六个文件保存在同一新下载目录。Linux/具备 sha256sum 的终端在该目录执行：

```sh
sha256sum -c SHA256SUMS
```

Windows PowerShell 可先读摘要表，再逐一计算同名文件；比较完整十六进制值，大小写不影响比较。对摘要表中的每个文件重复，任一不符就停止使用：

```powershell
Get-Content -LiteralPath ./SHA256SUMS
Get-FileHash -Algorithm SHA256 -LiteralPath ./canto-product-0.36.1-source.zip
Get-FileHash -Algorithm SHA256 -LiteralPath ./canto-web-0.36.1.zip
Get-FileHash -Algorithm SHA256 -LiteralPath ./canto-chrome-extension-0.36.1.zip
Get-FileHash -Algorithm SHA256 -LiteralPath ./release-manifest.json
Get-FileHash -Algorithm SHA256 -LiteralPath ./RELEASE-NOTES.md
```

摘要比对证明“下载字节与该摘要相同”，不认证发布者、软件安全、许可证或测试确实执行。SHA256SUMS 本身不是自签信任根。

## 解压源码与本地静态构建

先创建三个不同的新目录再分别解压。源码 ZIP **没有外层文件夹**，不要解压覆盖现有 checkout；Web/扩展也各解压到独立目录。PowerShell 示例从下载目录执行：

```powershell
Expand-Archive -LiteralPath ./canto-product-0.36.1-source.zip -DestinationPath ./source-0.36.1
Expand-Archive -LiteralPath ./canto-web-0.36.1.zip -DestinationPath ./web-0.36.1
Expand-Archive -LiteralPath ./canto-chrome-extension-0.36.1.zip -DestinationPath ./extension-0.36.1
Set-Location ./source-0.36.1
node --version
python --version
node tooling/build.mjs
```

使用已有 **Node.js ≥22、Python ≥3.12**；已审离线 Python 安装执行目前只支持 Windows amd64 / CPython 3.12。前端无第三方 npm 依赖，不需要 npm install。协调[构建器](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/build.mjs>)分别生成 Web/扩展 dist 和各自 shared；不要只运行 App 的复制器而漏掉共享模块。静态构建本身不会启动 API、浏览器、模型或音频。

如需准备 Python，先从完整源码根查看只读精确锁计划：

```text
python -B tooling/bootstrap_environment.py --profile control
python -B tooling/bootstrap_environment.py --profile inference
```

计划不安装或下载。实际安装是未来独立授权步骤，依据[基础锁](<../../requirements.lock>)、[推理锁](<../../requirements-inference.lock>)与[离线安装契约](<../../contracts/offline-install-plan-v1.md>)：需要正确平台、operator-reviewed 本地 wheels、独立 manifest SHA-256、逐文件 hash、明确 --execute 和 CANTO_INSTALL_AUTHORIZED=1；模板仍 pending，不能改成批准来绕过审阅。不提供任意 pip install 或网络回退；精确声明不证明 ABI/模型兼容。

在已具备完整隔离 Python 测试环境时，完整源码树可运行 `node tooling/code-check.mjs`；该命令重建静态文件并跑源码/mock/无监听检查。它不代替真实平台/模型验证，也不把指南编写变成一次已完成的检查。

## Web 与 API：未来明确获准后

Web 静态包需要同源 API，不可用 file:// 或孤立静态服务器完成登录、管理和字幕请求。保留整个 Web 解压目录及其 shared。未来操作员获得普通 API 运行授权，并准备好精确依赖后，从源码根设置以下**进程环境**；这里的启动命令不是本次已运行证据：

```powershell
$env:CANTO_RUNTIME_AUTHORIZED = "1"
$env:CANTO_API_INFERENCE_ENABLED = "0"
$env:CAV_WEBDIST = (Resolve-Path ../web-0.36.1).Path
python -B -m services.api
```

也可将 CAV_WEBDIST 指向协调构建生成的绝对 Web dist 路径。API 默认单进程绑定 http://127.0.0.1:18930，由[模块入口](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/__main__.py>)和[Settings](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/settings.py>)约束；同一工作台同时包含字幕和管理面板。普通 API 默认使用持久 SQLite，不是媒体演示的内存工厂。生产 HTTPS/WSS、精确 Origin/Host、Cookie Secure 与部署另行配置/验证，不能把本地 HTTP 当生产安全证明。

运行许可、环境 flag、ASR 模式和模型资产/用途批准相互独立。保持推理关闭时 provider 为 not_ready、拒绝转录，不会输出假字幕。启用 ASR/MT 还需另行启动授权、两份独立固定摘要政策文档、匹配 profile/purpose、未到期批准与只读资产校验，见 [API](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/README.md>)、[worker](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/inference-worker/README.md>)及[模型门禁](<../../contracts/model-asset-policy-v1.md>)。模型不随 Release 提供，也不由发布操作批准。

## Chrome 扩展：未来用户允许加载后

1. 核对 Chrome **116+**，保留解压目录根 manifest.json 与 shared；不要选择源码 src 或 ZIP 文件。
2. 用户明确允许后打开 chrome://extensions，启用 Developer mode，选择 **Load unpacked / 加载已解压的扩展程序**，选中 extension-0.36.1 目录。查看实际分配的 ID；这不属于本指南编写时已执行的操作。
3. 运营者把完整 chrome-extension:// 实际 ID 加入 CAV_CLIENT_ORIGINS 精确名单；不通配、不沿用假 ID。配置已授权 HTTPS/WSS backend，用户明确“授权此地址”后登录和选择工作区/会话。
4. 只有用户手势和当前服务端 read+capture、provider ready 都满足时才开始；tabCapture 来自当前获准标签页，mic 许可独立，不采集全系统声音或桌面会议 App。
5. 结束点击 **Stop**；关闭侧栏不会自动停止 offscreen。Stop 先停物理轨，再有界 drain。共享 collector 只结束自己的轨，不把别人的会话 complete。

此流程不是已加载 MV3、Chrome 权限/回声、service-worker 休眠恢复、商店或模型验收记录。[扩展说明](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/chrome-extension/README.md>)给出精确权限/存储/保存限制；[媒体](<../media/README.md>)仍是带 mock Chrome messaging 的 UI harness。

## 版本行为、隐私与剩余工作

- **架构：** 六个 App 独立，通用模块位于 packages，授权 API 与私有 worker 分离。服务器不打开/枚举声卡、不采服务器 mic；ToDesk 仅远程控制。详见[架构](<../architecture/README.md>)。
- **权限/Stop：** viewer 只读、collector read+capture、controller read+control 不含 capture；org_admin 不自动读成员内容。Stop 先停源，ACK 仅易失接纳，撤权清旧 scope；本地取消不保证回滚已派发写入。
- **0.36 修正与 CAS：** Android/macOS 角色 POST 前再核原始/更早内容期限。角色 20 行页翻页不延长期限，目录 pin 与行 CAS 不同，页外 0 不证明不存在；保存成功/409/结果不明须显式 Reload。机器历史只读，人工修订追加 CAS。
- **草稿/定稿：** partial/可修订快译为独立易失投影，快译默认关闭；不进入历史、人审、检索、导出或计费。默认 Nano 分句不是原生流式，online 需要明确匹配 ready。没有真实粤语质量、stable span 或 P95 保证。
- **隐私：** 合法 PCM 经网络及有界缓冲，默认不保存原音录音；SQLite 写定稿/修订/元数据。候选留存 30 天，可配 0..365；0 天仍写盘并在完成后宽限 60 秒，不是 RAM-only。逻辑删除不覆盖 WAL/备份/已下载副本。凭据不入 URL/日志/localStorage。

既有本地 3076 检查（2026-12-03T01:34:07.298Z，UTC）是正式 Release 流程改动前的源码/mock/无监听/原生源码证据，不是原生/框架编译或生产 CI。新 tag Actions 的 Node 22 构建与 JavaScript 检查需单独核验。regular Release 不改变[98 需求 accepted0](<../implementation-ledger.md>)、[T01–T30 整体未完成](<../remediation-status.md>)或四端 not_built。

项目许可证未确定，不推定 MIT/商业授权；依赖、模型权重和用途各需独立许可审阅与批准。真实平台、模型质量/性能、完整组织治理/HA/恢复、供应链与签名还有未完成工作。

本次整合检查 **3098 项通过**（2026-12-03T02:28:21.409Z UTC），包括新增的12项构建器与10项发布器测试。托管工作流亦执行这两套标准库测试和878项无需业务Python依赖的Node逻辑检查；本地完整套件仍保留903项Node／跨语言检查。它们不执行原生编译或模型。

## 维护者构建与发布顺序

本节供已获得本次正式 GitHub Release 构建/推送授权的负责人执行；本文档编辑者未运行 Git、编译、网络、浏览器或服务。先冻结全部拟发布字节并提交；源码 ZIP 来自 Git 快照，不包含未提交文件。版本声明/扩展 manifest 必须为 0.36.1，tag 为 v0.36.1，不使用漂移分支作为构建输入。

构建器固定 CLI（从完整规范仓库根运行）：

```text
python -m tooling.build_release --ref HEAD --output artifacts/releases/v0.36.1 --node node
python -m tooling.build_release --verify --output artifacts/releases/v0.36.1
```

首次命令取固定 HEAD Git 快照并构建；--verify 只核对指定输出。构建/校验命令见[构建器](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/build_release.py>)。ZIP 包根布局、各自 shared、元数据/版本、notes 字节、资产集合和 SHA256SUMS 都须核验。资产不含本地环境、模型、凭据或用户数据；四原生明确 not_built。

1. 依[仓库发布流程](<../publishing/README.md>)核对 main/投影与单一目标 remote，以固定 OID 非 force 推送；这是分支发布，不能当作 Release/附件收据。
2. 在确切提交创建匹配版本的 v0.36.1 tag；tag 创建、推送和远端回读由负责人记录。已存在 tag/Release/附件先核对；任何不同 OID/字节冲突都停止，不强推、不删 tag、不替换旧附件。
3. [tag 工作流](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/.github/workflows/release.yml>)按精确 tag 提交运行 Node 22 构建和 JavaScript 测试，不安装 npm/pip、不启动模型、音频、浏览器或原生工具链。只读 build job 后，publish job 才用内建 token 的 contents:write。
4. 以固定标题“v0.36.1 — Source, Web & Chrome Extension / 源码及Web与扩展构建”和完整[中英正文](<v0.36.1.md>)创建 draft，prerelease=false。上传恰好六个预期附件，核对服务端资产名称、大小、实际下载 SHA-256 与清单；失败保留 draft 并报告实际差距。
5. 资产验证全部通过才改 draft=false、保持 prerelease=false，并设为最新 regular Release；随后回读 tag、Release 状态及全部资产。负责人补入实际 OID/检查结果，未经验证不宣称 CI 或发布完成。

已公开 tag 与资产保持不可变；未来修复使用新的补丁版本与新 tag，不能复用 v0.36.1 覆盖旧文件。没有后台同步/计划任务承诺。
