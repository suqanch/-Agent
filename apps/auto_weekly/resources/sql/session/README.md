# session SQL

连接只读事务设置，不接收业务值。

本阶段所有语句：**已准备、未执行**。只有未来实际运行才生成查询日志。

S 参数依次为 tenant_id、start、end、可选 industry、可选 account_id。原预览无 account 时顺序不变。

| SQL / 查询编号 | 用途与粒度 | 参数顺序 | 输出字段 |
|---|---|---|---|
| [isolation.sql](isolation.sql) / `isolation` | 连接初始化 | 无 | `无结果集` |
| [query_timeout.sql](query_timeout.sql) / `query_timeout` | 连接初始化 | 无 | `无结果集` |
| [read_only.sql](read_only.sql) / `read_only` | 连接初始化 | 无 | `无结果集` |
| [snapshot.sql](snapshot.sql) / `snapshot` | 连接初始化 | 无 | `无结果集` |

结构片段 `{scope}`、`{allowed}`（仅占位符列表）、`{field}`、`{success_filter}` 只由固定代码提供。业务值始终 execute(sql, params)。

预览最多 500 行，截断标 partial；snapshot 数据集按主键分页或完整流式读取，保存字段清单、行数和摘要。
