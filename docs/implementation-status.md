# 产品工程实施状态｜代码构建基线 0.36.0

> 当前阶段：**CODE BUILD ONLY**。用户要求停止服务后，仅编写代码、构建静态文件、执行mock和无监听端口ASGI测试；没有重新启动API、模型、浏览器、原生App、录音或公网隧道。
> 这是一轮源码实施交付，不是98项PRD已经完成。所有产品级运行验收保持未完成；不把缺失SDK或禁止运行当成已经验证。

## 1. 六端路径独立性

| 端 | 主要已写代码 | 当前验证边界 |
|---|---|---|
| [Web](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/web/README.md>) | 账号/会话、访客mic/WSS、只读观看、团队角色、术语/留存/字幕管理、改密/全部登录撤销、敏感表单隔离与处理后PCM数值观察 | 静态构建与Node模拟；未做浏览器布局、实际音源或模型端到端 |
| [Chrome扩展](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/chrome-extension/README.md>) | 独立MV3、tab+mic、tab回放、续签/drain、工作区/会话选择及权限重验、增量字幕、历史/人审CAS/字面检索、scope隔离与分轨数值音源观察 | 静态包与Chrome/DOM模拟；未安装Chrome、未测真实权限/会议/回声 |
| [Windows](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/windows/README.md>) | 独立WPF、NAudio2.2.1 WASAPI显式capture/render双轨、有状态转换、CAV1/ACK/credit/续签、尾段、临时字幕投影、显式工作区/已有会话选择、受控导出另存、历史/人审CAS/literal检索与scope清理 | 未restore/build；9项源码参考检查。缺.NET SDK，not_built |
| [macOS](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/macos/README.md>) | SwiftUI、SCK13系统音/guarded15mic、AVAudioEngine、独立转换与WSS、watchdog/续签/drain、临时字幕、显式工作区/已有会话选择、受控导出另存、历史/人审CAS/literal检索与身份清理 | 无Swift/Xcode，not_built；7项静态检查。Swift XCTest已写未运行 |
| [Android](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/android/README.md>) | Kotlin、AudioRecord/FGS、OkHttp4.12.0、WSS/续签、有界交接、通知停采/权限ticket、临时字幕、明确目录、受控导出与系统新文件选择、历史/人审CAS/literal检索、account/run范围 | 源码/抽象状态机；未Gradle/SDK编译或真机 |
| [iOS](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/ios/README.md>) | SwiftUI、AVAudioSession/Converter、NativeAPI/Track actor、URLSessionWSS、身份/启动generation、临时字幕、明确目录、受控导出与系统copy-picker、历史/人审CAS/literal检索、后台清理 | 源码/抽象状态机；未Xcode编译或真机 |

各端拥有独立入口、权限、采集实现、构建配置与说明。无跨App私有源码/产物依赖；共享[packages](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/packages>)只包含协议、音频基础、流客户端与会话状态。根构建器将同版本共享模块分别发布到Web/扩展dist/shared。原生协议适配器仍是各语言独立实现，golden vectors不等于跨语言编译成功。

## 2. 云端与内容模块

| 模块 | 已有实现 | 仍需完成/验证 |
|---|---|---|
| [会话与鉴权](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/README.md>) | scrypt账号、团队membership与会话scope、修改密码/全账户凭据和本人观看邀请撤销、登录纪元竞态护栏、精确Origin/Host/CSP及容量边界 | verified signup/OIDC/SSO、完整组织策略/原生端管理、生产安全及多实例HA |
| [字幕内容](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/content.py>) | 机器历史触发器、人工稿append-only CAS、literal检索、machine/reviewed TXT/JSON/SRT/VTT一致快照导出与X-Result-Version | Web编辑/检索已接但未浏览器验收；其他端入口、大型记录性能和正式产品验收未完成 |
| [术语](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/glossary.py>) | tenant/session版本、继承/override、50条/4000字符预算、段入队固定、MT用户JSON数据上下文、segment版本/hash | 六端会话术语编辑已有源码；非Web tenant术语写入、真实模型质量和正式法务/质量门禁未完成 |
| [留存删除](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/retention.py>) | 候选30天/可配0..365天、0天完成后60秒TTL、过期拒读/拒音、idle限批回收、local_sqlite_content删除回执 | 0天不是纯RAM；备份/下载副本/对象存储/物理WAL擦除和区域合同未实现 |
| [事件](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/events.py>) | 授权增量轮询、60秒/1000事件、严格cursor、过窗快照、读取后重授权和viewer净化 | Web/扩展均已接bounded增量轮询，15秒/显式mutation补元数据；非SSE/WS fanout，瞬态失败不一定有持久事件 |
| [模型worker](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/inference-worker/README.md>) | 显式只读配置、双文档固定hash与资产许可用途门禁、审批到期拒绝、ASR/MT各容量1、not_ready与结构化术语 | 默认Nano分句；显式online已接公共音轨、易失partial/持久final与句尾MT；无实际获准粤语在线模型、稳定前缀快译或性能验收 |
| [计量](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/store.py>) | 唯一接纳采样、UTC日聚合ledger、删会话不删聚合用量 | 非完整套餐/支付/补偿/可恢复财务事件系统；保留与账户删除政策待批 |

撤权与正常停止已区分：撤权失效writer generation、取消/清队列、阻止迟到结果写入或回传；正常end/complete保留graceful drain。底层native模型线程不一定可取消，worker槽仍保留至线程实际完成，不虚报“已杀模型计算”。

## 本批Web管理接线

[管理面板](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/web/src/management-panel.mjs>)与[字幕管理](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/web/src/transcript-manager.mjs>)均按scope和实际loaded版本工作；[请求控制器](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/web/src/management-client.mjs>)在切账号/工作区/会话时取消旧请求。strict mock-DOM及[主工作台VM夹具](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/web/workbench-integration.test.mjs>)验证：切换响应丢失后先对账selectedworkspace、旧导出不下载、过期清正文、登出清标题/草稿、后台加载不抢用户会话选择。界面样式未运行浏览器截图，不虚报视觉验收。

## 本批浏览器端增量接线

[共享事件模块](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/packages/session-state/README.md>)用canonical signed64字符串cursor，整页验证后提交、scope取消、去重、过窗快照和有界段数。Web与扩展都每秒增量读取、15秒补元数据；不是SSE/WS fanout。扩展新增workspace/session管理，strict mock确认共享collector停止不complete别人会议、旧账号401/成功不回写、定期metadata更新会保存在后续status。真实Chrome与模型验收仍未执行。

## 本批创建幂等与六端接线

[创建幂等契约](<../contracts/creation-idempotency-v1.md>)已接后端、Web、扩展与四端原生请求适配：同scope/key/body并发只创建一个资源，删除保留24小时hash-only墓碑；音轨仅未连接created租约可用原凭据/Origin恢复同token，不延长TTL。服务端只存摘要，HMAC重建不保存原令牌。客户端固定内存操作键、不自动重试、不在409或24小时不确定到期时换新键；过期本地失败需先核对。扩展在不确定track创建时保留RUN标记，Stop不误complete，SW重启丢失key后拒绝猜建。四端适配仍未编译，原生测试仅源码/参考检查。

## 本批模型资产与许可用途门禁

[资产与许可契约](<../contracts/model-asset-policy-v1.md>)、[独立校验模块](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/inference-worker/inference_worker/model_policy.py>)与[只读预检工具](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/model_preflight.py>)已接worker和未来启动器。双文档独立pin、用途/profile/license记录、所有绑定文件大小/SHA256、路径与reparse安全、元数据变更和到期均有临时文件测试；Windows仅跨API窄处理ctime和.exe执行位差异。启动器许可失败不创建目录、secret、日志、端口或进程；上传/线程派发/完成跨到期均拒绝。审批模板故意pending/零hash，不是实际批准；校验是point-in-time，不证明法务结论或外部服务加载了哪份模型。未读取真实权重、未加载模型。

## 本批账户安全与客户端撤权清理

[账户安全契约](<../contracts/account-security-v1.md>)与[原子服务](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/account_security.py>)已接Web改密/全部登录撤销。当前密码重验证、hash/epoch/凭据同锁复核，防旧登录验证在撤权后签发新token；撤销全工作区本人凭据/音轨和owned会话观看邀请，不删除正文或影响同会议其他人音轨。Web清密码、锁敏感操作且保普通退出，错密码403仅inline；原生当前认证401按generation/bearer清状态。共享内存Cookie容器复现并修复改密、revoke-all和普通退出的迟到Set-Cookie删除竞态：服务端已撤销旧凭据，响应不再删除可能属于后续登录的同名Cookie。不是密码找回、账户删除或企业SSO；原生检查仍只是源码/参考。

## 本批私有在线识别基础

[私有在线契约](<../contracts/private-online-asr-v1.md>)与[在线适配](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/inference-worker/inference_worker/online_provider.py>)、[有界会话](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/inference-worker/inference_worker/online_sessions.py>)、[认证路由](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/inference-worker/inference_worker/online_routes.py>)已实现独立profile/资产门禁、实际结果partial/endpoint final、严格CAV1/seq/PTS、最近帧精确重放、结束幂等、取消/超时隔离与safe late close。仅使用假识别器和小型PCM夹具；未读真实模型。后续公共接线见下一节：只有显式online+匹配ready才capability为true，默认phrase仍非流式；本地启动器/预检仍只配Nano，暂无获准并验证的粤语在线模型，不是流式字幕产品已验收。空闲15s采用调用时sweep，无后台timer；进程静止时对象可有界留存至后续调用/关闭。

## 本批公共在线音轨与易失partial

[公共在线契约](<../contracts/public-online-pipeline-v1.md>)已接严格[私有传输](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/online_transport.py>)、[公共编排](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/online_pipeline.py>)、普通WebSocket授权/撤权和ASR/MT独立队列。partial仅当前连接内存、快照/events独立replace-only投影，不进入历史/检索/人工稿/导出/持久游标；final使用实际source_revision先commit后MT。Web/扩展分别组合render-only状态，空投影清旧字幕，metadata序号阻止旧partial恢复。完整ASGI/WS→privateASGI→fake-native测试覆盖正常end、撤权、创建中撤权、断线drain与非零时间轴拒续接；没有启动监听端口或实际模型。默认phrase不变，显式online健康门禁才captrue；真实粤语质量仍未验。

## 本批四端原生临时字幕与身份清理

[原生字幕契约](<../contracts/native-caption-projection-v1.md>)对应C#/Swift/Kotlin各自独立解析和UI接线：完整快照验证后原子替换，durable/live分开、final优先、最新200条final+当前临时未翻译标签，100tracks/10000durable/64partial有界。登录/会话切换/关闭先清私密投影，当前401清身份、resource403/404/410清selection但保bearer；普通失败只清live。只读复核发现Stop/新请求推进显示序号后可能吞掉API已确认401，Windows/macOS/iOS已将同身份authority401清理置于render-serial过滤前并保留新身份保护。

四端新测试是源代码断言与Python独立oracle，不执行C#/Swift/Kotlin。29组合成JSON向量及生成式参考检查不证明平台JSON库完全等价；新增窄字符串检查仅发现普通字面量意外换行/未闭合，不是原生parser/compiler。所有capabilities继续not_built/runtime-unverified，未调用任何nativeSDK、编译器、App或设备。

## 本批Web／扩展数值音源观察

[数值诊断契约](<../contracts/numeric-input-diagnostics-v1.md>)与[独立观察器](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/packages/audio/src/input-diagnostics.mjs>)已接处理后PCM的worklet摘要、共享捕获、Web状态及扩展分轨侧栏。最多4s/64000采样/256条标量记录，无诊断PCM留存；候选全零/低电平/近满幅/无帧/停帧不冒充语音、权限或硬件故障结论。观察器本身无I/O/定时器，仅明确采集后250ms脉冲；停止同步清空，迟到scope失效。时钟/指标或回调异常不阻断合法上传，首次读钟失败不会安装空转timer。

67项新增纯数值／生成式／fake-worklet／生命周期／strict-VM测试通过，不是实际音源或浏览器验收。未增加回听/录音上传/服务器诊断API，CAP-009仍未实现；原生同等数值诊断、神经VAD/有用语音、低频干扰和三阶段短回听保留未完成。

## 本批桌面工作区与已有会话选择

[桌面目录契约](<../contracts/desktop-workspace-directory-v1.md>)对应Windows/C#与macOS/Swift各自独立的有界元数据模型、明确Refresh/Pick/Select控制与API epoch。切换先清字幕/目录/选择和pending创建键、同步停源，再执行单次POST；成功或不明结果都先GET对账，server active获胜，GET失败保持unknown并阻断建session/track。列表不缓存字幕/历史，不自动抢选；实际选择GET和Start前GET重新核capture/control/expiry。Windows新GET禁采结果现同步停自有源并仅丢partial，仍可读的final保留。

后端GETsessions补整批返回前再授权，7项无socketASGI竞态覆盖早条在后续await中被撤权/到期、权限变化、membership/credential/workspace变动及home恢复；不返回旧标题/旧权限。两桌面各18项源码/参考测试+8项独立Python目录oracle，不执行C#/Swift；两端capabilities仍not_built。移动端目录源码现见下一节；完整原生角色/术语/内容/留存管理、四端编译和实际平台验收未完成。

## 本批移动工作区与已有会话选择

[移动目录契约](<../contracts/mobile-workspace-directory-v1.md>)对应Android/Kotlin与iOS/Swift各自独立的200行有界元数据、明确Refresh/Pick/Select及READY/UNCERTAIN状态。切换清私密scope和创建键；POST成功/非401结果不明都GET对账，不自动重试。Android取消待许可Start ticket并要求active/sourceIdle释放确认，iOS在active/stopping/busy时禁切范围；Start前新GET核scope、read/capture、状态、expiry和providerready再分配轨道/开启源。

18项Android、19项iOS源码/参考与8项独立Python移动生命周期oracle通过，不执行Kotlin/Swift。只读复核发现iOS API先检查Task取消可能吞已收到的当前401，已调整为identity/session/bearer优先、current401清理、普通结果再受cancel过滤，并新增单独回归。6项无socketASGI切换隔离测试确认只切断当前凭据的active/created，不误停同账号其他token或其他collector；清理期间后续switch获胜/credential失效也被重验。原生仍not_built，未运行任何App/SDK或真实音源。

## 本批离线文本／人工评价／延迟评估

[离线评估契约](<../contracts/offline-evaluation-v1.md>)与[显式JSON命令](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/evaluate_offline.py>)已实现：严格有界输入、声明的speaker/source开发/holdout隔离、先去空白后NFC的字符距离、失败/缺失按删除保留分母、MT双人一致或独立裁决、重大错误observed/未裁决标记单列，以及同客户端单调时钟锚点的warm/cold/short分组p50/p95/p99。默认holdout，全输入先校验；只输出聚合计数/指标/摘要，不回显正文/ID/评分者/路径。报告始终product_acceptance和release_gate为not_evaluated，不自动判通过。

78项新增测试仅合成文本/时间和临时JSON；无实际语料/音频/模型/评审执行。两个synthetic示例只展示工具，不是模型成绩。常见实际评估输入文件与目录已排除打包/默认源码扫描；不能替代实际授权语料、人工参考、真实模型与端到端采集/渲染埋点、条件控制、样本规模或质量阈值签字。

## 本批依赖声明与源码制品来源

[来源契约](<../contracts/source-provenance-v1.md>)对应18项固定声明读取、保守numeric锁定比较、schema2来源指针、确定性ZIP元数据和有界无解压校验。历史0.16清单42条声明有2处冲突；本批按现有Python接口表面及metadata核对后，API精确websockets==17.4、worker精确sherpa-onnx/core==2.0.3对齐既有lock，未升级锁/未扩大范围/未安装。当前18项来源43条声明、0冲突、11诊断；原生ABI/真实模型/网络兼容仍未验。range.resolved_version保持null，runtime/transitive/SBOM/许可证/漏洞/签名均未验证。

74项新测试含依赖24、ZIP校验24、来源读取/确定性9、集成11及打包副作用6；只用synthetic小文件/内存ZIP与固定声明文本。复核修复summary在安全读取前read_text及输出祖先检查前mkdir两处顺序问题，新增回归证没有提前外部读取/目录创建。源码ZIP先验证所有字节/18来源/summaryflags再逐文件原子发布，非多文件事务；digest完整性不认证发布者或证明测试真实执行，签名/完整SBOM和依赖兼容性仍未完成。

## 本批桌面字幕导出与显式另存

[桌面导出契约](<../contracts/desktop-transcript-export-v1.md>)对应Windows/C#和macOS/Swift各自独立的8格式/稿件组合、8MiB有界UTF8下载、严格X-Result-Version/MIME/length、独立payloadSHA、当前read+export与明确expiry重验。取消/私密scope/新操作使API独立nonce失效；当前401优先于普通取消，旧身份不得清新身份。保存面板之后再GET重验，再同步无await提交新文件，不覆盖旧文件或信任服务端filename。macOS仅新增用户选择文件沙盒权限并要求volumeIsLocal，fileURL不冒充物理本地卷。

18Windows+21macOS源码/配置/参考断言、8独立Python导出oracle、6无socketASGI导出契约通过；原生合计277项仍不执行C#/Swift/HTTPClient/URLSession/WPF/AppKit/保存文件。复核补齐cancel后旧缓存复活、授权GET无界读取、缺expiry误认为永久授权、本地URL落远程挂载卷等边界。两个桌面App继续not_built；真实沙盒/面板/取消/文件系统/网络与签名验收和完整原生内容管理未完成。移动导出新源码与不同提供者边界见本批整改。

## 本批系统整改首批重交付（T01/T02/T08/T30）

新增[全部T01–T30整改状态](<remediation-status.md>)与[JSON](<remediation-status.json>)，保留每项已处理、剩余、证据和未验证条件；整体objective_complete=false。T01精确对齐两项旧冲突，未真实安装；T02默认只读exact-lock plan，未来执行需独立许可/manifest pin/本地wheel hash，完整18声明每child前后复核，不覆盖旧环境、无index/依赖解析。17项计划/门禁测试均假runner或纯Python冷缓存计划，未执行pip/venv安装。

T08新增Android20与iOS22项源码/独立参考回归：八组合、8MiB、严格UTF8/版本、fresh read+export与明确expiry、nonce/401/旧picker隔离。Android只ACTION_CREATE_DOCUMENT原票据；iOS仅显式Save创建protected UUID缓存，系统提供者可能cloud、副本不受TTL召回；handoff从actor返回绑定票据和expiry，MainActor最后同步复核防跨线程到期。原生仍not_built。

T30生成器import无读写、98ID/状态不擅升级，修partial/roles/history旧句和QA187计数，16项隔离一致性测试。另7项整改台账测试防遗漏T编号和虚假验收。完整首批契约见[离线安装](<../contracts/offline-install-plan-v1.md>)与[移动导出](<../contracts/mobile-transcript-export-v1.md>)；候选草稿快译现另有本批部分源码；真实stable/质量分层、恢复和完整管理仍继续处理；扩展导出源码现另有本批交付。

## 本批T03候选快译草稿（0.18.0）

[快译契约](<../contracts/draft-translation-v1.md>)对应纯候选门、独立易失调度与Web/扩展草稿投影：显式online+独立开关默认关闭；3观察/500ms共同前缀或1500ms最大等待、≥8字单位、每段最多4次且间隔≥1秒。只竞争空闲共享MT槽，不排draft队列，final等待/队列优先；已运行调用不可抢占，晚于2秒返回不发布但实际容量要等调用结算。原文revision/final/撤权/结束使草稿失效，不改history/events cursor/usage，所有导出排除。

20纯候选、18服务器toyprovider/无socketASGI及26浏览器Node/strictDOM测试：版本/跨段/术语/过载/撤权、slow-send释放MT和发送锁二次授权、native不接新WS事件、两类旧metadata覆盖WSS新源/新草稿竞态均覆盖。启发式观察前缀不冒充model stable；原生草稿UI、独立快/质量层、真实语言质量/延迟/吞吐未验，T03只部分源码处理，accepted仍0。

## 本批T08扩展导出入口（0.19.0）

[扩展导出契约](<../contracts/extension-transcript-export-v1.md>)补齐八组合Worker/侧栏入口：fresh read+export/明确expiry/租户会话绑定，8MiB增量UTF8/MIME/版本/长度，60秒单内存receipt、5秒permit、32KiB顺序块和最终fresh commit销毁。身份/取消/旧请求/host/音源变化清缓存；同会话快照已确认read/export丢失立即撤票据。精确sidepanel sender、固定消息schema，无新增downloads等权限，正文不进扩展storage/status。

24Worker+21panel+9跨模块共54项mock测试通过；旧侧栏固定import计数更新为明确6本地模块白名单，安全断言保留。FSA手势同步开panel，哈希与final授权后写入；无FSA走明确警告的BlobURL/anchor，浏览器可能阻止/自行命名/覆盖，提供者已接受副本不能召回。未启动Chrome/服务/模型/音源，不冒充本地only或原子新文件保存；T08列源码入口已补、真实平台验收待补，全部整改目标仍false。

## 本批T09桌面内容管理（0.20.0）

[桌面内容契约](<../contracts/desktop-transcript-content-v1.md>)补齐Windows/macOS显式owner历史、人审changed-only CAS、literal检索入口。每请求8MiB/15秒且fresh授权快照同样流式有界；机器稿只读、人工字段单独覆写，409保草稿与已加载版本且不自动重试。完整scope/nonce/当前401隔离，已知权限丢失先清API/UI私密历史；Windows权限清理自cancel不再吞typed403，macOS预检不再先全缓冲。

20Win+20Mac源码/参考、10独立oracle与8无socketASGI共58项新增证据，不是原生解码器或编辑器执行。当时两端每历史集合200行、超限拒绝；新版分页现另有0.23源码；检索50行/页替换；移动入口现另有0.21源码，扩展同等入口现另有0.22源码，版本化分页源码已接，实际平台验收未完。四端仍not_built，原生UI/平台/大历史/真实取消网络行为未验，T09和整体目标均不标完成。

## 本批T09移动内容管理（0.21.0）

[移动内容契约](<../contracts/mobile-transcript-content-v1.md>)补Android/iOS独立历史、人审changed-only CAS与literal检索。history/search只需owner+read，保存额外edit；专用流式8MiB含前后fresh授权，65,536字节实际编码JSON预检，超限保草稿且无POST。独立内容票据/loaded对象或opaque token绑定身份、租户、SID和片段，不受字幕轮询serial干扰；当前401先于nonce/cancel，resource拒绝自失效不吞UI清理。后台/Start/身份切换先同步清私密内容。

新增20Android+20iOS源码/参考及7无socketAPI测试；完整原生源码/参考409通过。API测试区分20k字符与64KiB总JSON、6→7最终合法人审版本和+／Unicode字面检索。两端仍未编译，org.json/Foundation/编辑器/权限/真机未执行；旧形状各历史集合200行超限拒绝，新版分页现另有0.23源码；扩展入口现另有0.22源码，T09与整体目标不标完成。

## 本批T09扩展内容管理（0.22.0）

[扩展内容契约](<../contracts/extension-transcript-content-v1.md>)补Worker/侧栏历史、人审changed-only CAS与字面检索。机器稿/历史只读、人工稿独立；exact sidepanel消息白名单、8MiB/12秒有界JSON、64KiB实际保存请求、5分钟绑定完整身份/SID的内存load token，所有读写前后fresh owner/read/expiry且保存额外edit。409/不确定结果保草稿并要求显式重载，无自动GET/重试或正文存储、新权限。

24Worker+22panel+11模块集成+8宿主共65项新增Node回归；修复空快照初次挂载、取消后迟到403/404410被nonce吞、旧取消错误回执清后继草稿，并保持旧账号/SID隔离。实际Chrome、SW休眠/消息/DOM布局/编辑体验未运行验证；当时的200行历史限制现由0.23版本化分页源码处理，真实平台验收仍待补。六端已有内容入口源码，T09和全目标仍不标产品完成。

## 本批T09六端版本化历史分页（0.23.0）

[分页契约](<../contracts/transcript-history-pages-v1.md>)加入兼容的20行/集合keyset分页、机器/人工独立前后页、同片段SHA256历史pin和latest_human_edit编辑基线。六端初次读取请求paged，翻页只替当前页并保留草稿/reason，Save使用重新绑定的对象或token。历史变化409保页/基线/草稿，锁保存和翻页直至显式Reload；保存作废旧pin，不合成新page。旧unpaged接口仍兼容，新客户端仅初始接受≤200行旧形状且无分页控件。

20API+8独立oracle+20Web+24扩展+四端各20源码/参考+2跨协议共154新增方法通过；超过200条、稀疏ID往返、latest不在页内、旧scope和权限均覆盖。两组限定源码复核无开放finding，不等于运行安全审计；没有浏览器/原生编译/解码器或平台性能证据。分页是乐观一致性，不留存冻结快照，持续修订可能反复要求Reload；真实大历史/平台验收未完，T09与整体目标不标产品完成。

## 本批T04同连接同租约补帧（0.24.0）

[补帧契约](<../contracts/same-lease-audio-replay-v1.md>)新增默认关闭、双向协商的same-lease-v1，仅同WebSocket/轨道/epoch/lease保留原ASR/segmenter上下文。2秒/100帧/32000采样、每连接3次，Web/扩展原缓存按原seq/PTS重放，不额外计缓存/采样费用；future帧等待begin前不接纳/入队/计费，最终PTS在commit前检查，普通ACK后才发complete，pending/EOF等待修复结束。授权/期限在发送锁后二次复核，重复帧也不能绕过期限。

20纯门控+18无socket集成+20假Socket/时钟JS+2实际JS字节到PythonSQL接纳再回JS共60新增方法通过。服务端开关默认false，浏览器仅声明支持，四端原生不协商且不收新事件；既有online非零起点拒续接不变。WebSocket通常有序可靠，测试故意漏应用帧不等于真实网络丢包修复证明；断线、30秒窗口、跨进程/epoch/租约交接、原生支持及无损保证未齐，实际音频/模型/弱网/时延未验，T04仍部分、全目标未完成。

## 本批T10五端会话级管理（0.25.0）

[会话管理契约](<../contracts/session-management-v1.md>)为扩展及四端原生补角色授权/撤销、术语继承/空覆盖和只读有效future_segments策略、留存CAS及到期策略元数据。专用1MiB流式响应含授权预检、实际JSON请求≤64KiB，独立卡片基线/版本/nonce，409与不确定保存保草稿且需显式Reload，不自动重试。角色GET整数标志与POST布尔标志分开校验；到期策略GET不读正文，立即到期的成功POST保只读回执并清内容/export。

24Worker+24面板+10模块集成+四端各20源码/参考+10独立oracle+13无socketAPI+2跨协议共163新增方法通过；整合原生源码/参考587和扩展323通过。401凭据生命周期与资源403范围的初始规范歧义已明确，按管理路径保护性调整，不记为已证漏洞。两组限定复核无开放finding；组织成员/tenant术语编辑、200行角色目录分页/完整删除入口及真实Chrome/原生编译/编辑器/后台/可访问性验收仍未完，T10仅部分源码进展，整体目标不标完成。

## 本批T11登录凭据清单及定向撤销（0.26.0）

[登录清单契约](<../contracts/login-inventory-v1.md>)补独立随机登录ID/未知旧创建时间、50行keyset和六端显式账号入口，不依赖workspace/SID/字幕权限。当前密码确认后仅撤目标凭据及其音轨，保其他登录/采集者/观看邀请；本人回执先于Cancel清原账号，新登录保护，错密码403不走资源撤权。256KiB流式响应、64KiB请求、加载目标一次性消费且不重试，密码不进状态/票据/存储；编码传输临时内存不等于物理清零。

34无socketAPI、20Web、24Worker+24panel+10模块集成、四端81源码/参考（iOS21含明文Task捕获修复回归）、10oracle及3跨协议共206新方法通过，另1台账边界测试；既有回归保留。初次整合677原生/589浏览器与wire通过后，iOS追加第21回归现全iOS139+Node6通过；最终统一计数见下。服务端限定复核无finding，客户端1项Low密码生命周期差异已最小修复并末次复读关闭。T11仍缺邀请接受/找回/账号备份删除、企业身份与物理设备认证，四端仍not_built，整体目标不标完成。

## 本批T05输出配置协商（0.27.0）

[输出音频配置契约](<../contracts/audio-output-profile-v1.md>)增加固定版本cav1-pcm16le-mono16k-v1七字段descriptor。六端首个authenticate显式请求并在ready/上传前校验；缺失/错值拒绝，不自动回退。旧客户端省略仍保旧ready；profile与replay组合独立。服务端未知/畸形配置先于supersede/lease/provider拒绝，reap后重新读取token/state及授权再处理prior连接；capabilities的格式能力不代表模型ready。

六端固定只读处理链说明区分输出16k与硬件采样率、请求的浏览器AEC/NS/AGC与实际未知平台增强；不更改DSP算法/OS设置，不新增原音或诊断上传。浏览器授权准备/preflight缓存可能先于ready，本批保证不上传而非所有物理源后启。24API+20共享+14浏览器+80原生源码/参考+10独立oracle+2跨协议共150新方法，另1台账边界测试；浏览器完整600、原生源码/参考768通过。限定源码复核无开放finding，原生仍not_built，神经VAD/可调增强/低频弱语音兜底/完整分层诊断/演练隔离及真实声学验收仍未完，T05只部分源码进展。

## 本批T07停止后暂停新音轨准入（0.28.0）

[准入控制契约](<../contracts/capture-admission-gate-v1.md>)补独立版本capture-gate，owner或read+control的controller可在idle且全部音轨结束后暂停/恢复新音轨准入；不改idle/live/draining枚举、session版本/时长/留存、不强停音源、不复用旧流。创建含幂等重放在health前与事务中双重拦截，最终投影读取当前gate且只mask capture，保read/control。

Web/扩展有显式Load/确认/暂停/恢复控制和409不重试；四端实际已选快照/启动拒绝保护已接，原生控制UI未加。Android原有系统权限弹窗可能早于fresh快照，保证暂停时不创建音轨/启动录音，不声称阻全部权限请求。24API+14Web+17Worker+14panel+24原生源码/参考+8oracle+2跨协议共103新方法，另1台账边界测试；整合浏览器/wire647、原生源码/参考800通过。限定复核修复扩展present租户错误在投影前被丢弃的客户端验证缺口，末次定点复读已关闭（不是server授权绕过）。完整运行中暂停/交接、原生控制、全部CAS/SDK/事件与无损恢复和真实平台验收仍未完，T07只部分源码交付。

## 本批T07四端原生显式准入控制（0.29.0）

[原生准入控制契约](<../contracts/native-capture-gate-controls-v1.md>)补Windows/macOS/Android/iOS独立Load、动作、确认、Save、Cancel和专用read+control接口；不依赖owner或模型ready，128KiB流式响应/4096B请求、独立300秒加载基线与门版本，当前凭据401/资源403权威处理先于取消，旧账号/会话响应不清后继状态。成功、冲突或不确定保存均要求Reload，不自动重试或采集。POST前与确认后切断旧采集缓存，只有真实会话GET可重新授权；Windows角色帮助纠正为controller仅read+control。

四端81源码/参考（iOS21含全部音轨结束门禁修复）、8生命周期oracle、6无socketBearer契约共95新方法，另1台账边界测试；整合原生889通过。移动限定复核发现iOS仅凭idle开放Save的本地spec/UX缺口，实际typed tracks→不可变allTracksEnded→SessionAccess→父/actor共用写入谓词已修复并末次定点复读关闭，服务端原本仍会拒绝非全ended提交，未主张授权绕过。旧无原生接口/生命周期/构造函数/缓存赋值断言精确升级，保原安全规则。原生控制入口源码现齐，运行中暂停/交接/完整状态机/SDK/控制事件与真实平台验收仍未完，四端继续not_built，整体目标不标完成。

## 本批T15桌面事件变更检测（0.30.0）

[桌面事件检测契约](<../contracts/desktop-event-change-detection-v1.md>)为Windows/macOS补独立8MiB/100事件/64临时投影的有界读取、canonical signed64字符串游标与两阶段提交。自动上传/active轮询先读取事件；初始/过窗/有事件/当前或先前临时投影/15秒元数据触发既有真实会话GET，完整校验并发布后才提交原事件页游标，失败不前移。静默空页不更新权限年龄或采集缓存；手动/启动前仍真实GET，Windows停止不新增自动最终GET，macOS原最终整理GET等待旧单飞槽位后执行。

Windows21+macOS22源码/参考、9独立oracle、8无socketBearer接口、2跨协议共62新方法，另1台账边界；整合原生941通过。限定复核修复两桌面后到真实快照临时原文未记忆的清除竞态，macOS自动事件限定active且最终整理真实快照不被旧请求挡掉；末次定点复读已关闭已知项。不是字幕事件直接增量合并或完整原生SDK，零游标/有临时原文仍可全量，macOS空闲保持原真实快照轮询，不宣称全场景带宽/功耗改善；移动事件/原生草稿/完整事件族/订阅fanout与原生编译/性能验收仍未完，整体目标不标完成。

## 本批T15移动事件变更检测（0.31.0）

[移动事件检测契约](<../contracts/mobile-event-change-detection-v1.md>)补Android/iOS独立有界读取和两阶段游标提交，自动活跃音轨按现有1秒节奏读取事件；quiet不发布字幕或刷新采集授权，初始/过窗/事件/临时变化/15秒元数据触发真实GET，接受发布后才提交原页游标。显式刷新、启动前和最终整理仍真实GET，最终成功须当前归属且发布成功；当前401/资源拒绝的私有证明先于普通取消处理，换账号受保护。

Android21+iOS20源码/参考、8生命周期oracle、6无socketBearer契约与2实际协议交叉验证共57新方法，另1台账边界；整合原生990通过。Android Stop重置与prepare的交错用原子ReadMark/prepareIfCurrent失效旧页，避免正常整理误报协议错误，限定复核已关闭；iOS单飞与最终等待路径限定复核无finding。Android自动非授权读取失败清live/提案且不跳cursor，可在后续原1秒tick再读，无立即重试；后台薄hook仅重置事件请求，不改变前台服务采集行为。七项旧源码断言精确升级，保授权/清理/最终GET要求。四端变更检测入口源码现齐，完整字幕事件合并/SDK、原生草稿/完整事件族/订阅分发及真实性能/原生编译/真机验收仍未完。

## 本批T03/T15四端原生快译草稿显示（0.32.0）

[原生草稿契约](<../contracts/native-translation-drafts-v1.md>)补四端独立易失集合与“机器快译 · 草稿 · 可修订”标签，严格13必需字段/可选type、64行/2000码点与明确Unicode空白规则；候选发布revision独立于source_revision，只在当前原文同键/修订/时间/字面前缀匹配且无定稿时显示。全部候选先验证再过滤，遗漏/Stop/完成/整理清除；partial仍未翻译、定稿及历史/导出/计费不混草稿。

实际快照易失标记改为partials OR drafts，以确保事件空页可清除后到候选。限定复核发现Windows Stop仍在整理时手动新快照可重显草稿，已在完整Accept之后、Render之前按本地StopTask清两live集合，保定稿并从清理后结果记易失标记；21st回归与末次定点复读关闭该显示竞态。四端81源码/参考+8独立oracle+6无socketAPI+2实际协议共97新方法，另1台账边界；原生整合1079通过。六端候选显示源码现齐，服务端/浏览器/模型调度未改，快译默认关闭，稳定语义/快质量模型层/真实质量P95公平性与原生编译/真机验收仍未完，整体目标不标完成。

## 本批T10成员／角色目录分页（0.33.0）

[目录分页契约](<../contracts/management-directory-pages-v1.md>)补两条opt-in成员／角色分页接口与Web显式Load/Previous/Next，20行当前页、稀疏rowid字符串游标与SHA目录pin；同一授权只读事务完成pin/锚点/行读取，目录变化409要求Reload不混页。原有无查询接口与角色写入CAS不变；paged角色到期判断纯读取，不补写expiry或新建滚动宽限期，未知已完成0天时间拒绝409。

Web整页校验后替换当前页，翻页保留用户填写；保存成功只留只读回执，pin与全部行基线失效，冲突/不确定POST/读页失败也要求显式Load，无隐藏重读、自动重试或乐观权限变更。32Web逻辑/strictDOM+20分页API+6实际工厂无socketAPI+8独立reference+2wire共68新方法，另1台账边界；既有Web管理24项回归精确升级3项预期后通过。两组限定源码复核无开放finding；不是完整产品安全审计或浏览器体验验收。hash每页O(n)，扫描100000行/32MiB、单页1MiB的预算不等于大数据SLO；非Web角色目录仍200行超限拒绝，组织治理/完整目录/真实平台验收仍未完。

## 本批T10扩展会话角色分页（0.34.0）

[扩展角色分页契约](<../contracts/extension-role-pages-v1.md>)补侧栏明确Previous/Next、20行独立页模型及Worker相邻游标加载cap。每次翻页绑定当前token/目录pin/完整scope，成功轮换request/token但不延长原始300秒、auth或content到期；旧token/取消/定时器不能清新页。无分页旧消息仍兼容200行；新侧栏完整分页元数据必需，无失败降级或任意query接口。

翻页保用户/角色/授予撤销输入，当前页选择按复合键重对齐，成功后重新确认；页失败或保存后要求显式Reload，无后台重读/自动重试。既有当前401凭据与资源403先于普通取消，换账号受保护，1MiB/12秒/64KiB预算保持。10模型+20Worker+20strictDOM+8独立reference+2实际协议共60新方法，另1台账边界；扩展整合469通过。两组限定源码复核无开放finding，direct-handle类型末尾换行已精确拒绝。服务端/Web/四端原生/音频链不改，未运行Chrome；四端原生分页、组织成员治理和真实平台/性能验收仍未完成。

## 本批T10四端原生角色分页（0.35.0）

[原生角色分页契约](<../contracts/native-role-pages-v1.md>)补四端独立严格20行页模型、固定角色GET查询和Previous/Next；当前加载对象/token、期限、完整scope及相邻边界先于取消/nonce/HTTP校验，整页验证及前后fresh授权后才替换基线。复制原始300秒及已知content期限，macOS另以已有bearer到期收窄，其余三端不虚构本地auth TTL。

翻页保持用户/角色/授予撤销和其他卡草稿，按当前页同键重绑行CAS或页外0，成功后才重新确认；失败/保存后显式Reload，无隐藏重读/自动重试。旧200行解析辅助兼容保留但UI无paged失败降级。四端各20源码/参考+8独立oracle+2实际协议共90新方法，另1台账边界；全部原生整合1159通过。两项旧Android源码断言精确升级，保留到期留存元数据无需内容授权与owned IO要求；限定复核无开放finding。六端角色分页源码现齐，原生未编译，组织成员/tenant术语/完整目录与真实平台性能验收仍未完成。

## 本批T10期限一致性与T30证据交接（0.36.0）

限定当前调用链复核与独立反证确认Android/macOS角色Save可能在fresh授权读取跨过原加载期限后继续派发POST，已保留原始/已知content最小值并在角色POST派发前再验；macOS也捕获普通快照已知更早到期，避免后续fresh更长值抹掉。12项新增源码/显式时钟有限回归，不是服务端鉴权/CAS绕过或native执行。合法派发后迟到的有效只读回执允许保留、Save/分页仍需Reload，不代表服务端回滚；iOS现有更严格结果拒绝不被误报为六端共同保证。

[证据绑定交接工具](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/remediation_handoff.py>)按[契约](<../contracts/remediation-handoff-v1.md>)严格校验六份输入、8检查阶段、4套计数、官方台账精确重建，以及全部30项/98需求accepted0。按映射文件SHA摘要/末次重读验证，不接受旧同计数报告；20项隔离夹具通过，大小写与同文件输出别名的自身指纹循环已修复并定点复读关闭。每项剩余工作显式分为代码/运行授权/原生工具链/规则/外部证据/后续范围等非互斥门类，不自动授权或执行。官方证据路径按原序去重，不删除任务或新建验收。

本轮新增32项功能方法（12原生源码/有限回归+20工具隔离）及1台账保护；原生整合目标1171，当前手工/工具范围不等于完整独立安全审计。交接清单在最终官方台账生成后单独生成并--check只读重建验证；只证明映射字节一致性，不是全局原子快照/签名真实性、许可/CVE、真实质量/平台或产品验收。全部T01–T30仍保留且整体objective_complete=false。

## 仓库整理与媒体发布（0.36.0）

新增九分支投影发布工具、15项边界测试和仅供明确授权任务的loopback/RAM非模型演示工厂及8项边界测试；重写主工程、六客户端与服务端双语README，新增方案、发布、版本与媒体索引。2026-12-02T23:44:40.093Z统一源码检查3075通过（903Node+2156Python+9Windows源码+7macOS源码），不包含原生编译或模型质量。已实际采集Web/内置管理区域截图与无声录屏，扩展画面为明确标注的UI harness、非已加载MV3扩展；六张PNG、两份原始MP4、两份4倍速短片及两份GIF的来源/摘要见[媒体清单](<media/publication-manifest.json>)。四端原生未构建/未拍摄，不伪造画面。已关闭临时演示与BrowserSkill任务窗口。Git远程写入及OID以[发布记录](<releases/0.36.0-publication.md>)中的实际结果为准。

## 3. 实际代码检查证据

统一入口：`node tooling/code-check.mjs`。结果见[summary.json](<../artifacts/code-check/summary.json>)。

- Web/扩展独立静态构建、六端边界检查、Python/JSON/XML/plist源码解析及窄范围原生字符串扫描：通过；后者不是原生解析/编译。
- Node逻辑、模拟WebSocket/音轨、strict mock-DOM管理界面/主工作台、扩展及移动源码/状态机：903项。
- Python完整发现：API512、边界154、模型/术语/资产许可/私有在线mock150、原生源码/参考1171、离线评估78、依赖/制品来源91，共2156项；评估仅合成文本/时间，资产仅临时小文件，原生1171项（含Python独立oracle）仍不是编译或原生执行。
- Windows源码检查9、macOS源码检查7。
- **总计3075项测试断言通过**。计数是测试套件，不是3075项产品需求验收；PRD仍只有98项。
- 已修导出只读快照与首次留存补写冲突、TTL299秒兼容、warning非致命、迟到许可取消、跨账号字幕、音源初始化撤权、浏览器合法close码和撤权在途结果等问题。
- 既有Starlette/httpx弃用warning保留；未通过安装包临时变更掩盖。

这些证据不包含原生编译/NAudio ABI、Swift并发、实际音频、浏览器外观、TLS/网络、真实ASR/MT、长时并发、能耗或商店签名。源码中的测试字幕均是明确fixture，不是用户声音。

## 4. 98项需求追踪与未完成工作

[逐项表](<implementation-ledger.md>)与[JSON](<implementation-ledger.json>)覆盖全部98项；代码覆盖标签不等于产品级通过，**0项标为产品验收完成**。

核心剩余：
1. 公共在线音轨/撤权/持久final与易失partial已接；仍需获准粤语在线模型、真实stable语义/快慢模型分层与原生草稿UI真实平台验收（六端候选显示源码已写）、P95、实际授权语料/人工质量与客户端测量（离线评估工具已写，不代表已验）、原生partial编译/真机验收及正式online部署配置（RT/MOD/QA）。
2. Web/扩展处理后PCM数值观察已写；神经VAD/有用语音、低频干扰、原生同等诊断、可配处理profile、网络/模型分层诊断与三阶段短回听仍未完成（CAP）。
3. 四端原生完整团队/内容管理、邀请成员同意、企业SSO/verified signup、密码找回、账号删除/物理设备认证和完整审计（AUTH/SEC）；Web已接修改密码/全部登录撤销，四端已接当前401凭据清理但仍未编译。
4. 真正事件fanout、断线/30秒窗口/跨进程音频恢复、全PRD状态机与多实例故障恢复（同租约短缺口补帧本批已部分接入）（SES/API/OPS）；现有字幕事件窗口过期采用明确snapshot resync。
5. 非Web组织成员/tenant术语写入/完整管理目录分页、版本化历史分页真实大历史/持续修订体验，以及六端导出真实平台验证（扩展入口和四端原生导出均有源码，但原生未编译/浏览器保存未运行），Web真实浏览器体验，云区域/备份删除/录音对象和供应商治理（UI/DATA）。
6. 说话人分离、摘要、双向/TTS与会议SDK/bot（LANG/UI/INT）。
7. 正式计价/补偿、套餐/支付/账务对账、实际GPU容量成本（BILL）。
8. 固定正式HTTPS/WSS、KMS/HA/告警、真实模型许可法务审批、签名/完整runtime-SBOM/灰度/商店审核（OPS/SEC/PACK）；已有固定依赖声明与源码摘要完整性工具，旧两项声明冲突现已精确对齐，但不证明真实安装/ABI/模型兼容、许可证/漏洞或发布真实性；模型门禁仍只是运营者审批的固定hash/用途/到期技术校验。

## 5. 制品与下一阶段

本地 source 基线与静态包清单 `artifacts/packages/manifest.json`（不纳入 Git）由[打包工具](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/package_sources.py>)生成，排除真实密钥/账号数据库/原音/模型/本地路径配置/.venv/.runtime/.data和原型目录。Web/扩展ZIP是静态代码包，四端native仍not_built，没有可宣称已验证的EXE/DMG/APK/IPA。

当前没有任何服务启动许可。入口要求`CANTO_RUNTIME_AUTHORIZED=1`只防误启，不能代替人的明确授权。本轮可以作为代码阶段评审基线；未完成项应按追踪表继续实现，不能把所有剩余归因于禁止运行，也不能标全面产品已完成。
