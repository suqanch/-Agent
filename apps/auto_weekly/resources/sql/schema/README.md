# schema SQL

字段和索引核对；由原在线 baseline 调用。

本阶段所有语句：**已准备、未执行**。只有未来实际运行才生成查询日志。

S 参数依次为 tenant_id、start、end、可选 industry、可选 account_id。原预览无 account 时顺序不变。

| SQL / 查询编号 | 用途与粒度 | 参数顺序 | 输出字段 |
|---|---|---|---|
| [schema_columns.sql](schema_columns.sql) / `schema.<table>` | 字段 / 索引列 | database,table | `COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, COLUMN_COMMENT` |
| [schema_indexes.sql](schema_indexes.sql) / `indexes.<table>` | 字段 / 索引列 | database,table | `INDEX_NAME, NON_UNIQUE, COLUMN_NAME, SEQ_IN_INDEX` |

结构片段 `{scope}`、`{allowed}`（仅占位符列表）、`{field}`、`{success_filter}` 只由固定代码提供。业务值始终 execute(sql, params)。

预览最多 500 行，截断标 partial；snapshot 数据集按主键分页或完整流式读取，保存字段清单、行数和摘要。
