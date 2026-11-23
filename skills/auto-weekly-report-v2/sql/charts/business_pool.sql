-- online业务池。大盘统计不使用此筛选；NULL类别不纳入。
SELECT COUNT(DISTINCT r.call_id) AS business_calls
FROM cop_aisalesassist.call_record_analyze_result r
WHERE r.account_id=%(account_id)s AND r.start_time >= %(start)s AND r.start_time < %(end)s
 AND r.duration>10 AND r.call_category NOT IN ('internal','invalid');
