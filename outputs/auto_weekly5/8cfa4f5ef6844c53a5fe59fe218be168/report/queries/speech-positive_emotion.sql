SELECT
    s.*,
    k.record_type,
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
        s.account_id,
        s.call_id,
        s.duration,
        s.start_time,
        'speech' AS sample_kind,
        CONVERT(X'706f7369746976655f656d6f74696f6e' USING utf8mb4) AS sample_group,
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
        WHERE m.account_id = CONVERT(X'3861613961653932396564356330353630313965663863363032613630363533' USING utf8mb4)
            AND m.start_time >= CONVERT(X'323032362d31312d3032' USING utf8mb4)
            AND m.start_time < CONVERT(X'323032362d31312d3038' USING utf8mb4)
            AND m.analyze_status = 2
            AND (NULL IS NULL OR m.tenant_id = NULL)
            AND (NULL IS NULL OR m.industry = NULL)
    ) AS s
    WHERE (CONVERT(X'706f7369746976655f656d6f74696f6e' USING utf8mb4) = 'middle_high' AND s.score BETWEEN 5 AND 10)
        OR (CONVERT(X'706f7369746976655f656d6f74696f6e' USING utf8mb4) = 'positive_emotion' AND s.positive_emotion = 1)
    ORDER BY BINARY s.call_id
    LIMIT 10
) AS s
CROSS JOIN (
    SELECT 0 AS sort_order, 'sample' AS record_type
    UNION ALL SELECT 1, 'tag'
    UNION ALL SELECT 2, 'detail'
    UNION ALL SELECT 3, 'asr'
) AS k
LEFT JOIN call_tag_detail AS t
    ON k.sort_order = 1
    AND t.call_id = s.call_id
    AND t.tag_value IS NOT NULL
    AND TRIM(t.tag_value) <> ''
LEFT JOIN call_record_analyze_result_detail AS d
    ON k.sort_order = 2 AND d.call_id = s.call_id
LEFT JOIN asr_result AS a
    ON k.sort_order = 3 AND a.call_id = s.call_id
WHERE k.sort_order = 0 OR t.id IS NOT NULL OR d.id IS NOT NULL OR a.id IS NOT NULL
ORDER BY BINARY s.call_id, k.sort_order, t.id, d.type, d.label_name, d.id,
    a.`begin`, a.id