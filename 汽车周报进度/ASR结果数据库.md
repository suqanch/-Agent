# ASR 转写与音频分析 QA 结果数据库说明

本文依据下方两份建表语句整理，说明字段、数据粒度和查询注意事项。
未连接数据库，也未核实实际数据、写入流程或两表关联关系。
ASR 指语音识别，此处用于将通话音频转成文字。

## 1. 两张表分别保存什么

| 表名 | 用途 | 从字段推断的数据粒度 |
| --- | --- | --- |
| `asr_result` | 保存通话的语音转写片段 | 某次通话、某个转写任务中，以开始时点标识的一条转写片段 |
| `audio_analysis_qa_results` | 保存音频分析后的标准问题与回答 | 某个分析任务下的一条问答结果，实际唯一性由 `dedup_key` 决定 |

可以初步理解为：前者是转写明细，后者是进一步分析后的问答结果。
**两者是否存在直接的数据加工链路，尚需业务流程或关联字段证明。**
当前 DDL 没有外键约束，也没有汽车周报的生成规则或统计口径。

## 2. ASR 转写明细：asr_result

### 字段说明

| 字段 | 类型 | 可为空 | 含义与注意事项 |
| --- | --- | --- | --- |
| `id` | `bigint(20)` | 否 | 自增主键，标识一条转写记录 |
| `call_id` | `varchar(32)` | 否 | 通话 ID，用于定位一次通话 |
| `task_id` | `varchar(36)` | 否 | 转写任务 ID；同一通话可能存在不同任务，需核实是否包含重复转写或重试 |
| `spk` | `tinyint(4)` | 否 | 注释约定：`1` 本人，`2` 对方；“本人”对应销售还是客户，尚需确认 |
| `begin` | `bigint(20)` | 否 | 声音开始时点，单位毫秒；时间基准需确认，不能直接当作日历时间 |
| `end` | `bigint(20)` | 否 | 声音结束时点，单位毫秒；`end - begin` 可计算片段时长 |
| `text` | `varchar(2048)` | 否 | 转写文字，最大长度为 2048 个字符；是否发生截断需查看写入逻辑 |

### 主键与索引

| 名称 | 字段 | 作用 |
| --- | --- | --- |
| `PRIMARY` | `id` | 唯一定位一条记录 |
| `uk_call_task_begin` | `call_id, task_id, begin` | 同一通话、同一任务下，不允许两条记录使用相同开始时点 |
| `idx_call_id_begin` | `call_id, begin` | 支持按通话检索并按开始时点排序 |

唯一键不包含 `spk`。如果同一任务的两个说话人可能同时开始发声，
两条片段可能产生唯一键冲突；是否实际发生、如何处理，需要核实上游分段及写入逻辑。
索引也不代表字段已经建立了外键关联。

### 查询示例：查看某次通话的转写片段

以下仅为 SQL 示例，未执行。先确认转写任务，再使用准确的 `call_id` 和 `task_id`：

```sql
SELECT task_id, COUNT(*) AS segment_count
FROM asr_result
WHERE call_id = '替换为实际通话ID'
GROUP BY task_id;
```

```sql
SELECT
    id,
    call_id,
    task_id,
    spk,
    `begin` AS begin_ms,
    `end` AS end_ms,
    `end` - `begin` AS duration_ms,
    `text`
FROM asr_result
WHERE call_id = '替换为实际通话ID'
  AND task_id = '替换为实际转写任务ID'
ORDER BY `begin`, id
LIMIT 100;
```

注意：

- 一条记录不等于一次通话，不能将片段数当成通话数。
- 直接按 `call_id` 拼接所有文本，可能混入不同转写任务的内容。
- 多人重叠讲话时，片段时长之和不等于通话总时长。
- 表中没有明确的通话日期、企业 ID 或行业字段，不能仅凭本表直接计算企业周报。

## 3. 音频分析问答：audio_analysis_qa_results

### 字段说明

| 字段 | 类型 | 可为空 | 含义与注意事项 |
| --- | --- | --- | --- |
| `id` | `bigint(20)` | 否 | 自增主键 |
| `task_id` | `varchar(128)` | 否 | 分析任务 ID；注释约定格式为 `{account_id}_{industry}_{stat_date}_{uuid}` |
| `stat_date` | `varchar(10)` | 否 | 统计日期，注释约定为 `yyyy-MM-dd`；不是数据库 DATE 类型 |
| `account_id` | `varchar(64)` | 否 | 主账号 ID，注释指向企业 |
| `account_name` | `varchar(128)` | 是 | 企业名称 |
| `industry` | `varchar(64)` | 是 | 行业；“汽车”对应的实际值需查询或由业务确认 |
| `first_category` | `varchar(128)` | 是 | 一级分类，分类体系尚未提供 |
| `question` | `varchar(512)` | 是 | 标准问题 |
| `answer` | `text` | 是 | 回答内容；DDL 未规定它一定是纯文本或 JSON |
| `dedup_key` | `varchar(256)` | 否 | 幂等去重键，具体生成规则需查看写入逻辑 |
| `create_time` | `datetime` | 否 | 记录创建时间，默认当前时间；不应自动等同于通话发生时间或统计日期 |

### 主键与索引

| 名称 | 字段 | 作用 |
| --- | --- | --- |
| `PRIMARY` | `id` | 唯一定位一条记录 |
| `uk_dedup_key` | `dedup_key` | 不允许重复的去重键；重复写入时是报错、忽略还是更新，由写入代码决定 |
| `idx_account_id` | `account_id` | 支持按企业检索 |
| `idx_stat_date` | `stat_date` | 支持按统计日期检索 |
| `idx_task_id` | `task_id` | 支持按分析任务检索 |

这些是独立索引，不是企业、日期、行业的联合索引。
`task_id`、`question` 本身都没有唯一约束，同一任务可以保存多条记录。

### 查询示例：查看企业在指定统计周期的问答

以下为未执行的示例。日期采用左闭右开区间，结束日不计入；
字符串范围比较依赖 `stat_date` 实际值均为规范的 `yyyy-MM-dd` 格式。

```sql
SELECT
    task_id,
    stat_date,
    account_id,
    account_name,
    industry,
    first_category,
    question,
    answer,
    create_time
FROM audio_analysis_qa_results
WHERE account_id = '替换为实际企业ID'
  AND stat_date >= '2026-10-26'
  AND stat_date < '2026-11-02'
ORDER BY stat_date, task_id, id
LIMIT 100;
```

日期仅作示例，并未确定汽车周报应采用的自然周、业务周或其他周期。
统计记录条数也不直接等于通话数、客户数或销售机会数。

## 4. 两表关联与汽车周报：待确认事项

| 待确认项 | 为什么需要确认 |
| --- | --- |
| 两种 `task_id` 的含义及映射 | ASR 表为 36 字符上限的转写任务 ID，QA 表为 128 字符上限的分析任务 ID，不能因同名就直接 JOIN |
| QA 结果对应哪些通话 | QA 表没有 `call_id`，需确认映射表、任务输入记录或其他来源证据 |
| 通话与企业、行业、日期的关系 | ASR 表缺少这些业务维度，需定位通话主表或任务关联表 |
| `spk` 的实际角色 | 需明确销售、客户等身份，才能分析双方表达 |
| 日期口径和周报周期 | 需确定按通话日期、统计日期还是创建日期归属，以及时区和周边界 |
| 问答分类及去重规则 | 需取得标准问题清单、分类定义、去重键生成规则和重跑处理方式 |
| 回答格式及空值含义 | 需区分未分析、分析失败、未提及、空回答，不能一律当成否定或零 |
| 转写质量和异常记录 | 需核实结束早于开始、超长文本、重复任务、说话人取值异常等情况 |

在关联关系未确认前，可以分别查询转写片段和企业问答结果，
但不应声称某条 QA 回答已经追溯到某个具体通话片段。

## 5. 原始建表语句

以下保留原始 DDL 内容，仅增加代码块便于阅读，不是数据库迁移脚本。
`AUTO_INCREMENT=73946` / `21` 是导出时记录的自增计数器设置，
不能直接用于推断当前记录数或业务数量。实际记录数应另行查询。
`bigint(20)` 中的 `20` 不表示只能存储 20 位数字。

### asr_result

```sql
CREATE TABLE `asr_result` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT COMMENT '主键ID',
  `call_id` varchar(32) NOT NULL COMMENT '通话ID',
  `task_id` varchar(36) NOT NULL COMMENT '转写任务ID',
  `spk` tinyint(4) NOT NULL COMMENT '说话人: 1本人，2对方',
  `begin` bigint(20) NOT NULL COMMENT '声音开始时点（毫秒）',
  `end` bigint(20) NOT NULL COMMENT '声音结束时点（毫秒）',
  `text` varchar(2048) NOT NULL COMMENT '转写文本',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_call_task_begin` (`call_id`,`task_id`,`begin`),
  KEY `idx_call_id_begin` (`call_id`,`begin`)
) ENGINE=InnoDB AUTO_INCREMENT=73946 DEFAULT CHARSET=utf8mb4
```

### audio_analysis_qa_results

```sql
CREATE TABLE `audio_analysis_qa_results` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT COMMENT '主键ID',
  `task_id` varchar(128) NOT NULL COMMENT '任务ID，格式 {account_id}_{industry}_{stat_date}_{uuid}',
  `stat_date` varchar(10) NOT NULL COMMENT '统计日期，格式 yyyy-MM-dd',
  `account_id` varchar(64) NOT NULL COMMENT '主账号ID（企业）',
  `account_name` varchar(128) DEFAULT NULL COMMENT '主账号名称（企业名称）',
  `industry` varchar(64) DEFAULT NULL COMMENT '行业',
  `first_category` varchar(128) DEFAULT NULL COMMENT '一级分类',
  `question` varchar(512) DEFAULT NULL COMMENT '标准问题',
  `answer` text COMMENT '回答内容',
  `dedup_key` varchar(256) NOT NULL COMMENT '幂等去重键',
  `create_time` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '记录创建时间',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_dedup_key` (`dedup_key`),
  KEY `idx_account_id` (`account_id`),
  KEY `idx_stat_date` (`stat_date`),
  KEY `idx_task_id` (`task_id`)
) ENGINE=InnoDB AUTO_INCREMENT=21 DEFAULT CHARSET=utf8mb4 COMMENT='中间库QA结果表'
```
