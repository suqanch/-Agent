# analysis SQL

已有明细目录、覆盖与允许结果；不调用模型、不读 ASR。

本阶段所有语句：**已准备、未执行**。只有未来实际运行才生成查询日志。

S 参数依次为 tenant_id、start、end、可选 industry、可选 account_id。原预览无 account 时顺序不变。

| SQL / 查询编号 | 用途与粒度 | 参数顺序 | 输出字段 |
|---|---|---|---|
| [audio_qa_catalog.sql](audio_qa_catalog.sql) / `audio_qa_catalog` | 账号/统计日期/行业/分类/问题目录；无 answer | stat_start,stat_end,S | `q.account_id, q.stat_date, q.industry, q.first_category, q.question, COUNT(*) AS result_rows` |
| [coverage_detail.sql](coverage_detail.sql) / `coverage.detail.success_only=<bool>` | 聚合；按 SELECT/GROUP BY 所示维度 | S | `COUNT(*) AS denominator, SUM(EXISTS ( SELECT 1` |
| [coverage_nonempty_detail.sql](coverage_nonempty_detail.sql) / `coverage.nonempty_detail.success_only=<bool>` | 聚合；按 SELECT/GROUP BY 所示维度 | S | `COUNT(*) AS denominator, SUM(EXISTS ( SELECT 1` |
| [detail_labels.sql](detail_labels.sql) / `detail.labels / detail_catalog` | 聚合；按 SELECT/GROUP BY 所示维度 | S | `d.type, d.label_name, COUNT(DISTINCT m.call_id) AS calls, COUNT(DISTINCT CASE WHEN TRIM(d.text_result)<>'' THEN m.call_id END) AS nonempty_calls` |
| [records.sql](records.sql) / `details` | 主键分页；通话/标签/明细各自记录 | S,允许名称列表,last_id,last_id,page_size；首轮 last_id=NULL | `d.id, d.call_id, d.type, d.label_name, d.text_result` |
| [value_catalog.sql](value_catalog.sql) / `prepared.detail.values` | 准备查询，未接入自动采集；快照已有原始记录供本地计算 | S,允许名称列表 | `d.type, d.label_name, d.text_result, COUNT(DISTINCT m.call_id) AS calls` |

结构片段 `{scope}`、`{allowed}`（仅占位符列表）、`{field}`、`{success_filter}` 只由固定代码提供。业务值始终 execute(sql, params)。

预览最多 500 行，截断标 partial；snapshot 数据集按主键分页或完整流式读取，保存字段清单、行数和摘要。
