# 企业周报 Skill v2 online

面向可直接访问公司内网接口和数据库的智能体平台。Python 3.9+；确定性预处理仅使用标准库，批量MySQL导出额外依赖`PyMySQL>=1.1,<2`。运行环境需提供HTTP、只读MySQL连接、文件读写及Python执行能力，不需要SSH。

执行前确认本目录`config.py`中的企业账号、开始日期（含）、结束日期（不含）、每标签抽样上限和每通ASR字符上限。账号、日期和取数抽样量在init时固化；更换范围需使用新的运行目录重新init。ASR字符上限由prepare读取，修改后可直接重跑prepare。

完整准备顺序见`SKILL.md`：init生成请求、SQL和manifest；平台直接调用overview与labelValueStats两个内网统计接口；然后由`scripts/collect_sql.py`在只读事务中按manifest顺序执行全部SQL，结果直接流式写入JSONL，不经过模型上下文。全部成功后运行charts和prepare。接口、SQL或解析失败时终止准备阶段，不进入报告分析。已prepared的运行可直接复用原材料。

## 批量SQL取数

首次安装依赖：

```bash
python -m pip install -r requirements.txt
```

测试数据库直连参数位于`config.py`。同名`MYSQL_HOST`、`MYSQL_PORT`、`MYSQL_DATABASE`、`MYSQL_USER`、`MYSQL_PASSWORD`和`MYSQL_SSL`环境变量优先于Skill默认值。可选超时变量为`ONLINE_SQL_CONNECT_TIMEOUT`、`ONLINE_SQL_READ_TIMEOUT`、`ONLINE_SQL_WRITE_TIMEOUT`，字符集变量为`ONLINE_SQL_CHARSET`。online collect直接连接MySQL，不使用SSH字段，也不建立隧道。

```bash
python scripts/workflow.py init --run-dir "$R"
# 完成两个统计接口取数后：
python scripts/workflow.py collect --run-dir "$R"
python scripts/workflow.py charts --run-dir "$R"
python scripts/workflow.py prepare --run-dir "$R"
```

正常取数只运行一次`workflow.py collect`，不让模型逐条调用`execute_sql`。`collect`失败时立即终止，不回退到模型SQL工具。

`collect`对每条SQL使用临时文件和原子替换，输出`raw/<key>/part-0001.jsonl`，并将断点信息保存在`raw/sql_collection.json`。只有结果文件、成功收据和SQL哈希全部匹配时才会复用；不匹配时拒绝覆盖。查询失败会立即停止，不会把失败当成空结果。

需要在真实数据库先检查一条时：

```bash
python scripts/collect_sql.py --run-dir "$R" --only tag-001-sample
```

分析和写作按[任务计划](references/任务计划.md)的16项任务执行。计划只定义依赖、输入和输出，不绑定特定Agent框架；每项任务只读取其封闭输入，不预载全部prompt。任务16读取[HTML展示规范](prompts/HTML展示规范.md)，生成第06章后执行最终render。

`charts`生成`chart_data/datasets.json`、`chart_specs.json`、`charts.html`和诊断文件。完整图表数据与原始聚合行不进入模型上下文；`prepare`只生成`prepared/SQL聚合分析/02.json`和`03.json`两份有界交接。任务1读取02交接，任务7读取03交接；04、01、06不重新读取SQL。图表SQL、章节交接与口径边界见[图表数据说明](references/图表数据说明.md)。

prepared保留运行范围、共享统计、02等级/区间统计及03/05各五个专题和索引。04只使用共享统计。共享案例仅在预处理内存中使用；来源映射与引用目录放在evidence，仅供定点回查。[prepared字段说明](references/prepared字段说明.md)定义`prepared/统计.json`的字段来源、单位和使用限制。

同章五专题按call_id去重，一通只分配一次；03和05每个专题最多10通，不足不额外取数。ASR按`config.py`上限保留开头完整片段并标记截断；不得把截断当作客户没有回应，也不得为补尾部整份读取raw。

最终报告由`scripts/render_report.py`和`assets/report.css`装配为离线HTML。页面包含指标卡、接口分布、SQL图表、三阶段漏斗、独立客户意向和完整正文；CSS、Chart.js和数据均内联，不加载CDN。output-example只用于视觉参考，不复用示例数据或结论。

prepare的材料合并和输出见[prepare流程](references/prepare流程.md)。prepare不调用模型、不生成正文；重建prepared后报告标记stale，需重新生成受影响专题和章节再render。render允许生成明确标注缺章的partial报告，但不得把partial结果宣称为完整交付。
