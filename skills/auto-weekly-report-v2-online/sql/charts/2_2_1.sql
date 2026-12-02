-- online: 北京时间左闭右开；业务池 duration>10 且排除 internal/invalid。
SELECT
    COUNT(DISTINCT r.call_id) AS analyze_call_count,
    COUNT(DISTINCT CASE WHEN r.duration > 0 THEN r.call_id END) AS answered_count,
    COUNT(DISTINCT CASE WHEN r.duration > 10 THEN r.call_id END) AS over_ten_seconds_count,
    COUNT(DISTINCT CASE WHEN r.order_no = r.caller_no THEN r.call_id END) AS call_out_count,
    COUNT(DISTINCT CASE WHEN r.order_no = r.called_no THEN r.call_id END) AS call_in_count,
    IFNULL(SUM(r.duration), 0) AS total_seconds
FROM cop_aisalesassist.call_record_analyze_result r
WHERE r.account_id = %(account_id)s
  AND r.start_time >= %(start)s
  AND r.start_time < %(end)s;
