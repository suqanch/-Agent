/*
阶段：01_calls
用途：经营总览、转化漏斗：基础通话；一行一个call_id。
调用：scripts/auto_weekly2/collect_stages.py
参数顺序：account_id、start（包含）、end（不包含）、可选tenant_id、industry。
范围：以主表m.account_id限定企业；其他表通过call_id关联主表取得账号范围。
阶段06最后追加入选call_id参数。占位符由脚本绑定，禁止拼接业务值。
结果：保存同名JSONL；同一只读事务保证阶段间一致性。
*/
SELECT
    m.account_id,
    m.call_id,
    m.call_type,
    m.duration,
    m.start_time,
    m.end_time,
    m.time_period
FROM call_record_analyze_result AS m
WHERE m.account_id = %s
    AND m.start_time >= %s
    AND m.start_time < %s
    AND m.analyze_status = 2
    {optional_scope}
ORDER BY m.call_id
