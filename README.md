# 文档导航

[English](<README.en.md>) · [完整源码与项目首页（main）](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main>)

![产品截图总览](<docs/media/previews/product-overview.png>)

*真实 Web／管理页与扩展侧栏 harness 的合成总览；NON-MODEL 演示，字幕为合成文本，不是模型识别结果。扩展 harness 不是实际 MV3 运行。*

> **0.36.1 已公开发布，含 6 项 Release 资产；当前源码检查为 3098 项断言。** 六端已有独立源码，四端原生仍为 **not_built**；产品验收 **0/98**，T01–T30 整体整改未完成。[下载 Release](<https://github.com/copypasteltd/cantonese-realtime-translation/releases/tag/v0.36.1>) · [发布核验](<docs/releases/v0.36.1-verification.json>)。

## 从哪里开始

| 目的 | 阅读入口 |
| --- | --- |
| 理解六端、授权边界与字幕数据流 | [架构说明](<docs/architecture/README.md>) |
| 核对当前实现、证据及限制 | [实施状态](<docs/implementation-status.md>)、[98 项需求追踪](<docs/implementation-ledger.md>) |
| 继续未完成工作 | [T01–T30 整改台账](<docs/remediation-status.md>)、[证据绑定交接](<docs/remediation-handoff.md>) |
| 阅读需求而不把计划当成果 | [PRD V0.1](<docs/requirements/PRD-V0.1.md>)、[需求清单](<docs/requirements/requirements.json>) |
| 维护单仓多分支与安全公开流程 | [仓库发布与维护](<docs/publishing/README.md>) |
| 阅读媒体来源与真实证据边界 | [演示媒体索引](<docs/media/README.md>) |
| 阅读版本及发布证据 | [发布记录索引](<docs/releases/README.md>)、[0.36.1 发布说明](<docs/releases/v0.36.1.md>)、[首次公开准备历史](<docs/releases/0.36.0-publication.md>) |

**证据优先级：** 实际源码与版本契约决定行为；实施状态、逐项台账和当前检查报告说明验证边界；本导航与发布页是摘要。较早 README 或契约中的阶段性“尚无”描述应结合后续同主题增量核对，不能单凭旧段落否定新源码，也不能单凭新源码宣告平台验收。

## 六个客户端，各自拥有自己的入口

| 客户端 | 采集范围（源码设计） | 当前证据边界 | main 上的权威说明 |
| --- | --- | --- | --- |
| Web | 访客明确授权的麦克风；独立只读观看页不采集 | 独立静态构建、逻辑／模拟界面测试；本批另附截图只属 NON-MODEL 演示 | [Web README](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/web/README.md>) |
| Chrome 扩展 | 用户选中的浏览器标签页与单独授权麦克风；不是桌面会议／全系统采集 | MV3 静态源码／包与 mock；侧栏 harness 不是实际 MV3 运行 | [扩展 README](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/chrome-extension/README.md>) |
| Windows | 明确选定的 WASAPI 麦克风／render-loopback 双轨；非按进程隔离 | C# 源码／参考断言；未编译、未签名、未真机验证 | [Windows README](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/windows/README.md>) |
| macOS | AVAudioEngine 麦克风与 ScreenCaptureKit 系统音；受版本／许可约束 | Swift 源码／参考断言；未编译、未公证、未真机验证 | [macOS README](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/macos/README.md>) |
| Android | 本 App 麦克风与用户启动的前台服务；非通话／跨 App 万能采集 | Kotlin 源码／静态断言；未 SDK 编译、未签名、未真机验证 | [Android README](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/android/README.md>) |
| iOS | 本 App 麦克风；不含后台音频、通话或系统全局采集 | Swift 源码／静态断言；未 Xcode 编译、未签名、未真机验证 | [iOS README](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/ios/README.md>) |

六端不跨 App 导入私有源码、入口、权限或构建产物。共享协议、音频基础、流客户端与状态代码属于 [packages（main）](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/packages>)；原生适配器仍由各语言独立实现，参考向量不等于这些实现已经编译执行。

## 服务与接口索引

- [API README](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/README.md>)、[API Settings](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/settings.py>)：单进程 SQLite 工作区 pilot；身份、选定租户、会话／音轨权限、内容与用量。
- [推理 worker README](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/inference-worker/README.md>)、[worker 配置](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/inference-worker/inference_worker/config.py>)：私有模型适配与独立 ASR／MT 容量；默认 disabled，未就绪必须拒绝，服务器不打开或枚举声卡。
- [API 与 CAV1 总契约](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/api-v1.md>)、[输出音频配置](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/audio-output-profile-v1.md>)：40 字节帧头、PCM16LE／单声道／16 kHz、grant 与 ready 校验。
- [公共在线管线](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/public-online-pipeline-v1.md>)、[快译草稿](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/draft-translation-v1.md>)、[同租约短缺口修复](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/same-lease-audio-replay-v1.md>)：默认 phrase；online 需显式选择与匹配 ready；草稿及重放默认关闭。
- [工作区与内容](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/content-workspaces-v1.md>)、[历史分页](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/transcript-history-pages-v1.md>)：机器定稿、人审 CAS、字面检索与受控导出。
- [管理目录分页](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/management-directory-pages-v1.md>)、[扩展角色分页](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/extension-role-pages-v1.md>)、[原生角色分页与 0.36 修正](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/native-role-pages-v1.md>)：20 行当前页、原始期限、当前行 CAS、显式重载。
- [账户安全](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/account-security-v1.md>)、[登录凭据清单](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/login-inventory-v1.md>)、[模型资产审批](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/model-asset-policy-v1.md>)：凭据不是物理设备认证；固定摘要技术门禁不是法务许可或运行授权。

## 不启动服务的构建与检查

在 **main 的完整源码工作树根目录**，使用已有 Node 22+ 和符合[根工程依赖要求](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/README.md>)的 Python 环境。文档分支不是可直接构建的完整工程。

~~~text
node tooling/build.mjs
node tooling/check-workspace.mjs
node tooling/code-check.mjs
~~~

[根构建器](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/build.mjs>)只构建 Web／扩展并分别发布共享模块，不编译四端原生。[统一检查器](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/code-check.mjs>)运行静态、mock 与无监听端口测试，并将测试子进程运行开关强制为 0；它不是实际浏览器、声源、TLS、模型或原生编译验收。缺工具／依赖时如实记录，不自动安装。

## 运行门禁

默认 **CODE BUILD ONLY**。运行 API、采集麦克风／tab／系统音、模型推理、原生 App／编译器／SDK、安装或公网演示服务均需明确授权和对应门禁；禁止 Docker／WSL／虚拟化。非模型页面演示限临时回环服务、内存数据库与页面媒体捕获，不包含上述运行权限；结束后停止自建演示／录制并关闭不用的任务标签页，不影响无关用户程序。

**CANTO_RUNTIME_AUTHORIZED=1 只是防误启动开关，不是人的许可。** 文档、构建、截图或公开 Release 不授予真实音频、模型或原生运行权限。

## 如何解释媒体与数字

- 实际 Web／管理页截图应标为“实际页面，NON-MODEL 演示”；示例字幕必须标为合成文本，不是用户语音识别。
- 扩展侧栏 harness 必须标为“侧栏源码测试宿主，非实际 MV3 扩展运行”；不能从中推导 service worker、offscreen、tabCapture 或真实权限通过。
- 四端原生仍 not_built；源码渲染图须标明非运行截图，不伪造运行画面或已验证原生下载。架构图说明源码关系，不是部署监控。
- 当前保留的源码检查为 **3098** 项断言，生成于 **2026-12-03T02:43:31.299Z（UTC）**，不是需求验收或本次文档编辑重跑结果。[0.36.1 发布核验](<docs/releases/v0.36.1-verification.json>)另记录公开 Release、6 项资产与下载摘要；媒体、模型质量和生产运行分别核验。

## 维护约定

本 [GitHub 仓库](<https://github.com/copypasteltd/cantonese-realtime-translation>)的 main 是完整源码正本；docs 是文档内容投影，客户端／服务分支是生成投影。跨分支代码链接明确指向 main。中英文、版本记录、变更日志与媒体来源清单同批核对。更新只在人明确请求时手动执行，不设后台同步或定时发布。

尚未确立仓库许可证；作者／仓库所有者保留许可证决策，不把公开可读误写成 MIT、商业授权或模型许可。贡献、分发与商用决定应先澄清相应权利。


<details>
<summary>分支维护与定向检查</summary>

> Publication branch: **docs**. Canonical monorepo paths are retained; other apps/services are omitted. This is code-build-only, not a running/signed/accepted release. Root npm test, npm run build and check:all refer to the full main checkout and are NOT projection-wide validation commands. Use only targeted commands below; shared support/tests may still reference main-only targets.

```text
# Documentation projection: no runtime/build command.
```

</details>
