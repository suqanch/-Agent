-- online: 北京时间左闭右开；业务池 duration>10 且排除 internal/invalid。
SELECT
    base.call_id,
    base.duration,
    base.intent_score,
    GROUP_CONCAT(CASE WHEN ctd.tag_name IN ('营销通话小结', '通话小结', '会话总结') THEN ctd.tag_value END SEPARATOR ';') AS summary_txt,
    GROUP_CONCAT(CASE WHEN ctd.tag_name IN ('用户异议分析', '客户异议问题总结') THEN ctd.tag_value END SEPARATOR ';') AS obj_txt,
    GROUP_CONCAT(CASE WHEN ctd.tag_name = '用户核心诉求' THEN ctd.tag_value END SEPARATOR ';') AS core_need_txt,
    GROUP_CONCAT(CASE WHEN ctd.tag_name IN ('用户核心诉求', '客户问题清单') THEN ctd.tag_value END SEPARATOR ';') AS need_txt,
    GROUP_CONCAT(CASE WHEN ctd.tag_name IN ('员工优质话术', '员工优势话术') THEN ctd.tag_value END SEPARATOR ';') AS good_txt,
    GROUP_CONCAT(CASE WHEN ctd.tag_name IN ('员工负向话术', '员工需改进话术') THEN ctd.tag_value END SEPARATOR ';') AS bad_txt
FROM (
    SELECT
        r.call_id,
        IFNULL(r.duration, 0) AS duration,
        MAX(CASE WHEN d.type = 2 AND d.label_name IN ('客户意向', '营销意向')
                 THEN CAST(d.text_result AS UNSIGNED) ELSE NULL END) AS intent_score
    FROM cop_aisalesassist.call_record_analyze_result r
    LEFT JOIN cop_aisalesassist.call_record_analyze_result_detail d
           ON d.call_id = r.call_id
          AND d.type = 2
          AND d.label_name IN ('客户意向', '营销意向')
    WHERE r.call_category NOT IN ('internal', 'invalid') AND r.duration > 10
      AND r.account_id = %(account_id)s
      AND r.start_time >= %(start)s
      AND r.start_time < %(end)s
    GROUP BY r.call_id, r.duration
) base
LEFT JOIN cop_aisalesassist.call_tag_detail ctd
       ON ctd.call_id = base.call_id
      AND ctd.tag_name IN (
          '营销通话小结', '通话小结', '会话总结',
          '用户异议分析', '客户异议问题总结',
          '用户核心诉求', '客户问题清单',
          '员工优质话术', '员工优势话术',
          '员工负向话术', '员工需改进话术'
      )
WHERE base.call_id IN (%(call_ids)s)
GROUP BY base.call_id, base.duration, base.intent_score;
