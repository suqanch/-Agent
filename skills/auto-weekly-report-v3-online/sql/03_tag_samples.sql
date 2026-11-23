/*
方案2：单条SELECT内先限量抽样，再返回该样本的tag、AI明细和完整ASR。
参数、分组及抽样规则与方案1同名查询相同；本文件可单独加载执行。
record_type=sample/tag/detail/asr；每通必有sample行，缺失材料不生成伪记录。
四个记录类型分支通过互斥JOIN条件展开，不将tag×detail×ASR相乘。
样本LIMIT位于派生表内，外层不得再LIMIT，否则会截断材料。
*/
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
        %(tag_name)s AS sample_group,
        NULL AS score,
        NULL AS positive_emotion
    FROM call_record_analyze_result AS m
    WHERE m.account_id = %(account_id)s
        AND m.start_time >= %(start)s
        AND m.start_time < %(end)s
        AND m.analyze_status = 2
        AND m.duration > 10
        AND m.call_category NOT IN ('internal', 'invalid')
        AND (%(tenant_id)s IS NULL OR m.tenant_id = %(tenant_id)s)
        AND (%(industry)s IS NULL OR m.industry = %(industry)s)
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
