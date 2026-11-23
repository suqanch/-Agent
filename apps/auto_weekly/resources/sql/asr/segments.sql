/* 采集本次范围内实际存在的名称，不使用标签或明细名称白名单。 */
SELECT a.id, a.call_id, a.task_id, a.spk, a.`begin`, a.`end`, a.text
FROM asr_result a
JOIN call_record_analyze_result m ON m.call_id=a.call_id
WHERE {scope}
  AND EXISTS (
      SELECT 1 FROM call_tag_detail t
      WHERE t.call_id=m.call_id {tag_value_condition}
  )
  AND (%s IS NULL OR a.id>%s)
ORDER BY a.id LIMIT %s
