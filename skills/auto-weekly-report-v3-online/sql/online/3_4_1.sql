-- online: 北京时间左闭右开；业务池 duration>10 且排除 internal/invalid。
SELECT t.rangeName AS range_name,
       COUNT(DISTINCT t.call_id) AS call_count,
       COUNT(DISTINCT CASE WHEN CAST(d.text_result AS UNSIGNED) >= 4 THEN t.call_id END) AS positive_call_count,
       COUNT(DISTINCT CASE WHEN CAST(d.text_result AS UNSIGNED) >= 8 THEN t.call_id END) AS high_intent_call_count,
       COUNT(DISTINCT CASE WHEN CAST(d.text_result AS UNSIGNED) BETWEEN 4 AND 7 THEN t.call_id END) AS medium_intent_call_count
FROM (
    SELECT r.call_id,
           CASE
               WHEN r.duration < 30 THEN 1
               WHEN r.duration < 60 THEN 2
               WHEN r.duration < 120 THEN 3
               ELSE 4
           END AS sort_no,
           CASE
               WHEN r.duration < 30 THEN '30秒以下'
               WHEN r.duration < 60 THEN '30-60秒'
               WHEN r.duration < 120 THEN '60-120秒'
               ELSE '120秒以上'
           END AS rangeName
    FROM cop_aisalesassist.call_record_analyze_result r
    WHERE r.call_category NOT IN ('internal', 'invalid') AND r.duration > 10
      AND r.account_id = %(account_id)s AND r.start_time >= %(start)s AND r.start_time < %(end)s
      AND r.duration IS NOT NULL
) t
LEFT JOIN cop_aisalesassist.call_record_analyze_result_detail d
       ON t.call_id = d.call_id AND d.type = 2 AND (d.label_name = '客户意向' OR d.label_name = '营销意向')
GROUP BY t.sort_no, t.rangeName
ORDER BY t.sort_no;
