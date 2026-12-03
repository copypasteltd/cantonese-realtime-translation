# 粤语实时字幕与翻译

让粤语原文与简体中文译文并排呈现，在同一个工作台完成会话管理、人工审校和字幕导出。

**简体中文** · [English](<README.en.md>) · **v0.36.1** · [下载 Release](<https://github.com/copypasteltd/cantonese-realtime-translation/releases/tag/v0.36.1>) · [快速开始](#快速开始) · [文档](<docs/README.md>)

![Web 工作台、内置管理区域与扩展管理模块的真实截图合成](<docs/media/previews/product-overview.png>)

*上图由实际页面截图排版：Web／管理区域使用本地合成数据；扩展为 UI harness，未在 Chrome 中加载。点击图片可查看原尺寸。[原始截图与录屏](<docs/media/README.md>)*

当前可下载源码、Web 静态构建和 Chrome 扩展解压包。Windows、macOS、Android、iOS 提供独立源码与界面示意，尚无编译签名的原生安装包。

## 看看实际界面

### 字幕工作台

粤语原文与中文译文分栏，片段带时间范围；人工稿与机器记录独立保留。画面中的文字为预置合成演示，不代表模型识别质量。

![实际 Web 字幕工作台：双语字幕与独立人工稿](<docs/media/screenshots/web-workbench.png>)

### 登录、管理与审校

| 登录入口 | 会话角色管理 |
| --- | --- |
| ![实际 Web 登录页面](<docs/media/screenshots/web-login.png>) | ![实际 Web 会话角色管理页面](<docs/media/screenshots/admin-role-page-1.png>) |
| 使用账号进入工作台，采集由独立的明确操作开始。 | 工作区成员与会话权限分开；角色页最多 20 行，版本冲突需重新加载。 |

| 术语与留存设置 | 片段历史与人工审校 |
| --- | --- |
| ![实际 Web 术语与留存设置页面](<docs/media/screenshots/admin-overview.png>) | ![实际 Web 片段历史加载与机器稿](<docs/media/screenshots/web-transcript-history.png>) |
| 按工作区继承或会话覆盖术语，明确配置内容保留。 | 只读机器结果与人工修订分别管理，可按版本查看与导出。 |

**管理功能位于同一个 Web 工作台，不需要另开一个 Admin App。**

### 操作演示

![实际 Web 管理区域录屏：加载角色与翻页，4倍速预览](<docs/media/gifs/web-admin-demo.gif>)

*加载角色 → 查看第一页 → Next 翻页。实际无声录屏，预览为 4× 加速。[原速 MP4](<docs/media/recordings/web-admin-demo-raw.mp4>) · [短版 MP4](<docs/media/recordings/web-admin-demo.mp4>)*

### Chrome 扩展管理面板

![Chrome 扩展管理模块的 UI harness：实际模块，模拟 Chrome 消息](<docs/media/screenshots/extension-harness-role-page.png>)

![扩展管理模块连接并加载角色的4倍速录屏](<docs/media/gifs/extension-harness-demo.gif>)

*实际面板与管理模块连接本机 API；Chrome 消息由 harness 模拟。这是页面演示，不是已加载 MV3／offscreen／音源验收。[扩展使用说明](<apps/chrome-extension/README.md>) · [原速 MP4](<docs/media/recordings/extension-harness-demo-raw.mp4>)*

## 下载与选择客户端

| 需要什么 | 下载／入口 | 当前交付 |
| --- | --- | --- |
| 完整工程与服务端 | [源码 ZIP](<https://github.com/copypasteltd/cantonese-realtime-translation/releases/download/v0.36.1/canto-product-0.36.1-source.zip>) · [API 说明](<services/api/README.md>) | 源码、共享模块、文档及验证工具 |
| Web 字幕与内置管理 | [Web ZIP](<https://github.com/copypasteltd/cantonese-realtime-translation/releases/download/v0.36.1/canto-web-0.36.1.zip>) · [Web 说明](<apps/web/README.md>) | 静态构建，需同源 API 服务 |
| 浏览器标签页／麦克风 | [扩展 ZIP](<https://github.com/copypasteltd/cantonese-realtime-translation/releases/download/v0.36.1/canto-chrome-extension-0.36.1.zip>) · [扩展说明](<apps/chrome-extension/README.md>) | Chrome 116+ 解压包，非签名 CRX／商店版本 |

下载后先对照 [SHA256SUMS](<https://github.com/copypasteltd/cantonese-realtime-translation/releases/download/v0.36.1/SHA256SUMS>) 核对字节完整性，再按[安装与运行指南](<docs/releases/RELEASE.md>)使用。[发布与实际下载验证](<docs/releases/v0.36.1-verification.json>)记录六份附件均与本地构建一致。

## 四端原生界面示意

![Windows、macOS、Android与iOS源码界面示意；非运行截图](<docs/media/previews/native-previews.png>)

**这些图依据当前控件源码绘制，是界面结构示意，不是实机图或原生运行截图。四端仍为 NOT BUILT。** 每个平台的独立大图和源码入口见下表。

| 客户端 | 设计中的采集范围 | 界面／源码 |
| --- | --- | --- |
| Windows | WASAPI 麦克风和选定输出端点的系统音双轨 | ![源码界面示意，非运行截图](<docs/media/previews/windows-ui-preview.png>) · [WPF 说明](<apps/windows/README.md>) |
| macOS | AVAudioEngine 麦克风与 ScreenCaptureKit 系统音 | ![源码界面示意，非运行截图](<docs/media/previews/macos-ui-preview.png>) · [SwiftUI 说明](<apps/macos/README.md>) |
| Android | 本 App 麦克风、用户启动的前台服务 | ![源码界面示意，非运行截图](<docs/media/previews/android-ui-preview.png>) · [Kotlin 说明](<apps/android/README.md>) |
| iOS | 本 App 麦克风，无跨 App／通话系统录音 | ![源码界面示意，非运行截图](<docs/media/previews/ios-ui-preview.png>) · [SwiftUI 说明](<apps/ios/README.md>) |

## 快速开始

先选[现成构建包](#下载与选择客户端)，或在已有 Node.js ≥22 环境中构建源码：

```sh
git clone git@github.com:copypasteltd/cantonese-realtime-translation.git
cd cantonese-realtime-translation
node tooling/build.mjs
node tooling/check-workspace.mjs
```

Web 与扩展不需要 npm 安装。协调构建会分别生成各端静态目录与 shared 模块。完整源码检查另需已经准备好的 Python ≥3.12 环境：

```sh
node tooling/code-check.mjs
```

Web 包需要同源 API，不能通过双击 HTML 代替后端。扩展解压加载、后端地址和权限配置见[发布指南](<docs/releases/RELEASE.md>)；服务入口、精确依赖与运行门禁见[API 说明](<services/api/README.md>)和[Worker 说明](<services/inference-worker/README.md>)。默认模型 disabled／not_ready，发布包不包含模型权重或审批。

## 一次会话怎么用

1. 登录，选择工作区和会话；管理者按需授予独立会话角色。
2. 在对应客户端明确选择音源、授予系统权限并 Start；账号登录不会自动采集。
3. 原文与译文分别呈现；临时原文和可修订快译草稿与持久定稿分开。
4. Stop 先释放本地音源，再等待有界收尾。停止采集后审校人工稿、检索并导出 TXT／JSON／SRT／VTT。

viewer 只读，collector 为 read+capture，controller 为 read+control、**不自带 capture**；组织管理员不自动获得会话正文。服务器不打开或枚举声卡，ToDesk 仅用于远程操作。详细权限、CAS／Reload、音源范围和留存规则见各端说明。

## 架构与文档

```mermaid
flowchart LR
  Client["明确授权的访客客户端"] -->|"CAV1 / PCM / WSS"| API["API：会话与权限"]
  API --> Store["SQLite：定稿与人工稿"]
  API --> Worker["另行批准的 ASR / MT"]
  API --> UI["字幕工作台与内置管理"]
```

| 想了解什么 | 文档 |
| --- | --- |
| 数据流、客户端与私有推理边界 | [架构](<docs/architecture/README.md>) · [API 契约](<contracts/api-v1.md>) |
| 真实截图、示意图和录制来源 | [媒体画廊](<docs/media/README.md>) · [来源与摘要](<docs/media/publication-manifest.json>) |
| 当前实现与未完成工作 | [实施状态](<docs/implementation-status.md>) · [需求台账](<docs/implementation-ledger.md>) · [T01–T30](<docs/remediation-status.md>) |
| 版本、资产与复现构建 | [发布索引](<docs/releases/README.md>) · [中英 Release 说明](<docs/releases/v0.36.1.md>) · [变更记录](<CHANGELOG.md>) |
| 修改与同步各分支 | [维护及发布流程](<docs/publishing/README.md>) |

<details>
<summary>验证范围、隐私与许可</summary>

本地完整检查为 **3098 项**，托管发布运行 **878 项依赖独立的 Node 测试及 22 项发布工具测试**，详情见[当前检查](<artifacts/code-check/summary.json>)与[发布收据](<docs/releases/v0.36.1-verification.json>)。源码／模拟测试、页面演示和正式 Release 不等于原生编译、真实粤语质量或生产验收；需求台账仍为产品 accepted 0/98。

默认不持久保存原音；获准 PCM 仍经过网络和有界缓冲。定稿、人工稿和元数据写入 SQLite。保留 0 天仍写盘，并在完成后有 60 秒宽限；逻辑删除不覆盖 WAL、备份或已导出副本。[完整数据说明](<services/api/README.md>)。

项目许可证尚未确立，公开源码不自动授予 MIT、商业或模型权利。模型资产、用途与依赖许可需要各自审阅。

</details>

## 仓库分支

[main](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main>) 为规范源码；[docs](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/docs>)、[web](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/web>)、[extension](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/extension>)、[windows](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/windows>)、[macos](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/macos>)、[android](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/android>)、[ios](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/ios>)、[server](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/server>) 由规范源码生成。本地各分支使用独立 worktree；后续更新保持双语文档和媒体来源同批同步、非强推并回读验证。
