SELECT COUNT(*) AS denominator,
       SUM(EXISTS (
           SELECT 1 FROM call_tag_detail t WHERE t.call_id=m.call_id
       )) AS covered
FROM call_record_analyze_result m
WHERE {scope} {success_filter}
