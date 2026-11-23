SELECT m.industry, COUNT(DISTINCT m.call_id) AS calls
FROM call_record_analyze_result m
WHERE {scope}
GROUP BY m.industry
