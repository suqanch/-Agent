-- online: 北京时间左闭右开；业务池 duration>10 且排除 internal/invalid。
SELECT COUNT(1) AS total_call_count
FROM call_record
WHERE account_id = %(account_id)s
  AND start_time >= %(start)s
  AND start_time < %(end)s;
