/* 采集本次范围内实际存在的名称，不使用标签或明细名称白名单。 */
SELECT d.id, d.call_id, d.type, d.label_name, d.text_result
FROM call_record_analyze_result_detail d
JOIN call_record_analyze_result m ON m.call_id=d.call_id
WHERE {scope} AND (%s IS NULL OR d.id>%s)
ORDER BY d.id LIMIT %s
