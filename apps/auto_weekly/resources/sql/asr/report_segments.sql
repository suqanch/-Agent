SELECT a.id, a.call_id, a.task_id, a.spk, a.`begin`, a.`end`, a.text
FROM asr_result a
JOIN call_record_analyze_result m ON m.call_id=a.call_id
WHERE {scope}
  AND (%s IS NULL OR a.id>%s)
ORDER BY a.id LIMIT %s
