/*
仅读取样本并集的完整ASR，不限制task_id、不合并/去重文本、不截断片段。
命名绑定：account_id、start、end、tenant_id、industry及call_id_0、call_id_1等。
唯一结构片段{case_ids}只接受程序生成的命名占位符列表；空名单跳过查询。
返回零行不删除样本：以样本名单为基准，缺失ASR明确标missing。
*/
SELECT
    m.account_id,
    a.call_id,
    a.id,
    a.task_id,
    a.spk,
    a.`begin`,
    a.`end`,
    a.text
FROM call_record_analyze_result AS m
JOIN asr_result AS a ON a.call_id = m.call_id
WHERE m.account_id = %(account_id)s
    AND m.start_time >= %(start)s
    AND m.start_time < %(end)s
    AND m.analyze_status = 2
    AND (%(tenant_id)s IS NULL OR m.tenant_id = %(tenant_id)s)
    AND (%(industry)s IS NULL OR m.industry = %(industry)s)
    AND m.call_id IN ({case_ids})
ORDER BY BINARY a.call_id, a.`begin`, a.id
