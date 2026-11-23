SELECT MIN(m.start_time) AS first_call, MAX(m.start_time) AS last_call
FROM call_record_analyze_result m
WHERE m.tenant_id=%s
