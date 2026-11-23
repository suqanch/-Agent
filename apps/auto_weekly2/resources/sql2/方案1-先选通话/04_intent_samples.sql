/*
04漏斗案例：分别绑定sample_group=low、middle_high执行，每组SQL内最多10通。
命名绑定：account_id、start、end、tenant_id、industry、sample_group。
无额外时长条件；非法/缺失评分不入组；购买意向tag不参与正式评分。
detail依赖现有唯一键(call_id,type,label_name)，每通最多一条正式意向。
*/
SELECT
    s.account_id,
    s.call_id,
    s.duration,
    s.start_time,
    'intent' AS sample_kind,
    %(sample_group)s AS sample_group,
    s.score,
    NULL AS positive_emotion
FROM (
    SELECT
        m.account_id,
        m.call_id,
        m.duration,
        m.start_time,
        CASE
            WHEN TRIM(d.text_result) REGEXP '^[0-9]+([.][0-9]+)?$'
            THEN CAST(TRIM(d.text_result) AS DECIMAL(65, 20))
            ELSE NULL
        END AS score
    FROM call_record_analyze_result AS m
    JOIN call_record_analyze_result_detail AS d
        ON d.call_id = m.call_id
        AND d.type = 2
        AND d.label_name = '客户意向'
    WHERE m.account_id = %(account_id)s
        AND m.start_time >= %(start)s
        AND m.start_time < %(end)s
        AND m.analyze_status = 2
        AND (%(tenant_id)s IS NULL OR m.tenant_id = %(tenant_id)s)
        AND (%(industry)s IS NULL OR m.industry = %(industry)s)
) AS s
WHERE s.score BETWEEN 0 AND 10
    AND (
        (%(sample_group)s = 'low' AND s.score < 5)
        OR (%(sample_group)s = 'middle_high' AND s.score >= 5)
    )
ORDER BY BINARY s.call_id
LIMIT 10
