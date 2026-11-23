SELECT id, folder_name, scope_type, industry_id, status, is_deleted, update_time
FROM knowledge_folder
WHERE tenant_id=%s AND (%s IS NULL OR id>%s)
ORDER BY id LIMIT %s
