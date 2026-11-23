<!-- 新离线输出格式见报告智能体文档，旧运行文件不迁移。 -->
# 汽车周报指标、离线快照与报告

`snapshot`/`baseline` 使用固定 SQL 和确定性本地计算；`report --snapshot-id ID` 支持离线报告；`report --tenant-id TENANT --start YYYY-MM-DD --end YYYY-MM-DD` 直接查询公司数据库，先固定统计，再由报告 Agent 自主追加受控 SQL。两种模式均生成 analysis.json 与最终 report.md。报告命令详见 [第一版报告智能体](../../docs/汽车周报报告智能体.md)。最终生成可离线打开的 report.html，保留 Markdown。snapshot 默认不读取 ASR；公司模式 report 默认按营销意向分层读取 ASR。主动采集可通过 `--include-tagged-asr` 读取有允许标签通话的 ASR 目录及片段，详见 [ASR 采集说明](../../docs/汽车周报ASR采集.md)。完整指标拆解、证据边界和计算规则见 [指标与 SQL 说明](../../docs/汽车周报样例指标与SQL说明.md)。已有实库快照由用户运行取得；本次 ASR 扩展仅做离线验证，未连接数据库。

## 目录导航与阅读顺序

| 目录 | 职责 |
|---|---|
| `common/` | 配置、常量、统一路径及 JSON 文件操作 |
| `data/` | 数据库连接、租户发现、基础查询及快照采集读取 |
| `analysis/` | 指标计算、ASR 样本与证据校验 |
| `agents/` | 模型客户端、结构化输出类型与受控 SQL 工具 |
| `reporting/` | 命令处理、报告主流程与结果保存 |
| `resources/` | SQL 模板、提示词及业务映射配置 |

建议从 `__main__.py` → `reporting/cli.py` → `reporting/weekly.py` 开始阅读，再按需要查看数据访问、统计与模型模块。各函数说明包含用途、调用模块、输入与输出；内部辅助函数的调用方为所属主流程。所有子包导入均不主动建立数据库或模型连接。

- **baseline（基础统计）**：固定查询和计算步骤，不调用大模型。
- **metrics（统计指标）**：通话数量、分布和经口径确认的业务比例。
- **mapping（业务映射）**：数据库原值与业务含义的对应规则，默认配置为 `resources/metric_mapping.json`。
- **evidence（引用依据）**：支持报告陈述的指标、原话或成功查询结果。

命令行入口保持不变，新增 ASR 分层参数并兼容旧总上限参数；Python 内部模块统一使用新目录导入，不保留旧导入路径。SQL 保持不变；默认映射现为数据库来源说明与精确规则 v2；模型输入改为有定义的 v2 分组证据。旧快照仍按原版本读取，代码或路径变化只触发现有摘要提示，不修改快照。

## 一键采集、统计与报告

在项目根目录执行下面一条命令（将租户及日期替换为实际范围）：

```bash
bash scripts/auto_weekly/run.sh --tenant-id 000000 --start 2026-10-26 --end 2026-11-02 --industry 汽车 --include-tagged-asr
```

脚本依次执行 `snapshot → baseline → report`。只在第一步连接数据库采集，后两步复用同一快照；离线报告仍需要访问配置的模型服务，不进行自主追加 SQL。使用项目 `.venv/bin/python`，连接和模型配置默认读取项目根目录 `.env`，不需要激活 conda。

`--include-tagged-asr` 显式采集带标签通话的转写正文，报告默认按营销意向原值分层，每层两轮、每轮最多 10 通；历史快照未覆盖的通话标为未采集。若不需要原话核对，去掉该参数并添加 `--skip-asr`；不采集正文或跳过核对时，报告通常为 `partial`。转写正文会保存到快照，选中原话会发送给配置的模型服务。

| 参数 | 用途 |
|---|---|
| `--tenant-id`、`--start`、`--end` | 必填，结束日期不包含 |
| `--account-id`、`--industry` | 可选范围过滤 |
| `--env-file`、`--mapping-file` | 使用指定配置和业务映射 |
| `--output-dir` | 输出根目录，默认 `outputs/auto_weekly` |
| `--include-tagged-asr`、`--asr-tag-mode` | 显式采集转写；模式沿用原命令 |
| `--asr-mode stratified\|legacy` | 默认分层；legacy 为旧顺序抽样 |
| `--asr-per-layer`、`--asr-rounds`、`--asr-seed` | 每层每轮数量 1..10（默认 10）、轮次 1..2（默认 2）、种子（默认 0） |
| `--asr-limit`、`--skip-asr` | 单独指定旧总上限时沿用顺序抽样；与显式 stratified 冲突；或跳过核对 |
| `--task-timeout` | 读取、统计、ASR 阶段预算，默认 600 秒 |
| `--report-timeout` | 独立报告生成阶段预算，默认 600 秒 |
| `--no-ssh` | 直连数据库或复用已建立隧道 |

每次创建独立的 `outputs/auto_weekly/pipelines/run-XXXXXXXX/`，其中 `snapshots/<ID>/` 保存采集结果，`runs/` 下分别保存 baseline 与报告结果。终端会打印本次目录、快照编号、baseline 的 `analysis.json` 和报告的 `report.md` 路径。重复执行不会覆盖旧结果。

采集或 baseline 未成功时停止后续步骤；报告为 `partial` 或 `failed` 时保留结果并返回非零退出码，不能将流程走完等同于完整成功。缺少业务映射时即使生成报告也可能为 `partial`。使用 `bash scripts/auto_weekly/run.sh --help` 查看选项。相对文件路径按启动脚本时所在目录解释。

## 手动采集和复用

下列为未来运行命令，未执行：

```bash
python -m apps.auto_weekly snapshot --tenant-id 000000 --start 2025-10-26 --end 2026-11-02
python -m apps.auto_weekly baseline --snapshot-id SNAPSHOT_ID
```

采集必须明确日期，结束日不含；可选 `--account-id`、`--industry`。清单保存原始范围和采集时间，不按天过期或自动刷新。重复主动采集生成新 ID，不覆盖；同一快照可跨天重复统计。

默认结果在已忽略提交的 `outputs/auto_weekly/`：`snapshots/<ID>/` 保存完整 JSONL、manifest.json、queries.jsonl；`runs/<ID>/` 的新离线任务只保存 analysis.json；report 额外生成 report.md 和最终 report.html。查询日志记录实际 SQL、参数、时间、页行数和状态；所有语句只能经 sql_loader.load_sql() 加载。主键分页无 500 行上限；全部必要数据集成功写完才标记 complete。失败保留 failed 清单，不当作空数据。查询错误只记录错误代码，日志不含连接凭证。

`baseline --snapshot-id` 在读取配置或导入数据库驱动前分流，范围来自清单；如另传范围参数则逐项要求完全相等。不读取 .env、不建立 SSH/MySQL、不回源。缺文件、摘要失败、不兼容版本时报告缺项，仍可直接查看保存的原始文件。离线记录数据库查询次数为 0，展示原采集时间。更改 SQL/代码但输入仍兼容时提示摘要变化，允许本地重算；新增必需输入时需更新输入版本要求。

`resources/metric_mapping.json` 默认全部未确认，只输出原始分布和缺口。经业务确认精确值映射后，可用 `--mapping-file PATH` 选择配置；每次保存配置内容及摘要。标签和明细先归并为通话集合再交叉，不重复计数；未知/冲突单列，未提及不等于否定。三条件预约按集合交集，漏斗逐级嵌套。具体映射格式和分母见指标文档。complete/success 是采集或运行状态，不能当作所有业务指标均已支持。

## 连接与保留的预览

在线分支仍使用根目录 `.env` 的 MYSQL_* / SSH_*（环境变量优先），自动隧道结束后关闭；直连或已有隧道使用 `--no-ssh`。不需要模型密钥。连接使用只读、repeatable read 一致性事务，查询超时 15 秒；当前仅支持 MYSQL_SSL=false，要求 TLS 时不静默降级。表结构、业务时区和实际值仍待运行核对。

```bash
python -m apps.auto_weekly discover-tenants
python -m apps.auto_weekly baseline --tenant-id TENANT --start 2026-10-26 --end 2026-11-02
```

discover-tenants 仅跨租户聚合发现，默认全部历史，可指定周期，不接受 tenant/account/industry。在线 baseline 仍是基础预览，默认上一个北京时间完整自然周，可选行业与账号；可用时间/行业发现保留租户发现范围。每项最多 500 行，截断或失败为 partial，不能当作完整快照。正常退出码 0，partial/failed 为 1。

## SQL 分类

| 目录 | 用途 |
|---|---|
| [discovery](resources/sql/discovery/README.md) | 租户、行业、账号及范围发现 |
| [schema](resources/sql/schema/README.md) | 字段和索引核对 |
| [calls](resources/sql/calls/README.md) | 通话统计与完整基础记录 |
| [tags](resources/sql/tags/README.md) | 标签目录、覆盖、原值及完整允许标签 |
| [analysis](resources/sql/analysis/README.md) | 明细目录、允许结果、音频 QA 问题目录 |
| [qa](resources/sql/qa/README.md) | 标准问题、推荐话术、相似问、规则、分类、绑定 |
| [knowledge](resources/sql/knowledge/README.md) | 文件夹、文档、文件和解析元数据 |
| [filters](resources/sql/filters/README.md) | 固定范围片段 |
| [session](resources/sql/session/README.md) | 只读、隔离级别、超时与一致性快照 |

QA/知识按租户分别采集，保留删除、状态和有效期，不做一对多联结数量统计；仅为建议素材，不证明通话使用。音频 QA 仅限定主表账号范围并读取分类/问题目录，不读取 answer，账号归属未证实前不纳入指标。两个 ASR 相关表 task_id 不关联。导出允许列表见 definitions.py；ASR 正文为显式选择的新增导出，包含原话且未脱敏，snapshot/baseline 不发送给模型；显式运行 report 时默认按意向原值分层，每层最多 20 通发送给模型观察及核对，可用 --skip-asr 跳过。旧快照不追加。

## 离线验证

2026-11-03 已运行离线与模拟模型测试；未运行真实模型请求。本次覆盖：SQL 迁移和原统计回归、1001 行完整分页、不覆盖快照、失败/缺项/篡改/版本不兼容、离线禁止导入凭证和连接模块、重复结果一致、同通话交叉、未知预约、非嵌套条件、零分母、600 秒边界及评分/质检覆盖。

```bash
python -m unittest discover -s tests/auto_weekly -p '*_test.py' -v
```

## 运行预算与质量检查

读取、统计、ASR 默认共用 600 秒预算，使用 `--task-timeout` 调整；之后报告生成独立分配 600 秒，使用 `--report-timeout` 调整，涵盖全部章节、修复及报告追加 SQL；超时为 failed 并保留已保存结果。停止后额外清理最多约 60 秒；阻塞的第三方操作不能被 Python 强制终止，清理失败不会声称资源已释放。数据库操作使用同一个独占线程，保持只读一致性事务。

analysis.json 在原结构上新增 errors：code、stage、message、retryable 及可选定位。issues 保留；retryable 是诊断信息，不会增加自动重试。报告布局及占位符不变。程序只拦截明确的受控指标句式错配，其他自然语言仍需业务复核。

安装 `.[auto-weekly-dev]` 后，在项目根目录执行 `bash scripts/auto_weekly/check.sh`，检查 Ruff、Pyright、离线回归及核心统计、证据与 SQL 边界的覆盖率（至少 80%）。不访问真实数据库或模型。

## 模型结果校验失败时

报告现在接收程序提供的可用引用编号。首次结构或引用校验失败时，将安全错误定位反馈给模型，最多重新生成一次完整报告，仍受原 600 秒总预算和现有 SQL 查询预算限制；再次不通过仍为 failed，不会删除错误引用来伪造成功。错误记录保留失败尝试，最终是否成功以 meta.status 和 report 为准。

errors.details 对引用错误记录报告分组、陈述索引及受限引用编号；对于无法安全显示的编号记录摘要。结构错误仅记录字段路径和错误类型，不在 errors 中保存模型正文或异常输入；report_attempts 单独保存模型实际返回，供本地排查。ASR 失败子集的原有一次重试也会获得字段反馈，提示词明确逐通输出结构；同一 call_id 的多个 ASR 任务合并分析，片段和原话保留真实 task_id 来源。

已有快照无需重采。例如，仅重新生成本次失败运行的报告：

```bash
.venv/bin/python -m apps.auto_weekly report --snapshot-id 20261103T173303-b2a73ffcf5804198992808c75f92def1 --output-dir outputs/auto_weekly/pipelines/run-ozDvo4HU
```

这会创建新的 runs 子目录并调用配置的模型服务；保留原快照、baseline 和失败结果。即使模型校验通过，ASR 覆盖不足或待确认映射仍可能导致 partial。

## 报告实时日志与失败定位

`report` 自动在本次 `runs/<ID>/run.log` 记录阶段、耗时、ASR与报告尝试次数和安全错误定位，同时实时输出到终端；等待期间每15秒输出进度。`analysis.json` 的 `errors` 保留错误类型及定位，`diagnostics` 保存最终原因、耗时和日志路径，`report.md` 展示运行诊断。日志不保存密钥或内部 thinking；默认显示限长的公开模型输出和工具过程，完整公开事件另存 react.jsonl。结果写入失败会在终端明确提示；强制终止可能没有最终摘要，但已刷新的日志仍保留。

报告现支持 `M/asr_coverage/...` 覆盖统计引用，只有允许清单中的编号可引用，不改变覆盖统计或业务指标口径。此前的结果不会补写日志，需重新执行第三步生成新结果。

## 报告流程阅读入口

`reporting/weekly.py` 保留预算入口、阶段顺序、异常处理与资源清理。
业务细节按以下顺序阅读：

1. `reporting/context.py`：`ReportRun` 管理结果、证据、阶段和检查点。
2. `reporting/stages.py`：读取校验、固定统计、ASR 准备、报告生成修复和状态判断。
3. `reporting/asr_review.py`：批次核对与失败样本重试。

公司查询的检查点在异步查询完成后由主协程提交；查询线程不写报告结果。
超时取消不接收迟到查询结果，保留最后一次已提交记录。心跳只输出进度；
变量日志在阶段和检查点更新，仍采用限长预览。

## 报告调试产物与日志

每次 report 额外保留 mapping.json（完整配置及摘要）、evidence.json（可引用证据）和
report_attempts/attempt-01.json 等尝试记录（冻结的输入 payload、实际输出、结束状态、校验错误）。
失败原文仅用于诊断，不作为通过校验的正式报告；无法取得输出时明确标记。
默认 info 日志显示业务摘要；--log-level debug 显示限长字典更新，流水线支持透传。
历史运行不会追补不存在的模型返回。所有产物本地保存，不包含密钥或推理上下文。

## v2 输入层：实际执行顺序与数据关系

```text
读取校验 → 固定统计 → 指标定义与初始证据
→ ASR 核对 → 分组证据与 payload
→ 模型生成／成功查询 → 校验及一次修复
→ 保存正式结果与调试产物
```

| 阶段与实际函数 | 输入 | 输出 |
|---|---|---|
| `load_inputs` → `validate_inputs` | 指定快照或公司数据、范围 | 校验后的 manifest、原始记录；不回退到其他来源 |
| `calculate_metrics` → `metrics.calculate` | 记录、完整 mapping | 固定 statistics，保存在 `analysis.json.metrics`；算法不变 |
| `build_metric_catalog` → `metric_definitions` | statistics、映射状态、范围 | 有定义的初始证据、不可用状态和过滤诊断 |
| `prepare_asr` → `review_batches` → `commit_batch` | 样本及模型核对结果 | 已校验原话与发现；失败原话不进入证据目录 |
| `generate_report` → `build_payload` | 同一份证据目录、ASR 发现、限制 | `payload_version: 2`，按基础统计、原始分布、业务指标、数据质量、原话、成功查询分组 |
| `QueryTools.query_analysis` → `query_evidence` | 已受范围和语法约束的 SELECT | 完整成功结果及带值、单位、SQL、行分组上下文的证据；目的不确认业务口径 |
| `validate_analysis` → 一次修复 → `write_report` | 模型输出、同一证据目录 | 保持 `ReportAnalysis` 结构与原 M/A/Q 引用编号，新增 S 分层计数引用；数值由同一证据渲染 |

statistics 是程序计算的完整逐项聚合，mapping 说明原始值能否解释为业务含义，
evidence 是经过定义与可用性筛选的对外证据，payload 只是将同一证据按组发送给模型。
payload 不再重复传输完整 metrics、裸数字引用清单或裸原话编号清单。
ASR 发现通过 ref 关联原话，原话正文只在证据中发送一次。
成功 SQL 在工具回复中立即返回 evidence，进入同一目录；修复输入包含已成功查询的新证据。
未知单位的 SQL 数值保留在本地查询记录中，不能引用。

每个数值证据包含 `ref/name/value/unit/definition/status/scope/limitations/context`，
比例的 `fraction` 同时给出分子、分母数值及分母定义。单位由显式定义或 SQL 表达式确认，
不通过路径后缀、别名或 purpose 猜测。日期、标签原值和交叉分组取值保存在 context，
不是可引用数值。多值标签不可相加，交叉统计的分母是当前交叉分组通话，
质检通过率的分母是业务有效范围内已判断质检的通话；质检判断覆盖率的分母才是业务有效通话。

例如 `M/duration/mean_seconds` 的单位是“秒”，分子是合法时长之和，分母是时长有效通话数；
`M/by_day/coverage_percent` 的单位是“%”，表示日期字段非空通话数除以范围内总通话数，
不能改称接通率。`analyze_status` 是原始分析状态，非空或分析成功不能支持有效通话占比。
提示词、few-shot 和已知句式校验均约束这两类错配；自然语言规则仍不能代替业务复核。

业务映射已确认且观察到明确否定时，计数与比例可保留 `value: 0`；
未确认映射、缺失数据和零分母分别在 `unavailable_metrics` 中标明原因，`value: null`，不能补零。
标签没有非空观测时标为“暂无可用观测”，不展开枚举零值；必要分母和非零缺口仍保留。
零问题质量检查合并为程序生成的 quality_summary，逐项路径留在本地诊断文件，
不开放大量零问题引用。摘要不能推导接通率、总体准确率或经营效果。

每次报告目录额外保存：

| 文件 | 用途 |
|---|---|
| `analysis.json` | 正式结构化结果、完整聚合、ASR 核对及运行状态 |
| `mapping.json` | 完整配置、版本和摘要 |
| `evidence.json` | 与模型输入、引用校验、渲染共用的对外证据目录 |
| `evidence_diagnostics.json` | 被过滤数量、缺少定义的字段路径、零问题检查路径及不可用指标 |
| `report_attempts/attempt-01.json`、`attempt-02.json` | 每次调用前冻结输入；成功、失败、超时均保留输出可得性和错误 |
| `report.md`、`run.log` | 可读结果和默认业务摘要；debug 仍采用限长预览 |

失败时先看 `analysis.json.meta.stage/errors` 与 `run.log`，再按错误中的组和索引查看
对应 attempt 的 input_payload/output。缺少引用或单位定义时查看 evidence_diagnostics，
不从完整统计里自行拼接新编号。第二次仍失败就保留 failed，不删错引伪装通过。
所有新产物仅写入本次新运行目录，不迁移或改写历史运行、原快照与完整统计。

离线比较输入字节数和证据数量：

```bash
PYTHONPATH=.:src .venv/bin/python scripts/auto_weekly/compare_input.py
```

该脚本使用默认映射和已确认映射的测试样本，比较紧凑 UTF-8 JSON（不含系统提示词、
ASR 和实时 SQL），并检查正常原始分布计数和占比仍可引用。v2 增加逐项定义和上下文，
因此总输入字节数可能增加；不通过删除正常业务分布来缩短输入。结果仅是本地样本比较，
不代表真实模型 token 计费或生成效果。

2026-11-04 离线验收：`check.sh` 通过，95 项测试全部通过，Ruff、Pyright 通过；
覆盖率检查已纳入新增输入构建、定义表和 SQL 证据模块，核心合计覆盖率 93%。
未连接真实数据库或模型。统计计算、紧凑化、快照、默认映射和输出模型文件与重构前逐字一致。

| 离线样本 | v1 输入字节 | v2 输入字节 | v1 可引用证据 | v2 可引用证据 |
|---|---:|---:|---:|---:|
| 默认映射 | 13,560 | 67,850 | 177 | 86 |
| 部分已确认业务映射 | 22,463 | 146,435 | 277 | 182 |

以上分别过滤 39/47 项零问题检查和 52/48 项无观测展开项；缺少定义字段均为空。
逐项定义、范围与使用限制增加了输入体积，属于本次语义可解释性的成本，不声称压缩了输入。
正常原始分布和交叉业务计数及比例由比较脚本和回归测试检查保留。

## HTML 报告（校验后最后生成）

报告流程现在先完成结构化 JSON 分析、SQL 新证据合并、引用与业务口径校验及最多三次局部修复，
保存 JSON、调试产物和 Markdown 后，最后原子写入 `report.html`。HTML 阶段不调用模型。
`report_format.txt` 只指导分析内容组织；页面由本地模板渲染，数字、图表和原话读取同一证据目录。
findings 支持可选 section：lead_quality、appointment、customer_needs、speech、growth、team、exploration；
旧输出缺少分类时归入其他发现。没有内容的章节和导航不展示。

页面参考《周报样例2》的页头、卡片、导航和分析结构，内嵌 CSS/SVG，可离线打开。
不依赖图表 CDN，不包含追踪或营销脚本；业务文本统一转义。分析失败时显示未完成，
HTML 写入失败仍计为运行失败，定位见 analysis.json/errors 与 run.log。

离线生成虚构样本预览（不访问真实模型或数据库）：

```bash
PYTHONPATH=.:src .venv/bin/python scripts/auto_weekly/preview_html.py
```

终端打印最终 HTML 路径；同目录保留 JSON、Markdown 和完整诊断。

## 每轮 ReAct 日志

默认 info 级别也会逐轮打印 ASR／报告 Agent 的 LLM 开始、结束、耗时、token 用量，
以及可见回复、计划调用的工具、参数（包括 SQL purpose）、执行开始、结果及结束状态。
每次 analyze 调用有独立调用序号，轮号在该次调用内递增；报告修复和 ASR 重试可据此区分。
模型仍使用非 token 流式请求，完成本轮返回后立即输出事件，不等整份报告结束。

终端及 run.log 的单条内容限长，完整可见事件逐条追加到本次目录的 react.jsonl。
结构化报告经 GenerateStructuredOutput 工具返回时，其参数也可在工具参数日志中查看。
中途取消时保留尚未闭合的可见输出。日志记录模型实际可见回复、工具意图与执行轨迹，
不记录 thinking 事件，不要求模型额外输出内部思维链，不打印模型配置或请求凭证；
已知模型密钥会脱敏。react.jsonl 可包含模型原文、SQL 和业务查询结果，按本地调试产物保留。
这些日志不作为统计或报告证据，不改变查询预算和校验规则。


## 意向分层抽样与七维 ASR 观察

默认 `report` 使用 `--asr-mode stratified --asr-per-layer 10 --asr-rounds 2 --asr-seed 0`。每层第一轮最多 10 通，第二轮从剩余候选最多取 10 通；候选不足时按实际数量，不重复补足。`--asr-per-layer` 指每层**每轮**配额。显式 `--asr-limit N` 且未指定新模式时保留按 call_id 顺序抽取的旧行为；`--asr-mode stratified --asr-limit N` 报参数冲突。

```bash
.venv/bin/python -m apps.auto_weekly report --snapshot-id SNAPSHOT_ID --asr-per-layer 10 --asr-rounds 2 --asr-seed 0
.venv/bin/python -m apps.auto_weekly report --snapshot-id SNAPSHOT_ID --asr-limit 10
```

`analysis/stratified.py` 先按 call_id 去重，收集“营销意向”的非空原值并去重：一个原值进正常层，没有非空原值进“意向缺失”，多个不同原值只进“意向多值待核对”。不合并原值、不解释为高、中、低；前后空格只用于空值判断，不用于归并。内部 stratum_id 和 kind 区分同名辅助层与真实业务原值。

每层按 SHA-256 排序（算法版本 `intent-sha256-v1`），散列输入为算法、种子、层类型、原值、call_id 的 JSON 数组；以 call_id 作为散列相同的排序补充。与数据库行返回顺序、Python 随机库版本无关。`asr_sampling.json` 保存范围、算法、种子、配额、完整候选顺序、检查记录、每轮实际入选 call_id 和状态。

公司模式的数据流为：固定范围 calls/tags/details → 全范围 ASR 任务目录（`asr/report_tasks.sql`）→ 分层候选顺序 → 按 call_id 读取该通话全部 task_id 的正文（`asr/report_segments.sql`）→ 校验正文 → ASR 模型观察。任务目录、正文查询都保留租户、半开日期、账号及行业条件，不以非空标签作为入口，无标签通话也可进入缺失层；正文读取不再受旧全局 10 通限制。同通话多任务按 begin、id 合并排序，不按后缀推定角色或版本；合并后单通超过 12,000 字符、片段时间无效或无有效正文时记录原因并从本层补选。模型失败仅重试原通话一次，不换样。

快照模式仅使用已有材料，绝不回源或改写快照。现有 `--include-tagged-asr` 采集范围仍是带允许标签通话；历史快照没有覆盖的目录或 ASR 标为“未采集、无法判断”，不能解释成没有转写。若需要覆盖无标签通话，应在经授权的公司模式运行；重跑旧快照不会凭空增加材料。

`resources/prompts/asr.txt` 负责逐通原话观察和标签核对，要求先读原话再核对，不能用层名或原标签自证结论。保留 labels、discoveries，新增七项 dimension_reviews：意向与线索质量、客户需求与市场信号、客户异议与阻碍、预约与跟进推进、话术动作与客户回应、表达风险与信任边界、新线索与待验证假设。每项返回 dimension/status/description/evidence；七维必须完整且不重复。“有观察”须有连续、逐字、可定位的原话；“本段未观察到”和“证据不足”不能解释为业务否定或零发生。原话统一校验片段、通话和任务归属。标签冲突需要反向原话，不能因为未提及而判断冲突。程序验证结构及原话定位，解释是否合理仍需业务复核。

抽样轮次与实际模型请求批次分开：每个请求最多 10 通、24,000 正文字符，需要时将同层同轮拆成多个请求。每次输入、输出及逐通校验结果保存到 `asr_attempts/attempt-NNNN.json`；中断时仍保存请求状态。`run.log` 与真实客户端的 `react.jsonl` 显示分层、抽样轮次和实际请求批次。成功子集在重试前保存结果和原话，超时保留已完成轮次及未完成状态；所有工作仍共用默认 600 秒预算。

`analysis.json.asr.stratified_summary` 由程序从成功 reviews 生成，逐层逐轮列候选、已检查、正文合格、入选、成功、失败和待完成数，并列七维三种状态计数。单位为“通”：层候选为层全集，本轮候选为该轮开始时剩余候选，不能跨轮相加；合格数只统计已检查候选，未检查不补零；维度分母是本层本轮成功且执行维度分析的通话。历史 reviews 缺少 dimension_reviews 时标记“未执行维度分析”，维度计数为不可用（null），不补成零。空轮次同样没有维度分母。

分层计数登记为 `S/<stratum_id>/<round>/...` 证据及数值占位符，与原 M 指标独立，原固定业务指标算法和口径不变。报告 payload 同时提供各层各轮观察、程序汇总及原话引用，在原报告分析调用中比较重复现象和个案，不增设组级调用。HTML 在报告校验后渲染，展示覆盖表、维度分母和逐通原话，并标注层与轮次。Markdown 保留同一汇总和观察。

固定分层配额不代表真实总体构成；不能将混合样本占比当成总体比例，不能以两轮一致宣称统计显著性或总体准确率。观察不证明真实到店、成交、员工身份、个人能力排名或话术因果效果。coverage.status 的 complete 表示抽样及入选分析完成，不表示遍历了全部通话；正文跳过、未采集、失败或未完成会标 partial/not_executed，缺口可在抽样清单中定位。

离线演示：运行 `PYTHONPATH=. .venv/bin/python scripts/auto_weekly/preview_html.py`，会生成包含多种意向原值、辅助层和两轮抽样的虚构数据 HTML，不调用真实模型或数据库。验收执行 `bash scripts/auto_weekly/check.sh`；涵盖种子复现、原值去重、跨层跨轮互斥、配额不足、正文补选、无标签公司查询范围、历史快照缺采集、七维和原话校验、模型失败重试、超时检查点及汇总/引用/HTML 一致性。


## 命令模式、模型输出与 ReAct 日志

`bash scripts/auto_weekly/run.sh --tenant-id 000000 --start 2026-10-26 --end 2026-11-02 --industry 汽车 --include-tagged-asr` 是有效命令：采集快照、计算 baseline，再基于同一快照调用模型生成报告。报告阶段数据库查询次数为 0，不注册追加 SQL 工具；仍会记录模型调用及 GenerateStructuredOutput 结构化工具过程。没有追加 SQL，不代表没有运行 Agent。

需要报告 Agent 主动追加范围内只读 SQL 时，使用公司模式命令（不要带仅供 snapshot 使用的 `--include-tagged-asr`）：

```bash
.venv/bin/python -m apps.auto_weekly report --tenant-id 000000 --start 2026-10-26 --end 2026-11-02 --industry 汽车
```

脚本使用脚本自身所在项目的 `.venv` 和代码，启动时打印代码目录及 Python 路径。桌面项目与 Codex 工作树可能是不同版本；切换当前终端目录或增加 `--log-level debug` 不能给旧客户端补上 ReAct 日志。

报告客户端消费 `Agent.reply_stream(..., yield_final_msg=True)` 的公开事件。默认 info 级别已显示模型开始/结束、完整可见文本块、工具名称/参数、执行结果、最终结构化输出及调用状态；`--log-level debug` 额外显示业务变量预览，不是启用 ReAct 的开关。终端和 run.log 的单条输出限长，完整公开事件保存为本次报告目录的 `react.jsonl`；内部 thinking 不记录。`OPENAI_STREAM` 在 `.env` 中默认 true，服务不支持流式时可设 false：仍记录逐轮事件，但正文需等待该次模型响应完成后才出现。切换不会绕过结构及引用校验。

失败定位：先看 `analysis.json.errors` 与 `run.log`，再看 `report_attempts/attempt-NN.json` 中的 output/candidate/validation_errors，及 `react.jsonl` 中对应调用。报告失败可能是模型已返回但内容未通过校验，不等于模型未响应；结构化输出只是候选，验证通过后才接受。历史失败目录不会追补不存在的 ReAct 事件。


ReAct 日志只在完整文本块、工具参数或工具结果结束时记录，不再记录流式片段；工具参数 JSON 解析后以中文显示。终端长内容仍限长，完整内容见 react.jsonl。OPENAI_STREAM 仅控制模型传输方式。最终保存同时生成 report.html；失败页显示状态、诊断和可信基础信息，不展示未通过校验的模型报告。旧证据格式也可呈现，不要求重新采集。


## 备忘录 TODO：统计数据与呈现

- [ ] 内存管理暂不实施：后续评估JSONL流式读取、分批聚合及磁盘中间存储，避免全文件读取和长文本复制。当前datasets仍为内存中的calls/tags/details列表。
- [ ] 图表准备及呈现暂不实施：后续根据已核对统计结果构建分类柱状图、日期折线图；采集缺口不能绘成零值。
- 当前calculate新增by_category，按数据库call_category原值分别输出通话数、合格时长数量、总时长、均值、中位数及呼叫方向分布；不将分类转换为业务有效结论。
- 意向和确定预约尚需补取真实字段原值；本次不新增其转换规则或交叉统计，不从details摘要猜测指标。默认mapping已升级v2并去掉confirmed；calculate(datasets, mapping)接口保留，v2业务统计写入database_metrics，未就绪指标不计算。


## 工作区成果合并记录（2026-11-05）

已合并语义证据payload v2、可选章节HTML、分层ASR和七维观察，以及桌面版Token预算保护、初次生成后最多三次局部修复。所有旧运行和快照保留。此为合并时状态；随后mapping已升级v2并移除confirmed，datasets结构仍保留原始calls/tags/details；内存管理和图表仍为TODO，未实施。默认ASR模式遵循合并代码的分层模式，显式--asr-limit沿用顺序样本。日志不输出流式片段。

报告输入预算默认32768上下文、4096输出预留、2048安全余量；需本地tokenizer。修复逐项保留草稿和错误定位，不能通过换样或补零隐藏失败。


## 数据库指标 mapping v2（2026-11-05）

默认文件为 `resources/metric_mapping.json`，只有 `intent`（意向）、`appointment`（确定预约）、`business_valid`（有效通话）。已去掉 `confirmed`。每项明确 `label`、`definition`、`status`、`reason`、`sources`、`selected_source`、`rules`；来源逐项写明数据库表、SQL模板、结果字段、标签/明细名称、明细type及现有材料限制。预约时间仅为 `context_sources`，不能作为预约结果规则。

- `pending_source`：正式来源未核定，selected_source为null，不计算。
- `pending_values`：已列定候选字段，仍缺实际原值规则，不计算。
- `ready`：已核定唯一来源与实际枚举规则，才按该来源执行精确值匹配。意向output必须等于原值；预约与有效通话只能使用人工核对后的原值到true/false规则。

当前默认三项均未就绪；不从“同意到店=是”、时间非空、摘要、ASR、时长或分类推断业务结果。候选字段仍有采集白名单缺口，修改mapping不会自动扩大SQL采集范围或回源。下一步需另行调整采集并核对真实原值，不能直接改status绕过。

`load_mapping` 校验版本、来源、范围、状态、规则及原值冲突。`calculate` 对v2保留原有基础统计（含duration_bands、by_category），另返回 `database_metrics`；每项未就绪时只有状态、原因及空by_category，不补业务零值。就绪后按所有call_category原值分别计算：同通同值去重、多原值冲突退出已判断分母，未知数包含冲突；values中比例分母为judged_calls，coverage_percent分母为该分类全部通话。没有已判断通话时values为空，分母为0，覆盖率按实际记录计算；空分类全集的比例为null。

v2不会进入v1的高意向归并、业务有效范围过滤、日期∩时段∩确认预约公式，也不生成意向×预约交叉。v1自定义mapping继续按旧版语义读取，不迁移、不覆盖历史运行。运行mapping.json保存原配置与摘要，analysis.json保留状态、来源和未就绪原因，ReAct日志显示可执行/待核对数量。

离线真实材料示例见 `outputs/auto_weekly/examples/datasets-Bwcli9t2/mapping-v2.json` 和 `calculate-output-v2.json`。原datasets及原calculate-output.json保留。内存管理、图表和采集清理仍为TODO。


## 分章节报告与 v3 模型上下文

报告依次生成线索质量、预约推进、需求异议、话术洞察、增长卡点、团队能力和开放探索，最后生成概况与汇总建议。缺少相关证据的章节记录跳过原因；通过章节保存在 `analysis.json.report_sections`，其他章节修复不会重新生成它们。报告失败仍保存已通过章节，不自动跨运行恢复。

公共证据规则位于 `resources/prompts/report_common.txt`，每个章节的任务位于 `resources/prompts/sections/`。这些是 v3 实际运行提示词；旧 `report.txt` 和 v2 `build_payload` 保留供兼容调用与历史比较。最终输出仍为 `ReportAnalysis`，HTML 与 Markdown 继续使用完整审计目录渲染。

`reporting/section_context.py` 将完整证据转换为章节视图：`scope` 为共享范围，`evidence_sets` 中 `shared` 为完全相同的定义、单位和限制，`items` 保留引用、值、分母及差异字段，特殊范围不丢弃。输入只带本章映射状态、相关不可用原因及维度观察；候选物理来源、SQL 路径、全量抽样流程和质量检查计数留在审计文件。共享元数据不改变统计计算，未知状态不补零。

`search_evidence(query, section, cursor)` 返回最多八条索引，`get_evidence(ref_ids)` 按最多八个 ID 取证。取证结果最多约 3000 本地估算 tokens；完整条目放不下时列入 `not_returned`，不得截断原话或 JSON，可单独重试；单条仍过大则不返回正文。搜索索引本身不构成取证。证据工具只访问本次运行，不使用长期记忆、向量库或 embedding。SQL 查询仍共享六次总上限。

首次章节输入按 prompt、payload、schema 估算，以 12000 tokens 为软目标，将可检索的非必要证据移出预置内容；必要原话不删。实际每轮完整请求（含工具定义、输出 schema 和工具历史）继续执行本地 tokenizer 硬预算检查，默认上限 26624。估算不等于服务实测 usage。每章最多首次生成加三次修复；修复仅携带目标原句、有限邻文及已提供证据，最终合并后再次完整校验。

`report_attempts/<section>-NN.json` 保存实际输入、返回、候选、校验错误、取证记录和 token 预算；对应 `.md` 为可读输入快照。`react.jsonl` 保留每轮可见事件及服务 usage（若返回）。超时与失败保持 failed 状态，完整 `mapping.json`、`evidence.json` 不裁剪。

可离线比较历史输入与 v3 章节输入，不调用数据库或模型：

```sh
PYTHONPATH=. .venv/bin/python scripts/auto_weekly/evaluate_report_context.py 历史运行目录 --output-dir 新的比较目录
```

比较目录包含 `comparison.json` 和逐章 JSON/Markdown。离线比较仅证明输入体积与预算，汇总预览未包含真实生成章节；总费用、内容质量和模型耗时须另做同快照真实回放确认。


### 阅读生成主循环

从 `reporting/weekly.py` 的 `_run_report()` 开始：创建 client → 在线模式注册数据库工具 → ASR 分析 → `prepare_report_evidence()` 补齐证据 → 创建 `EvidenceTools` → 注册报告及修复 Agent 的取证工具 → 开始独立报告预算 → 分章生成。工具注册不再隐藏在章节函数中。

`generate_sections()` 展示 `section_payload → generation_payload` 的选择与压缩、章节跳过、章节保存和最终合并。`generate_section()` 展示 `initial/regenerate` 与 `repair` 分支：前者准备整章请求，后者使用 `build_repair_payload()` 准备定点补丁请求；返回补丁后先 `merge_patch()`，再校验。结构不合法且没有草稿时重新生成，有草稿且内容校验失败时局部修复；补丁协议失败保留原稿。每章共四次尝试，硬预算不足、超时和其他不可重试错误直接停止。

`PreparedReportRequest` 显式携带角色、prompt、最终 payload、输出 schema、提供的证据引用及预算估算。`prepare_report_request()` 完成输入处理；`analyze_request()` 只发送请求与执行每轮硬预算检查。旧 `analyze(kind, payload, schema)` 保留兼容，ASR 沿用该入口。尝试 JSON 增加 `input_prompt`、`output_schema`、`provided_refs` 和 `prepared_budget`，可直接对照本次模型实际输入。


### ASR 紧凑输入与模型预检

ASR 的 `calls` 仅保留每通一次的 `call_id/task_id`、原标签和 `transcript`。对话字符串按行编码为 JSON 数组 `[segment_id, spk, text]`，换行和引号转义后可以无损定位原文；不再逐片段重复通话、任务、时间字段。身份 ID 每通仍保留一次用于严格匹配，短片段 ID 用于原话引用；原始片段和任务来源保存在 `asr_attempts.source_calls` 中，不发送给模型。返回结构与原话校验规则不变，片段真实任务、时间、引用 ID 仍由程序从原样本恢复。重试仍只处理失败子集。

`run.sh` 在参数解析和创建本次输出目录后，首先执行 `[0/3]` 模型预检，再进行快照采集。预检使用同一个 `--env-file` 中的模型、地址、密钥和流式设置，实际测试小型结构化输出请求，最多运行约 60 秒（另限时清理），不访问数据库。失败返回非零退出码并阻止后续步骤，结果写在流水线根目录的 `model_preflight.json` 和 `model_preflight.log`。预检成功只证明小请求可用，不保证完整报告一定成功。

APIError 在尝试记录、`analysis.json` 及 `run.log` 的 `details.provider_error` 中保存服务端错误码、消息、类型及请求 ID（服务返回时）；`react.jsonl` 同时保存“模型调用异常”事件。日志仅保留受限错误字段，脱敏已知密钥和认证 token，不保存整个请求头或服务响应体。可单独运行预检：

```sh
.venv/bin/python -m apps.auto_weekly.agents.preflight --env-file .env --output-dir tmp/model-preflight
```


### 临时关闭报告内容校验（2026-11-06）

`reporting/sections.py` 已注释逐章 `collect_analysis_errors/validate_analysis` 及合并后的 `validate_analysis` 调用；当前报告不因数字、措辞、引用、单位或业务口径规则触发内容修复。`meta.report_validation=disabled` 和运行日志记录此状态。结构化输出解析、输入预算、ASR 原话校验及补丁合并协议保留。未知引用不阻止汇总和渲染，未能解析的占位符保留原文，证据处显示“引用未找到”。恢复时取消上述导入与两处调用的注释，移除临时直接接受分支；现有严格内容校验函数与对应测试仍保留。
