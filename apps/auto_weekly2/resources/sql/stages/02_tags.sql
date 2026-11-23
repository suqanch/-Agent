/*
阶段：02_tags
用途：标签统计分析、用户洞察：仅非空原值；一行一个独立通话、标签名称和非空原值；脚本去重聚合并另存覆盖数。
调用：scripts/auto_weekly2/collect_stages.py
参数顺序：account_id、start（包含）、end（不包含）、可选tenant_id、industry。
范围：以主表m.account_id限定企业；其他表通过call_id关联主表取得账号范围。
阶段06最后追加入选call_id参数。占位符由脚本绑定，禁止拼接业务值。
结果：保存同名JSONL；同一只读事务保证阶段间一致性。
*/
SELECT DISTINCT
    m.account_id,
    m.call_id,
    t.tag_name,
    t.tag_value
FROM call_tag_detail AS t
JOIN call_record_analyze_result AS m ON m.call_id = t.call_id
WHERE m.account_id = %s
    AND m.start_time >= %s
    AND m.start_time < %s
    AND m.analyze_status = 2
    {optional_scope}
    AND t.tag_value IS NOT NULL
    AND TRIM(t.tag_value) <> ''
ORDER BY t.tag_name, t.tag_value, m.call_id
