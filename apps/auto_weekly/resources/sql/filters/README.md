# filters SQL

程序固定结构片段，业务值参数绑定。

本阶段所有语句：**已准备、未执行**。只有未来实际运行才生成查询日志。

S 参数依次为 tenant_id、start、end、可选 industry、可选 account_id。原预览无 account 时顺序不变。

| SQL / 查询编号 | 用途与粒度 | 参数顺序 | 输出字段 |
|---|---|---|---|
| [all.sql](all.sql) / `all` | WHERE 片段，无独立查询 | 无 | `无结果集` |
| [period.sql](period.sql) / `period` | WHERE 片段，无独立查询 | start,end | `无结果集` |
| [success.sql](success.sql) / `success` | WHERE 片段，无独立查询 | 无 | `无结果集` |
| [tenant.sql](tenant.sql) / `tenant` | WHERE 片段，无独立查询 | tenant,start,end | `无结果集` |
| [tenant_industry.sql](tenant_industry.sql) / `tenant_industry` | WHERE 片段，无独立查询 | tenant,start,end,industry | `无结果集` |

结构片段 `{scope}`、`{allowed}`（仅占位符列表）、`{field}`、`{success_filter}` 只由固定代码提供。业务值始终 execute(sql, params)。

预览最多 500 行，截断标 partial；snapshot 数据集按主键分页或完整流式读取，保存字段清单、行数和摘要。
