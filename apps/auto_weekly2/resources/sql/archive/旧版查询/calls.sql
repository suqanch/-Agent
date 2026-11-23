/*
所属章节：总览、漏斗
调用与用途：statistics_rows：通话基础数据
参数：按原查询顺序绑定；结构占位符仅由程序填充。
说明：本文件仅排版注释，保持旧查询行为；独立分阶段取数使用stages目录。
*/
SELECT m.call_id,
    m.call_type,
    m.duration,
    m.start_time,
    m.end_time,
    m.time_period
FROM call_record_analyze_result m
WHERE {scope}
