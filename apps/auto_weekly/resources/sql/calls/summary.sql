SELECT COUNT(DISTINCT m.call_id) AS calls,
       COALESCE(SUM(m.duration), 0) AS duration_seconds,
       AVG(m.duration) AS average_duration_seconds,
       MIN(m.start_time) AS first_call, MAX(m.start_time) AS last_call
FROM call_record_analyze_result m
WHERE {scope}
