SELECT m.id, m.call_id, m.start_time, m.end_time, m.duration,
       m.time_period, m.call_type, m.account_id, m.app_id, m.industry,
       m.call_category, m.analyze_status, m.use_recommend, m.update_time
FROM call_record_analyze_result m
WHERE {scope} AND (%s IS NULL OR m.id>%s)
ORDER BY m.id LIMIT %s
