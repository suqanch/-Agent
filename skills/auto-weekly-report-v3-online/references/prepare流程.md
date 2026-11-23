# prepare流程

读取manifest及清单，必须已expand-queries且每项都有part-*.jsonl。先解析所有结果，缺失或格式错误停止；不核对业务行数或筛选条件。原始数据不改写。

统计SQL结果映射到prepared/统计.json，保留aggregate_results及每项query编号。第二章只接收路由允许的分布类标签及独立覆盖，SQL已做的归并不二次加工。姓名排除、未知标签待归类。业务池数量由独立聚合查询取得，不由时长档估算。

案例按call_id跨查询合并，tag/detail/asr按来源行ID去重；同来源冲突报错，不同来源相同文本保留。ASR按begin、id排序，保留task_id到来源映射。生成共享案例、03/05专题、04独立案例及引用目录，不调用模型、不生成结论。

成功后状态prepared，随后才按写作顺序生成分析及六章，再render。重跑保留原始文件、分析稿和章节，旧报告标stale；受影响章节必须重写，不把旧正文当本期结果。
## Online 数据契约

只使用本次SQL结果。全量大盘不筛分类或时长；业务池为duration>10且call_category NOT IN ('internal','invalid')，NULL分类不纳入。恰好10秒不计有效。漏斗总通话→应答→业务池，不用时长推断成交或深入交流。
统计查询语义见根目录SQL_REFERENCE.md。客户意向为独立客户口径，手册SQL缺评分可能归LOW；4/8统计分界和案例5分界不能混用。标签统计按4.2保留SQL括号归并，计数按独立通话，覆盖不得用值计数相加替代；未知标签待归类。平均时长=total_seconds/analyze_call_count，展示分母。缺失不补零，零分母不计算比例。
prepared/统计.json的aggregate_results包含加微、交叉、触达频次、热词等聚合结果，结合SQL_REFERENCE逐query理解；加微仅是标签记录，不证明成功添加，差额不用于推断D级客户原因。
全部计划查询完成后才能prepare；全部取数和prepare完成后才分析。案例限量，保留完整ASR及引用，不外推总体。配置、SQL结果文件齐全不证明同一数据库快照，保留取数时间差异。

## 图表数据准备

本阶段还将已有聚合结果映射到prepared/chart_data.json，保留各行原始query/row_index，按各行已有分子分母计算比例；不增加查询、全量采集或语义分类。prepared/chart_catalog/01.json至06.json列出默认图、专题候选、字段绑定和数据口径，不提前写本期章节配置。模型按需用chart-data读取切片，在专题/章节总结时选图；详见图表数据与变量.md。

operating_context另保留既有企业背景、有效账号数、通信指标、外部联系号码数和业务池聚合，供01/06定点核对。分析阶段按[分析流程](分析流程.md)保存统计检查、案例核验边界和后续动作；prepare不生成这些业务结论。
