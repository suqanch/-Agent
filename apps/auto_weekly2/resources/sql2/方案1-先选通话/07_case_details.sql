/*
仅读取样本并集的完整AI明细，保留type、label_name、text_result及来源id。
命名绑定：account_id、start、end、tenant_id、industry及call_id_0、call_id_1等。
唯一结构片段{case_ids}只接受程序生成的命名占位符列表；空名单跳过查询。
*/
SELECT m.account_id, d.call_id, d.id, d.type, d.label_name, d.text_result
FROM call_record_analyze_result AS m
JOIN call_record_analyze_result_detail AS d ON d.call_id = m.call_id
WHERE m.account_id = %(account_id)s
    AND m.start_time >= %(start)s
    AND m.start_time < %(end)s
    AND m.analyze_status = 2
    AND (%(tenant_id)s IS NULL OR m.tenant_id = %(tenant_id)s)
    AND (%(industry)s IS NULL OR m.industry = %(industry)s)
    AND m.call_id IN ({case_ids})
ORDER BY BINARY d.call_id, d.type, d.label_name, d.id
