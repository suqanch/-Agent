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
        m.account_id,
        m.call_id,
        m.duration,
        m.start_time,
        'tag' AS sample_kind,
        CONVERT(X'e5aea2e688b7e698afe590a6e5908ce6848fe98280e7baa6e588b0e5ba97e79c8be8bda6' USING utf8mb4) AS sample_group,
        NULL AS score,
        NULL AS positive_emotion
    FROM call_record_analyze_result AS m
    WHERE m.account_id = CONVERT(X'3861613961653932396564356330353630313965663863363032613630363533' USING utf8mb4)
        AND m.start_time >= CONVERT(X'323032362d31312d3032' USING utf8mb4)
        AND m.start_time < CONVERT(X'323032362d31312d3038' USING utf8mb4)
        AND m.analyze_status = 2
        AND (NULL IS NULL OR m.tenant_id = NULL)
        AND (NULL IS NULL OR m.industry = NULL)
        AND m.duration >= 30
        AND EXISTS (
            SELECT 1
            FROM call_tag_detail AS t
            WHERE t.call_id = m.call_id
                AND t.tag_name = CONVERT(X'e5aea2e688b7e698afe590a6e5908ce6848fe98280e7baa6e588b0e5ba97e79c8be8bda6' USING utf8mb4)
                AND t.tag_value IS NOT NULL
                AND TRIM(t.tag_value) <> ''
        )
    ORDER BY BINARY m.call_id
    LIMIT 5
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