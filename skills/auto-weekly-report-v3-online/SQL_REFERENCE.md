# Online 查询语义与执行索引

实际执行以 sql/online 为准；sql/reference 保存原始SQL。开始日期含，结束日期不含。
业务池统一 duration>10 且排除 internal/invalid；SQL NULL分类按 NOT IN 语义不纳入。大盘不应用业务池过滤。
统计保留手册评分及括号归并行为；缺评分可归LOW，不代表明确拒绝。案例保持v2分组，与统计不混算。
4.5只允许绑定已选案例call_ids；5.1/5.2为限量替代方案，默认不执行；5.3默认改用逐段ASR查询保留来源，避免GROUP_CONCAT截断。

|编号|语义|原始SQL|执行模板|默认|
|---|---|---|---|---|
|1_1_1|查询企业客户名称与所属行业|[原始](sql/reference/1_1_1.sql)|[online](sql/online/1_1_1.sql)|是，依赖展开|
|1_1_2|查询企业客户名称与所属行业|[原始](sql/reference/1_1_2.sql)|[online](sql/online/1_1_2.sql)|是，依赖展开|
|1_2_1|统计企业正常在职坐席员工数|[原始](sql/reference/1_2_1.sql)|[online](sql/online/1_2_1.sql)|是，依赖展开|
|1_2_2|统计企业正常在职坐席员工数|[原始](sql/reference/1_2_2.sql)|[online](sql/online/1_2_2.sql)|是，依赖展开|
|2_1_1|统计外呼总通话量（通信流水全量口径）|[原始](sql/reference/2_1_1.sql)|[online](sql/online/2_1_1.sql)|是，依赖展开|
|2_2_1|统计大盘接通量、呼入呼出、有效通话(>10s)与总通话时长|[原始](sql/reference/2_2_1.sql)|[online](sql/online/2_2_1.sql)|是，依赖展开|
|2_3_1|统计周期内触达去重客户线索总规模|[原始](sql/reference/2_3_1.sql)|[online](sql/online/2_3_1.sql)|是，依赖展开|
|3_1_1|客户意向分级统计（高意向>=8 / 中意向4-7 / 低意向<=3）|[原始](sql/reference/3_1_1.sql)|[online](sql/online/3_1_1.sql)|是，依赖展开|
|3_2_1|同意添加微信去重客户数|[原始](sql/reference/3_2_1.sql)|[online](sql/online/3_2_1.sql)|是，依赖展开|
|3_3_1|按意向分层拆解同意添加微信客户数|[原始](sql/reference/3_3_1.sql)|[online](sql/online/3_3_1.sql)|是，依赖展开|
|3_4_1|通话时长区间分布及中高意向产出表现|[原始](sql/reference/3_4_1.sql)|[online](sql/online/3_4_1.sql)|是，依赖展开|
|3_5_1|呼叫时段分布及意向产出表现（2小时分档）|[原始](sql/reference/3_5_1.sql)|[online](sql/online/3_5_1.sql)|是，依赖展开|
|3_6_1|客户触达频次分层（单次建联 vs 多次回访 vs 深度促单）|[原始](sql/reference/3_6_1.sql)|[online](sql/online/3_6_1.sql)|是，依赖展开|
|4_1_1|动态发现企业真实有效业务标签|[原始](sql/reference/4_1_1.sql)|[online](sql/online/4_1_1.sql)|是，依赖展开|
|4_2_1|标签值分布与同通话意向交叉推进表现（打标区分度核心矩阵）|[原始](sql/reference/4_2_1.sql)|[online](sql/online/4_2_1.sql)|是，依赖展开|
|4_3_1|标签有效通话覆盖量统计|[原始](sql/reference/4_3_1.sql)|[online](sql/online/4_3_1.sql)|是，依赖展开|
|4_4_1|客户关注高频热词 Top N 及其意向转化表现|[原始](sql/reference/4_4_1.sql)|[online](sql/online/4_4_1.sql)|是，依赖展开|
|4_5_1|自由文本标签语义画像聚合（小结/异议/诉求/话术）|[原始](sql/reference/4_5_1.sql)|[online](sql/online/4_5_1.sql)|否|
|5_1_1|典型标签通话案例确定性抽样（严控废单）|[原始](sql/reference/5_1_1.sql)|[online](sql/online/5_1_1.sql)|否|
|5_2_1|高/中/低意向完整对话全文抽样（GROUP_CONCAT 转写句子）|[原始](sql/reference/5_2_1.sql)|[online](sql/online/5_2_1.sql)|否|
|5_3_1|话单完整 ASR 转写按时间顺序聚合|[原始](sql/reference/5_3_1.sql)|[online](sql/online/5_3_1.sql)|否|

## Online 执行约定

- 1.1两条企业信息查询均保存供回查，展示名称优先配置库，缺失采用租户表；1.2先取得tenant_id再展开员工数，缺租户不报告员工零值。
- 2.1返回total_call_count（原始流水行数）；2.2返回analyze_call_count、answered_count、over_ten_seconds_count、call_out_count、call_in_count（独立call_id）及total_seconds（按查询行求和）；2.3为去重外部联系号码数。大盘不添加业务池过滤。
- business_pool为online新增查询，返回business_calls（duration>10且排除internal/invalid的独立call_id）。漏斗末层引用该值；平均时长=total_seconds/analyze_call_count，分母展示为分析通话数。
- 3.1为每客户最新业务通话的HIGH/MEDIUM/LOW数量；缺评分可归LOW，多明细可能影响分组，不宣称分类互斥完备。3.2为加微同意标签去重客户数；3.3按意向拆分，不作为实际微信验证。3.4/3.5为业务池时长/时段通话与意向交叉，3.6按客户周期通话频次及最高分聚合，不能当客户最新意向。
- 4.1发现实际标签及非空覆盖；4.2只绑定现有路由中的分布标签，值计数和意向交叉均按独立call_id；4.3独立计算覆盖，不能用值计数加总替代。4.4为业务池热词Top15，按命中通话计数，不是词出现次数。
- 标签统计保留手册括号截取；不恢复被截去的值或自行改分档。3/4类统计与v2候选案例评分定义不同，必须分别说明。
- 4.5 online模板必须绑定已选case call_ids；5.1/5.2是限量备选模板；5.3保留原始聚合语义供理解，默认案例通过v2材料查询按段取ASR，避免GROUP_CONCAT截断。
- 运行模板参数采用命名占位符，账号、起止日期、tenant_id、标签名单、call_ids必须由本次运行绑定；空名单绑定NULL，不移除WHERE；不得将参考文件直接交给数据库执行。

## 原始手册（历史口径，以上述online索引为准）

# 企业营销分析报告取数 SQL 全景手册 (SQL Reference & Methodology)

本文档整理了 `jarvis_agent/report` 微服务在数据采集与聚合阶段（`report/core/db_service.py`）所执行的**全量 SQL 语句、数据库拓扑、过滤口径设计及业务方法映射**，方便数仓、研发、测试及业务分析人员进行指标对账与调试。

---

## 一、指标口径设计原则与阅读边界

报告系统严格遵循**“全量大盘总账”与“业务销售池”双口径**设计原则：

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                              1. 全量大盘总账口径 (Unfiltered)                           │
│  • 总通话量 (call_record)                                                               │
│  • 总应答量 / 呼入呼出量 / 总通话时长 (call_record_analyze_result)                        │
│  • 去重客户总规模 (customer_count，外部独立线索全集)                                     │
│  👉 作用：通信账单对账、真实线路接通基线、人均外呼负荷                                 │
└──────────────────────────────────────────┬─────────────────────────────────────────────┘
                                           │
                    ┌──────────────────────┴──────────────────────┐
                    ▼                                             ▼
┌───────────────────────────────────────┐   ┌────────────────────────────────────────────┐
│ 2. 业务销售池口径 (Filtered)           │   │ 3. 混池损耗/未有效接通 (D级损耗)             │
│   WHERE r.call_category NOT IN        │   │                                            │
│         ('internal', 'invalid')       │   │ • D级未评定/无效客户 = customer_count - (A+B+C)│
│                                       │   │ • 无效接通通话 = 全量接通量 - 业务有效通话量    │
│ • 意向分层 (A级即时锁单 / B级私域培育 /│   │ • 混池损耗率 = 无效接通 / 全量接通量         │
│   C级培育跟进)                        │   │                                            │
│ • 微信转化率 (添加微信意向交叉)        │   │ 👉 作用：直观向管理者揭示无效拨打与内测占用│
│ • 结构化标签分布与正推交叉矩阵         │   │   指导企业实施名单清洗与分池策略           │
│ • 通话时长区间 / 拨打时段意向产出     │   └────────────────────────────────────────────┘
│ • 客户高频热词 / 自由文本语义画像     │
│ • 真实通话录音抽样与 ASR 转写复盘      │
└───────────────────────────────────────┘
```

---

## 二、数据库与数据表拓扑

| 数据库名 | 逻辑角色 | 包含的数据表与主要职责 |
| :--- | :--- | :--- |
| **`cop_aisalesassist`** | 助销/数析业务主库 | • `call_record`：运营商原始呼叫通信流水（全量大盘）<br>• `call_record_analyze_result`：AI 质检与分析后的话单主表<br>• `call_record_analyze_result_detail`：话单分析明细（意向打分、营销小结等）<br>• `call_tag_detail`：话单标签提取明细（结构化与文本标签）<br>• `call_keyword`：话单关键词明细<br>• `asr_result`：ASR 语音转写逐句分段明细（带角色 spk 与时间戳）<br>• `csf_tenant` / `csf_user`：企业租户与在职坐席员工表 |
| **`cop_ai_analyze`** | 分析配置库 (可选) | • `subscribed_customer`：企业客户行业画像与展示名称配置<br>• `ai_model`：大模型 API、URL 与默认提示词配置 |

---

## 三、标准查询参数映射说明

在以下 SQL 中，出现的 `%s` 占位符按序映射为：
- `%s (account_id)`: 企业主账号 ID（如 `'8aa9ae8b81a4c3580181ae67b790006c'` 或 `'A377038'`）
- `%s (start_time)`: 周期起始时间（如 `'2026-10-19 00:00:00'`）
- `%s (end_time)`: 周期截止时间（如 `'2026-10-25 23:59:59'`）

---

## 四、全量 SQL 语句清单与详细解析

### 1. 企业基础与坐席配置类 SQL

#### 1.1 查询企业客户名称与所属行业
- **对应代码**：`DbService.get_subscribed_customer(account_id)`
- **口径说明**：配置元数据表，无时间与通话状态限制。
```sql
-- 优先查分析配置库
SELECT account_id, account_name, industry 
FROM cop_ai_analyze.subscribed_customer 
WHERE account_id = %s 
LIMIT 1;

-- 兜底查助销租户表
SELECT tenant_name AS account_name 
FROM cop_aisalesassist.csf_tenant 
WHERE account_id = %s 
LIMIT 1;
```

#### 1.2 统计企业正常在职坐席员工数
- **对应代码**：`DbService.get_employee_count(account_id)`
- **口径说明**：统计企业有效账号数，用于计算人均外呼量与人均触达客户数。
```sql
-- 1. 查询企业 tenant_id
SELECT tenant_id 
FROM cop_aisalesassist.csf_tenant 
WHERE account_id = %s 
LIMIT 1;

-- 2. 统计状态正常 (status=1) 的坐席人数
SELECT COUNT(1) AS emp_count 
FROM cop_aisalesassist.csf_user 
WHERE tenant_id = %s AND status = 1;
```

---

### 2. 通信大盘总账类 SQL（全量口径，不过滤 invalid/internal）

#### 2.1 统计外呼总通话量（通信流水全量口径）
- **对应代码**：`DbService.get_call_metrics`（Part 1）
- **口径说明**：**不过滤**。统计企业在运营商发生的所有呼叫（含未接通、振铃放弃、秒挂、内测），反映总触达入口与通信账单成本。
```sql
SELECT COUNT(1) AS total_call_count
FROM cop_aisalesassist.call_record
WHERE account_id = %s
  AND start_time >= %s
  AND start_time <= %s;
```

#### 2.2 统计大盘接通量、呼入呼出、有效通话(>10s)与总通话时长
- **对应代码**：`DbService.get_call_metrics`（Part 2）
- **口径说明**：**不过滤**。反映真实线路接通基线（接通率 = `answered_count / total_call_count`）。
```sql
SELECT
    COUNT(DISTINCT r.call_id) AS analyze_call_count,
    COUNT(DISTINCT CASE WHEN r.duration > 0 THEN r.call_id END) AS answered_count,
    COUNT(DISTINCT CASE WHEN r.duration > 10 THEN r.call_id END) AS over_ten_seconds_count,
    COUNT(DISTINCT CASE WHEN r.order_no = r.caller_no THEN r.call_id END) AS call_out_count,
    COUNT(DISTINCT CASE WHEN r.order_no = r.called_no THEN r.call_id END) AS call_in_count,
    IFNULL(SUM(r.duration), 0) AS total_seconds
FROM cop_aisalesassist.call_record_analyze_result r
WHERE r.account_id = %s
  AND r.start_time >= %s
  AND r.start_time <= %s;
```

#### 2.3 统计周期内触达去重客户线索总规模
- **对应代码**：`DbService.get_customer_count`
- **口径说明**：**不过滤**（但排除坐席主叫号码 `order_no`）。作为全量去重客户线索总池分母。与有效意向池客户相减即为“D级未评定/未有效接通客户数”。
```sql
SELECT COUNT(DISTINCT customer_no) AS customer_count
FROM (
    SELECT r.called_no AS customer_no FROM cop_aisalesassist.call_record_analyze_result r
    WHERE r.called_no IS NOT NULL
      AND r.account_id = %s AND r.start_time >= %s AND r.start_time <= %s
    UNION ALL
    SELECT r.caller_no AS customer_no FROM cop_aisalesassist.call_record_analyze_result r
    WHERE r.caller_no IS NOT NULL
      AND r.account_id = %s AND r.start_time >= %s AND r.start_time <= %s
) t
WHERE t.customer_no IS NOT NULL
  AND t.customer_no NOT IN (
    SELECT r2.order_no FROM cop_aisalesassist.call_record_analyze_result r2
    WHERE r2.order_no IS NOT NULL
      AND r2.account_id = %s AND r2.start_time >= %s AND r2.start_time <= %s
  );
```

---

### 3. 业务销售池核心转化指标 SQL（严格过滤 internal 与 invalid）

以下 SQL 统一显式约束：
```sql
WHERE r.call_category NOT IN ('internal', 'invalid')
```

#### 3.1 客户意向分级统计（高意向>=8 / 中意向4-7 / 低意向<=3）
- **对应代码**：`DbService.get_intent_distribution`
- **口径说明**：过滤内部测试与无效短呼；若周期内对同一客户拨打多次，**以客户最新一通有效通话判定其最终意向**。
```sql
SELECT intentLevel, COUNT(DISTINCT customer_no) AS cnt
FROM (
    SELECT t.customer_no,
        CASE
            WHEN CAST(d.text_result AS UNSIGNED) >= 8 THEN 'HIGH'
            WHEN CAST(d.text_result AS UNSIGNED) >= 4 AND CAST(d.text_result AS UNSIGNED) <= 7 THEN 'MEDIUM'
            ELSE 'LOW'
        END AS intentLevel
    FROM (
        SELECT customer_no, MAX(call_id) AS call_id
        FROM (
            SELECT
                CASE WHEN r.caller_no = r.order_no THEN r.called_no ELSE r.caller_no END AS customer_no,
                r.call_id,
                r.start_time
            FROM cop_aisalesassist.call_record_analyze_result r
            INNER JOIN (
                SELECT
                    CASE WHEN l.caller_no = l.order_no THEN l.called_no ELSE l.caller_no END AS customer_no,
                    MAX(l.start_time) AS max_start_time
                FROM cop_aisalesassist.call_record_analyze_result l
                WHERE l.call_category NOT IN ('internal', 'invalid')
                  AND l.account_id = %s AND l.start_time >= %s AND l.start_time <= %s
                GROUP BY CASE WHEN l.caller_no = l.order_no THEN l.called_no ELSE l.caller_no END
            ) latest ON (CASE WHEN r.caller_no = r.order_no THEN r.called_no ELSE r.caller_no END) = latest.customer_no
                AND r.start_time = latest.max_start_time
            WHERE r.call_category NOT IN ('internal', 'invalid')
              AND r.account_id = %s AND r.start_time >= %s AND r.start_time <= %s
        ) inner_t
        GROUP BY customer_no
    ) t
    LEFT JOIN cop_aisalesassist.call_record_analyze_result_detail d
        ON t.call_id = d.call_id AND d.type = 2 AND (d.label_name = '客户意向' OR d.label_name = '营销意向')
) t2
GROUP BY intentLevel;
```

#### 3.2 同意添加微信去重客户数
- **对应代码**：`DbService.get_wechat_consent_count`
- **口径说明**：通过标签库统计在真实业务通话中达成微信私域沉淀的独立客户数。
```sql
SELECT COUNT(DISTINCT CASE WHEN r.caller_no = r.order_no THEN r.called_no ELSE r.caller_no END) AS wechat_count
FROM cop_aisalesassist.call_record_analyze_result r
INNER JOIN cop_aisalesassist.call_tag_detail ctd ON r.call_id = ctd.call_id
WHERE r.call_category NOT IN ('internal', 'invalid')
  AND r.account_id = %s AND r.start_time >= %s AND r.start_time <= %s
  AND ctd.tag_name IN ('是否同意添加微信', '是否加微', '添加微信')
  AND ctd.tag_value IN ('同意', '是', '已添加', '同意添加', '愿意', '已加', '微信已添加', '添加成功', '已填加', '好');
```

#### 3.3 按意向分层拆解同意添加微信客户数
- **对应代码**：`DbService.get_wechat_intent_breakdown`
- **口径说明**：将加微客户与意向打分关联，统计高/中/低意向分别沉淀了多少私域好友。
```sql
SELECT COALESCE(cust_tier.intentLevel, 'UNRATED') AS intentLevel,
       COUNT(DISTINCT wc.customer_no) AS cnt
FROM (
    SELECT DISTINCT
        CASE WHEN r.caller_no = r.order_no THEN r.called_no ELSE r.caller_no END AS customer_no
    FROM cop_aisalesassist.call_record_analyze_result r
    INNER JOIN cop_aisalesassist.call_tag_detail ctd ON r.call_id = ctd.call_id
    WHERE r.call_category NOT IN ('internal', 'invalid')
      AND r.account_id = %s AND r.start_time >= %s AND r.start_time <= %s
      AND CASE WHEN r.caller_no = r.order_no THEN r.called_no ELSE r.caller_no END IS NOT NULL
      AND ctd.tag_name IN ('是否同意添加微信', '是否加微', '添加微信')
      AND ctd.tag_value IN ('同意', '是', '已添加', '同意添加', '愿意', '已加', '微信已添加', '添加成功', '已填加', '好')
) wc
LEFT JOIN (
    SELECT t.customer_no,
        CASE
            WHEN MAX(CAST(d.text_result AS UNSIGNED)) >= 8 THEN 'HIGH'
            WHEN MAX(CAST(d.text_result AS UNSIGNED)) >= 4 AND MAX(CAST(d.text_result AS UNSIGNED)) <= 7 THEN 'MEDIUM'
            ELSE 'LOW'
        END AS intentLevel
    FROM (
        SELECT customer_no, MAX(call_id) AS call_id
        FROM (
            SELECT
                CASE WHEN r.caller_no = r.order_no THEN r.called_no ELSE r.caller_no END AS customer_no,
                r.call_id,
                r.start_time
            FROM cop_aisalesassist.call_record_analyze_result r
            INNER JOIN (
                SELECT
                    CASE WHEN l.caller_no = l.order_no THEN l.called_no ELSE l.caller_no END AS customer_no,
                    MAX(l.start_time) AS max_start_time
                FROM cop_aisalesassist.call_record_analyze_result l
                WHERE l.call_category NOT IN ('internal', 'invalid')
                  AND l.account_id = %s AND l.start_time >= %s AND l.start_time <= %s
                GROUP BY CASE WHEN l.caller_no = l.order_no THEN l.called_no ELSE l.caller_no END
            ) latest ON (CASE WHEN r.caller_no = r.order_no THEN r.called_no ELSE r.caller_no END) = latest.customer_no
                AND r.start_time = latest.max_start_time
            WHERE r.call_category NOT IN ('internal', 'invalid')
              AND r.account_id = %s AND r.start_time >= %s AND r.start_time <= %s
        ) inner_t
        GROUP BY customer_no
    ) t
    LEFT JOIN cop_aisalesassist.call_record_analyze_result_detail d
        ON t.call_id = d.call_id AND d.type = 2 AND (d.label_name = '客户意向' OR d.label_name = '营销意向')
    GROUP BY t.customer_no
) cust_tier ON wc.customer_no = cust_tier.customer_no
GROUP BY COALESCE(cust_tier.intentLevel, 'UNRATED');
```

#### 3.4 通话时长区间分布及中高意向产出表现
- **对应代码**：`DbService.get_duration_distribution`
- **口径说明**：统计 30秒以下、30-60秒、60-120秒、120秒以上的通话数与正推表现，测算“黄金通话时长”。
```sql
SELECT t.rangeName AS range_name,
       COUNT(DISTINCT t.call_id) AS call_count,
       COUNT(DISTINCT CASE WHEN CAST(d.text_result AS UNSIGNED) >= 4 THEN t.call_id END) AS positive_call_count,
       COUNT(DISTINCT CASE WHEN CAST(d.text_result AS UNSIGNED) >= 8 THEN t.call_id END) AS high_intent_call_count,
       COUNT(DISTINCT CASE WHEN CAST(d.text_result AS UNSIGNED) BETWEEN 4 AND 7 THEN t.call_id END) AS medium_intent_call_count
FROM (
    SELECT r.call_id,
           CASE
               WHEN r.duration < 30 THEN 1
               WHEN r.duration < 60 THEN 2
               WHEN r.duration < 120 THEN 3
               ELSE 4
           END AS sort_no,
           CASE
               WHEN r.duration < 30 THEN '30秒以下'
               WHEN r.duration < 60 THEN '30-60秒'
               WHEN r.duration < 120 THEN '60-120秒'
               ELSE '120秒以上'
           END AS rangeName
    FROM cop_aisalesassist.call_record_analyze_result r
    WHERE r.call_category NOT IN ('internal', 'invalid')
      AND r.account_id = %s AND r.start_time >= %s AND r.start_time <= %s
      AND r.duration IS NOT NULL
) t
LEFT JOIN cop_aisalesassist.call_record_analyze_result_detail d
       ON t.call_id = d.call_id AND d.type = 2 AND (d.label_name = '客户意向' OR d.label_name = '营销意向')
GROUP BY t.sort_no, t.rangeName
ORDER BY t.sort_no;
```

#### 3.5 呼叫时段分布及意向产出表现（2小时分档）
- **对应代码**：`DbService.get_hour_distribution`
- **口径说明**：统计全天各时段呼叫分布与中高意向产出，测算“最佳拨打时段”。
```sql
SELECT t.rangeName AS range_name,
       COUNT(DISTINCT t.call_id) AS call_count,
       COUNT(DISTINCT CASE WHEN CAST(d.text_result AS UNSIGNED) >= 4 THEN t.call_id END) AS positive_call_count,
       COUNT(DISTINCT CASE WHEN CAST(d.text_result AS UNSIGNED) >= 8 THEN t.call_id END) AS high_intent_call_count,
       COUNT(DISTINCT CASE WHEN CAST(d.text_result AS UNSIGNED) BETWEEN 4 AND 7 THEN t.call_id END) AS medium_intent_call_count
FROM (
    SELECT r.call_id,
           CASE
               WHEN HOUR(r.start_time) >= 8  AND HOUR(r.start_time) < 10 THEN 1
               WHEN HOUR(r.start_time) >= 10 AND HOUR(r.start_time) < 12 THEN 2
               WHEN HOUR(r.start_time) >= 12 AND HOUR(r.start_time) < 14 THEN 3
               WHEN HOUR(r.start_time) >= 14 AND HOUR(r.start_time) < 16 THEN 4
               WHEN HOUR(r.start_time) >= 16 AND HOUR(r.start_time) < 18 THEN 5
               WHEN HOUR(r.start_time) >= 18 AND HOUR(r.start_time) < 20 THEN 6
               ELSE 7
           END AS sort_no,
           CASE
               WHEN HOUR(r.start_time) >= 8  AND HOUR(r.start_time) < 10 THEN '08:00-10:00'
               WHEN HOUR(r.start_time) >= 10 AND HOUR(r.start_time) < 12 THEN '10:00-12:00'
               WHEN HOUR(r.start_time) >= 12 AND HOUR(r.start_time) < 14 THEN '12:00-14:00'
               WHEN HOUR(r.start_time) >= 14 AND HOUR(r.start_time) < 16 THEN '14:00-16:00'
               WHEN HOUR(r.start_time) >= 16 AND HOUR(r.start_time) < 18 THEN '16:00-18:00'
               WHEN HOUR(r.start_time) >= 18 AND HOUR(r.start_time) < 20 THEN '18:00-20:00'
               ELSE '20:00-08:00'
           END AS rangeName
    FROM cop_aisalesassist.call_record_analyze_result r
    WHERE r.call_category NOT IN ('internal', 'invalid')
      AND r.account_id = %s AND r.start_time >= %s AND r.start_time <= %s
      AND r.start_time IS NOT NULL
) t
LEFT JOIN cop_aisalesassist.call_record_analyze_result_detail d
       ON t.call_id = d.call_id AND d.type = 2 AND (d.label_name = '客户意向' OR d.label_name = '营销意向')
GROUP BY t.sort_no, t.rangeName
ORDER BY t.sort_no;
```

#### 3.6 客户触达频次分层（单次建联 vs 多次回访 vs 深度促单）
- **对应代码**：`DbService.get_customer_touch_distribution`
- **口径说明**：统计单次触达、2-3次回访、4次以上深度回访的客户规模及其最高意向达成情况。
```sql
SELECT
    CASE
        WHEN t.call_cnt = 1 THEN 1
        WHEN t.call_cnt BETWEEN 2 AND 3 THEN 2
        ELSE 3
    END AS sort_no,
    CASE
        WHEN t.call_cnt = 1 THEN '单次触达客户（周期内1通·首次建联/首拨为主）'
        WHEN t.call_cnt BETWEEN 2 AND 3 THEN '多次回访客户（周期内2-3通·持续跟进回访）'
        ELSE '高频深度回访客户（周期内4通及以上·深度促单）'
    END AS range_name,
    COUNT(1) AS customer_count,
    IFNULL(SUM(t.call_cnt), 0) AS call_count,
    COUNT(CASE WHEN t.max_score >= 4 THEN 1 END) AS positive_cust_count,
    COUNT(CASE WHEN t.max_score >= 8 THEN 1 END) AS high_intent_cust_count,
    COUNT(CASE WHEN t.max_score >= 4 AND t.max_score <= 7 THEN 1 END) AS medium_intent_cust_count
FROM (
    SELECT
        CASE WHEN r.caller_no = r.order_no THEN r.called_no ELSE r.caller_no END AS customer_no,
        COUNT(DISTINCT r.call_id) AS call_cnt,
        MAX(CASE WHEN d.type = 2 AND (d.label_name = '客户意向' OR d.label_name = '营销意向')
                 THEN CAST(d.text_result AS UNSIGNED) ELSE 0 END) AS max_score
    FROM cop_aisalesassist.call_record_analyze_result r
    LEFT JOIN cop_aisalesassist.call_record_analyze_result_detail d ON r.call_id = d.call_id
    WHERE r.call_category NOT IN ('internal', 'invalid')
      AND r.account_id = %s AND r.start_time >= %s AND r.start_time <= %s
    GROUP BY CASE WHEN r.caller_no = r.order_no THEN r.called_no ELSE r.caller_no END
) t
WHERE t.customer_no IS NOT NULL
GROUP BY sort_no, range_name
ORDER BY sort_no;
```

---

### 4. 业务标签、高频热词与语义分析类 SQL（严格过滤 internal 与 invalid）

#### 4.1 动态发现企业真实有效业务标签
- **对应代码**：`DbService.get_enterprise_labels`
- **口径说明**：从话单真实打标明细中按样本量倒序提取业务标签，自动识别枚举型与自由文本型。
```sql
SELECT ctd.tag_name AS label_name,
       COUNT(DISTINCT ctd.call_id) AS call_count,
       COUNT(DISTINCT SUBSTRING_INDEX(ctd.tag_value, '(', 1)) AS bucket_count,
       AVG(CHAR_LENGTH(SUBSTRING_INDEX(ctd.tag_value, '(', 1))) AS avg_len
FROM cop_aisalesassist.call_record_analyze_result r
STRAIGHT_JOIN cop_aisalesassist.call_tag_detail ctd ON ctd.call_id = r.call_id
WHERE r.account_id = %s
  AND r.call_category NOT IN ('internal', 'invalid')
  AND ctd.tag_value IS NOT NULL AND ctd.tag_value <> ''
  AND r.start_time >= %s AND r.start_time <= %s
GROUP BY ctd.tag_name
ORDER BY call_count DESC;
```

#### 4.2 标签值分布与同通话意向交叉推进表现（打标区分度核心矩阵）
- **对应代码**：`DbService.get_label_value_stats`
- **口径说明**：对每个离散标签值，统计其样本量及在同通话中的正推率、高意向率。自动剥离分档括号（如 `一般(62.0)` 归一化为 `一般`）。
```sql
SELECT ctd.tag_name AS tag_name,
       CASE 
           WHEN ctd.tag_name IN ('用户购买意向', '客户意向', '营销意向') THEN ctd.tag_value 
           ELSE SUBSTRING_INDEX(ctd.tag_value, '(', 1) 
       END AS tag_value,
       COUNT(DISTINCT base.call_id) AS call_count,
       COUNT(DISTINCT CASE WHEN base.intent_score >= 4 THEN base.call_id END) AS positive_call_count,
       COUNT(DISTINCT CASE WHEN base.intent_score >= 8 THEN base.call_id END) AS high_intent_call_count,
       COUNT(DISTINCT CASE WHEN base.intent_score BETWEEN 4 AND 7 THEN base.call_id END) AS medium_intent_call_count
FROM (
    SELECT r.call_id,
           MAX(CAST(d.text_result AS UNSIGNED)) AS intent_score
    FROM cop_aisalesassist.call_record_analyze_result r
    LEFT JOIN cop_aisalesassist.call_record_analyze_result_detail d
           ON d.call_id = r.call_id AND d.type = 2 AND d.label_name IN ('客户意向', '营销意向')
    WHERE r.account_id = %s
      AND r.start_time >= %s
      AND r.start_time <= %s
      AND r.call_category NOT IN ('internal', 'invalid')
    GROUP BY r.call_id
) base
STRAIGHT_JOIN cop_aisalesassist.call_tag_detail ctd ON ctd.call_id = base.call_id
WHERE ctd.tag_value IS NOT NULL
  AND ctd.tag_value <> ''
  AND ctd.tag_name IN ('客户关注点', '客户所属行业', '预算区间') -- 替换为实际标签名
GROUP BY ctd.tag_name, tag_value
ORDER BY ctd.tag_name ASC, call_count DESC;
```

#### 4.3 标签有效通话覆盖量统计
- **对应代码**：`DbService.get_label_call_counts`
- **口径说明**：统计各标签有打标值的通话总数，用于计算标签覆盖率。
```sql
SELECT ctd.tag_name AS tag_name, COUNT(DISTINCT ctd.call_id) AS call_count
FROM cop_aisalesassist.call_record_analyze_result r
STRAIGHT_JOIN cop_aisalesassist.call_tag_detail ctd ON ctd.call_id = r.call_id
WHERE r.call_category NOT IN ('internal', 'invalid')
  AND r.account_id = %s
  AND r.start_time >= %s
  AND r.start_time <= %s
  AND ctd.tag_value IS NOT NULL
  AND ctd.tag_value <> ''
  AND ctd.tag_name IN ('标签A', '标签B')
GROUP BY ctd.tag_name;
```

#### 4.4 客户关注高频热词 Top N 及其意向转化表现
- **对应代码**：`DbService.get_hot_words`
- **口径说明**：从 `call_keyword` 抽取外部客户提及的高频热词（如降价/续保/分期），计算各热词命中通话的正推率。
```sql
SELECT k.keyword AS word,
       COUNT(DISTINCT base.call_id) AS call_count,
       COUNT(DISTINCT CASE WHEN base.intent_score >= 4 THEN base.call_id END) AS positive_call_count,
       COUNT(DISTINCT CASE WHEN base.intent_score >= 8 THEN base.call_id END) AS high_intent_call_count,
       COUNT(DISTINCT CASE WHEN base.intent_score BETWEEN 4 AND 7 THEN base.call_id END) AS medium_intent_call_count
FROM (
    SELECT r.call_id,
           MAX(CAST(d.text_result AS UNSIGNED)) AS intent_score
    FROM cop_aisalesassist.call_record_analyze_result r
    LEFT JOIN cop_aisalesassist.call_record_analyze_result_detail d
           ON d.call_id = r.call_id AND d.type = 2 AND d.label_name IN ('客户意向', '营销意向')
    WHERE r.call_category NOT IN ('internal', 'invalid')
      AND r.account_id = %s
      AND r.start_time >= %s
      AND r.start_time <= %s
    GROUP BY r.call_id
) base
STRAIGHT_JOIN cop_aisalesassist.call_keyword k ON k.call_id = base.call_id
WHERE k.keyword IS NOT NULL
  AND TRIM(k.keyword) <> ''
GROUP BY k.keyword
ORDER BY call_count DESC, k.keyword ASC
LIMIT 15;
```

#### 4.5 自由文本标签语义画像聚合（小结/异议/诉求/话术）
- **对应代码**：`DbService.get_semantic_mining_stats`
- **口径说明**：一次性拉取每通有效话单的会话总结、异议分析、核心诉求、坐席优势话术与负向话术，供行业规则与大模型深入挖掘。
```sql
SELECT
    base.call_id,
    base.duration,
    base.intent_score,
    GROUP_CONCAT(CASE WHEN ctd.tag_name IN ('营销通话小结', '通话小结', '会话总结') THEN ctd.tag_value END SEPARATOR ';') AS summary_txt,
    GROUP_CONCAT(CASE WHEN ctd.tag_name IN ('用户异议分析', '客户异议问题总结') THEN ctd.tag_value END SEPARATOR ';') AS obj_txt,
    GROUP_CONCAT(CASE WHEN ctd.tag_name = '用户核心诉求' THEN ctd.tag_value END SEPARATOR ';') AS core_need_txt,
    GROUP_CONCAT(CASE WHEN ctd.tag_name IN ('用户核心诉求', '客户问题清单') THEN ctd.tag_value END SEPARATOR ';') AS need_txt,
    GROUP_CONCAT(CASE WHEN ctd.tag_name IN ('员工优质话术', '员工优势话术') THEN ctd.tag_value END SEPARATOR ';') AS good_txt,
    GROUP_CONCAT(CASE WHEN ctd.tag_name IN ('员工负向话术', '员工需改进话术') THEN ctd.tag_value END SEPARATOR ';') AS bad_txt
FROM (
    SELECT
        r.call_id,
        IFNULL(r.duration, 0) AS duration,
        MAX(CASE WHEN d.type = 2 AND d.label_name IN ('客户意向', '营销意向')
                 THEN CAST(d.text_result AS UNSIGNED) ELSE NULL END) AS intent_score
    FROM cop_aisalesassist.call_record_analyze_result r
    LEFT JOIN cop_aisalesassist.call_record_analyze_result_detail d
           ON d.call_id = r.call_id
          AND d.type = 2
          AND d.label_name IN ('客户意向', '营销意向')
    WHERE r.call_category NOT IN ('internal', 'invalid')
      AND r.account_id = %s
      AND r.start_time >= %s
      AND r.start_time <= %s
    GROUP BY r.call_id, r.duration
) base
LEFT JOIN cop_aisalesassist.call_tag_detail ctd
       ON ctd.call_id = base.call_id
      AND ctd.tag_name IN (
          '营销通话小结', '通话小结', '会话总结',
          '用户异议分析', '客户异议问题总结',
          '用户核心诉求', '客户问题清单',
          '员工优质话术', '员工优势话术',
          '员工负向话术', '员工需改进话术'
      )
GROUP BY base.call_id, base.duration, base.intent_score;
```

---

### 5. 真实案例确定性抽样与 ASR 转写原声 SQL（第六章）

#### 5.1 典型标签通话案例确定性抽样（严控废单）
- **对应代码**：`DbService.sample_label_cases`
- **口径说明**：不再使用 `ORDER BY RAND()`，优先选取 45~420 秒黄金通话区间、文本内容饱满的代表性录音，并按 `call_id` 升序保证 100% 可复现。
```sql
SELECT ctd.call_id AS call_id,
       ctd.tag_name AS tag_name,
       ctd.tag_value AS tag_value,
       r.duration AS duration,
       CASE
           WHEN r.order_no = r.caller_no THEN '呼出'
           WHEN r.order_no = r.called_no THEN '呼入'
           ELSE '呼出'
       END AS call_type,
       MAX(d.text_result) AS intent_score
FROM cop_aisalesassist.call_record_analyze_result r
STRAIGHT_JOIN cop_aisalesassist.call_tag_detail ctd ON ctd.call_id = r.call_id
LEFT JOIN cop_aisalesassist.call_record_analyze_result_detail d
       ON r.call_id = d.call_id AND d.type = 2 AND d.label_name IN ('客户意向', '营销意向')
WHERE r.call_category NOT IN ('internal', 'invalid')
  AND r.account_id = %s
  AND r.start_time >= %s
  AND r.start_time <= %s
  AND ctd.tag_name = %s
  AND ctd.tag_value IS NOT NULL
  AND ctd.tag_value <> ''
  AND ctd.tag_value NOT LIKE '未涉及%'
  AND ctd.tag_value NOT LIKE '未提及%'
  AND ctd.tag_value <> '无'
GROUP BY ctd.call_id, ctd.tag_name, ctd.tag_value, r.duration, r.order_no, r.caller_no, r.called_no
ORDER BY
    CASE
        WHEN r.duration BETWEEN 45 AND 420 THEN 0
        WHEN r.duration > 420 THEN 1
        WHEN r.duration >= 15 THEN 2
        ELSE 3
    END ASC,
    CHAR_LENGTH(ctd.tag_value) DESC,
    r.duration DESC,
    ctd.call_id ASC
LIMIT 4;
```

#### 5.2 高/中/低意向完整对话全文抽样（GROUP_CONCAT 转写句子）
- **对应代码**：`DbService.get_intent_conversation_samples`
- **口径说明**：过滤 `invalid/internal` 且限制 `duration >= 20`，分层抽样后聚合 ASR 双声道句子并区分【坐席】与【市民】角色。
```sql
SELECT c.call_id,
       c.call_type,
       c.duration,
       c.intent_score,
       GROUP_CONCAT(
           CONCAT(
               CASE 
                   WHEN c.call_type = '呼入' AND a.spk = 1 THEN '【市民】' 
                   WHEN c.call_type = '呼入' AND a.spk = 2 THEN '【坐席】' 
                   WHEN a.spk = 1 THEN '【坐席】' 
                   WHEN a.spk = 2 THEN '【市民】' 
                   ELSE '【未知】' 
               END, 
               ': ', a.text
           ) 
           ORDER BY a.`begin` ASC 
           SEPARATOR '\n'
       ) AS conversation_text
FROM (
    SELECT r.call_id,
           r.duration,
           CASE WHEN r.order_no = r.called_no THEN '呼入' ELSE '呼出' END AS call_type,
           MAX(d.text_result) AS intent_score
    FROM cop_aisalesassist.call_record_analyze_result r
    INNER JOIN cop_aisalesassist.call_record_analyze_result_detail d
            ON r.call_id = d.call_id
           AND d.type = 2
           AND (d.label_name = '客户意向' OR d.label_name = '营销意向')
    WHERE r.call_category NOT IN ('internal', 'invalid')
      AND r.account_id = %s
      AND r.start_time >= %s
      AND r.start_time <= %s
      AND r.duration >= 20
      AND CAST(d.text_result AS UNSIGNED) >= 8 -- 分层条件: 高意向>=8 / 中意向4-7 / 低意向<=3
    GROUP BY r.call_id, r.duration, r.order_no, r.called_no
    ORDER BY
        CASE
            WHEN r.duration BETWEEN 60 AND 480 THEN 0
            WHEN r.duration > 480 AND r.duration <= 900 THEN 1
            ELSE 2
        END ASC,
        CAST(MAX(d.text_result) AS UNSIGNED) DESC,
        r.duration DESC,
        r.call_id ASC
    LIMIT 2
) c
INNER JOIN cop_aisalesassist.asr_result a ON a.call_id = c.call_id
GROUP BY c.call_id, c.call_type, c.duration, c.intent_score;
```

#### 5.3 话单完整 ASR 转写按时间顺序聚合
- **对应代码**：`DbService.get_asr_dialogue_snippet(call_id)`
- **口径说明**：按单通确定的有效 `call_id` 抽取转写文本。
```sql
SELECT 
    a.call_id,
    GROUP_CONCAT(
        CONCAT(
            CASE 
                WHEN c.call_type = '呼入' AND a.spk = 1 THEN '【市民】' 
                WHEN c.call_type = '呼入' AND a.spk = 2 THEN '【坐席】' 
                WHEN a.spk = 1 THEN '【坐席】' 
                WHEN a.spk = 2 THEN '【市民】' 
                ELSE '【未知】' 
            END, 
            ': ', a.text
        ) 
        ORDER BY a.`begin` ASC 
        SEPARATOR '\n'
    ) AS conversation_text
FROM cop_aisalesassist.asr_result a
LEFT JOIN (
    SELECT call_id,
           CASE WHEN order_no = called_no THEN '呼入' ELSE '呼出' END AS call_type
    FROM cop_aisalesassist.call_record_analyze_result
    WHERE call_id = %s
    LIMIT 1
) c ON a.call_id = c.call_id
WHERE a.call_id = %s
GROUP BY a.call_id;
```

---

## 五、混池损耗与四级漏斗关联计算

在报表第二章「线索四级转化分层」中，系统通过上述 SQL 计算出的结果自动完成以下勾稽计算：

| 指标项 | 取数与计算公式 | 业务含义 |
| :--- | :--- | :--- |
| **A级线索（即时锁单）** | `intent_distribution['HIGH']` | 评定意向 8-10 分，高意向强烈客户 |
| **B级线索（私域培育）** | `intent_distribution['MEDIUM']` | 评定意向 4-7 分，适合加微跟进培育 |
| **C级线索（培育跟进）** | `intent_distribution['LOW']` | 评定意向 0-3 分，低意向或明确拒绝 |
| **已评定有效客户** | `A + B + C` | 发生过有效业务沟通并完成 AI 意向评定的去重客户 |
| **D级线索（未评定/混池）**| `customer_count - (A + B + C)` | 仅发生过秒挂（<10s）或未有效接通的客户 |
| **全量接通量** | `get_call_metrics['answered_count']` | 运营商大盘总接通通话数 |
| **混池损耗量** | `全量接通量 - 业务池有效接通通话数` | 被秒挂废单（invalid）和内部测试（internal）占用的通话数 |
| **混池损耗率** | `混池损耗量 / 全量接通量` | 反映企业拨打名单脏污、资源空耗程度 |
