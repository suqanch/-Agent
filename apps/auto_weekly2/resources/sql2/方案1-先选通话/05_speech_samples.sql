/*
05优秀候选：分别绑定sample_group=middle_high、positive_emotion执行，各最多10通。
命名绑定：account_id、start、end、tenant_id、industry、sample_group。
无额外时长条件；积极情绪不要求正式意向存在/合法。不代表已经核验话术优秀。
员工tag样本另用03_tag_samples；同一call_id可保留多组入选依据。
*/
SELECT
    s.account_id,
    s.call_id,
    s.duration,
    s.start_time,
    'speech' AS sample_kind,
    %(sample_group)s AS sample_group,
    s.score,
    s.positive_emotion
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
    WHERE m.account_id = %(account_id)s
        AND m.start_time >= %(start)s
        AND m.start_time < %(end)s
        AND m.analyze_status = 2
        AND (%(tenant_id)s IS NULL OR m.tenant_id = %(tenant_id)s)
        AND (%(industry)s IS NULL OR m.industry = %(industry)s)
) AS s
WHERE (%(sample_group)s = 'middle_high' AND s.score BETWEEN 5 AND 10)
    OR (%(sample_group)s = 'positive_emotion' AND s.positive_emotion = 1)
ORDER BY BINARY s.call_id
LIMIT 10
