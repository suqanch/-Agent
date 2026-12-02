-- online: 北京时间左闭右开；业务池 duration>10 且排除 internal/invalid。
SELECT intentLevel, COUNT(DISTINCT customer_no) AS cnt
FROM (
    SELECT t.customer_no,
        CASE
            WHEN CAST(d.text_result AS UNSIGNED) >= 8 THEN 'HIGH'
            WHEN CAST(d.text_result AS UNSIGNED) >= 4 AND CAST(d.text_result AS UNSIGNED) <= 7 THEN 'MEDIUM'
            ELSE 'LOW'
        END AS intentLevel
    FROM (
        SELECT customer_no, MAX(call_id) AS call_id
        FROM (
            SELECT
                CASE WHEN r.caller_no = r.order_no THEN r.called_no ELSE r.caller_no END AS customer_no,
                r.call_id,
                r.start_time
            FROM cop_aisalesassist.call_record_analyze_result r
            INNER JOIN (
                SELECT
                    CASE WHEN l.caller_no = l.order_no THEN l.called_no ELSE l.caller_no END AS customer_no,
                    MAX(l.start_time) AS max_start_time
                FROM cop_aisalesassist.call_record_analyze_result l
                WHERE l.call_category NOT IN ('internal', 'invalid') AND l.duration > 10
                  AND l.account_id = CONVERT(X'3861613961653932396564356330353630313965663863363032613630363533' USING utf8mb4) AND l.start_time >= CONVERT(X'323032362d31312d3032' USING utf8mb4) AND l.start_time < CONVERT(X'323032362d31312d3038' USING utf8mb4)
                GROUP BY CASE WHEN l.caller_no = l.order_no THEN l.called_no ELSE l.caller_no END
            ) latest ON (CASE WHEN r.caller_no = r.order_no THEN r.called_no ELSE r.caller_no END) = latest.customer_no
                AND r.start_time = latest.max_start_time
            WHERE r.call_category NOT IN ('internal', 'invalid') AND r.duration > 10
              AND r.account_id = CONVERT(X'3861613961653932396564356330353630313965663863363032613630363533' USING utf8mb4) AND r.start_time >= CONVERT(X'323032362d31312d3032' USING utf8mb4) AND r.start_time < CONVERT(X'323032362d31312d3038' USING utf8mb4)
        ) inner_t
        GROUP BY customer_no
    ) t
    LEFT JOIN cop_aisalesassist.call_record_analyze_result_detail d
        ON t.call_id = d.call_id AND d.type = 2 AND (d.label_name = '客户意向' OR d.label_name = '营销意向')
) t2
GROUP BY intentLevel