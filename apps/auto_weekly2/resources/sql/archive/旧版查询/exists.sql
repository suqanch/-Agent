/*
所属章节：用户洞察、话术质量
调用与用途：search_calls：EXISTS开头，调用方追加字段条件与右括号
参数：按原查询顺序绑定；结构占位符仅由程序填充。
说明：本文件仅排版注释，保持旧查询行为；独立分阶段取数使用stages目录。
*/
AND EXISTS (SELECT 1
FROM {table} {alias}
WHERE {alias}.call_id=m.call_id
