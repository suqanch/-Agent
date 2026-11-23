# auto_weekly2

新版采集与章节准备说明见[scripts/auto_weekly2/COLLECTION.md](../../scripts/auto_weekly2/COLLECTION.md)。预处理代码集中在[preprocessing/](preprocessing/README.md)，包括标签加工、抽样、共享案例和专题文本准备。以下运行命令描述原有报告入口。

独立简版：三类统计 → 五章顺序查询 ASR → 总览与行动建议 → Markdown / 离线 HTML。旧版保持原样，新版不导入旧应用代码。

## SQL 与提示词资源

SQL 保存在 `resources/sql/`：顶层为共用会话设置，`stages/`为新版六阶段查询，`archive/旧版查询/`为仍受旧入口兼容加载的统计、查询、ASR与条件片段。提示词保存在 `resources/prompts/`：旧入口所需TXT已归档至`resources/prompts/archive/旧版运行提示词/`，`common.txt` 为公共规则，五个章节各有同名 `.txt`，`summary.txt` 为最终汇总，`tools.json` 为工具定义及描述。

`resources.py` 按应用文件位置读取资源，不依赖当前工作目录。修改文件后重新启动脚本即可应用。SQL 的 `{scope}` 等占位符只由程序填充结构，租户、日期、账号、行业、关键词等业务值仍通过 `%s` 参数绑定。SQL 条件片段的前导空格用于连接语句，请保留。

## 运行

在内网、项目根目录执行。使用已有 `.env` 的 `MYSQL_*`、`SSH_*`、`OPENAI_API_KEY / OPENAI_BASE_URL / OPENAI_MODEL`；不需要 mapping、embedding、Qdrant、tokenizer。聊天请求为非流式，每次完整输入输出都写日志。`OPENAI_TIMEOUT` 为单次请求超时，默认180秒。

```bash
bash scripts/auto_weekly2/run.sh \
  --tenant-id TENANT_ID \
  --account-id ACCOUNT_ID \
  --industry 汽车 \
  --start 2026-10-26 --end 2026-11-02 \
  --env-file .env
```

```bash
bash scripts/auto_weekly2/run.sh \
  --tenant-id 000000 \
  --account-id 8aa9ae929ed5c056019ef8c602a60653 \
  --industry 汽车 \
  --start 2025-10-26 --end 2026-11-02 \
  --env-file .env
```


`account-id / industry` 可省略；指定时与租户和日期条件同时生效。按 `start_time` 筛选，结束日期不包含。只统计 `analyze_status=2`，称“分析成功通话”，不额外筛选 call_category。已有隧道或直接连库时使用 `--no-ssh`。脚本固定使用项目 `.venv/bin/python`，任意目录均可调用。

安装依赖（在可访问依赖源的环境执行）：

```bash
.venv/bin/python -m pip install -e '.[auto-weekly2]'
```

## 数字与查询

- 主表：去重通话数、呼入呼出、总时长与平均时长、五档时长数量、开始/结束日期、原始时段分布。
- 明细：按 `type + label_name + text_result` 原值计数。
- 标签：总记录数、`tag_name + tag_value` 原值计数。

不拆分逗号、不合并原值、不计算业务率。空值保留。完整统计保存为 `stats.json`；每章初始拿到相关字段各自的前20项与全部字段名称目录，可用 `read_stats` 按名称分页查看其余值。图表放在相关章节正文之后；完整分布放可展开附录。

固定工具 `search_calls` 按 ASR 关键词、标签、明细、时长筛选，条件之间为 AND，默认10通/页；`get_call` 按 call_id 返回基础信息和 ASR，默认100片段/页。后续使用 `next_cursor / next_offset` 翻页。所有 SQL 均参数化，附带本次范围，只读执行。

同一 call_id 的所有 task 按 begin、id 排序拼接，保留片段与说话人编号，不进行身份推断或文本去重。不拼接任何 AI 摘要；无 ASR 就返回无转写。明细文本可用于原值统计和筛选，但不会混入 ASR 正文。

## 五章与输出

五章依次为线索质量与预约推进、客户需求与异议、话术洞察、通话时长与增长卡点、团队提升与待验证发现。工作记忆仅为本次已完成章节的开头摘要（最多3000字符），完整正文另存；不读取往期记忆。最终单独调用一次模型汇总总览与建议。

每次新建 `outputs/auto_weekly2/时间-编号/`：

- `stats.json`：三类统计；`memory.json`：本次章节工作记录。
- 五份章节 `.md`、`report.md / report.html`：每章收到文字就更新，随时可打开。
- `state.json`：进度、状态和错误；`run.log / events.jsonl`：完整模型输入输出及工具、SQL、结果、耗时，密钥和密码脱敏。

不做正文、数字、引用、单位或结构验收，不因这些内容重写。单章异常仍保留已返回文字，继续下一章；状态 partial。数据库等运行失败为 failed。HTML 转义原文，完整分布放在可展开附录。

模型请求串行；429 优先采用 Retry-After，否则等待120秒加少量随机偏移，最多再试两次，每30秒显示等待进度。每章最多10轮，最后一轮要求直接写正文。没有收到任何正文则记录错误，不用虚构内容补位。

## 离线检查

```bash
bash scripts/auto_weekly2/check.sh
```

检查不连接数据库或模型；内网通道、真实字段及平台工具调用能力需在内网运行时确认。

新版六板块提示词采用中文Markdown文件名，详见`resources/prompts/使用说明.md`；旧入口仍读取归档TXT。

新版页面设计见[HTML展示规范](resources/prompts/HTML展示规范.md)，以仓库中的《周报样例2.html》为视觉基准，按新版六章与当前数据口径展示。该规范尚未接入HTML渲染，现有`render.py`仍为旧版简易页面。
