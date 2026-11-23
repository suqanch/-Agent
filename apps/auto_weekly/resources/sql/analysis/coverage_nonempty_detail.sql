SELECT COUNT(*) AS denominator,
       SUM(EXISTS (
           SELECT 1 FROM call_record_analyze_result_detail d
           WHERE d.call_id=m.call_id AND TRIM(d.text_result)<>''
       )) AS covered
FROM call_record_analyze_result m
WHERE {scope} {success_filter}
