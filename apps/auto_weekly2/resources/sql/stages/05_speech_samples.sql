/*
阶段：05_speech_samples
用途：话术质量：返回意向与客户积极情绪候选；脚本分别选10通。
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
        END AS score,
    EXISTS (
        SELECT 1
        FROM call_record_analyze_result_detail AS e
        WHERE e.call_id = m.call_id
            AND e.type = 1
            AND e.label_name = '客户情绪'
            AND TRIM(e.text_result) IN ('积极', '积极情绪', '是积极情绪')
    ) AS positive_emotion
FROM call_record_analyze_result AS m
LEFT JOIN call_record_analyze_result_detail AS d
    ON d.call_id = m.call_id
    AND d.type = 2
    AND d.label_name = '客户意向'
WHERE m.account_id = %s
    AND m.start_time >= %s
    AND m.start_time < %s
    AND m.analyze_status = 2
    {optional_scope}
HAVING (score BETWEEN 5 AND 10) OR positive_emotion = 1
ORDER BY m.call_id
