/*
所属章节：客户画像、用户洞察
调用与用途：statistics_rows：旧统计含空值；新统计见stages/02_tags.sql
参数：按原查询顺序绑定；结构占位符仅由程序填充。
说明：本文件仅排版注释，保持旧查询行为；独立分阶段取数使用stages目录。
*/
SELECT t.tag_name,
    t.tag_value,
    COUNT(*) AS count
FROM call_tag_detail t
JOIN call_record_analyze_result m ON m.call_id=t.call_id
WHERE {scope}
GROUP BY t.tag_name,
    t.tag_value
ORDER BY count DESC,
    t.tag_name,
    t.tag_value
