SELECT id, file_name, folder_id, file_id, status, is_deleted, validity_type, validity_start_time, validity_end_time, parse_status, download_permission, update_time
FROM knowledge_document
WHERE tenant_id=%s AND (%s IS NULL OR id>%s)
ORDER BY id LIMIT %s
