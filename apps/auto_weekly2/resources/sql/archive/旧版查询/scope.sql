/*
所属章节：全部章节
调用与用途：Database初始化：租户、日期、分析状态条件片段
参数：按原查询顺序绑定；结构占位符仅由程序填充。
说明：本文件仅排版注释，保持旧查询行为；独立分阶段取数使用stages目录。
*/
m.tenant_id=%s
    AND m.start_time>=%s
    AND m.start_time<%s
    AND m.analyze_status=2
