---
name: auto-weekly-report-v2
description: 使用公司统计接口和SQL限量案例材料，离线预处理后生成六章中文营销周报及Markdown和离线HTML。
---

# 企业通话周报 v2

先读[README.md](README.md)、[取数格式](references/取数格式.md)及[图表数据说明](references/图表数据说明.md)。无需.env、数据库密码、模型配置或pip。

**执行前先打开本Skill目录的[config.py](config.py)，确认任务范围及材料上限：**

- `AUTO_WEEKLY2_ACCOUNT_ID`：本次报告的企业账号。
- `AUTO_WEEKLY2_START_DATE`：开始日期，包含当天。
- `AUTO_WEEKLY2_END_DATE`：结束日期，不包含当天。例如统计11月2日至11月8日，填开始2026-11-02、结束2026-11-09。
- `AUTO_WEEKLY2_TAG_ASR_SAMPLES`：每标签案例抽样上限，默认10，必须为正整数；04／05候选组仍各最多10通。
- 第03章和第05章每个专题最多10通；同章五专题之间不重复分配同一通话，不足不补取。
- `AUTO_WEEKLY2_ASR_MAX_CHARS`：每通输入ASR字符上限，默认1500；03、04、05均按完整片段截取开头，明确标注截断。

确认账号、周期和抽样量后再执行

``` bash
init
```

；不要直接使用包内默认范围。init会将范围及取数抽样量固化到manifest.json，修改这些参数需重新init，不混用旧查询、请求或结果。ASR字符上限在prepare时读取config.py并记录到manifest；调整后重跑prepare即可，不改变本次取数范围。

1. **auto_weekly5宿主阶段（模型启动前）**：宿主使用固定的`report`目录执行init，通过SSH调用两个统计接口，用只读数据库连接执行manifest内全部SQL，再执行charts与prepare。统计接口、SQL限量、原始落盘及错误恢复规则仍以[取数格式](references/取数格式.md)和[prepare处理流程](references/prepare流程.md)为准。
2. 宿主必须确认`report/manifest.json`的`status=prepared`，且统计材料、两个专题索引及索引引用的真实文件均存在且非空，才能构造模型与Team。恢复会话时复用已prepared材料，不重复init、取数或prepare。
3. 宿主一次性向Leader `AgentState.tasks_context`写入[任务计划](references/任务计划.md)的16项官方Task及全部依赖，并一次保存到SQLite。Agent只能读取和更新这些任务，不得创建、补建或重建固定任务。
4. **Agent分析阶段**：`prepare`先把已完成的SQL聚合结果压缩成`prepared/SQL聚合分析/02.json`和`03.json`。任务1在写02时读取02交接，任务7在汇总03时读取03交接；完整`chart_data`、raw和queries不进入模型上下文。04仍只使用接口统计，01和06只复用已完成章节，不再次读取SQL。随后按02→03专题与汇总→04→05专题与汇总→01→06与render执行。每个专题形成一份分析；单行截断无需补读，受影响的判断在limitations中说明，不声称已读完整ASR。示例只参考展示，不复用其数字、结论、章节或外链脚本。
5. 第16项任务写完06后，使用LocalWorkspace的Bash执行当前Skill目录中的`python scripts/workflow.py render --run-dir R`，按HTML展示规范检查桌面和窄屏页面。固定渲染器负责指标卡、标签图、三阶段漏斗、独立客户意向、完整正文和引用，并把`chart_data`中的SQL聚合图表按章节嵌入最终`report.html`；图表数据不进入Agent上下文。CSS和Chart.js内联、无需联网。返回报告文件和具体缺口；缺章不能宣称完整完成。

写作采用分组概要：03/05每个专题保存一份约800—1200中文字符的结论JSON，不逐通展开；章节汇总只用精简概要和必要统计。最终正文遵循内容层P1.5：01一段总判断与最多4张决策卡；02仅保留3—5条“结论—经营含义—行动／待核验”；03将五个中间专题合并为2—4条用户洞察；04只解释最值得关注的阶段与口径限制；05精选1—3张连续对话证据卡；06最多3项有证据、角色和复盘指标的行动。01/06优先使用本次会话记忆，不强制重读前章，缺少数字或引用时仅定点核对。具体字段及迭代上限收尾见00-通用规则和对应章节提示词。

统计采用接口口径。漏斗为总量→应答→接口除30秒以下外三档合计；客户意向独立展示，04不读取通话或SQL评分候选。02只合计原标签已有等级/区间和枚举，不展开具体评分或金额；计数可能重叠，不当去重通话数。接口样本不当总体。案例逐tag按duration>=30抽样，05候选沿用正式评分/积极情绪规则。使用活动专题索引，不遍历archive；evidence只供引文回查，不整份输入模型。完整来源保留在raw，不生成共享案例文本、接口标签样本、标签用途或04/05候选名单文件。不调用通知回调。
