# 实际页面媒体索引

[English](<README.en.md>) · [来源及 SHA-256 清单](<publication-manifest.json>) · [发布流程](<../publishing/README.md>)

> 2026-12-03，Asia/Taipei。全部素材来自已明确授权的本机 **NON-MODEL** 演示，使用实际 [Web 源码](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/web/src/index.html>)／[API 工厂](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/app.py>)及内存合成数据。不是录音识别、模型质量、生产或原生验收。每张图／录屏保留 LOCAL DEMO 横幅，字幕明确标为 SYNTHETIC。

## 实际素材

| 范围 | 截图 | 短版视频 | GIF | 证据边界 |
|---|---|---|---|---|
| Web 登录 | [PNG](<screenshots/web-login.png>) | [原始录制](<recordings/web-admin-demo-raw.mp4>) | — | 实际生产页面与 PUBLIC disposable 演示账号，密码掩码 |
| Web 字幕工作台 | [PNG](<screenshots/web-workbench.png>) | 原始录制涵盖登录／管理 | — | 预置合成双语文本，不是模型输出 |
| 内置管理／角色分页 | [角色页](<screenshots/admin-role-page-1.png>)、[术语／留存区](<screenshots/admin-overview.png>) | [4× 短版 MP4](<recordings/web-admin-demo.mp4>) | [GIF](<gifs/web-admin-demo.gif>) | admin 是同一工作台内的成员／角色／术语／留存区域，非独立后台 App |
| 字幕审校与历史 | [PNG](<screenshots/web-transcript-history.png>) | — | — | 实际加载只读机器稿／人工稿历史；记录是合成 fixture |
| 扩展管理 UI harness | [PNG](<screenshots/extension-harness-role-page.png>) | [4× 短版 MP4](<recordings/extension-harness-demo.mp4>) | [GIF](<gifs/extension-harness-demo.gif>) | 实际侧栏 HTML/CSS、面板／管理模块＋真实本机 API；Chrome messaging 模拟，**非已加载 MV3 扩展** |
| Windows／macOS／Android／iOS | 未采集 | 未采集 | 不制作 | **NOT BUILT**，没有安装 SDK、编译、启动原生 App；不伪造真机画面 |

![Web 合成字幕工作台](<screenshots/web-workbench.png>)

![管理区域角色页](<screenshots/admin-role-page-1.png>)

![扩展 UI harness；非 MV3 运行](<screenshots/extension-harness-role-page.png>)

## 操作与转换记录

- Web：实际登录 → 加载角色第一页 20 行 → Next 到其余 7 行；另访问字幕工作台并明确加载片段历史。未点击 Start／采集、未触发音频权限、未调用模型。
- 扩展 harness：明确 Connect → 明确 Load roles，返回 20 行。加载凭据随后到期；最后一次输入因只读未执行，**没有声称完成翻页或保存**。其原始录制到 180 秒上限停止，不能当作整个任务录制。
- [Web 原始 MP4](<recordings/web-admin-demo-raw.mp4>)：183.666 秒、1424×848、无声音，BrowserSkill complete／user_stopped。
- [扩展 harness 原始 MP4](<recordings/extension-harness-demo-raw.mp4>)：180 秒、1084×848、无声音，complete／duration_limit。
- 短版／GIF：Web 取原始 115–183 秒，harness 取 100–179 秒；FFmpeg 本地裁剪、**4× 加速**、降采样率与缩放，移除非必要 metadata，无插入／重绘 UI 帧。GIF 是可循环预览，不是实时性能证据。
- 每份文件的真实字节数、SHA-256、原始关联与转换范围见 [清单](<publication-manifest.json>)。哈希不是录屏真实性签名或安全审计。

## 可复现的安全演示

[演示工具](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/demo_site.py>)只绑定 127.0.0.1:18780，数据库仅 RAM；provider 始终 not_ready，track POST 和 stream WebSocket 被拒绝。实际页面由静态构建目录提供，演示工厂不自行构建。

```bash
node tooling/build.mjs
CANTO_DEMO_AUTHORIZED=1 python -X utf8 -B -m tooling.demo_site --authorized-demo
```

PUBLIC fixture 登录账号为 demo@example.test，密码在演示源码常量中公开，仅用于一次性本机数据，不是生产秘密。扩展 harness 地址为 http://127.0.0.1:18780/_demo/extension。

录屏、任务 Agent Window 和闲置 task tabs 已关闭，托管演示进程已停止并收集终止结果；没有停止无关用户应用。原始媒体仍为独立文件，不表示远程召回／物理擦除。

## 后续维护

更新相关界面时，成对更新中英文 README、媒体来源清单及版本说明；仅在授权范围内重新采集，再用发布工具 --include-media 计划／生成／非强推／回读。未构建原生和真实扩展生命周期仍是明确缺口；不能用 harness、占位图或生成式图片补成运行证据。
