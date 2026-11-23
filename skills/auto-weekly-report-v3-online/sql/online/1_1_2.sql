-- online: 北京时间左闭右开；业务池 duration>10 且排除 internal/invalid。
-- 兜底查助销租户表
SELECT tenant_name AS account_name 
FROM cop_aisalesassist.csf_tenant 
WHERE account_id = %(account_id)s 
LIMIT 1;
