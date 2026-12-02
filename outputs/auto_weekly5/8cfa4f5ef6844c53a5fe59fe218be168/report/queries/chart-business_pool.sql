-- online业务池。大盘统计不使用此筛选；NULL类别不纳入。
SELECT COUNT(DISTINCT r.call_id) AS business_calls
FROM cop_aisalesassist.call_record_analyze_result r
WHERE r.account_id=CONVERT(X'3861613961653932396564356330353630313965663863363032613630363533' USING utf8mb4) AND r.start_time >= CONVERT(X'323032362d31312d3032' USING utf8mb4) AND r.start_time < CONVERT(X'323032362d31312d3038' USING utf8mb4)
 AND r.duration>10 AND r.call_category NOT IN ('internal','invalid')