SELECT id, qa_script_id, rule_description, status, is_deleted, update_time
FROM qa_rule_rel
WHERE tenant_id=%s AND (%s IS NULL OR id>%s)
ORDER BY id LIMIT %s
