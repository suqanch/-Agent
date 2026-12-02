-- online: 北京时间左闭右开；业务池 duration>10 且排除 internal/invalid。
SELECT t.rangeName AS range_name,
       COUNT(DISTINCT t.call_id) AS call_count,
       COUNT(DISTINCT CASE WHEN CAST(d.text_result AS UNSIGNED) >= 4 THEN t.call_id END) AS positive_call_count,
       COUNT(DISTINCT CASE WHEN CAST(d.text_result AS UNSIGNED) >= 8 THEN t.call_id END) AS high_intent_call_count,
       COUNT(DISTINCT CASE WHEN CAST(d.text_result AS UNSIGNED) BETWEEN 4 AND 7 THEN t.call_id END) AS medium_intent_call_count
FROM (
    SELECT r.call_id,
           CASE
               WHEN HOUR(r.start_time) >= 8  AND HOUR(r.start_time) < 10 THEN 1
               WHEN HOUR(r.start_time) >= 10 AND HOUR(r.start_time) < 12 THEN 2
               WHEN HOUR(r.start_time) >= 12 AND HOUR(r.start_time) < 14 THEN 3
               WHEN HOUR(r.start_time) >= 14 AND HOUR(r.start_time) < 16 THEN 4
               WHEN HOUR(r.start_time) >= 16 AND HOUR(r.start_time) < 18 THEN 5
               WHEN HOUR(r.start_time) >= 18 AND HOUR(r.start_time) < 20 THEN 6
               ELSE 7
           END AS sort_no,
           CASE
               WHEN HOUR(r.start_time) >= 8  AND HOUR(r.start_time) < 10 THEN '08:00-10:00'
               WHEN HOUR(r.start_time) >= 10 AND HOUR(r.start_time) < 12 THEN '10:00-12:00'
               WHEN HOUR(r.start_time) >= 12 AND HOUR(r.start_time) < 14 THEN '12:00-14:00'
               WHEN HOUR(r.start_time) >= 14 AND HOUR(r.start_time) < 16 THEN '14:00-16:00'
               WHEN HOUR(r.start_time) >= 16 AND HOUR(r.start_time) < 18 THEN '16:00-18:00'
               WHEN HOUR(r.start_time) >= 18 AND HOUR(r.start_time) < 20 THEN '18:00-20:00'
               ELSE '20:00-08:00'
           END AS rangeName
    FROM cop_aisalesassist.call_record_analyze_result r
    WHERE r.call_category NOT IN ('internal', 'invalid') AND r.duration > 10
      AND r.account_id = CONVERT(X'3861613961653932396564356330353630313965663863363032613630363533' USING utf8mb4) AND r.start_time >= CONVERT(X'323032362d31312d3032' USING utf8mb4) AND r.start_time < CONVERT(X'323032362d31312d3038' USING utf8mb4)
      AND r.start_time IS NOT NULL
) t
LEFT JOIN cop_aisalesassist.call_record_analyze_result_detail d
       ON t.call_id = d.call_id AND d.type = 2 AND (d.label_name = '客户意向' OR d.label_name = '营销意向')
GROUP BY t.sort_no, t.rangeName
ORDER BY t.sort_no