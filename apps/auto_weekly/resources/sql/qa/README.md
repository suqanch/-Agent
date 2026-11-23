# qa SQL

租户级 QA 素材；一对多关系各自查询，不做联结计数；不证明实际话术使用。

本阶段所有语句：**已准备、未执行**。只有未来实际运行才生成查询日志。

S 参数依次为 tenant_id、start、end、可选 industry、可选 account_id。原预览无 account 时顺序不变。

| SQL / 查询编号 | 用途与粒度 | 参数顺序 | 输出字段 |
|---|---|---|---|
| [bindings.sql](bindings.sql) / `qa_bindings` | 每条主键记录；租户素材目录，非周内事件 | tenant_id,last_id,last_id,page_size；首轮 last_id=NULL | `id, assistant_id, target_id, biz_type, bind_status, status, is_deleted, update_time` |
| [categories.sql](categories.sql) / `qa_categories` | 每条主键记录；租户素材目录，非周内事件 | tenant_id,last_id,last_id,page_size；首轮 last_id=NULL | `id, category_name, parent_id, source_type, folder_id, document_id, scope_type, industry_id, status, is_deleted, update_time` |
| [rules.sql](rules.sql) / `qa_rules` | 每条主键记录；租户素材目录，非周内事件 | tenant_id,last_id,last_id,page_size；首轮 last_id=NULL | `id, qa_script_id, rule_description, status, is_deleted, update_time` |
| [scripts.sql](scripts.sql) / `qa_scripts` | 每条主键记录；租户素材目录，非周内事件 | tenant_id,last_id,last_id,page_size；首轮 last_id=NULL | `id, standard_question, recommended_script, category_id, source_type, document_id, status, is_deleted, validity_type, validity_start_time, validity_end_time, cumulative_hits, update_time` |
| [similar_questions.sql](similar_questions.sql) / `qa_similar_questions` | 每条主键记录；租户素材目录，非周内事件 | tenant_id,last_id,last_id,page_size；首轮 last_id=NULL | `id, qa_script_id, similar_question, status, is_deleted, update_time` |

结构片段 `{scope}`、`{allowed}`（仅占位符列表）、`{field}`、`{success_filter}` 只由固定代码提供。业务值始终 execute(sql, params)。

预览最多 500 行，截断标 partial；snapshot 数据集按主键分页或完整流式读取，保存字段清单、行数和摘要。

删除标记、status、有效期及 parse_status/bind_status 原样保留；不自动判断可用。cumulative_hits 是累计值，不能作为周命中率或话术转化率。
