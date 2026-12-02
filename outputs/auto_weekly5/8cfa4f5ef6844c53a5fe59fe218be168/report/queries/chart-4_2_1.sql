-- online: 北京时间左闭右开；业务池 duration>10 且排除 internal/invalid。
SELECT ctd.tag_name AS tag_name,
       CASE 
           WHEN ctd.tag_name IN ('用户购买意向', '客户意向', '营销意向') THEN ctd.tag_value 
           ELSE SUBSTRING_INDEX(ctd.tag_value, '(', 1) 
       END AS tag_value,
       COUNT(DISTINCT base.call_id) AS call_count,
       COUNT(DISTINCT CASE WHEN base.intent_score >= 4 THEN base.call_id END) AS positive_call_count,
       COUNT(DISTINCT CASE WHEN base.intent_score >= 8 THEN base.call_id END) AS high_intent_call_count,
       COUNT(DISTINCT CASE WHEN base.intent_score BETWEEN 4 AND 7 THEN base.call_id END) AS medium_intent_call_count
FROM (
    SELECT r.call_id,
           MAX(CAST(d.text_result AS UNSIGNED)) AS intent_score
    FROM cop_aisalesassist.call_record_analyze_result r
    LEFT JOIN cop_aisalesassist.call_record_analyze_result_detail d
           ON d.call_id = r.call_id AND d.type = 2 AND d.label_name IN ('客户意向', '营销意向')
    WHERE r.account_id = CONVERT(X'3861613961653932396564356330353630313965663863363032613630363533' USING utf8mb4)
      AND r.start_time >= CONVERT(X'323032362d31312d3032' USING utf8mb4)
      AND r.start_time < CONVERT(X'323032362d31312d3038' USING utf8mb4)
      AND r.call_category NOT IN ('internal', 'invalid') AND r.duration > 10
    GROUP BY r.call_id
) base
STRAIGHT_JOIN cop_aisalesassist.call_tag_detail ctd ON ctd.call_id = base.call_id
WHERE ctd.tag_value IS NOT NULL
  AND ctd.tag_value <> ''
  AND ctd.tag_name IN (CONVERT(X'e4bb8ee4ba8be8818ce4b89a' USING utf8mb4), CONVERT(X'e59198e5b7a5e68385e7bbaa' USING utf8mb4), CONVERT(X'e59198e5b7a5e698afe590a6e58aa0e5beaee4bfa1' USING utf8mb4), CONVERT(X'e59198e5b7a5e8a7a3e586b3e5aea2e688b7e997aee9a298e79a84e68081e5baa6' USING utf8mb4), CONVERT(X'e59198e5b7a5e8bf9de8a784e794a8e8afad' USING utf8mb4), CONVERT(X'e59198e5b7a5e9809ae8af9de8af84e58886e58f8ae58886e69e90e4be9de68dae' USING utf8mb4), CONVERT(X'e5a99ae5a7bb' USING utf8mb4), CONVERT(X'e5ada6e58e86' USING utf8mb4), CONVERT(X'e5aea2e688b7e588b0e5ba97e9a284e7baa6e697b6e997b4' USING utf8mb4), CONVERT(X'e5aea2e688b7e68385e7bbaa' USING utf8mb4), CONVERT(X'e5aea2e688b7e68980e5b19ee8a18ce4b89a' USING utf8mb4), CONVERT(X'e5aea2e688b7e698afe590a6e5908ce6848fe98280e7baa6e588b0e5ba97e79c8be8bda6' USING utf8mb4), CONVERT(X'e5b185e4bd8fe59cb0' USING utf8mb4), CONVERT(X'e5b7a5e4bd9ce59cb0' USING utf8mb4), CONVERT(X'e680a7e588ab' USING utf8mb4), CONVERT(X'e698afe590a6e5908ce6848fe6b7bbe58aa0e5beaee4bfa1' USING utf8mb4), CONVERT(X'e698afe590a6e69c89e5ad90e5a5b3' USING utf8mb4), CONVERT(X'e698afe590a6e69cace4baba' USING utf8mb4), CONVERT(X'e6b29fe9809ae58da0e6af94' USING utf8mb4), CONVERT(X'e794a8e688b7e5b9b4e9be84' USING utf8mb4), CONVERT(X'e794a8e688b7e688bfe4baa7e78ab6e586b5' USING utf8mb4), CONVERT(X'e794a8e688b7e6b581e5a4b1e9a38ee999a9' USING utf8mb4), CONVERT(X'e794a8e688b7e8b4ade4b9b0e6848fe59091' USING utf8mb4), CONVERT(X'e794a8e688b7e8b4ade4b9b0e9a284e7ae97' USING utf8mb4), CONVERT(X'e794a8e688b7e8bda6e4baa7e78ab6e586b5' USING utf8mb4), CONVERT(X'e794a8e8bda6e59cbae699af' USING utf8mb4), CONVERT(X'e794a8e8bda6e5afb9e8b1a1' USING utf8mb4), CONVERT(X'e8af95e9a9bee6848fe684bf' USING utf8mb4), CONVERT(X'e8b4ade7bdaee7b1bbe59e8b' USING utf8mb4)) -- 替换为实际标签名
GROUP BY ctd.tag_name, tag_value
ORDER BY ctd.tag_name ASC, call_count DESC