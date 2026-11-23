-- online: 北京时间左闭右开；业务池 duration>10 且排除 internal/invalid。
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
WHERE r.call_category NOT IN ('internal', 'invalid') AND r.duration > 10
  AND r.account_id = %(account_id)s
  AND r.start_time >= %(start)s
  AND r.start_time < %(end)s
  AND ctd.tag_name = %(tag_name)s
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
LIMIT %(sample_limit)s;
