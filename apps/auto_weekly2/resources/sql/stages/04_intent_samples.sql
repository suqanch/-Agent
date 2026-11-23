/*
阶段：04_intent_samples
用途：用户洞察：返回合法意向候选；脚本按两层分别截取前10通。
调用：scripts/auto_weekly2/collect_stages.py
参数顺序：account_id、start（包含）、end（不包含）、可选tenant_id、industry。
范围：以主表m.account_id限定企业；其他表通过call_id关联主表取得账号范围。
阶段06最后追加入选call_id参数。占位符由脚本绑定，禁止拼接业务值。
结果：保存同名JSONL；同一只读事务保证阶段间一致性。
*/
SELECT
    m.account_id,
    m.call_id,
    CASE
            WHEN TRIM(d.text_result) REGEXP '^[0-9]+([.][0-9]+)?$'
            THEN CAST(TRIM(d.text_result) AS DECIMAL(65, 20))
            ELSE NULL
        END AS score
FROM call_record_analyze_result AS m
JOIN call_record_analyze_result_detail AS d ON d.call_id = m.call_id
WHERE m.account_id = %s
    AND m.start_time >= %s
    AND m.start_time < %s
    AND m.analyze_status = 2
    {optional_scope}
    AND d.type = 2
    AND d.label_name = '客户意向'
HAVING score BETWEEN 0 AND 10
ORDER BY m.call_id
