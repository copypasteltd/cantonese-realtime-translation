# Inference Worker · 私有识别与翻译适配

**CPU 分句 / 显式在线基础 · 仅回环 · 0.36.1**

**简体中文** | [English](<README.en.md>) · [项目首页](<../../README.md>) · [API](<../api/README.md>) · [私有在线契约](<../../contracts/private-online-asr-v1.md>)

```mermaid
flowchart LR
    API[产品 API] --> Worker[私有 worker · 127.0.0.1:18931]
    Worker --> ASR[ASR · 默认 disabled]
    Worker --> MT[MT · 默认 disabled]
```

*源码结构图，不是推理截图或部署证明。ASR／MT 默认 `disabled`，返回 `ready:false`／`not_ready`；无生产 mock provider。*

> 0.36.1 [Release 已公开](<https://github.com/copypasteltd/cantonese-realtime-translation/releases/tag/v0.36.1>)，含 6 项资产；当前源码检查 **3098** 项断言。模型质量与实时性能尚未验收，四端原生 **NOT BUILT**，产品验收 **0/98**。默认 **CODE BUILD ONLY**；worker／MT、音频、真实权重读取／加载、原生 App、SDK 安装／编译均需明确授权，非模型 Web 演示不授予这些权限；禁止 Docker／WSL／虚拟化。

## 最小职责，明确不做什么

[应用](<inference_worker/app.py>)仅接收已经由 API 授权的访客 PCM 或文本，装配[有界 runtime](<inference_worker/runtime.py>)与独立 provider。它不打开/枚举声卡、不录服务器麦克风、不接 ToDesk 音源、不读音频文件，不记录音频/正文/密钥，也不导入 prototype/App 私有源码。

模型仅通过明确配置只读引用，不下载、复制或写入权重。导入应用不导入 sherpa/OpenCC 或加载模型；被启用的 provider 只有通过独立资产/用途门禁后才可加载。**此 worker 不启动 MT 服务器**，也不自动部署 online 模式。

## 源码检查与未来入口

项目文档与检查以 **Python ≥3.12** 为基础，全仓构建另需 **Node.js ≥22**。使用已经准备好的适配环境，不自动安装依赖。精确依据为[推理锁](<../../requirements-inference.lock>)、[基础锁](<../../requirements.lock>)与[服务声明](<requirements.txt>)；固定版本不是 ABI、漏洞或模型许可批准。

```text
# 从完整工程根目录：无监听、无下载、假适配器
python -B -m unittest discover -s tests/inference -p "test_*.py" -v

# 默认只读精确计划，不执行 venv/pip
python -B tooling/bootstrap_environment.py --profile inference
```

真实安装必须另行授权并核验 operator-reviewed 本地 wheels、清单独立 SHA-256 与精确锁，见[离线安装契约](<../../contracts/offline-install-plan-v1.md>)。没有普通 `pip install` 快捷路径；模板故意 pending。安装能力与模型/产品运行许可不同。

以下为**明确授权并完成配置后**的真实入口：

```text
# 操作员先在独立进程环境设置 CANTO_RUNTIME_AUTHORIZED=1
python -B services/inference-worker/run.py
```

[入口](<run.py>)缺少精确 flag 时在创建模型服务前退出。仅一个 Uvicorn 进程，不 reload、多 worker 或公网 bind；关闭 access/HTTP-client 日志。flag 是防误启锁，provider 名称是配置，**二者都不是人类许可、用途批准或真实资产已通过**。不自动发现 dotenv。

## 配置：默认失效关闭

以[Settings](<inference_worker/config.py>)为准。密钥只在独立进程环境中提供，不放命令参数、URL、提交文件或浏览器存储。

| 环境变量 | 默认 / 约束 |
| --- | --- |
| `CANTO_INFERENCE_KEY` | 私有服务间共享 key，通过 `X-Inference-Key`；缺失则不 ready，不在 health 回显 |
| `CANTO_ASR_PROVIDER` | `disabled`；显式 `sherpa-onnx-funasr-nano` 分句，或 `sherpa-onnx-online-transducer` 在线基础 |
| `CANTO_ASR_MODEL_DIR` | 空；操作员明确绝对只读目录，不回退 prototype 路径 |
| `CANTO_MT_PROVIDER` | `disabled`；显式 `openai-compatible` |
| `CANTO_MT_BASE_URL` | 空；明确的已存在回环 MT 服务，可含 `/v1` 后缀；无凭据/query/fragment |
| `CANTO_MT_KEY` | 空；MT Bearer key，缺失不启用 |
| `CANTO_ASR_TIMEOUT_SECONDS` | `60`，范围 0.01..300 秒 |
| `CANTO_MT_TIMEOUT_SECONDS` | `30`，范围 0.01..120 秒 |
| `CANTO_LOAD_TIMEOUT_SECONDS` | `120`，每 provider 0.01..600 秒启动预算 |
| `CANTO_BODY_TIMEOUT_SECONDS` | `5`，范围 0.01..30 秒 |
| `CANTO_POLICY_TIMEOUT_SECONDS` | `120`，范围 0.01..600 秒；与 provider load 分开 |
| `CANTO_MODEL_MANIFEST` / `CANTO_MODEL_MANIFEST_SHA256` | 明确资产清单绝对本地路径与独立固定摘要 |
| `CANTO_MODEL_APPROVAL` / `CANTO_MODEL_APPROVAL_SHA256` | 另一个批准文档绝对本地路径与独立固定摘要 |
| `CANTO_MODEL_PURPOSE` | `local-evaluation`；必须匹配批准用途，不能自行假定 commercial-service |
| `CANTO_MT_MODEL_PATH` / `CANTO_MT_RUNTIME_PATH` | 明确 MT 权重和 runtime 的本地只读绑定；不是远端服务认证 |

底层 HTTP adapter 支持 HTTPS，但当前本地政策只准入 **loopback MT**，因为本地 hash 不能证明远端 provider 用的资产。无代理环境继承、不跟随 redirect。MT 启动时以 Bearer、3 秒上限请求 `GET /health`，不启动上游模型；这个初始探测不是持续可用性保证，后续失败返回 502/504。

## 双文档与只读资产门禁

[政策契约](<../../contracts/model-asset-policy-v1.md>)与[校验实现](<inference_worker/model_policy.py>)要求：

1. **两个文档分别 pin**：独立 SHA-256 匹配实际 UTF-8 字节；严格 schema、大小、重复键、非有限数值、路径/reparse 检查。不能只让批准文档引用一个未独立固定的清单。
2. 精确 profile、manifest digest、purpose、批准时间/期限与 license records 匹配，所有绑定角色声明资产按大小/hash 检查，loader 前完成。模板的 pending、零 hash 和空归属不是批准。
3. UTC 与 monotonic 期限在读取 body 后、真正线程派发前、完成后复核；过期抑制结果并不谎称已杀 native 计算。hash/加载/HTTP 预算各自有界。
4. 仅绝对本地只读配置，无自动猜路径/下载/批准写入。point-in-time 检查不锁定后续 loader 字节，也不能认证“谁批准”或法律解释；需要操作员保护不可变资产与真实法务审查。

[示例资产](<../../config/model-assets.example.json>)、[示例批准](<../../config/model-approval.example.json>)及[在线示例](<../../config/model-assets-online.example.json>)是未批准模板，不可当真实许可。**模型权重许可不能从 sherpa 等代码包许可证推导；项目许可证也尚未决定。** 对商用/分发用途、归属要求和确切工件必须另行审核。

### ASR 资产与 profile

| 模式 | 明确绑定的必需资产 | 实际边界 |
| --- | --- | --- |
| Nano phrase | `encoder_adaptor.int8.onnx`、`llm.int8.onnx`、`embedding.int8.onnx`，以及 `Qwen3-0.6B/` 内 tokenizer.json、tokenizer_config.json、vocab.json、merges.txt；有 external-data 时保持对应资产完整 | `canto-funasr-nano-int8-cpu4-hymt2-phrase-terms-v2`，offline phrase CPU，不是 streaming |
| Online transducer | `encoder.onnx`、`decoder.onnx`、`joiner.onnx`、`tokens.txt` | `canto-online-transducer-cpu4-hymt2-stream-terms-v1`；适配器契约名，不证明粤语支持或质量 |

Nano 调用 `OfflineRecognizer.from_funasr_nano`，CPU / 4 threads / max_new_tokens 160 / ITN 与固定转录提示；缺接口安全 `load_failed`，不自动找替代模型。在线需要单独 profile/批准，Nano 批准不能通用。强制只读文件系统需操作员 OS 权限，不是 Python flag 保证。现有本地 preflight/supervisor 仍仅 Nano phrase，不把在线基础当已部署产品。

## 私有 HTTP 契约

所有推理请求需单一有效 `X-Inference-Key`；浏览器 Origin 被拒绝，无 CORS。API 先负责 tenant/session/track 访问控制，此 key 不代替用户授权。响应 no-store；错误固定 `{error:{code,message,retryable}}`，不带 provider 异常、路径、正文或秘密。

| 路由 | 输入与输出 / 限额 |
| --- | --- |
| `GET /health` | 无认证回环元数据。顶层 `ready` 需 private key + 两 provider + 有效政策；分项 engine 可单独服务。`capabilities` 内 streaming_asr/partial_captions 仅已加载批准 online 为 true，phrase_asr 单独表示模式；online_sessions 只给计数 |
| `POST /v1/transcribe?start_ms=0&end_ms=100` | raw PCM16LE / mono / 16k，`application/octet-stream` 或精确匹配 audio/pcm 参数。非空偶数字节、最多 **15 秒 / 480000 字节**，时间跨度匹配采样（1ms 舍入容差）。返回 source_text/asr_ms/model_profile_version |
| `POST /v1/translate` | JSON source_text，可选 bounded terminology；source 最多 **2000 字符**、body 最多 **32768 字节**，无额外键/query。返回 translated_text/translation_ms/model_profile_version，术语时另带 version/hash |
| `POST /v1/asr-streams` | 建立私有在线 context，额外 `X-Stream-Lease` 为 hash-only 租约；不是浏览器流令牌 |
| `POST /v1/asr-streams/{id}/audio` | 私有 CAV1 连续帧；严格 epoch/seq/PTS 与精确 replay 检查 |
| `POST /v1/asr-streams/{id}/finish` / `DELETE /v1/asr-streams/{id}` | 幂等结束 / 取消；详见[私有在线契约](<../../contracts/private-online-asr-v1.md>) |

不接受 WAV/MP3/容器文件；raw PCM 本身不描述采样率，调用者必须真的输出此格式。返回 `*_ms` 仅 worker 调用墙钟，不含上传，更不是端到端字幕延迟。常见状态：401 缺/错 key，403 浏览器 Origin，408 body timeout，413 超限，415 格式，422 时间/PCM/文本/JSON，429 `worker_busy` + Retry-After:1（**无排队**），503 `not_ready`，504 时间预算，502 已净化 provider 失败。

## 容量与在线行为

**独立 ASR 与 MT 各 1 个阻塞线程/准入槽，总容量 2，无等待队列。** 慢 MT 不占 ASR，ASGI loop 不跑阻塞模型。同阶段竞争立即拒绝。health 的 busy 是任一槽忙，并非两个都不可用。HTTP 超时/断开**不会提前释放 native 槽**；直到真正完成，防无界 executor 堆积。底层永远挂住时槽保持忙，需要未来操作员重启自有 worker，不能停无关进程或谎称可强杀 Python thread。

[在线适配器](<inference_worker/online_provider.py>)和[有界 context manager](<inference_worker/online_sessions.py>)只使用实际 recognizer 改变后的文本、endpoint finals、revisioned 段；finish 的 decoder-only tail 不计 accepted samples。最多 8 context（包括 tombstone/quarantine），全局仅 1 ASR 操作，无等待队列；timeout/cancel 抑制结果但保 native capacity 至真正完成/安全关闭。idle 15 秒、墙钟/音频 7200 秒在调用/reap/stats 检查，无后台 timer，进程空闲时对象可有界保留到后续 sweep。

[公共 pipeline](<../../contracts/public-online-pipeline-v1.md>)仅显式 `CAV_ASR_MODE=online` 且匹配正向 health 才接通；默认 phrase 不宣称 streaming。原文 partial 是易失投影，final 先提交后 MT；无 fake partial、Nano fallback 或新 recognizer 续非零时间线。没有已选定/批准/实测粤语在线模型。公共[短缺口补帧](<../../contracts/same-lease-audio-replay-v1.md>)另行默认关闭，仅同租约/同连接 2 秒/100 帧，不是此 worker 提供断线恢复。

## 翻译、术语与草稿边界

[MT adapter](<inference_worker/providers.py>)使用 `cantonese-translator` alias、固定 no-thinking 提示及 `enable_thinking:false`，temperature 0.1、top_p 0.8、非流式 completions；推理标签被去除/拒绝而非发布。OpenCC t2s 转为简体。worker 不自动启动上游，也没有另一个经过质量验证的快模型。

[结构化术语](<inference_worker/terminology.py>)为 `terminology:{version,entries,content_hash}`：最多 50 对、每字段 1..80 字符、合计≤4000；JSON/source 总预算保持。上下文 invalid/hash mismatch 在 provider 前拒绝。术语是引用 user data，不能覆盖固定系统规则；段上下文固定，真实术语质量未验。

[可选快译](<../../contracts/draft-translation-v1.md>)由公共 API 做重复前缀/最大等待候选，不是 worker 的 stable-span 保证。默认关闭；已运行 provider 不能抢占，final 可能等已有草稿。原文 partial 与快译草稿不入数据库历史、检索、人审、导出或计费，Stop/final/rewrite/revoke 清除。四端原生仅有独立投影源码，未编译、无实际画面。

## 证据与未完成事项

测试使用 unittest、httpx ASGITransport、临时小资产/合成 PCM、fake adapters 与 injected clocks。它们验证 disabled/auth/格式/预算/双文档门禁、到期/并发/取消与 sanitized errors，**不启动监听、不读真实权重、不下载、不采真实音源、不代表模型运行或法务审核**。

当前[保留检查摘要](<../../artifacts/code-check/summary.json>)为 **3098** 项断言（Node 903 + Python 2179 + Windows 源码 9 + macOS 源码 7），生成于 **2026-12-03T02:43:31.299Z（UTC）**；本次文档编辑未重跑测试。[发布核验](<../../docs/releases/v0.36.1-verification.json>)记录 0.36.1 已公开及 6 项资产的下载摘要。原生源码/参考 oracle 不证明 C#/Swift/Kotlin 编译。见[实施状态](<../../docs/implementation-status.md>)、[整改台账](<../../docs/remediation-status.md>)、[更新记录](<../../CHANGELOG.md>)。

真实资产/用途/商用许可、实际在线模型与人工语料质量、端到端 P95、CPU/GPU 容量、TLS/证书、原生编译/真机、持久恢复、HA/运维与正式分发均未验收。离线评估工具只分析明确 JSON，始终不自动判产品或发布通过。产品验收保持 **0/98**；不要把局部技术门禁当全系统合规/质量证明。
