SELECT id, category_name, parent_id, source_type, folder_id, document_id, scope_type, industry_id, status, is_deleted, update_time
FROM qa_category
WHERE tenant_id=%s AND (%s IS NULL OR id>%s)
ORDER BY id LIMIT %s
