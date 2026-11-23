/*
仅读取样本并集的非空tag原值，不在这里汇总总体分布；保留tag来源行id。
命名绑定：account_id、start、end、tenant_id、industry及call_id_0、call_id_1等。
唯一结构片段{case_ids}：程序生成命名占位符列表，禁止拼入实际call_id。
空名单跳过本查询；只返回样本材料，不在SQL中过滤专题标签。
*/
SELECT m.account_id, t.call_id, t.id, t.tag_name, t.tag_value
FROM call_record_analyze_result AS m
JOIN call_tag_detail AS t ON t.call_id = m.call_id
WHERE m.account_id = %(account_id)s
    AND m.start_time >= %(start)s
    AND m.start_time < %(end)s
    AND m.analyze_status = 2
    AND (%(tenant_id)s IS NULL OR m.tenant_id = %(tenant_id)s)
    AND (%(industry)s IS NULL OR m.industry = %(industry)s)
    AND m.call_id IN ({case_ids})
    AND t.tag_value IS NOT NULL
    AND TRIM(t.tag_value) <> ''
ORDER BY BINARY t.call_id, t.id
