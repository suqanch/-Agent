-- scope is selected by the program; dates are bound parameters.
SELECT m.tenant_id, COUNT(DISTINCT m.call_id) AS calls,
       MIN(m.start_time) AS first_call, MAX(m.start_time) AS last_call,
       COUNT(DISTINCT m.account_id) AS accounts,
       COUNT(DISTINCT m.app_id) AS applications
FROM call_record_analyze_result m
WHERE {scope}
GROUP BY m.tenant_id
ORDER BY calls DESC, m.tenant_id
