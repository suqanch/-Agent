/*
阶段：06_asr
用途：用户洞察、漏斗解释、话术质量：读取每tag样本、意向样本、话术样本去重并集的完整ASR；一行一个转写片段。
调用：scripts/auto_weekly2/collect_stages.py
参数顺序：account_id、start（包含）、end（不包含）、可选tenant_id、industry。
范围：以主表m.account_id限定企业；其他表通过call_id关联主表取得账号范围。
阶段06最后追加入选call_id参数。占位符由脚本绑定，禁止拼接业务值。
结果：保存同名JSONL；同一只读事务保证阶段间一致性。
*/
SELECT
    m.account_id,
    a.id,
    a.call_id,
    a.task_id,
    a.spk,
    a.`begin`,
    a.`end`,
    a.text
FROM asr_result AS a
JOIN call_record_analyze_result AS m ON m.call_id = a.call_id
WHERE m.account_id = %s
    AND m.start_time >= %s
    AND m.start_time < %s
    AND m.analyze_status = 2
    {optional_scope}
    AND m.call_id IN ({case_ids})
ORDER BY a.call_id, a.`begin`, a.id
