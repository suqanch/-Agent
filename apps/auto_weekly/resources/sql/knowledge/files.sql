SELECT id, file_name, file_size, file_type, status, is_deleted, update_time
FROM knowledge_document_file
WHERE tenant_id=%s AND (%s IS NULL OR id>%s)
ORDER BY id LIMIT %s
