SELECT ctd.tag_name AS label_name,
       COUNT(DISTINCT ctd.call_id) AS call_count,
       COUNT(DISTINCT SUBSTRING_INDEX(ctd.tag_value, '(', 1)) AS bucket_count,
       AVG(CHAR_LENGTH(SUBSTRING_INDEX(ctd.tag_value, '(', 1))) AS avg_len
FROM cop_aisalesassist.call_record_analyze_result r
STRAIGHT_JOIN cop_aisalesassist.call_tag_detail ctd ON ctd.call_id = r.call_id
WHERE r.account_id = %s
  AND r.call_category NOT IN ('internal', 'invalid')
  AND ctd.tag_value IS NOT NULL AND ctd.tag_value <> ''
  AND r.start_time >= %s AND r.start_time <= %s
GROUP BY ctd.tag_name
ORDER BY call_count DESC;
