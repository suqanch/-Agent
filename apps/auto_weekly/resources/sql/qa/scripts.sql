SELECT id, standard_question, recommended_script, category_id, source_type, document_id, status, is_deleted, validity_type, validity_start_time, validity_end_time, cumulative_hits, update_time
FROM qa_script
WHERE tenant_id=%s AND (%s IS NULL OR id>%s)
ORDER BY id LIMIT %s
