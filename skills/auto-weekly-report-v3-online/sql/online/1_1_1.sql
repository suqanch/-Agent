-- online: 北京时间左闭右开；业务池 duration>10 且排除 internal/invalid。
-- 优先查分析配置库
SELECT account_id, account_name, industry 
FROM cop_ai_analyze.subscribed_customer 
WHERE account_id = %(account_id)s 
LIMIT 1;
