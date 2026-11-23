SELECT t.tag_value, COUNT(DISTINCT m.call_id) AS calls
FROM call_record_analyze_result m
JOIN call_tag_detail t ON t.call_id=m.call_id
WHERE {scope} AND t.tag_name=%s
GROUP BY t.tag_value
ORDER BY calls DESC
