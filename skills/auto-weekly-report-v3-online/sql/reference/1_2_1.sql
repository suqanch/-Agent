-- 1. 查询企业 tenant_id
SELECT tenant_id 
FROM cop_aisalesassist.csf_tenant 
WHERE account_id = %s 
LIMIT 1;
