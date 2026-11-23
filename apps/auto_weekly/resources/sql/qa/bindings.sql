SELECT id, assistant_id, target_id, biz_type, bind_status, status, is_deleted, update_time
FROM qa_assistant_binding
WHERE tenant_id=%s AND (%s IS NULL OR id>%s)
ORDER BY id LIMIT %s
