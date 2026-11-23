# QA 对话数据库笔记

## 1. 表介绍、关键字段与关系

| 表名 | 简介 | 关键字段 |
| --- | --- | --- |
| `qa_script` | QA 话术主表，保存标准问题和推荐话术。 | `id`(关联 qa_script_id)、`standard_question`、`recommended_script`、`category_id`、`source_type`、`document_id`、`update_time` |
| `qa_similar_question` | 保存一条 QA 的相似问法。 | `id`、`qa_script_id`、`similar_question` |
| `qa_rule_rel` | 保存 QA 关联的规则描述。 | `id`、`qa_script_id`、`rule_description` |
| `qa_category` | 保存话术分类、层级及提示词。 | `id`、`category_name`、`parent_id`、`source_type`、`folder_id`、`document_id`、`prompt_text` |
| `qa_assistant_binding` | 保存 AI 助手与分类或知识文档的绑定关系。 | `assistant_id`、`target_id`、`biz_type`、`bind_status` |

`qa_script.source_type` 与 `qa_category.source_type`：`1` 为人工 QA，`2` 为文档切片。截图样本中，[人工 QA](qa_type1.png) 的一条话术对应多条相似问题；[文档切片 QA](qa_type2.png) 的 20 条查询结果均未匹配到相似问题，仅代表该样本。

| 关联表 | 关联方式 | 关系方向 |
| --- | --- | --- |
| `qa_similar_question` | `qa_similar_question.qa_script_id = qa_script.id` | QA → 相似问题，1:N |
| `qa_rule_rel` | `qa_rule_rel.qa_script_id = qa_script.id` | QA → 规则，1:N |
| `qa_category` | `qa_script.category_id` 对应 `qa_category.id` | 分类 → QA，1:N |
| `knowledge_document` | `qa_script.document_id = knowledge_document.id` | 文档 → QA，可能 1:N |
| `qa_assistant_binding` | `biz_type = 1` 时，`target_id` 对应 `qa_category.id`；`biz_type = 2` 时，对应 `knowledge_document.id` | 通过分类或文档间接关联 QA，无直接关联字段 |

以上为业务关联，建表 SQL 未定义外键。绑定表以 `target_id` + `biz_type` + `assistant_id` 联合唯一；`bind_status`：`0` 待绑定、`1` 已绑定、`2` 待解绑、`3` 已解绑。

## 2. 建表 SQL

### `qa_script`

```sql
CREATE TABLE `qa_script` (
  `id` bigint(20) NOT NULL COMMENT '主键',
  `standard_question` varchar(1000) DEFAULT NULL COMMENT '标准问题',
  `category_id` varchar(64) DEFAULT NULL COMMENT '话术分类id',
  `status` tinyint(1) DEFAULT '0' COMMENT '状态',
  `validity_type` int(11) DEFAULT '1' COMMENT '有效期',
  `validity_start_time` date DEFAULT NULL COMMENT '有效期开始时间',
  `validity_end_time` date DEFAULT NULL COMMENT '有效期结束时间',
  `recommended_script` text COMMENT '推荐话术',
  `tenant_id` varchar(64) DEFAULT NULL COMMENT '租户ID',
  `create_user` bigint(20) DEFAULT NULL COMMENT '创建人',
  `create_time` datetime DEFAULT NULL COMMENT '创建时间',
  `update_user` bigint(20) DEFAULT NULL COMMENT '更新人',
  `update_time` datetime DEFAULT NULL COMMENT '更新时间',
  `is_deleted` tinyint(1) DEFAULT '0' COMMENT '是否已删除',
  `third_id` varchar(64) DEFAULT NULL COMMENT '第三方同步id',
  `cumulative_hits` int(11) DEFAULT '0' COMMENT '累计命中次数',
  `source_type` tinyint(1) NOT NULL DEFAULT '1' COMMENT '分类来源 1-人工QA 2-文档切片',
  `document_id` bigint(20) DEFAULT NULL COMMENT '知识文档id（文档切片来源时使用）',
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='QA话术信息';
```

### `qa_similar_question`

```sql
CREATE TABLE `qa_similar_question` (
  `id` bigint(20) NOT NULL COMMENT '主键',
  `qa_script_id` bigint(20) DEFAULT NULL COMMENT 'QA话术id',
  `similar_question` varchar(1000) DEFAULT NULL COMMENT '相似问题内容',
  `tenant_id` varchar(64) DEFAULT NULL COMMENT '租户ID',
  `create_user` bigint(20) DEFAULT NULL COMMENT '创建人',
  `create_time` datetime DEFAULT NULL COMMENT '创建时间',
  `update_user` bigint(20) DEFAULT NULL COMMENT '更新人',
  `update_time` datetime DEFAULT NULL COMMENT '更新时间',
  `status` tinyint(1) DEFAULT '1' COMMENT '业务状态',
  `is_deleted` tinyint(1) DEFAULT '0' COMMENT '是否已删除',
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='QA话术相似问题关联';
```

### `qa_rule_rel`

```sql
CREATE TABLE `qa_rule_rel` (
  `id` bigint(20) NOT NULL COMMENT '主键',
  `qa_script_id` bigint(20) DEFAULT NULL COMMENT 'QA话术id',
  `rule_description` varchar(500) DEFAULT NULL COMMENT '规则描述',
  `tenant_id` varchar(64) DEFAULT NULL COMMENT '租户ID',
  `create_user` bigint(20) DEFAULT NULL COMMENT '创建人',
  `create_time` datetime DEFAULT NULL COMMENT '创建时间',
  `update_user` bigint(20) DEFAULT NULL COMMENT '更新人',
  `update_time` datetime DEFAULT NULL COMMENT '更新时间',
  `status` tinyint(1) DEFAULT '1' COMMENT '业务状态',
  `is_deleted` tinyint(1) DEFAULT '0' COMMENT '是否已删除',
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='QA话术规则关联';
```

### `qa_category`

```sql
CREATE TABLE `qa_category` (
  `id` int(11) NOT NULL AUTO_INCREMENT COMMENT '主键',
  `category_name` varchar(255) DEFAULT NULL COMMENT '话术分类名称',
  `parent_id` bigint(20) DEFAULT '0' COMMENT '父级id',
  `tenant_id` varchar(64) DEFAULT NULL COMMENT '租户ID',
  `dept_code` varchar(17) DEFAULT NULL COMMENT '部门层级编码（关联csf_dept.code）',
  `create_user` bigint(20) DEFAULT NULL COMMENT '创建人',
  `create_time` datetime DEFAULT NULL COMMENT '创建时间',
  `update_user` bigint(20) DEFAULT NULL COMMENT '更新人',
  `update_time` datetime DEFAULT NULL COMMENT '更新时间',
  `status` tinyint(1) DEFAULT '1' COMMENT '业务状态',
  `is_deleted` tinyint(1) DEFAULT '0' COMMENT '是否已删除',
  `sort` int(11) DEFAULT '0' COMMENT '排序',
  `third_id` varchar(64) DEFAULT NULL COMMENT '第三方同步id',
  `scope_type` tinyint(1) DEFAULT NULL COMMENT '作用域 0-通用 1-行业',
  `industry_id` bigint(20) DEFAULT NULL COMMENT '行业id',
  `source_type` tinyint(1) NOT NULL DEFAULT '1' COMMENT '分类来源 1-人工QA 2-文档切片',
  `folder_id` bigint(20) DEFAULT NULL COMMENT '知识文件夹id（文档切片来源时使用）',
  `document_id` bigint(20) DEFAULT NULL COMMENT '知识文档id（文档切片来源时使用）',
  `prompt_text` text COMMENT '分类对应的提示词/定义',
  PRIMARY KEY (`id`)
) ENGINE=InnoDB AUTO_INCREMENT=1122 DEFAULT CHARSET=utf8mb4 COMMENT='QA话术分类信息';
```

### `qa_assistant_binding`

```sql
CREATE TABLE `qa_assistant_binding` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT COMMENT '主键',
  `tenant_id` varchar(32) NOT NULL DEFAULT '' COMMENT '租户ID',
  `target_id` bigint(20) NOT NULL COMMENT '目标资源ID（分类ID/文档ID）',
  `biz_type` tinyint(4) NOT NULL COMMENT '业务类型 1-话术分类 2-知识文档',
  `assistant_id` bigint(20) NOT NULL COMMENT '助手ID',
  `bind_status` tinyint(4) NOT NULL DEFAULT '0' COMMENT '绑定状态 0-待绑定 1-已绑定 2-待解绑 3-已解绑',
  `retry_count` int(11) NOT NULL DEFAULT '0' COMMENT '同步失败重试次数',
  `last_error` varchar(2048) DEFAULT NULL COMMENT '最新失败原因',
  `create_user` bigint(20) DEFAULT NULL,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_user` bigint(20) DEFAULT NULL,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  `status` tinyint(4) NOT NULL DEFAULT '0' COMMENT '状态',
  `is_deleted` tinyint(4) NOT NULL DEFAULT '0',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_target_biz_assistant` (`target_id`,`biz_type`,`assistant_id`),
  KEY `idx_status` (`bind_status`)
) ENGINE=InnoDB AUTO_INCREMENT=932 DEFAULT CHARSET=utf8mb4 COMMENT='QA侧助手绑定关系表';
```
