-- online: 北京时间左闭右开；业务池 duration>10 且排除 internal/invalid。
SELECT COUNT(DISTINCT customer_no) AS customer_count
FROM (
    SELECT r.called_no AS customer_no FROM cop_aisalesassist.call_record_analyze_result r
    WHERE r.called_no IS NOT NULL
      AND r.account_id = %(account_id)s AND r.start_time >= %(start)s AND r.start_time < %(end)s
    UNION ALL
    SELECT r.caller_no AS customer_no FROM cop_aisalesassist.call_record_analyze_result r
    WHERE r.caller_no IS NOT NULL
      AND r.account_id = %(account_id)s AND r.start_time >= %(start)s AND r.start_time < %(end)s
) t
WHERE t.customer_no IS NOT NULL
  AND t.customer_no NOT IN (
    SELECT r2.order_no FROM cop_aisalesassist.call_record_analyze_result r2
    WHERE r2.order_no IS NOT NULL
      AND r2.account_id = %(account_id)s AND r2.start_time >= %(start)s AND r2.start_time < %(end)s
  );
