/*
所属章节：用户洞察、话术质量
调用与用途：get_call：分页读取ASR，保留task_id与说话人
参数：按原查询顺序绑定；结构占位符仅由程序填充。
说明：本文件仅排版注释，保持旧查询行为；独立分阶段取数使用stages目录。
*/
SELECT a.id,
    a.task_id,
    a.spk,
    a.`begin`,
    a.`end`,
    a.text
FROM asr_result a
JOIN call_record_analyze_result m ON m.call_id=a.call_id
WHERE {scope}
    AND m.call_id=%s
ORDER BY a.`begin`,
    a.id
LIMIT %s
OFFSET %s
