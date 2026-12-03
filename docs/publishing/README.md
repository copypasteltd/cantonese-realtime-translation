# 仓库公开与按需维护

[English](<README.en.md>) · [文档导航](<../README.md>) · [发布记录](<../releases/README.md>)

> 本页是**公开操作规范与检查门禁**，不是“已经推送”的回执，也不批准产品上线。[发布工具](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/publish_repository.py>)已按实际参数解析源码核对；执行前仍须核对当前帮助、测试与计划。工具缺失／接口不符时停止核对，不拼凑一个看似可运行的替代命令。

## 1. 一个仓库，九个有边界的分支

唯一确认的 Git remote 为：

~~~text
git@github.com:copypasteltd/cantonese-realtime-translation.git
~~~

[GitHub 仓库](<https://github.com/copypasteltd/cantonese-realtime-translation>)作者身份为 **carzygod / carzyg@outlook.com**。配置 remote 不证明网络推送已完成；public 可读也不等于授予源码或模型商用许可。仓库许可证尚未确立，由所有者决定，不代填 MIT／商业条款。

| 分支 | 生成内容定位 | 入口／链接原则 |
| --- | --- | --- |
| main | 完整且经公开排除规则筛选的源码正本；跨端集成在此修改 | 权威代码、契约、构建与总体状态 |
| docs | 文档内容投影，重点是导航、架构、需求、实施／整改、发布和媒体来源 | 保留 docs 内路径；代码链接指向 main，不复制代码冒充另一个正本 |
| web | Web 源码及必要共享代码／构建支持的投影 | 保留 apps/web；根 landing 从本端说明生成并重定向相对链接 |
| extension | Chrome 扩展源码及必要共享支持的投影 | 保留 apps/chrome-extension；不能借 Web 的私有入口 |
| windows | Windows 独立项目与相关支持的投影 | 保留 apps/windows；not_built 不变 |
| macos | macOS 独立项目与相关支持的投影 | 保留 apps/macos；not_built 不变 |
| android | Android 独立项目与相关支持的投影 | 保留 apps/android；not_built 不变 |
| ios | iOS 独立项目与相关支持的投影 | 保留 apps/ios；not_built 不变 |
| server | API／inference-worker 与必要契约、示例、测试支持的投影 | 保留 services 路径；不包含模型／运行数据库／生产密钥 |

投影的准确 allowlist、共享依赖闭包及支持脚本以**该次已审 plan**为准，不默认为把整个 main 都复制过去。main 的跨端全部检查不一定能在组件投影执行；本端命令保留 canonical 路径，缺跨端上下文时回到 main，而不是修改依赖边界。

main 使用 product 根工作树，另八个分支使用 product 内的 .worktrees 子目录。根 .publication 保存本地 plan／publication.json 发布映射收据；.worktrees 与 .publication 为忽略的本地元数据，不应混入公开树。已有目录、Git worktree、分支或远端 refs 碰撞必须先比较身份／历史／内容，不能删除、reset、rebase、force 或覆盖未知工作。

**只在 main 改权威源码和文档，再生成投影。** 不在 docs／组件分支手工修复正文／构建：这样会制造不可追溯漂移。发现修复需要时回 main，检查、重新 plan，并以正常后继提交更新相应投影，不做历史重写。自动生成分支不等于后台自动发布。

## 2. 人工请求与权限始终分开

更新只在用户明确请求时手动运行。没有定时任务、后台监听／自动同步、提交钩子静默 push 或自动发布服务。本次请求允许公开到上述唯一 remote；不批准额外仓库、镜像、GitHub Release 上传、包注册表、商店发行或公网演示服务。

默认工作仍是 CODE BUILD ONLY。此次额外允许的仅是临时 loopback／内存／NON-MODEL Web/API 演示与页面媒体捕获，不允许音频、模型／provider、原生 App／SDK／编译或安装、Docker／WSL／虚拟化。CANTO_RUNTIME_AUTHORIZED=1 仅为防误启动开关，不是人的许可。演示结束要停止自建进程／录制并关闭不再使用的任务标签页。

## 3. 发布状态机：plan → 审查／stage → apply → push → verify

| 阶段 | 允许的副作用 | 必须留下或核对的证据 |
| --- | --- | --- |
| plan | 读取已选源码、构造待公开文件／分支计划；仅指定本地 plan 输出可写 | 精确 remote、源文件摘要、排除理由、九分支内容、媒体是否包含；本地／远端碰撞仍须在 apply／push 前复核 |
| 审查／stage 门禁 | 人工审查计划和候选字节；不是网络发布，也不是另一个自创 CLI | 敏感信息、fixture 真伪、双语链接、许可证、媒体授权／标签、构建范围、状态边界 |
| apply | 离线按已审计划生成 Git 内容、提交与本地独立工作树 | 源摘要仍匹配，作者固定，路径安全，只有批准字节；记录生成 OID／内容摘要／源码关系 |
| push | 明确网络写入唯一 remote，九分支 atomic、non-force | 推前核对精确目的地及远端 refs；不改变未知历史，不含隐式 tag／额外 refs |
| verify | 从同一远端读取 refs，对照本地实际生成 OID | 每个目标 ref 均相等；有区别就报未验证，不用“push 命令发出”冒充成功 |

**stage 是审查门禁，不是当前接口中的 stage 子命令。** 当前确定的动作名只有 plan、apply、push、verify。apply 也不等于远端已更新；verify 完成之前不能写“九分支已发布”。OID 相等只证明选定 Git 对象的一致，不证明签名、许可证、测试确实执行或产品安全。

### 已确定的 CLI 接口

从 main 的完整源码工作树根目录，使用已具备的 Python。命令中不传密码／token；SSH 身份由用户已有的 Git／SSH 凭据渠道处理，不将私钥复制进工程。

~~~text
python tooling/publish_repository.py --include-media plan --output .publication/plan.json
# 先人工审查 plan；下行仅在审查通过后执行，仍为离线本地操作：
python tooling/publish_repository.py --include-media apply --plan .publication/plan.json --message "Publish 0.36.0 source baseline and bilingual documentation" --author-name carzygod --author-email carzyg@outlook.com
# 下两步才接触确认的 GitHub remote；不得无审查批量串行执行：
python tooling/publish_repository.py --include-media push
python tooling/publish_repository.py --include-media verify
~~~

全局 --root PATH、--remote URL、--include-media 必须放在子命令**之前**。--remote 若显式填写只能是本页唯一确认地址；各步使用相同 root／remote／媒体选择。plan 可指定 --output；apply 使用 --plan、--message、--author-name、--author-email，--no-worktrees 仅在明确不创建工作树的方案下使用，不能静默替代用户已要求的独立工作树。没有 --include-media 的计划不可在后续偷偷加媒体；计划过期或文件改变就重新生成／审查，不绕过摘要。

本页命令是接口说明，不是本次执行记录。实际帮助、命令返回码、生成摘要、refs 回读与最终日志由协调发布者记录；当前进度见[0.36.0 公开记录](<../releases/0.36.0-publication.md>)。

## 4. 候选源码与排除规则

公开树使用明确 allowlist，再执行 denylist 和内容复核；不能仅依赖 [.gitignore](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/.gitignore>) 或“git status 看起来正常”。特别排除：

- .venv、虚拟环境、node_modules、缓存、__pycache__、.runtime、.data、services 下实际 data／数据库、SQLite／WAL／SHM、运行 secret 和实际本地配置。
- 密钥、口令／token、Cookie、CSRF、SSH 私钥、证书私钥、未批准模型配置／审批文件、机器绝对路径、真实账号、日志、trace、崩溃转储、原音／用户正文。
- 模型权重／runtime 二进制、corpora／评估实际输入、下载、wheelhouse、SDK、安装包、dist／bin／obj、旧 source／Web／扩展 ZIP 与其他制品包。
- 原型工程、product 外文件、符号链接／reparse 外逃、已有无关工作树内容、Git 元数据和自动发现的额外媒体。

明确可保留的是源码、实际使用的依赖声明与锁、无密钥示例、契约、合成测试夹具和已审文档。已有 [代码检查摘要](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/artifacts/code-check/summary.json>)与[声明依赖清单](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/artifacts/dependency-inventory.json>)可作为**明确例外**保留；这不是允许上传整个 artifacts 目录、测试日志或 ZIP。历史报告必须标历史，不把声明清单称为完整 runtime SBOM／许可证／CVE 审计。

合成测试中的示例口令只有在确认是 fixture、非有效生产凭据且上下文标签明确时才可保留；不能为了消除关键词误报删掉安全测试，也不能以“它在测试里”为理由放行真实 secret。发布者逐一核对候选字节，不回显实际秘密。

### Git 与凭据安全

1. 核对工作目录和 repo root，预先记录未提交的用户／其他协作者改动；只处理批准的候选文件，不把整个磁盘／未跟踪目录 git add。
2. 提交身份仅使用已确认作者；Git remote 名称不是授权，最终 URL 必须逐字匹配。
3. 推前读取目标 refs；未知同名分支、非快进或并发更新必须停止重审。atomic 失败要核对结果，不强推、删 ref 或以其他协议绕过。
4. SSH 代理／系统凭据可供 Git 使用，但不复制、记录或上传秘密。排查鉴权时不打印 credential helper、环境或私钥全文。
5. 推送后读取同一 remote 的全部目标分支并逐一比对 OID；只声明实际通过的范围。没有验证就保留 pending。

## 5. 双语、媒体与手动后续更新

每次明确更新请求按以下顺序：

1. 在 main 做实际源码／文档改动，保持独立 App 边界；核对[实施状态](<../implementation-status.md>)、[98 项追踪](<../implementation-ledger.md>)及[T01–T30](<../remediation-status.md>)，仅以新增证据修改对应事项，不批量升级 accepted。
2. 同批维护中文／英文 README、版本记录和变更日志；不同语言的功能、限制、数字、命令与链接必须对应。先确认仓库许可证决定，未决定继续写“未指定”。
3. 有媒体才审来源清单：显式列 path、SHA-256、public=true、contains_personal_data=false、采集方式／版本／命令和限制。只有同意公开的文件可加入 --include-media；清单不存在、摘要不符或含敏感信息则不纳入。[媒体索引](<../media/README.md>)当前逐项记录待采集／实际状态；机器清单路径约定为 docs/media/publication-manifest.json，由协调者按真实文件生成。
4. 实际 Web／管理页标“实际页面，NON-MODEL 演示”；扩展 harness 标“非实际 MV3 运行”；合成字幕必须标合成；原生 not_built 不作运行图片。不得使用 AI 生成或套壳 UI 冒充原生截图。
5. 用现有环境重新执行[不启动服务的统一检查](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/code-check.mjs>)及发布工具相关测试，保存该次命令／时间／结果／摘要；不复用 3052 历史数字冒充最新检查。缺依赖就报告，不安装。
6. 重新 plan，人工审查，离线 apply，核对作用域，再明确 push 和 verify；发布记录仅在远端回读证据齐备后更新完成状态。

若无需网络更新，停在本地审查／apply 并明确“未 push”。若只有媒体、文档或本地检查完成，就只报告那些事实。仓库公开不能替代真实音频／模型质量、原生编译、分布式 HA、签名、公证、商店或许可证审批。
