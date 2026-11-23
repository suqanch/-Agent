SELECT t.tag_name, COUNT(DISTINCT m.call_id) AS calls
FROM call_record_analyze_result m
JOIN call_tag_detail t ON t.call_id=m.call_id
WHERE {scope}
GROUP BY t.tag_name
ORDER BY calls DESC
