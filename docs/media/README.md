# 产品画廊与界面预览

[English](<README.en.md>) · [项目首页](<../../README.md>) · [所有媒体来源与 SHA-256](<publication-manifest.json>)

![实际 Web 工作台、管理与扩展模块截图总览](<previews/product-overview.png>)

此页把**真实页面截图、操作录屏、截图合成和源码界面示意**放在一起，并在每项旁说明来源。所有演示文字均为合成数据，未录音、未调用模型。

## 真实 Web 页面

![双语字幕工作台](<screenshots/web-workbench.png>)

*原始 Web 页面截图：粤语原文、中文译文与独立人工稿。*

| 登录 | 会话角色管理 |
| --- | --- |
| ![实际登录页](<screenshots/web-login.png>) | ![实际会话角色管理](<screenshots/admin-role-page-1.png>) |

| 术语与留存 | 字幕历史与审校 |
| --- | --- |
| ![实际术语与留存管理](<screenshots/admin-overview.png>) | ![实际字幕历史加载](<screenshots/web-transcript-history.png>) |

管理区域与字幕共用同一个 Web 工作台。[Web 说明](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/web/README.md>) · [API 说明](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/README.md>)。

## 操作录屏

![Web 管理角色分页的实际录屏，4倍速](<gifs/web-admin-demo.gif>)

*实际点击加载角色并翻页；GIF 为 4× 加速无声预览。[原速 MP4](<recordings/web-admin-demo-raw.mp4>) · [短版 MP4](<recordings/web-admin-demo.mp4>)*

## Chrome 扩展模块演示

![实际扩展管理模块的 UI harness](<screenshots/extension-harness-role-page.png>)

![扩展模块连接并加载角色的录屏，4倍速](<gifs/extension-harness-demo.gif>)

实际侧栏 HTML/CSS 与管理模块连接真实本机 API，Chrome messaging 由 harness 模拟，**不是已加载 MV3 扩展或音源验证**。只记录成功的 Connect／Load roles，未声称保存或翻页完成。[原速 MP4](<recordings/extension-harness-demo-raw.mp4>) · [短版 MP4](<recordings/extension-harness-demo.mp4>) · [扩展说明](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/chrome-extension/README.md>)。

## 四端原生界面示意

![Windows、macOS、Android与iOS源码界面示意，非运行截图](<previews/native-previews.png>)

依据当前控件源码绘制的界面研究图：**NOT BUILT、非实机图、非运行截图**。图内永久保留英文和中文标识；控件为说明而分区重排，实际布局由 OS 决定。示意状态为空字幕／未采集，没有填入虚构识别结果。

| 桌面源码示意 | 移动端源码示意 |
| --- | --- |
| [![Windows](<previews/windows-ui-preview.png>)](<previews/windows-ui-preview.png>) | [![Android](<previews/android-ui-preview.png>)](<previews/android-ui-preview.png>) |
| [![macOS](<previews/macos-ui-preview.png>)](<previews/macos-ui-preview.png>) | [![iOS](<previews/ios-ui-preview.png>)](<previews/ios-ui-preview.png>) |

[控件源码、审读范围与生成来源](<previews/native-preview-provenance.json>)记录了参考文件摘要；图片不是 SDK、类型检查、签名、真机或性能证据。

<details>
<summary>录制与转换记录</summary>

- 实际截图和录屏采集日期：2026-12-03，Asia/Taipei。使用[隔离演示工厂](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/demo_site.py>)、实际 Web/API 与内存合成数据；provider 保持 not_ready，音轨创建和流 WebSocket 被拒绝。
- Web：登录 → 加载20行角色 → Next至其余7行；另查看字幕工作台并明确加载片段历史。原始录屏183.666秒、1424×848、无声音。
- 扩展 harness：Connect → Load roles返回20行；后续凭据到期，最后输入只读且未执行。原始录屏180秒、1084×848，到时长上限停止，不代表整个任务。
- 短版／GIF：Web取原始115–183秒，harness取100–179秒，FFmpeg本地4×加速、缩放与降帧，无插入或重绘UI。截图合成仅排版／缩放原图，原图保留。
- 原生预览由Pillow按已审控件源码绘制，没有运行App、原生编译、SDK安装、浏览器、音频或模型调用。
- [媒体清单](<publication-manifest.json>)记录18份图／视频的字节数、SHA-256与类型；哈希核对完整性，不是签名或真实性证明。
- 演示、录制和任务浏览器窗口均已关闭。

</details>

## 更新这些画面

界面变化时同步更新中英文 README、媒体清单与相关版本说明；重新采集需遵守当前运行授权。真实截图保留原始来源，源码示意始终标注为示意；先验证，再经[发布流程](<../publishing/README.md>)同步分支。
