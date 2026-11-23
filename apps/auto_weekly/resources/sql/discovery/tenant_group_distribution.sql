SELECT m.tenant_id, {field} AS value, COUNT(DISTINCT m.call_id) AS calls
FROM call_record_analyze_result m
WHERE {scope}
GROUP BY m.tenant_id, {field}
ORDER BY calls DESC, m.tenant_id, {field}
