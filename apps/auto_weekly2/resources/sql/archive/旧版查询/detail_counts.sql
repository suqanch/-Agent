/*
所属章节：用户洞察、话术质量
调用与用途：statistics_rows：明细原值计数
参数：按原查询顺序绑定；结构占位符仅由程序填充。
说明：本文件仅排版注释，保持旧查询行为；独立分阶段取数使用stages目录。
*/
SELECT d.type,
    d.label_name,
    d.text_result,
    COUNT(*) AS count
FROM call_record_analyze_result_detail d
JOIN call_record_analyze_result m ON m.call_id=d.call_id
WHERE {scope}
GROUP BY d.type,
    d.label_name,
    d.text_result
ORDER BY count DESC,
    d.type,
    d.label_name,
    d.text_result
