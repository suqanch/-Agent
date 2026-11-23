/* 采集本次范围内实际存在的名称，不使用标签或明细名称白名单。 */
SELECT t.id, t.call_id, t.tag_name, t.tag_value
FROM call_tag_detail t
JOIN call_record_analyze_result m ON m.call_id=t.call_id
WHERE {scope} AND (%s IS NULL OR t.id>%s)
ORDER BY t.id LIMIT %s
