-- online: 北京时间左闭右开；业务池 duration>10 且排除 internal/invalid。
SELECT COUNT(1) AS total_call_count
FROM cop_aisalesassist.call_record
WHERE account_id = CONVERT(X'3861613961653932396564356330353630313965663863363032613630363533' USING utf8mb4)
  AND start_time >= CONVERT(X'323032362d31312d3032' USING utf8mb4)
  AND start_time < CONVERT(X'323032362d31312d3038' USING utf8mb4)