# knowledge SQL

租户级元数据；ID 关联，不导出 OSS 路径和存储名；不下载文档正文。

本阶段所有语句：**已准备、未执行**。只有未来实际运行才生成查询日志。

S 参数依次为 tenant_id、start、end、可选 industry、可选 account_id。原预览无 account 时顺序不变。

| SQL / 查询编号 | 用途与粒度 | 参数顺序 | 输出字段 |
|---|---|---|---|
| [documents.sql](documents.sql) / `knowledge_documents` | 每条主键记录；租户素材目录，非周内事件 | tenant_id,last_id,last_id,page_size；首轮 last_id=NULL | `id, file_name, folder_id, file_id, status, is_deleted, validity_type, validity_start_time, validity_end_time, parse_status, download_permission, update_time` |
| [files.sql](files.sql) / `knowledge_files` | 每条主键记录；租户素材目录，非周内事件 | tenant_id,last_id,last_id,page_size；首轮 last_id=NULL | `id, file_name, file_size, file_type, status, is_deleted, update_time` |
| [folders.sql](folders.sql) / `knowledge_folders` | 每条主键记录；租户素材目录，非周内事件 | tenant_id,last_id,last_id,page_size；首轮 last_id=NULL | `id, folder_name, scope_type, industry_id, status, is_deleted, update_time` |

结构片段 `{scope}`、`{allowed}`（仅占位符列表）、`{field}`、`{success_filter}` 只由固定代码提供。业务值始终 execute(sql, params)。

预览最多 500 行，截断标 partial；snapshot 数据集按主键分页或完整流式读取，保存字段清单、行数和摘要。

删除标记、status、有效期及 parse_status/bind_status 原样保留；不自动判断可用。cumulative_hits 是累计值，不能作为周命中率或话术转化率。
