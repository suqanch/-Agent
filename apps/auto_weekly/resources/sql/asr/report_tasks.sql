SELECT m.call_id, a.task_id, COUNT(a.id) AS segment_count,
       SUM(CASE WHEN a.id IS NOT NULL AND TRIM(a.text)<>'' THEN 1 ELSE 0 END) AS nonempty_segments,
       MIN(a.`begin`) AS first_begin_ms, MAX(a.`end`) AS last_end_ms
FROM call_record_analyze_result m
LEFT JOIN asr_result a ON a.call_id=m.call_id
WHERE {scope}
GROUP BY m.call_id, a.task_id
ORDER BY m.call_id, a.task_id
