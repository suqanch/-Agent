/*
03用户洞察、05员工标签共用：每次只抽一个tag，专题按路由逐tag执行后取并集。
命名绑定：account_id、start、end、tenant_id、industry、tag_name、sample_limit。
tenant_id、industry不筛选时绑定None；sample_limit为正整数，默认10。
EXISTS避免同一tag多值占用多个名额；BINARY排序对应Python的call_id稳定排序。
*/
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
    AND m.duration > 10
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
