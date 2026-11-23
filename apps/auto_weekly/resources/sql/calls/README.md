# calls SQL

通话主表选择及聚合，不导出姓名或号码。

本阶段所有语句：**已准备、未执行**。只有未来实际运行才生成查询日志。

S 参数依次为 tenant_id、start、end、可选 industry、可选 account_id。原预览无 account 时顺序不变。

| SQL / 查询编号 | 用途与粒度 | 参数顺序 | 输出字段 |
|---|---|---|---|
| [distribution.sql](distribution.sql) / `distribution.<field>` | 聚合；按 SELECT/GROUP BY 所示维度 | S | `{field} AS value, COUNT(DISTINCT m.call_id) AS calls` |
| [records.sql](records.sql) / `calls` | 主键分页；通话/标签/明细各自记录 | S,last_id,last_id,page_size；首轮 last_id=NULL | `m.id, m.call_id, m.start_time, m.end_time, m.duration, m.time_period, m.call_type, m.account_id, m.app_id, m.industry, m.call_category, m.analyze_status, m.use_recommend, m.update_time` |
| [summary.sql](summary.sql) / `summary` | 聚合；按 SELECT/GROUP BY 所示维度 | S | `COUNT(DISTINCT m.call_id) AS calls, COALESCE(SUM(m.duration), 0) AS duration_seconds, AVG(m.duration) AS average_duration_seconds, MIN(m.start_time) AS first_call, MAX(m.start_time) AS last_call` |

结构片段 `{scope}`、`{allowed}`（仅占位符列表）、`{field}`、`{success_filter}` 只由固定代码提供。业务值始终 execute(sql, params)。

预览最多 500 行，截断标 partial；snapshot 数据集按主键分页或完整流式读取，保存字段清单、行数和摘要。
