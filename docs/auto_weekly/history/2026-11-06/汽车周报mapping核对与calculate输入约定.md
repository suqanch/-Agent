# 汽车周报 mapping 核对与 calculate 输入约定

核对日期：2026-11-05。本文保留来源核对，并记录已实现的mapping v2接口；候选业务规则仍未就绪。

实际运行代码基准：`/Users/mileshe/Desktop/联通能力/agentscope`。核对快照为 `run-Bwcli9t2/snapshots/20261104T163122-799dd6a4647340928121dcee77ed04a9`。本次没有查询真实数据库。

## 1. 已确定的指标原则

- 核心业务指标只有：**意向、确定预约**。
- 所有call_category原值分别分析；car_sales不等同于有效通话，internal、invalid也不据名称自动当作业务否定。
- **有效通话**仅使用数据库中已经存在的明确字段及其原值；没有字段或可用值则不统计，不通过时长、分类、分析状态或文本猜测。
- **实际到店率、成交率**移出本轮指标，不配置、不计算。
- 所有数值以数据库已取得的记录为依据；模型不补字段、不合成枚举、不确认映射。
- 先确定每项指标的来源、原值、含义和分母，再构建 datasets；此前新增参数接口与输入样例撤回，尚未确定新接口。

## 2. 来源表、SQL 与粒度

SQL 路径以下均相对 `apps/auto_weekly/resources/sql/`。

| 文件 | 数据库来源 | SQL | 一条记录的含义／取得方式 |
|---|---|---|---|
| calls | call_record_analyze_result | calls/records.sql | 一条主记录；call_id 应唯一。按租户、日期、可选账号和行业限定，按主键分页 |
| tags | call_tag_detail | tags/records.sql | 一条标签记录；通过 call_id 关联范围主表，按标签名白名单取 tag_value |
| details | call_record_analyze_result_detail | analysis/records.sql | 一条已有分析结果；通过 call_id 关联主表，按名称白名单取 text_result；type 必须保留 |
| tag_catalog | call_tag_detail + 主表 | tags/tag_names.sql | 每个原始标签名的 COUNT(DISTINCT call_id)，不是逐通话标签值；当前 SQL 没有非空计数 |
| detail_catalog | 明细表 + 主表 | analysis/detail_labels.sql | 每个 type × label_name 的存在、非空通话数，不提供正文 |
| asr_segments | asr_result + 主表 | asr/segments.sql | 一条转写片段；主键 id 为片段标识，通过 call_id 关联通话，包含时间、说话人编号及 text |

当前 ASR SQL 还要求命中旧标签白名单及相应空值条件，这是旧采集约束，不是 ASR 天然只覆盖这些通话。新方案应取消该前置条件，按销售范围取文本。QA、知识素材及 audio_qa_catalog 按本轮方向退出采集和指标计算。

## 3. 指标来源核对清单

以下候选字段来自实际快照目录，不代表已取得原值或已选定统计来源。目录覆盖量是全范围90通的数量，不能当成销售12通的覆盖数量。

| 指标 | 来源表／SQL | 候选字段与取值方式 | 当前材料与待核实内容 |
|---|---|---|---|
| 意向 | call_record_analyze_result_detail；analysis/records.sql | `label_name=客户意向`，取 `text_result`；type=1、2分别保留 | 目录显示两种类型各覆盖90通，但正文均未采集；先核对原值、类型差异及是否一致，不默认选择某类型 |
| 意向依据（解释材料） | 同上 | `label_name=客户意向判断依据`，取 `text_result` | 目录两种类型各覆盖90通；正文未采集；不作为另一个意向指标，不当作ASR原话 |
| 意向的另一候选来源 | call_tag_detail；tags/records.sql | `tag_name=用户购买意向`，取 `tag_value` | 目录显示10通有记录，原值未采集；不得与明细意向直接混合或设置优先级 |
| 确定预约 | call_tag_detail；tags/records.sql | `客户是否同意到店看车`、`客户是否同意邀约到店看车`的tag_value分别核对 | 前者全范围仅2通非空（是、否），后者仅目录；需核对字段实际含义是否对应用户要求的确定预约 |
| 预约相关信息 | 同上 | `客户到店预约时间`、`客户邀约到店看车预约时间`的tag_value | 前者全范围1通非空（周二），后者仅目录；作为数据库预约信息保留，不因时间文本非空自行判定确定预约 |
| 有效通话（有值才统计） | call_tag_detail；tags/records.sql | `tag_name=是否有效通话`，取tag_value | 目录89通存在记录，值未采集；核对销售范围原值。不存在可用字段／值时不生成有效通话指标 |

数据库笔记对明细type的注释为：1=对话分析，2=对话总结。此注释说明来源类型，不证明哪种客户意向结果更准确，不能据此擅自选一项或合并。

当前快照中的 `营销意向` 没有非空数据，不能继续以此作为唯一意向来源。现有明细只采集摘要、通话小结、AI总结、沟通建议，不从它们重新识别意向、预约或有效通话。

## 4. 每项mapping确认时必须写清的内容

1. **指标名称**：意向、确定预约或来源有效通话。
2. **来源**：数据库表、SQL模板、字段名、type及label_name／tag_name精确条件。
3. **原值**：列出实际取得的数据库枚举及各原值通话数，不编造high/medium/low或true/false。
4. **字段含义**：以已有数据库定义及取得的结果核对；字段名称不足以确定业务含义时保留待核对。
5. **统计规则**：同一call_id相同原值去重；多来源、不同原值不能任选、强制合并或当作否。
6. **统计范围与分母**：所有call_category原值分别分析；业务比例分母为该分类已判断通话，同时列出判断覆盖率（已判断数/分类全部通话）。
7. **缺失处理**：未采集、有记录但空值、没有记录和结果冲突分别保留；没有有效通话值时不统计该项，不补零。
8. **执行状态**：v2去掉confirmed，使用pending_source、pending_values、ready；来源及原值尚未核对的指标不能ready。

确定预约不再预设日期∩时段∩客户确认的三条件公式。若数据库存在明确预约结果，以核对后的字段和值为准；若只有同意到店或时间文本，则先保留这些原始结果，不能自行升级为确定预约。不存在对应结果时，标明本批数据无法提供该指标。

## 5. datasets结构暂缓

当前代码仍为 `calculate(datasets, mapping)`，使用calls、tags、details原始记录；mapping v2已接入。datasets不为尚未取得的业务字段补值。

下一步顺序：

1. 在销售范围内补取上述候选字段的实际值及分布，记录来源、非空覆盖和多来源差异。
2. 核定意向和确定预约各自的正式字段与原值；有效通话只在实际有字段和值时纳入。
3. 确定数量、比例分母与缺失处理。
4. 最后据此决定datasets必需字段及calculate输入，不为预设接口增加额外指标。

ASR用于原文观察及核对，不反向填补数据库没有的指标结果。QA、知识素材不采集、不统计，不进入datasets。

## 6. 当前核实事实与未执行事项

全范围90通，car_sales 12、internal 32、invalid 46。销售12通现有标签60条，非空0条；不能据此认定数据库没有意向或预约，因为当前采集白名单漏掉上述候选字段。ASR现有4通全部属于internal，不能用于销售原话观察。

来源核对只使用本地文件，没有执行数据库取数或模型调用。现已修改默认mapping与接入代码，SQL和历史快照未修改；仍须先取得候选字段原值，再启用正式规则。


## 7. 已实现的v2字段与调用顺序

默认配置：`apps/auto_weekly/resources/metric_mapping.json`。

| 字段 | 作用／约束 |
|---|---|
| version | 2；v1自定义文件仍可读取，保持原语义 |
| scope | group_by=call_category、categories=all，禁止默认筛成销售或有效通话 |
| count_unit / denominator | call_id / judged_calls |
| policies / provenance | 去重、冲突、缺失处理，以及本地核对快照、范围和证据限制 |
| features | 仅intent、appointment、business_valid |
| label / definition / reason | 指标名、含义边界、当前未就绪原因 |
| status | pending_source / pending_values / ready，不使用confirmed |
| sources | id、source、table、sql、field、name、明细type、note；是候选来源目录，不自动合并 |
| selected_source | 单一正式来源id；未选择时null |
| rules | value到output精确匹配。待核对状态必须为空；意向原值原样保留，预约/有效通话output为布尔值 |
| context_sources | 预约时间等解释信息，不参与判断 |

调用顺序：`load_mapping` → `validate_mapping` → `calculate`。v2先计算原有基础统计，再调用 `calculate_database_metrics` 生成独立的database_metrics，不进入v1的业务组合公式。`mapping_summary`保存完整状态和来源；证据目录只登记有明确定义的程序数值，未就绪原因进入unavailable列表。

已就绪指标：每个分类输出all_calls、judged_calls、unknown_calls、conflict_calls、coverage_percent、denominator及values。unknown_calls包含冲突，不能与conflict_calls相加。只有单一非空原值且命中规则的通话进入judged_calls；未匹配、无记录、空值或未采集均不判断。当前接口不把“查不到行”强行分成未采集/无记录，两者须结合原快照manifest；不回源。

当前三项未就绪，database_metrics各项只记录状态和原因，by_category为空。这不表示业务发生次数为零。

本次只更新映射与必要接入；没有扩大采集白名单、删除QA采集、重写ASR任务选择、实现内存管理或图表。原示例calculate-output.json未覆盖，新版例子另存calculate-output-v2.json。
