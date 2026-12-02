# 企业周报 Skill v2

Python 3.9+、纯标准库，无需pip或.env。公司智能体需具备SSH远端HTTP、只读SQL、文件读写及Python执行能力。解压后以auto-weekly-report-v2目录为工作目录；本地脚本不访问内网或模型。

**执行前先修改本目录config.py**：企业账号、开始日期（含）、结束日期（不含）及每标签抽样上限（正整数）。第03章和第05章每个专题固定最多10通；每通ASR字符上限默认1500，按完整片段截取开头。北京时间；例如统计2026-11-02至2026-11-08，结束日期应填2026-11-09。不要直接使用默认账号或周期。

账号、日期和取数抽样量在init时固化；更换范围需重新init。ASR字符上限由prepare读取config.py并记入manifest.json；修改后可直接重跑prepare，不重取数据或覆盖原范围。

auto_weekly5使用固定的`report`目录，在构造模型之前由宿主依次完成
init、两个统计接口、manifest内全部SQL、charts和prepare。已prepared的
恢复会话直接复用原材料，不重复取数或预处理。随后宿主一次性初始化
16项官方Task；Agent只执行分析、写作、进度更新和最终render，不再运行
init、取数或prepare，也不创建或重建固定任务。

独立调试Skill脚本时仍可手工执行`workflow.py init/charts/prepare/render`，具体交接格式见
`references/取数格式.md`；该手工入口不是auto_weekly5模型的职责。

`charts` 生成 `chart_data/datasets.json`、`chart_specs.json`、`charts.html` 和诊断文件。该目录与 `prepared/` 并列，不进入模型写作输入；原始聚合行仍保存在 `raw/chart-*`。最后 `render` 保留独立核对页，并将同一批SQL图表按章节嵌入 `report.html`。图表 SQL、Top15、每页 12 类、长标签横向显示、章节归属及口径边界见 [图表数据说明](references/图表数据说明.md)。

prepared保留运行范围、共享统计、02等级/区间统计及03/05各五个专题和索引。04只使用共享统计，不再采集或生成通话案例；也不生成04漏斗或05话术质量名单文件。共享案例仅在预处理内存中使用，不落盘；接口样本和重复的标签用途文件不生成。标签路由以runtime/resources/topic_routes.json为准，未知标签名记入统计.json。来源映射与唯一的引用目录放在evidence，仅供回查。

`references/prepared字段说明.md`记录`prepared/统计.json`的字段来源、单位和使用限制；业务提示词引用该说明，不在多个prompt中重复维护字段定义。

同章五专题按call_id去重，一通只分配一次；03和05的所有专题每个最多10通，不足不额外取数。03与05服务不同分析目的，分别去重。ASR仅输入开头最多1500字符的完整片段，保留原片段号及时间，并标注截断。完整ASR仍在raw；不得把截断当作客户没有回应。

写作与展示要求见[HTML展示规范](prompts/HTML展示规范.md)。output-example保留两份视觉参考；最终报告由scripts/render_report.py与assets/report.css装配为离线HTML，包括六项指标、接口分布图、逐标签图、三阶段漏斗、独立客户意向、按章节嵌入的SQL聚合图表及完整正文。固定图表使用原生HTML/CSS，SQL图表使用内联的本地Chart.js；页面不加载CDN或埋点。示例数据与旧漏斗规则不用于本次报告。

两个统计接口均须通过SSH主机cop_hadoop@10.41.14.89:22088访问，不能从本机直连；私钥由执行环境提供，不写入Skill。接口地址和交接格式见references/取数格式.md。失败保留已有原始文件，修正来源后重跑prepare。重建prepared后报告标记stale，重新生成受影响专题和章节后再render；不要复用旧报告冒充新结果。渲染允许查看缺章的partial报告，不设置写作评分或自动重写循环。

企业通知回调不自动调用。旧Skill不受影响；旧运行重跑prepare时，取消的入口会迁入archive，原始数据保留。数据库执行计划、接口口径与公司平台导入效果需在内网验证。

prepare的输入、校验、材料合并与输出详见[prepare流程](references/prepare流程.md)。

prepare已移除交接检查：不要求complete.json，不执行count，不复核账号日期、样本数量、时长或评分。读取与JSON解析仍需成功；统计整理和来源去重保持原流程。

写作采用分组概要：03/05每组保存一份约800—1200中文字符的JSON，最多3条结论、每条最多1个代表引用；05仅保留最多2项关键建议核验。章节汇总复用精简概要，不重读整批通话。01/06优先使用本次会话上下文及压缩摘要，缺少具体数字或引用才定点核对，不强制批量重读前章。字段及证据边界见对应prompts。

本地app4每次回复的常规迭代上限设为30，框架额外提供一次禁止工具的进度总结调用；这不是整份报告的总预算，也不强制压缩或自动继续。完成状态以实际保存与工具结果为准，收尾报告已完成文件、缺口和下一步。修改源Skill只影响新任务；已有会话的独立Skill副本不自动更新。
