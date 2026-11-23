-- online: 北京时间左闭右开；业务池 duration>10 且排除 internal/invalid。
-- 2. 统计状态正常 (status=1) 的坐席人数
SELECT COUNT(1) AS emp_count 
FROM cop_aisalesassist.csf_user 
WHERE tenant_id = %(tenant_id)s AND status = 1;
