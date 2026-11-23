SELECT id, qa_script_id, similar_question, status, is_deleted, update_time
FROM qa_similar_question
WHERE tenant_id=%s AND (%s IS NULL OR id>%s)
ORDER BY id LIMIT %s
