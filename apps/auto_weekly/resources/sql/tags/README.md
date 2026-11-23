# tags SQL

标签目录、预览覆盖与完整通话级业务标签；非身份白名单。

本阶段所有语句：**已准备、未执行**。只有未来实际运行才生成查询日志。

S 参数依次为 tenant_id、start、end、可选 industry、可选 account_id。原预览无 account 时顺序不变。

| SQL / 查询编号 | 用途与粒度 | 参数顺序 | 输出字段 |
|---|---|---|---|
| [coverage_tag.sql](coverage_tag.sql) / `coverage.tag.success_only=<bool>` | 聚合；按 SELECT/GROUP BY 所示维度 | S | `COUNT(*) AS denominator, SUM(EXISTS ( SELECT 1` |
| [nonempty_coverage.sql](nonempty_coverage.sql) / `prepared.tag.nonempty` | 准备查询，未接入自动采集；快照已有原始记录供本地计算 | S,允许名称列表 | `t.tag_name, COUNT(DISTINCT m.call_id) AS covered, COUNT(DISTINCT CASE WHEN TRIM(t.tag_value)<>'' THEN m.call_id END) AS nonempty_calls` |
| [records.sql](records.sql) / `tags` | 主键分页；通话/标签/明细各自记录 | S,允许名称列表,last_id,last_id,page_size；首轮 last_id=NULL | `t.id, t.call_id, t.tag_name, t.tag_value` |
| [tag_coverage.sql](tag_coverage.sql) / `tag.coverage.<tag>` | 覆盖通话分子/分母 | tag_name,S | `COUNT(*) AS denominator, SUM(EXISTS ( SELECT 1` |
| [tag_names.sql](tag_names.sql) / `tag.names / tag_catalog` | 聚合；按 SELECT/GROUP BY 所示维度 | S | `t.tag_name, COUNT(DISTINCT m.call_id) AS calls` |
| [tag_values.sql](tag_values.sql) / `tag.values.<tag>` | 标签值的去重通话 | S,tag_name | `t.tag_value, COUNT(DISTINCT m.call_id) AS calls` |

结构片段 `{scope}`、`{allowed}`（仅占位符列表）、`{field}`、`{success_filter}` 只由固定代码提供。业务值始终 execute(sql, params)。

预览最多 500 行，截断标 partial；snapshot 数据集按主键分页或完整流式读取，保存字段清单、行数和摘要。
