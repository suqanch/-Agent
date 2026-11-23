---
name: auto-weekly-report-v2-online
description: 使用SQL聚合统计和限量ASR案例，先完成全部取数，再生成六章中文营销周报、Markdown和离线HTML。
---

# 企业通话周报 online

先读[取数格式](references/取数格式.md)和[查询语义](SQL_REFERENCE.md)。脚本仅使用Python标准库，不访问网络，无需.env或数据库密码。

1. 运行任何命令前修改本Skill的config.py，确认账号、开始日期（含）、结束日期（不含）及每标签抽样量。init后参数以运行目录manifest为准；改范围必须新建运行目录。
2. 执行`python scripts/workflow.py init`，记下运行目录R。用宿主数据库工具执行R/queries中的SQL，每个查询结果完整保存到R/raw/<查询名>/part-0001.jsonl；空结果也保存空文件。
3. 第一轮取数完成后执行`python scripts/workflow.py expand-queries --run-dir R`，执行新增加的标签统计和坐席查询。全部清单查询（含限量案例）都取完才进入下一步；取数期间不分析、不写章节。
4. 读[prepare流程](references/prepare流程.md)，执行`python scripts/workflow.py prepare --run-dir R`。缺文件或无法解析时修正后重试，禁止补造结果。
5. 先读[分析流程](references/分析流程.md)，逐维度统计检查、原文核验并保存analysis_notes，再按[写作顺序](references/写作顺序.md)及prompts各章说明逐专题保存分析和正文：02→03专题与汇总→04→05专题与汇总→01→06。先读HTML展示规范、[图表变量与交接](references/图表数据与变量.md)及output-example视觉参考；不复用示例数字结论。每个专题保存chart_candidates；每章汇总用chart-config生成charts/NN.json，在Markdown相关位置插入命令给出的图表标记。06生成空图配置。
6. 执行`python scripts/workflow.py render --run-dir R`，检查桌面和窄屏，返回report.md、report.html及具体缺口。检查manifest中的report_status与chart_status、chart_diagnostics.json；缺章或图表缺口须分别交代。

## 数值处理与取数重试

`runtime/resources/data_policy.json` 集中保存逐查询数值字段映射及取数重试设置，独立于范围配置 `config.py`。prepare 按映射转换统计数字字符串，正文与图表共用转换结果；计数为非负整数，时长和均值允许非负小数。缺失不补零，非法值报出查询、行号和字段；原始 JSONL、标签、编号及 ASR 不改写。

宿主应加载本 Skill 的 `scripts/data_policy.py`，调用异步 `export(query, execute, emit)`：`execute("export", query=query)` 为宿主现有 SQL 导出方法，`emit(event)` 为宿主脱敏日志回调。脚本不连接数据库、不读取凭据。app5 新会话已接入两轮 SQL 导出；其他宿主仅阅读本文不会自动获得重试功能，须实现同样的回调接入。

默认每个查询首次执行外最多重试 3 次，固定等待 5 秒；修改 JSON 中 `retry.max_retries`、`retry.delay_seconds` 可调整，次数 0 表示禁用重试。只重试明确的断连、网络不可达及超时；鉴权、权限、SQL、配置、文件、数值格式及无法区分原因的 SSH 启动错误立即停止。每次重试重新调用宿主导出，宿主须重新连接并从头写临时文件，成功后原子替换，完整结果可复用。取消立即传播，prepare 本身不自动重试。日志记录次数、等待、错误及成功/复用状态，宿主须过滤凭据。

写作采用分组概要：03/05每个专题保存一份约800—1200中文字符的结论JSON，不逐通展开；章节汇总只用精简概要和必要统计。01/06优先使用本次会话记忆，不强制重读前章，缺少数字或引用时仅定点核对。具体字段及迭代上限收尾见00-通用规则和对应章节提示词。

## Online 数据契约

只使用本次SQL结果。全量大盘不筛分类或时长；业务池为duration>10且call_category NOT IN ('internal','invalid')，NULL分类不纳入。恰好10秒不计有效。漏斗总通话→应答→业务池，不用时长推断成交或深入交流。
统计查询语义见根目录SQL_REFERENCE.md。客户意向为独立客户口径，手册SQL缺评分可能归LOW；4/8统计分界和案例5分界不能混用。标签统计按4.2保留SQL括号归并，计数按独立通话，覆盖不得用值计数相加替代；未知标签待归类。平均时长=total_seconds/analyze_call_count，展示分母。缺失不补零，零分母不计算比例。
prepared/统计.json的aggregate_results包含加微、交叉、触达频次、热词等聚合结果，结合SQL_REFERENCE逐query理解；加微仅是标签记录，不证明成功添加，差额不用于推断D级客户原因。
全部计划查询完成后才能prepare；全部取数和prepare完成后才分析。案例限量，保留完整ASR及引用，不外推总体。配置、SQL结果文件齐全不证明同一数据库快照，保留取数时间差异。

## 离线图表

prepare生成图表数据集和章节目录，不新增SQL或全量语义预处理。chart-data按数据集/标签定点读取，chart-config复制程序字段绑定；模型选择图与位置，不抄写数字。HTML内联Chart.js4.4.1及其许可证，打开报告无需网络；Python仍只依赖标准库。逐图分类轴、数值、分子分母及口径见references/图表数据与变量.md。
