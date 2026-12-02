-- online: 北京时间左闭右开；业务池 duration>10 且排除 internal/invalid。
SELECT ctd.tag_name AS tag_name, COUNT(DISTINCT ctd.call_id) AS call_count
FROM cop_aisalesassist.call_record_analyze_result r
STRAIGHT_JOIN cop_aisalesassist.call_tag_detail ctd ON ctd.call_id = r.call_id
WHERE r.call_category NOT IN ('internal', 'invalid') AND r.duration > 10
  AND r.account_id = %(account_id)s
  AND r.start_time >= %(start)s
  AND r.start_time < %(end)s
  AND ctd.tag_value IS NOT NULL
  AND ctd.tag_value <> ''
  AND ctd.tag_name IN (%(tag_names)s)
GROUP BY ctd.tag_name;
