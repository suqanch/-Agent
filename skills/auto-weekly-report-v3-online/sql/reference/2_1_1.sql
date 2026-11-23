SELECT COUNT(1) AS total_call_count
FROM cop_aisalesassist.call_record
WHERE account_id = %s
  AND start_time >= %s
  AND start_time <= %s;
