# discovery SQL

租户和数据范围发现；保留原发现范围，不能当企业业务指标。

本阶段所有语句：**已准备、未执行**。只有未来实际运行才生成查询日志。

S 参数依次为 tenant_id、start、end、可选 industry、可选 account_id。原预览无 account 时顺序不变。

| SQL / 查询编号 | 用途与粒度 | 参数顺序 | 输出字段 |
|---|---|---|---|
| [available_time.sql](available_time.sql) / `available_time` | 租户全历史时间范围 | tenant_id | `MIN(m.start_time) AS first_call, MAX(m.start_time) AS last_call` |
| [industry_discovery.sql](industry_discovery.sql) / `industry.discovery` | 租户周期行业发现 | tenant,start,end | `m.industry, COUNT(DISTINCT m.call_id) AS calls` |
| [tenant_distribution.sql](tenant_distribution.sql) / `tenants.summary` | 跨租户汇总 | 无；指定周期时 start,end | `m.tenant_id, COUNT(DISTINCT m.call_id) AS calls, MIN(m.start_time) AS first_call, MAX(m.start_time) AS last_call, COUNT(DISTINCT m.account_id) AS accounts, COUNT(DISTINCT m.app_id) AS applications` |
| [tenant_group_distribution.sql](tenant_group_distribution.sql) / `tenants.{industry|analyze_status}` | 跨租户汇总 | 无；指定周期时 start,end | `m.tenant_id, {field} AS value, COUNT(DISTINCT m.call_id) AS calls` |

结构片段 `{scope}`、`{allowed}`（仅占位符列表）、`{field}`、`{success_filter}` 只由固定代码提供。业务值始终 execute(sql, params)。

预览最多 500 行，截断标 partial；snapshot 数据集按主键分页或完整流式读取，保存字段清单、行数和摘要。
