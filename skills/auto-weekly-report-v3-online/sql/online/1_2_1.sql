-- online: 北京时间左闭右开；业务池 duration>10 且排除 internal/invalid。
-- 1. 查询企业 tenant_id
SELECT tenant_id 
FROM cop_aisalesassist.csf_tenant 
WHERE account_id = %(account_id)s 
LIMIT 1;
