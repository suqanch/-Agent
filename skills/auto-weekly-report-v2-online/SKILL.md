---
name: auto-weekly-report-v2-online
description: 在内网智能体平台直接调用统计接口并执行只读SQL，完成确定性预处理后生成六章中文营销周报、Markdown和离线HTML；适用于企业通话周报的新建、恢复和渲染。
---

# 企业通话周报 v2 online

## 1. 确认范围

先打开本Skill目录的[config.py](config.py)，确认企业账号、左闭右开日期范围、每标签抽样上限和每通ASR字符上限。不要直接使用未确认的配置。

- 账号、日期和取数抽样量在`init`时固化到`manifest.json`；修改后使用新的运行目录重新执行。
- ASR字符上限在`prepare`时读取；只修改该上限时可重跑`prepare`，不改变取数范围。

## 2. 一次完成取数与预处理

在内网智能体平台中，以Skill目录为工作目录完成本节。任何接口、SQL、JSON解析、`charts`或`prepare`错误都立即终止，不进入报告分析。SQL取数由确定性脚本完成，禁止让模型逐条调用SQL工具或转抄结果。

首次运行需安装只读MySQL导出依赖：

```bash
python -m pip install -r requirements.txt
```

测试数据库的直连配置位于`config.py`；同名`MYSQL_*`环境变量可在运行时覆盖Skill默认值。online平台直接访问MySQL，`collect`不建立SSH隧道。

```bash
set -euo pipefail
R=/绝对路径/report

python scripts/workflow.py init --run-dir "$R"

curl --fail --location \
  'http://10.41.81.170:5100/enterprise/report/api/callStatistics/overview' \
  --header 'Content-Type: application/json' \
  --data "@$R/request.json" \
  --output "$R/raw/overview/response.json.tmp"
python -m json.tool "$R/raw/overview/response.json.tmp" >/dev/null
mv "$R/raw/overview/response.json.tmp" "$R/raw/overview/response.json"

curl --fail --location \
  'http://10.41.81.170:5100/enterprise/report/api/callStatistics/labelValueStats' \
  --header 'Content-Type: application/json' \
  --data "@$R/request.json" \
  --output "$R/raw/labelValueStats/response.json.tmp"
python -m json.tool "$R/raw/labelValueStats/response.json.tmp" >/dev/null
mv "$R/raw/labelValueStats/response.json.tmp" "$R/raw/labelValueStats/response.json"

python scripts/workflow.py collect --run-dir "$R"
```

取数阶段只执行上述`collect`命令。禁止逐条调用`execute_sql`，禁止在`collect`失败后回退到模型SQL工具；失败时保留回执和已完成结果并立即终止。

批量脚本读取`$R/manifest.json`的`queries`，按顺序执行`$R/queries/<key>.sql`。SQL统一使用连接已选择的数据库和裸表名（例如`SELECT * FROM call_keyword`），不添加库名前缀。案例抽样的同一个`bundle`固定包含`sample/tag/detail/asr`四条独立SELECT，四条都必须执行。

脚本把每个查询的真实结果按“一行一个扁平JSON对象”写入`$R/raw/<key>/part-0001.jsonl`，空结果写空文件，并在`$R/raw/sql_collection.json`记录SQL哈希、行数和成功状态。临时文件仅在查询完整成功后原子替换为正式JSONL；查询失败不得当作空结果。默认只复用“正式文件存在、成功收据存在且SQL哈希一致”的查询；结果文件存在但没有匹配收据时拒绝覆盖。

单条真实数据库冒烟检查可使用：

```bash
python scripts/collect_sql.py --run-dir "$R" --only tag-001-sample
```

全部取数成功后执行：

```bash
python scripts/workflow.py charts --run-dir "$R"
python scripts/workflow.py prepare --run-dir "$R"
```

只有`raw/sql_collection.json.status=complete`且`manifest.json.status=prepared`，并且共享统计、两份SQL分析交接、03/05专题索引及索引指向的文件均存在且非空，才能进入下一阶段。恢复已prepared的运行时直接复用，不重复取数或预处理。

## 3. 按任务计划生成报告

材料prepared后读取[任务计划](references/任务计划.md)。该计划保留16项任务的依赖、封闭输入和输出；可由内网平台串行或按依赖并行执行，不依赖特定Agent框架或任务状态实现。

不要一次读取全部prompt或整个Skill。执行某项任务时，只读取该任务列出的文件：先读`prompts/00-通用规则.md`，再读当前章节prompt及少量数据材料。任务16读取[HTML展示规范](prompts/HTML展示规范.md)，完成第06章后执行`python scripts/workflow.py render --run-dir "$R"`，并检查`$R/report.md`与`$R/report.html`。HTML规范不提供给其他章节任务，也不是探索分析的数据输入。

## 按需读取维护资料

以下资料不属于正常报告分析输入，只在对应流程需要维护或诊断时读取：

- 修改或诊断确定性预处理时，读取[prepare处理流程](references/prepare流程.md)。
- 修改`prepared/统计.json`结构或字段解释时，读取[prepared字段说明](references/prepared字段说明.md)。正常写作中仅任务1和任务8读取。
- 修改SQL图表、交接筛选或图表渲染时，读取[图表数据说明](references/图表数据说明.md)。
- 调整任务依赖、章节顺序、prompt暴露或落盘位置时，读取[任务计划](references/任务计划.md)和[写作顺序](references/写作顺序.md)。

`output-example/`只供渲染维护时参考视觉层次，不复用其中的企业、数字、结论或外链脚本。
