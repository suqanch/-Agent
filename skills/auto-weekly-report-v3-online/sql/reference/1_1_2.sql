-- 兜底查助销租户表
SELECT tenant_name AS account_name 
FROM cop_aisalesassist.csf_tenant 
WHERE account_id = %s 
LIMIT 1;
