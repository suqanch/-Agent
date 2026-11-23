-- 优先查分析配置库
SELECT account_id, account_name, industry 
FROM cop_ai_analyze.subscribed_customer 
WHERE account_id = %s 
LIMIT 1;
