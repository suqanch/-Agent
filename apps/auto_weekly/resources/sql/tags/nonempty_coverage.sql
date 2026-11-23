SELECT t.tag_name, COUNT(DISTINCT m.call_id) AS covered,
       COUNT(DISTINCT CASE WHEN TRIM(t.tag_value)<>'' THEN m.call_id END) AS nonempty_calls
FROM call_tag_detail t JOIN call_record_analyze_result m ON m.call_id=t.call_id
WHERE {scope} AND t.tag_name IN ({allowed})
GROUP BY t.tag_name ORDER BY t.tag_name
