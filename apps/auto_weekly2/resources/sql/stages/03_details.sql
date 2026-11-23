/*
阶段：03_details
用途：用户洞察、话术质量、意向排查：完整明细，不使用标签白名单。
调用：scripts/auto_weekly2/collect_stages.py
参数顺序：account_id、start（包含）、end（不包含）、可选tenant_id、industry。
范围：以主表m.account_id限定企业；其他表通过call_id关联主表取得账号范围。
阶段06最后追加入选call_id参数。占位符由脚本绑定，禁止拼接业务值。
结果：保存同名JSONL；同一只读事务保证阶段间一致性。
*/
SELECT
    m.account_id,
    d.id,
    d.call_id,
    d.type,
    d.label_name,
    d.text_result
FROM call_record_analyze_result_detail AS d
JOIN call_record_analyze_result AS m ON m.call_id = d.call_id
WHERE m.account_id = %s
    AND m.start_time >= %s
    AND m.start_time < %s
    AND m.analyze_status = 2
    {optional_scope}
ORDER BY d.call_id, d.type, d.label_name, d.id
