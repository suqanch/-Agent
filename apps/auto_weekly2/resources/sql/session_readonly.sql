/*
所属章节：全部章节
调用与用途：connect：只读一致性快照事务
参数：按原查询顺序绑定；结构占位符仅由程序填充。
说明：本文件仅排版注释，保持旧查询行为；独立分阶段取数使用stages目录。
*/
START TRANSACTION WITH CONSISTENT SNAPSHOT,
     READ ONLY
