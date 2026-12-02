-- online: 北京时间左闭右开；业务池 duration>10 且排除 internal/invalid。
SELECT k.keyword AS word,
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
    WHERE r.call_category NOT IN ('internal', 'invalid') AND r.duration > 10
      AND r.account_id = CONVERT(X'3861613961653932396564356330353630313965663863363032613630363533' USING utf8mb4)
      AND r.start_time >= CONVERT(X'323032362d31312d3032' USING utf8mb4)
      AND r.start_time < CONVERT(X'323032362d31312d3038' USING utf8mb4)
    GROUP BY r.call_id
) base
STRAIGHT_JOIN cop_aisalesassist.call_keyword k ON k.call_id = base.call_id
WHERE k.keyword IS NOT NULL
  AND TRIM(k.keyword) <> ''
GROUP BY k.keyword
ORDER BY call_count DESC, k.keyword ASC
LIMIT 15