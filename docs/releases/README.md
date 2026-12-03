# 发布记录索引

[English](<README.en.md>) · [文档导航](<../README.md>) · [仓库发布流程](<../publishing/README.md>)

这里区分**源码版本记录、仓库公开记录、可分发产品发行**。写了发布说明或生成本地分支不代表已推送；GitHub 分支可读不代表原生安装包、真实模型、签名、商店或产品验收完成。

## 当前记录

**currentRelease：** [v0.36.0 — Source, Web & Chrome Extension / 源码及Web与扩展构建（完整中英正文）](<v0.36.0.md>) · [下载、使用与正式发布指南](<RELEASE.md>) · [English guide](<RELEASE.en.md>)。范围为 SOURCE + WEB + EXT，目标为普通非 prerelease；资产核验前保留 draft，实际 OID、检查和公开状态由发布负责人补入。四端原生仍 not_built，产品 accepted0 不变。

| 基线 | 记录 | 已知证据 | 公开状态 |
| --- | --- | --- | --- |
| 0.36.0 | [首次公开准备记录](<0.36.0-publication.md>) | 既有源码／历史代码检查 3052 项；新增双语文档、投影工具与本次媒体须各自记录新证据 | 待协调者完成本次检查、plan／apply／push／verify 并更新实际摘要／远端回读 |

0.36.0 来自 [main 的版本声明](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/package.json>)，不因补写说明自动改版本。早期 0.17–0.36 的增量与限制见[实施状态](<../implementation-status.md>)，这里不把历史章节改写成已签名发行历史。

## 每个记录必须说明

1. **变更范围：** 实际源码行为与文档／工具／媒体变更分开；列出权威契约和实际目标，不把规范当实现。
2. **验证日期和来源：** 命令、已有环境、返回码、测试范围、时间／时区、summary 与源码摘要／Git OID。历史数字标历史；本次未跑标 pending，不复制旧总数充当新报告。
3. **媒体真实性：** 实际页面与 NON-MODEL 演示、扩展侧栏 harness、源码图分别标注；合成字幕不是识别结果，not_built 原生端没有运行截图。媒体仅以显式来源清单、hash、公开批准和无个人数据声明纳入。
4. **发布对象：** 唯一确认 remote、九分支映射、每个实际生成／回读 OID；本地 apply、网络 push 和远端 verify 分开记录。未创建 tag、GitHub Release 或附件时不要暗示已创建。
5. **未完成项：** 保留四端 not_built、真实浏览器／音源／模型质量／性能、签名／商店、许可证与生产治理边界；对应 T01–T30 和 98 项追踪，不批量改 accepted。
6. **同批维护：** 中文／英文记录、相关 README、变更日志和媒体来源一致。只在明确更新请求后手动维护，不运行后台发布或定时同步。

## 证据如何解读

- [统一检查器](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/code-check.mjs>)只证明其实际执行范围；mock、静态原生断言、合成语料／时钟不是实际平台或模型运行。
- [历史检查摘要](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/artifacts/code-check/summary.json>)可追溯既有基线，但本次改动后应重新核对当前结果；摘要生成时间不能单独证明它覆盖后来修改的字节。
- [证据绑定交接](<../remediation-handoff.md>)核映射字节一致性，不证明签名真实性、法务许可或产品验收；重建它需要相应源码与台账一致。
- [T01–T30](<../remediation-status.md>)全部保留、整体未完成；[98 项需求](<../implementation-ledger.md>)产品验收仍为 **0**。发布文档不能把这些事实“清零”。

仓库许可证尚未确立，不能把“发布”误写为 MIT／商业许可或模型权利获批。源码哈希完整性也不是发布者签名。后续真正的产品发行需要单独的构建、质量、安全、许可、平台和授权证据，不由本索引自动批准。
