SELECT d.type, d.label_name, d.text_result, COUNT(DISTINCT m.call_id) AS calls
FROM call_record_analyze_result_detail d
JOIN call_record_analyze_result m ON m.call_id=d.call_id
WHERE {scope} AND d.label_name IN ({allowed})
GROUP BY d.type, d.label_name, d.text_result
ORDER BY calls DESC
