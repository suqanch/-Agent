-- online: 北京时间左闭右开；业务池 duration>10 且排除 internal/invalid。
SELECT c.call_id,
       c.call_type,
       c.duration,
       c.intent_score,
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
FROM (
    SELECT r.call_id,
           r.duration,
           CASE WHEN r.order_no = r.called_no THEN '呼入' ELSE '呼出' END AS call_type,
           MAX(d.text_result) AS intent_score
    FROM cop_aisalesassist.call_record_analyze_result r
    INNER JOIN cop_aisalesassist.call_record_analyze_result_detail d
            ON r.call_id = d.call_id
           AND d.type = 2
           AND (d.label_name = '客户意向' OR d.label_name = '营销意向')
    WHERE r.call_category NOT IN ('internal', 'invalid') AND r.duration > 10
      AND r.account_id = %(account_id)s
      AND r.start_time >= %(start)s
      AND r.start_time < %(end)s
      AND r.duration >= 20
      AND CAST(d.text_result AS UNSIGNED) >= 8 -- 分层条件: 高意向>=8 / 中意向4-7 / 低意向<=3
    GROUP BY r.call_id, r.duration, r.order_no, r.called_no
    ORDER BY
        CASE
            WHEN r.duration BETWEEN 60 AND 480 THEN 0
            WHEN r.duration > 480 AND r.duration <= 900 THEN 1
            ELSE 2
        END ASC,
        CAST(MAX(d.text_result) AS UNSIGNED) DESC,
        r.duration DESC,
        r.call_id ASC
    LIMIT %(sample_limit)s
) c
INNER JOIN cop_aisalesassist.asr_result a ON a.call_id = c.call_id
GROUP BY c.call_id, c.call_type, c.duration, c.intent_score;
