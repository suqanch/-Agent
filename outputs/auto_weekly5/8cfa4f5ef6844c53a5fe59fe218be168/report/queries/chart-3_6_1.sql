-- online: 北京时间左闭右开；业务池 duration>10 且排除 internal/invalid。
SELECT
    CASE
        WHEN t.call_cnt = 1 THEN 1
        WHEN t.call_cnt BETWEEN 2 AND 3 THEN 2
        ELSE 3
    END AS sort_no,
    CASE
        WHEN t.call_cnt = 1 THEN '单次触达客户（周期内1通·首次建联/首拨为主）'
        WHEN t.call_cnt BETWEEN 2 AND 3 THEN '多次回访客户（周期内2-3通·持续跟进回访）'
        ELSE '高频深度回访客户（周期内4通及以上·深度促单）'
    END AS range_name,
    COUNT(1) AS customer_count,
    IFNULL(SUM(t.call_cnt), 0) AS call_count,
    COUNT(CASE WHEN t.max_score >= 4 THEN 1 END) AS positive_cust_count,
    COUNT(CASE WHEN t.max_score >= 8 THEN 1 END) AS high_intent_cust_count,
    COUNT(CASE WHEN t.max_score >= 4 AND t.max_score <= 7 THEN 1 END) AS medium_intent_cust_count
FROM (
    SELECT
        CASE WHEN r.caller_no = r.order_no THEN r.called_no ELSE r.caller_no END AS customer_no,
        COUNT(DISTINCT r.call_id) AS call_cnt,
        MAX(CASE WHEN d.type = 2 AND (d.label_name = '客户意向' OR d.label_name = '营销意向')
                 THEN CAST(d.text_result AS UNSIGNED) ELSE 0 END) AS max_score
    FROM cop_aisalesassist.call_record_analyze_result r
    LEFT JOIN cop_aisalesassist.call_record_analyze_result_detail d ON r.call_id = d.call_id
    WHERE r.call_category NOT IN ('internal', 'invalid') AND r.duration > 10
      AND r.account_id = CONVERT(X'3861613961653932396564356330353630313965663863363032613630363533' USING utf8mb4) AND r.start_time >= CONVERT(X'323032362d31312d3032' USING utf8mb4) AND r.start_time < CONVERT(X'323032362d31312d3038' USING utf8mb4)
    GROUP BY CASE WHEN r.caller_no = r.order_no THEN r.called_no ELSE r.caller_no END
) t
WHERE t.customer_no IS NOT NULL
GROUP BY sort_no, range_name
ORDER BY sort_no