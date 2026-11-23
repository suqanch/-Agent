/*
所属章节：用户洞察、话术质量
调用与用途：search_calls：ASR关键词LIKE条件片段
参数：按原查询顺序绑定；结构占位符仅由程序填充。
说明：本文件仅排版注释，保持旧查询行为；独立分阶段取数使用stages目录。
*/
AND EXISTS (SELECT 1
FROM asr_result a
WHERE a.call_id=m.call_id
    AND a.text LIKE %s ESCAPE '=')
