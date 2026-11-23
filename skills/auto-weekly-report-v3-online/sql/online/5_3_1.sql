-- online: 北京时间左闭右开；业务池 duration>10 且排除 internal/invalid。
SELECT 
    a.call_id,
    GROUP_CONCAT(
        CONCAT(
            CASE 
                WHEN c.call_type = '呼入' AND a.spk = 1 THEN '【市民】' 
                WHEN c.call_type = '呼入' AND a.spk = 2 THEN '【坐席】' 
                WHEN a.spk = 1 THEN '【坐席】' 
                WHEN a.spk = 2 THEN '【市民】' 
                ELSE '【未知】' 
            END, 
            ': ', a.text
        ) 
        ORDER BY a.`begin` ASC 
        SEPARATOR '\n'
    ) AS conversation_text
FROM cop_aisalesassist.asr_result a
LEFT JOIN (
    SELECT call_id,
           CASE WHEN order_no = called_no THEN '呼入' ELSE '呼出' END AS call_type
    FROM cop_aisalesassist.call_record_analyze_result
    WHERE call_id = %(call_id)s
    LIMIT 1
) c ON a.call_id = c.call_id
WHERE a.call_id = %(call_id)s
GROUP BY a.call_id;
