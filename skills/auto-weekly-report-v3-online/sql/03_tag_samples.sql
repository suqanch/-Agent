/*
同一抽样组执行四次，每次绑定一个record_type：sample/tag/detail/asr。
互斥JOIN保证每次只读取一种材料，不将tag×detail×ASR相乘。
sample查询为每通生成一行；其余查询仅返回真实存在的材料。
样本LIMIT位于派生表内，外层不得再LIMIT，否则会截断材料。
*/
SELECT
    s.*,
    %(record_type)s AS record_type,
    t.id AS tag_id,
    t.tag_name,
    t.tag_value,
    d.id AS detail_id,
    d.type AS detail_type,
    d.label_name,
    d.text_result,
    a.id AS asr_id,
    a.task_id,
    a.spk,
    a.`begin`,
    a.`end`,
    a.text AS asr_text
FROM (
    SELECT
        m.account_id,
        m.call_id,
        m.duration,
        m.start_time,
        'tag' AS sample_kind,
        %(tag_name)s AS sample_group,
        NULL AS score,
        NULL AS positive_emotion
    FROM call_record_analyze_result AS m
    WHERE m.account_id = %(account_id)s
        AND m.start_time >= %(start)s
        AND m.start_time < %(end)s
        AND m.analyze_status = 2
        AND (%(tenant_id)s IS NULL OR m.tenant_id = %(tenant_id)s)
        AND (%(industry)s IS NULL OR m.industry = %(industry)s)
        AND m.duration >= 30
        AND EXISTS (
            SELECT 1
            FROM call_tag_detail AS t
            WHERE t.call_id = m.call_id
                AND t.tag_name = %(tag_name)s
                AND t.tag_value IS NOT NULL
                AND TRIM(t.tag_value) <> ''
        )
    ORDER BY BINARY m.call_id
    LIMIT %(sample_limit)s
) AS s
LEFT JOIN call_tag_detail AS t
    ON %(record_type)s = 'tag'
    AND t.call_id = s.call_id
    AND t.tag_value IS NOT NULL
    AND TRIM(t.tag_value) <> ''
LEFT JOIN call_record_analyze_result_detail AS d
    ON %(record_type)s = 'detail' AND d.call_id = s.call_id
LEFT JOIN asr_result AS a
    ON %(record_type)s = 'asr' AND a.call_id = s.call_id
WHERE %(record_type)s = 'sample'
    OR t.id IS NOT NULL
    OR d.id IS NOT NULL
    OR a.id IS NOT NULL
ORDER BY BINARY s.call_id, t.id, d.type, d.label_name, d.id,
    a.`begin`, a.id
