-- online: 北京时间左闭右开；业务池 duration>10 且排除 internal/invalid。
SELECT ctd.tag_name AS tag_name,
       CASE 
           WHEN ctd.tag_name IN ('用户购买意向', '客户意向', '营销意向') THEN ctd.tag_value 
           ELSE SUBSTRING_INDEX(ctd.tag_value, '(', 1) 
       END AS tag_value,
       COUNT(DISTINCT base.call_id) AS call_count,
       COUNT(DISTINCT CASE WHEN base.intent_score >= 4 THEN base.call_id END) AS positive_call_count,
       COUNT(DISTINCT CASE WHEN base.intent_score >= 8 THEN base.call_id END) AS high_intent_call_count,
       COUNT(DISTINCT CASE WHEN base.intent_score BETWEEN 4 AND 7 THEN base.call_id END) AS medium_intent_call_count
FROM (
    SELECT r.call_id,
           MAX(CAST(d.text_result AS UNSIGNED)) AS intent_score
    FROM cop_aisalesassist.call_record_analyze_result r
    LEFT JOIN cop_aisalesassist.call_record_analyze_result_detail d
           ON d.call_id = r.call_id AND d.type = 2 AND d.label_name IN ('客户意向', '营销意向')
    WHERE r.account_id = %(account_id)s
      AND r.start_time >= %(start)s
      AND r.start_time < %(end)s
      AND r.call_category NOT IN ('internal', 'invalid') AND r.duration > 10
    GROUP BY r.call_id
) base
STRAIGHT_JOIN cop_aisalesassist.call_tag_detail ctd ON ctd.call_id = base.call_id
WHERE ctd.tag_value IS NOT NULL
  AND ctd.tag_value <> ''
  AND ctd.tag_name IN (%(tag_names)s) -- 替换为实际标签名
GROUP BY ctd.tag_name, tag_value
ORDER BY ctd.tag_name ASC, call_count DESC;
