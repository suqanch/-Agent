SELECT d.type, d.label_name, COUNT(DISTINCT m.call_id) AS calls,
       COUNT(DISTINCT CASE WHEN TRIM(d.text_result)<>'' THEN m.call_id END) AS nonempty_calls
FROM call_record_analyze_result m
JOIN call_record_analyze_result_detail d ON d.call_id=m.call_id
WHERE {scope}
GROUP BY d.type, d.label_name
ORDER BY calls DESC
