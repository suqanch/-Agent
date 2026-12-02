# 企业周报 Skill v2

Python 3.9+、纯标准库，无需pip或.env。公司智能体需具备SSH远端HTTP、只读SQL、文件读写及Python执行能力。解压后以auto-weekly-report-v2目录为工作目录；本地脚本不访问内网或模型。

**运行任何workflow.py命令前，先修改本目录config.py的四项配置**：企业账号、开始日期（含）、结束日期（不含）及每标签抽样上限（正整数，默认10）。北京时间；例如统计2026-11-02至2026-11-08，结束日期应填2026-11-09。不要直接使用默认账号或周期。

init之后参数已固化到运行目录。若要更换账号、日期或抽样量，修改config.py后重新init建立新目录；prepare和render使用运行目录manifest.json，不用后改的config.py覆盖旧范围。

```sh
python --version
python scripts/workflow.py init
# 按references/取数格式.md完成接口与各组SQL导出，将R替换为真实路径
python scripts/workflow.py prepare --run-dir R
# 按references/写作顺序.md生成并保存专题结果和六章
python scripts/workflow.py render --run-dir R
```

prepared入口保持统计、02标签、03五专题、04漏斗、05五专题、案例文本与来源映射；统计结构已改为接口口径，不能混用旧版statistics。接口样本单独保存在接口标签样本.json，未分类标签见标签用途.json。

写作与展示要求见[HTML展示规范](prompts/HTML展示规范.md)。output-example保留两份视觉参考；最终报告由scripts/render_report.py与assets/report.css装配为离线HTML，包括六项指标、接口分布图、逐标签图、三阶段漏斗、独立客户意向及完整正文。图表使用原生HTML/CSS，样式内联，不加载示例中的CDN或埋点。示例数据与旧漏斗规则不用于本次报告。

两个统计接口均须通过SSH主机cop_hadoop@10.41.14.89:22088访问，不能从本机直连；私钥由执行环境提供，不写入Skill。接口地址和交接格式见references/取数格式.md。失败保留已有原始文件，修正来源后重跑prepare。重建prepared后报告标记stale，重新生成受影响专题和章节后再render；不要复用旧报告冒充新结果。渲染允许查看缺章的partial报告，不设置写作评分或自动重写循环。

企业通知回调不自动调用。旧Skill、旧输出不受影响。数据库执行计划、接口口径与公司平台导入效果需在内网验证。

prepare的输入、校验、材料合并与输出详见[prepare流程](references/prepare流程.md)。

prepare已移除交接检查：不要求complete.json，不执行count，不复核账号日期、样本数量、时长或评分。读取与JSON解析仍需成功；统计整理和来源去重保持原流程。

写作采用分组概要：03/05每组保存一份约800—1200中文字符的JSON，最多3条结论、每条最多1个代表引用；05仅保留最多2项关键建议核验。章节汇总复用精简概要，不重读整批通话。01/06优先使用本次会话上下文及压缩摘要，缺少具体数字或引用才定点核对，不强制批量重读前章。字段及证据边界见对应prompts。

本地app4每次回复的常规迭代上限设为30，框架额外提供一次禁止工具的进度总结调用；这不是整份报告的总预算，也不强制压缩或自动继续。完成状态以实际保存与工具结果为准，收尾报告已完成文件、缺口和下一步。修改源Skill只影响新任务；已有会话的独立Skill副本不自动更新。
