# v2 图表重构 TODO

本清单是 Skill 源码维护任务，不属于 `任务计划.md` 中的 16 个报告生成任务，
Leader 不应把这里的条目转换为 AgentScope Task。

## 阶段一：先整理现有代码

- [x] 抽离原子 JSON、JSONL 与 SQL 参数绑定工具，保留原有原子写入行为。
- [x] 抽离 overview 接口统计映射，保持 `prepared/统计.json` 字段兼容。
- [x] 抽离案例查询读取、去重和来源映射，明确只消费 `tag`、`speech` 查询。
- [x] 运行现有 `skill_v2_test`，确认 `init → prepare → render` 行为未改变。

## 阶段二：独立图表数据支线

- [x] 在 manifest 中登记 `kind=chart` 的只读聚合 SQL；宿主继续按 query key 导出。
- [x] 图表 SQL 原始结果仍保存在 `raw/<query>/`，但不得进入 `prepared/` 或模型分析材料。
- [x] 将规范化图表数据写入运行目录 `chart_data/`，保存查询编号、原始行号、分子和分母。
- [x] 支持时长、时段、触达频次、标签原值、标签覆盖、热词、客户意向、加微标签、呼入呼出和三阶段通话漏斗。
- [x] 图面每页最多 12 类；分组图超过 6 类或分类名超过 12 字时改横向；完整数据保留在核对表。
- [x] 使用本地 Chart.js，HTML 单文件离线打开，不加载 CDN。
- [x] 旧运行缺少 chart 查询时继续生成 legacy HTML，并明确图表数据缺口。

## 阶段三：验证与文档

- [x] 增加图表数据隔离、字段校验、长标签、分页、零分母和缺失值测试。
- [x] 更新 `SKILL.md`、`README.md`、取数格式、HTML 展示规范和 prepared 字段说明，避免重复维护同一口径。
- [x] 运行 Skill 校验、相关单元测试和桌面／窄屏离线页面检查。

## 阶段四：最终报告装配

- [x] 保持取数、prepare和Agent写作顺序不变，仅在最后render按章节嵌入SQL图表。
- [x] 独立`charts.html`继续作为核对页；最终`report.html`共享同一批图表规格和数据。
- [x] 图表数据继续不进入`prepared/`、章节Markdown或Agent上下文。

