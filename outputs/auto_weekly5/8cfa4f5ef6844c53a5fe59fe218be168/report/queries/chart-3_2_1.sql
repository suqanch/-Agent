-- online: 北京时间左闭右开；业务池 duration>10 且排除 internal/invalid。
SELECT COUNT(DISTINCT CASE WHEN r.caller_no = r.order_no THEN r.called_no ELSE r.caller_no END) AS wechat_count
FROM cop_aisalesassist.call_record_analyze_result r
INNER JOIN cop_aisalesassist.call_tag_detail ctd ON r.call_id = ctd.call_id
WHERE r.call_category NOT IN ('internal', 'invalid') AND r.duration > 10
  AND r.account_id = CONVERT(X'3861613961653932396564356330353630313965663863363032613630363533' USING utf8mb4) AND r.start_time >= CONVERT(X'323032362d31312d3032' USING utf8mb4) AND r.start_time < CONVERT(X'323032362d31312d3038' USING utf8mb4)
  AND ctd.tag_name IN ('是否同意添加微信', '是否加微', '添加微信')
  AND ctd.tag_value IN ('同意', '是', '已添加', '同意添加', '愿意', '已加', '微信已添加', '添加成功', '已填加', '好')