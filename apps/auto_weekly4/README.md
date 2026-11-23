# auto_weekly4

基于官方 AgentScope Python **2.0.11** 的独立终端周报 Agent。不依赖 app3，不迁移旧报告；复用官方模型、文件工具、Skill、上下文管理和 SQLite 存储，应用层提供相对路径边界及固定工作流入口。

## 启动

现有项目 `.venv` 已补装 `aiosqlite`，无需重装 AgentScope。**推荐流程是先由宿主完成全部取数和 prepare，再进入 LLM 分析写作。**在仓库根目录执行：

```bash
# 新报告：先完成两个统计接口及全部 SQL 导出，再进入分析对话
bash scripts/auto_weekly4/run.sh --new-session --prepare-data
# 断点续跑：保留原范围、原始数据、已保存的上下文和分析稿
bash scripts/auto_weekly4/run.sh --session <会话ID> --prepare-data
# 不使用脚本的等价入口
PYTHONPATH=src:. .venv/bin/python -m apps.auto_weekly4 --new-session --prepare-data
```

等待终端显示“数据准备完成”并进入对话后，新报告输入“基于已准备材料生成完整周报”；恢复时输入“继续原会话周报，先核对已有文件和待办，再完成剩余章节并 render”。章节生成顺序为 02 → 03 专题与汇总 → 04 → 05 专题与汇总 → 01 → 06，每章完成后按系统提示调用 finish_chapter，再进入下一章。Console 按 .env 的 CONSOLE_VERBOSITY 显示执行过程，exit / Ctrl+D 退出，Ctrl+C 中断当前回复。

```bash
bash scripts/auto_weekly4/run.sh --check-config
bash scripts/auto_weekly4/run.sh --list-sessions
# 其他 .env 或 MySQL 直连（统计接口仍走 SSH）
bash scripts/auto_weekly4/run.sh --env-file /path/to/.env --new-session --prepare-data --no-ssh
```

`.env` 中 `AUTO_WEEKLY4_SESSION_ID` 留空时新建会话，填写已有 ID 则恢复；也可用 `--session ID` 覆盖，或 `--new-session` 临时新建。恢复按 ID 读取官方 AgentState 和原工作区，不重新打印历史。SQLite 路径由 `AUTO_WEEKLY4_SQLITE_PATH` 指定，工作区根目录由 `AUTO_WEEKLY4_OUTPUT_DIR` 指定。宿主配置中的相对路径相对于仓库根目录；模型工具中的相对路径相对于本会话工作区。同一会话不能同时打开两个运行进程。

不带 `--prepare-data` 的原入口仍可使用，但只是进入普通对话，启动本身不取数；之后由模型按请求调度取数。它不是本文推荐的“先全部取数、再分析”入口。`--prepare-data` 是每次启动的参数，恢复时仍须显式携带，不因上次使用过就自动启用。

### 在 LLM 对话前准备数据

加 `--prepare-data` 后，宿主在恢复范围、取得会话锁、核对 Skill 副本配置之后，先执行 `init → 两个统计接口 → manifest 中全部 SQL 导出 → prepare`。该阶段访问公司服务，但不创建模型客户端、不调用 LLM。然后进入终端对话，输入“基于已准备材料生成完整周报”开始分析写作。

```bash
bash scripts/auto_weekly4/run.sh --new-session --prepare-data
bash scripts/auto_weekly4/run.sh --session <会话ID> --prepare-data
```

终端和 `logs/run.log` 显示逐项准备进度。操作失败或取消就停止，不进入 LLM；重新使用同一会话 ID 和参数启动，成功响应与完整导出文件复用，只补齐未完成结果。真实零行导出有效，`.tmp` 不算完成。若 `report` 已存在却缺少 manifest，明确报错，不覆盖后重新初始化。

manifest 已标记 `prepared` 时核对交接入口文件并直接复用，不重新取数或 prepare，不改变已有章节及报告状态。入口缺失时停止并报告；此检查只核对文件存在，不增加 count、业务复核或回执要求。恢复继续使用原会话范围；需要更新数据或更换范围时另建会话，不把 `--prepare-data` 当作强制刷新。

准备成功后的本次对话中，`WeeklyWorkflow` 只开放 `render/finish_chapter`，`WeeklyData` 只开放 `aggregate`；schema 与执行入口均拒绝重新初始化、取数和 prepare。通用 Skill、SQL 和预处理脚本不变，系统提示说明 Skill 的准备步骤已经由宿主完成。该参数不自动启动报告写作，普通启动行为保持原样；恢复分析时继续带上 `--prepare-data`。

`--prepare-data` 不能与 `--check-config` 或 `--list-sessions` 合用。独立模型预检默认仍使用普通模式的正式输入装配，不执行取数；准备模式的提示及工具 schema 另有离线测试。批量准备减少取数阶段的模型往返，不代表写作阶段不会遇到 429。

### 断点续跑前是否检查上下文

正常通过 exit、Ctrl+D 或 Ctrl+C 收尾后，不需要每次人工完整审计历史，更不需要固定执行一次压缩。恢复入口会加载 SQLite 的 AgentState（summary 和当前 context）、读取 scope.json，并核对 Skill 副本配置；带 `--prepare-data` 时先复用或补齐取数及 prepared，再进入对话。这些是程序已有的检查，不等于自动核验所有历史工具配对、章节质量或业务数据完整性。

每次续跑做轻量核对即可：确认会话 ID 与恢复范围正确；查看最近日志的中断原因；确认现有章节/分析稿与待办能对应。若是强制杀进程、异常退出、升级了流程，或模型进度与磁盘文件明显不一致，再深入核对 SQLite 当前 context、summary 和实际产物。文件可能已写入，而当前轮上下文尚未保存，应优先核对现有产物，不盲目重写。

不要仅用“消息数少”判断上下文很小，长结果和压缩摘要也会占用输入。`logs/compression/*-summary.md` 是诊断附件，恢复来源仍是 SQLite 中的 state；无需手工把 context.jsonl 全部拼回，也不要为续跑清空 summary、删除 SQLite 或重新 init。finish_chapter 只卸载符合范围的活跃工具结果，不会追溯清理旧摘要中已包含的细节。

以下为默认输出/SQLite 路径的**只读快照检查**，不启动 app4、不调用模型或公司服务；若 `.env` 自定义了路径，先替换脚本中的 base。它只展示状态元数据，不打印业务原文。请先结束同一会话正在运行的实例：

```bash
.venv/bin/python - <<'PY'
import json
import sqlite3
from pathlib import Path

sid = "596509458bab4e4e8235821cc71dfc07"  # 换成要恢复的会话 ID
base = Path("outputs/auto_weekly4")
run = base / sid / "report"
with sqlite3.connect(f"file:{base / 'sessions.sqlite3'}?mode=ro", uri=True) as db:
    row = db.execute("SELECT payload FROM sessions WHERE id = ?", (sid,)).fetchone()
if row is None:
    raise SystemExit("会话不存在，请核对 ID 和 SQLite 路径")
state = json.loads(row[0])["state"]
print("原任务范围：", json.loads((base / sid / "scope.json").read_text()))
print("上下文消息数：", len(state["context"]))
summary = state["summary"]
print("摘要字符数：", len(summary) if isinstance(summary, str) else len(json.dumps(summary, ensure_ascii=False)))
calls, results = {}, {}
for message in state["context"]:
    content = message.get("content", [])
    for block in content if isinstance(content, list) else []:
        if block.get("type") == "tool_call":
            calls[block["id"]] = block
        elif block.get("type") == "tool_result":
            results[block["id"]] = block
print("未配对调用：", [(v["name"], v["state"]) for k, v in calls.items() if k not in results])
print("未配对结果 ID：", [k for k in results if k not in calls])
print("未成功结果：", [(v["name"], v["state"]) for v in results.values() if v["state"] != "success"])
manifest = json.loads((run / "manifest.json").read_text())
print("数据/报告状态：", manifest.get("status"), manifest.get("report_status"))
print("已有章节：", [p.name for p in sorted((run / "chapters").glob("*.md"))])
for chapter in ("03", "05"):
    print(f"{chapter} 专题分析：", [p.name for p in sorted((run / "analysis" / chapter).glob("*.json"))])
PY
```

若发现未配对调用，先分辨是否是可恢复的待执行/等待确认操作，不直接删历史。若出现取数或 prepared 入口缺失，先处理准备阶段的问题；`--prepare-data` 对已 prepared 的会话只检查交接入口，不会自动修复丢失的旧原始文件。

例如继续本项目已有会话：

```bash
bash scripts/auto_weekly4/run.sh --session 596509458bab4e4e8235821cc71dfc07 --prepare-data
```

2026-11-16 的只读快照中，该会话已有两份统计响应、41 份 SQL 导出和 prepared 交接入口；manifest.status=prepared、report_status=stale。磁盘已有 02/03/04 章和 05 专题 1 分析稿，保存进度指向 05 专题 2；文件存在不等于本次已审核正文质量。此时准备入口会复用材料，stale 不代表需要重新取数。进入对话后可以输入：

```text
继续原会话周报。先核对 manifest、专题索引、已有章节及分析稿，优先复用已有结果。
当前已有 02、03、04 章文件和 05 专题 1 分析稿，请核对后从 05 专题 2 的未完成任务继续，随后完成 05 汇总、01、06 并 render。
保持原会话账号、日期和样本范围；遵循本轮 Read 展示规则，不为单行截断反复补读。
每章完整保存后按系统提示调用 finish_chapter，不重新 init、取数或 prepare。
```

这段进度文字只对应上述快照；再次运行已有新进度时，应以最新文件和保存状态为准。该会话原日期范围是 `[2026-11-02, 2026-11-08)`，即结束日不包含 11 月 8 日，恢复时不按当前日期改周期。

### 章节完成后卸载工具结果

模型保存完整章节后，按系统提示单独调用 `WeeklyWorkflow(action="finish_chapter", chapter="03")`，成功后再进入下一章或 render。章节编号接受 `01` 至 `06` 的字符串。03、05 要先完成专题分析及章内汇总；保存一次草稿不会自动触发，也不代表完成整章。

宿主检查对应 `report/chapters/03.md` 存在且非空，不做内容评分。仅将该章路径范围内、已结束且成功的 Read/Grep 长文本结果写到 `sessions/<会话ID>/tool_result-*.txt`，再把活跃结果正文替换为原材料路径和归档引用。替换比原文长时跳过。章节范围见 `chapter_offload.py` 的 `chapter_materials()`：02—05 对应各自 prepared/分析材料，01/06 对应其读取的前章正文，每章也包含自身正文的读取结果。

原材料、分析稿、章节文件、Skill、代码均不删除；Skill 及公共统计的读取结果、模型分析、Write/Edit 参数和已有压缩摘要继续保留。归档保存当时已展示的输出，不补回 Read 行尾被截掉的部分。普通模式和 `--prepare-data` 模式都支持此动作，不新增摘要模型调用，也不改变官方压缩设置。

同一结果重复完成时不重复归档；重新读取产生的新结果可再次卸载。所有候选归档完成后才替换上下文；失败或提交前取消保留原活跃结果，已经写出的归档文件保留。返回值和日志记录卸载结果数及移出字符数，字符数不是 token 数。替换及幂等标记沿用现有 SQLite 会话保存机制，强制杀进程仍可能丢失当前未保存轮次。

## 配置

沿用根目录 `.env` 的 OPENAI_API_KEY、OPENAI_BASE_URL、OPENAI_MODEL，以及 MYSQL_*、SSH_*。四个报告参数沿用 AUTO_WEEKLY2_ACCOUNT_ID、AUTO_WEEKLY2_START_DATE、AUTO_WEEKLY2_END_DATE、AUTO_WEEKLY2_TAG_ASR_SAMPLES；结束日期不包含当天。新会话将范围写入 scope.json 和 Skill 副本 config.py，不修改源 Skill。恢复沿用原范围，模型和运行配置读取当前 .env。

所有应用可调参数统一写在仓库根目录 `.env`，`.env.example` 提供完整模板。修改后重启生效，系统环境变量优先于 `.env`。`config.py` 只读取、转换和校验，不维护第二份参数默认值；缺少参数会明确报错。CLI 仅保留临时操作和覆盖入口。

| 配置分组 | `.env` 中对应参数 |
|---|---|
| 账号、日期、抽样 | 原有 `AUTO_WEEKLY2_*` 四项 |
| 模型凭据、连接 | 原有 `OPENAI_*`、`MYSQL_*`、`SSH_*` |
| 权限 | `AUTO_WEEKLY4_PERMISSION_MODE`，当前为 `bypass` |
| 模型与重试 | `MODEL_MAX_RETRIES`、`MODEL_RETRY_SECONDS`、`MODEL_TIMEOUT`、`MODEL_STREAM`、`PARALLEL_TOOL_CALLS`、`SDK_MAX_RETRIES`、`AGENT_MAX_RETRIES` |
| 上下文 | `CONTEXT_TOKENS`、`CONTEXT_TRIGGER_RATIO`、`CONTEXT_RESERVE_RATIO`、`CONTEXT_BUFFER_RATIO`、`TOOL_RESULT_LIMIT`、`COMPRESSION_TOOL_ENABLED`、`COMPRESSION_FALLBACK_TO_TRUNCATION` |
| ReAct 与时区 | `MAX_ITERS`、`STRUCTURED_OUTPUT_GRACE_ITERS`、`STOP_ON_REJECT`、`TIMEZONE` |
| Console | `CONSOLE_USER_NAME`、`CONSOLE_VERBOSITY`、`CONSOLE_MAX_TOOL_RESULT_LINES`（支持 `none`） |
| 身份、会话和路径 | `USER_ID`、`AGENT_ID`、`SESSION_ID`、`SESSION_NAME_TEMPLATE`、`OUTPUT_DIR`、`SQLITE_PATH`、`SKILL_PATH`、`SKILL_NAME` |
| 取数连接 | `NO_SSH`、`STATISTICS_API_ROOT`、`HTTP_CONNECT_TIMEOUT`、`HTTP_TIMEOUT`、`STATISTICS_PROCESS_TIMEOUT`、`SSH_CONNECT_TIMEOUT` |
| 隧道和 MySQL | `TUNNEL_START_TIMEOUT`、`TUNNEL_POLL_SECONDS`、`SOCKET_PROBE_TIMEOUT`、`TUNNEL_STOP_TIMEOUT`、`MYSQL_CONNECT_TIMEOUT`、`MYSQL_READ_TIMEOUT`、`MYSQL_WRITE_TIMEOUT`、`MYSQL_CHARSET` |

表中除现有共享配置外，参数均加 `AUTO_WEEKLY4_` 前缀。超时和等待间隔单位为秒，布尔值只接受 `true` / `false`。会话名称模板支持 `{start}`、`{end}`、`{account_id}`。改变身份或 SQLite 路径会切换会话列表来源。

重试、间隔及超时以每次进入会话时展示的配置为准；`.env.example` 保留示例值。SDK 和 Agent 外层重试通常设为 0，避免重试叠加。仅官方识别的异常触发重试，不识别 HTTP 200 中的特殊业务限流。文件边界、固定工具协议、文件格式及只读事务由代码实现，不作为可关闭的调参项。

`AUTO_WEEKLY4_MESSAGE_FORMAT=openai` 保留标准消息序列；遇到 `Only supports u/a/u/a/u...` 的网关时设为 `merge_user_turns`，重启后生效。兼容模式仅在发送时合并相邻 user（含摘要、用户输入、运行提示），保留原文顺序及多模态分段，不伪造 assistant，不改变 tool 消息和调用 ID，也不修改 SQLite 历史。该设置同时作用于正式推理、压缩和独立预检；启动日志会显示实际模式。此模式不代表网关必然支持工具调用，仍需在使用者环境中验证。

## 官方组件和应用配件

入口装配官方模型、LocalWorkspace、Toolkit 和 Agent，再调用 `await launch_console(agent, **settings.console)`。Skill 由 workspace.list_skills() 获取；模型装备下面的受控工具及官方任务工具，不装备本机 Bash/PowerShell、任意 Python 执行或动态 MCP。

| 工具 | 输入 | 用途 |
|---|---|---|
| Read / Write / Edit | 工作区相对 file_path | 复用原生读取、缓存和 diff；实际 I/O 前再次检查边界 |
| Glob / Grep | 相对 pattern/path；Grep pattern 为正则 | 只搜索允许的材料，不遍历内部日志、其他会话或 Skill 种子目录 |
| WeeklyWorkflow | action=init/prepare/render/finish_chapter | 前三项执行受控脚本；finish_chapter 需 chapter，仅卸载已完成章节的长工具结果 |
| WeeklyData | action=collect/export/aggregate；source/query/topics | 宿主配置取数；export 的 query 来自 report/manifest.json 的 queries 数组 |
| TaskCreate / TaskGet / TaskList / TaskUpdate | 官方任务字段，如 subject/description/task_id/status | 创建、查看和更新任务计划，使用当前 AgentState.tasks_context |

上表为普通模式；使用 `--prepare-data` 成功进入对话后，动作收窄为 `WeeklyWorkflow(action=render/finish_chapter)` 和 `WeeklyData(action=aggregate, topics=...)`。

四个 Task 工具在两种模式中都开放，用于跟踪计划与进度；这不是禁止执行操作的只读模式。任务随现有 SQLite 会话保存和恢复，无需独立任务文件；是否创建和更新任务由模型决定。

Write/Edit 只允许 `report/analysis/`、`report/chapters/`、`scratch/`。报告原始数据、prepared、model_inputs、queries、manifest/request、最终产物、当前 Skill 副本、本会话卸载历史和 data 只读。`.env`、仓库、SQLite、锁文件、内部日志、其他会话以及 `skills/.seed/` 不开放；绝对路径、`..`、符号链接和多重硬链接文件被拒绝。Glob/Grep 零匹配返回 error 与 no_matches，提示核对索引或改变搜索；翻页越界单独说明。真实空导出和业务零值仍然有效。

权限从 .env 解析为官方 PermissionMode；文件边界在工具内部执行，即使 BYPASS 也不能绕过。LocalWorkspace 本身不是 OS 沙箱，本应用不承诺隔离拥有宿主权限的其他进程。不要把不可信的 Skill 代码交给宿主执行。

宿主在新会话填写 Skill 副本 config.py，恢复时核对原范围，不覆盖副本。Skill 的命令示例在 app4 中由 WeeklyWorkflow/WeeklyData 替代；原 Skill 的独立使用方式不变。每次启动追加 `logs/skill_versions.jsonl` 记录源版本和会话副本指纹，不自动升级旧会话；本轮运行中副本发生变化时，固定动作拒绝继续执行。workflow 使用隔离的 Python 启动参数及不含凭据的子进程环境。

模型请求使用相对路径视图：Skill 目录、工具返回、卸载引用和旧历史中的已知宿主路径在发送前转换或遮蔽。SQLite、卸载原文及原始业务文件不做就地重写；调用 ID 与结果配对保留。宿主终端/日志仍可显示真实路径供排查。

存储直接采用官方 AsyncSQLAlchemyStorage，使用 sqlite+aiosqlite URL。会话保存中间件 SessionPersistenceMiddleware 只在每轮结束、中断或异常收尾时调用官方 update_session_state；不另建状态格式、不记录所有事件、不转发队列、不从日志重建。退出再保存一次。强杀进程可能丢失未保存的一轮；工具写入的文件不会由 SQLite 自动回滚，不能从请求中间精确续执行。

公司取数通过 WeeklyData 接入模型；同时保留以下宿主 CLI 供人工诊断，不将其命令和配置路径发送给模型：

```bash
PYTHONPATH=src:. .venv/bin/python -m apps.auto_weekly4.data collect --run-dir /absolute/R
PYTHONPATH=src:. .venv/bin/python -m apps.auto_weekly4.data export --run-dir /absolute/R --query tag-001
PYTHONPATH=src:. .venv/bin/python -m apps.auto_weekly4.data aggregate --run-dir /absolute/R --topics 专题键
```

配件读取同一份 .env，支持 --env-file；--no-ssh / --ssh 临时覆盖 AUTO_WEEKLY4_NO_SSH。collect 用 SSH 调用两个统计接口；export 只接受 manifest 中的查询名并在只读事务中完整导出；aggregate 按引用映射 call_id 去重。成功原件可复用，临时分片不算完成。执行顺序以 Skill 为准：init → collect/export 全部取数 → prepare → 写作 → render。取数过程只显示状态，失败响应保留以便诊断，不维护完整事件日志。

## 运行日志与压缩诊断

每次新建或恢复会话会显示日志路径、会话 ID、上下文消息数、配置文件路径和实际生效的模型名、模型重试次数、等待间隔、超时、上下文大小、最大迭代次数，以及 SDK / Agent 外层重试次数。使用解析后的配置值，系统环境变量覆盖 `.env` 时也能直接看到结果；app4 只读取 `AUTO_WEEKLY4_*`，修改 `AUTO_WEEKLY3_*` 不会影响它。INFO / DEBUG 级别时同样写入 `run.log`，更高日志级别仍在终端打印配置。

使用官方 `setup_logger`，框架日志与应用日志共用同一个文件；恢复同一会话时追加写入，退出时关闭文件 handler。不记录全量模型输入和事件流。

正式会话的每次底层模型请求附带本地 attempt_id。失败在 ERROR 级别保存耗时、模型名、消息/工具数量、接口或流消费阶段、异常类型、可取得的 HTTP 状态与平台 Request ID、脱敏网关错误字段和代码位置；当前 INFO 配置即可保留。请求开始/成功详情仅 DEBUG，取消/提前关闭流记 INFO。未收到服务响应时可能没有平台 ID，本地 attempt_id 不能代替它。错误字段限长，不保存请求正文、认证头或任意响应全文；新增诊断写入失败不改变模型结果、重试或原异常。

```dotenv
AUTO_WEEKLY4_LOG_LEVEL=INFO
AUTO_WEEKLY4_LOG_FILE=logs/run.log
AUTO_WEEKLY4_COMPRESSION_LOG_ENABLED=true
AUTO_WEEKLY4_COMPRESSION_SAVE_SUMMARY=true
AUTO_WEEKLY4_COMPRESSION_LOG_DIR=logs/compression
```

日志相对路径以会话工作区为基准；绝对路径保持原样。每会话独立日志建议使用相对路径。所有参数在根目录 `.env` 修改，重启或恢复时生效。

`run.log` 保留官方的触发压缩、模型重试、警告，以及压缩诊断中间件补充的：

- 成功：session ID、耗时、压缩前后消息数、摘要字符数、摘要文件路径。
- 失败：耗时与异常堆栈，原异常继续向上传递。
- 中断：明确标记 cancelled。
- 等待：压缩超过 10 秒后，每 10 秒显示累计耗时，包含模型调用和重试等待；结束或中断即停止提示。这是等待状态，不代表模型服务端进度。
- 无需压缩：仅 DEBUG 输出检查与跳过，INFO 不刷屏。

摘要保存到 `logs/compression/001-summary.md` 等文件，恢复后续号，不覆盖已有摘要。摘要附件写入失败单独记录，不把已经完成的压缩改报为失败。关闭 COMPRESSION_LOG_ENABLED 会禁用额外中间件；关闭 COMPRESSION_SAVE_SUMMARY 只关闭摘要附件，仍记录压缩结果。官方被压缩原文仍由 workspace offloader 保存。

例如查看运行进度：

```bash
tail -f outputs/auto_weekly4/<ID>/logs/run.log
```

修改后需重启应用才会开始记录；此前仅显示在终端的日志不会补写进文件。

### 累计 token 用量

每个会话工作区的 `logs/token_usage.json` 保存接口已上报的累计输入、输出、总 token，以及 `recorded_calls`（有用量的请求数）和 `unknown_usage_calls`（用量未知的请求数）。新会话从零开始，恢复同一会话读取已有累计；旧会话此前的消耗不补算。普通推理、上下文压缩和结构化输出回退的底层请求均计入；独立模型预检不计入正式会话。

每次请求结束后更新 JSON，并通过现有 logger 输出到终端和 `run.log`（INFO / DEBUG 级别）：

```text
Token：本次输入=12000 输出=800；会话累计输入=45000 输出=2300 总计=47300 已记录请求=3 未知用量请求=0
```

流式输出只累计最后一次有效的 usage，不重复累加流中携带的快照；请求失败、中断或服务端未返回 usage 时单独记为未知，不拿本地估算填零。缓存 token 不额外叠加。总计是已知用量，不保证等同于服务端账单；强制结束进程可能丢失当次尚未收到或结算的用量。JSON 采用临时文件替换，已有文件损坏会明确报错，禁止静默清零；运行中保存失败会报错并保留内存累计供下次写入。此功能随应用重启生效，不改变上下文、模型参数或原日志开关。

## 文档与验证

离线优先参考仓库 `docs/agentscope/2.0.11`，无需每次访问网站：

- deploy/agent-service.md：官方 SQL 存储。
- building-blocks/agent/configure-agent.md：装配参数。
- building-blocks/console.md：Console 无自动持久化。
- building-blocks/middleware.md：on_reply 扩展接口。

在使用者网络环境执行 `bash scripts/auto_weekly4/check.sh`：先按以下顺序诊断模型协议，通过后执行单元测试、Ruff 与 Shell 语法检查。支持 `--env-file /path/to/.env`，模型与 SDK 的瞬时错误重试关闭，每项总时限取 `AUTO_WEEKLY4_MODEL_TIMEOUT`；独立实验失败后继续执行，逐项记录成功和失败；缺少前置装配结果或有效工具调用时，依赖实验明确跳过。最终有任一失败即返回非零退出码，failed_phases 汇总全部失败阶段；coverage 表示实验执行范围，不代表全部通过。

| 阶段 | 检查内容 |
|---|---|
| minimal_chat | 单条 user、字符串 content，不带工具 |
| alternating_chat | user/assistant/user 普通多轮 |
| consecutive_users | system/user/user 连续用户消息 |
| merged_users | 同一正文合并 user 后的分段消息 |
| minimal_tool | 单条字符串 user 加简单工具 |
| system_tool | 字符串 system/user 加简单工具 |
| parts_tool | 分段 system/user 加简单工具 |
| named_tool | 分段消息带 name 加简单工具 |
| system_text | 增加 system 消息 |
| content_parts | 字符串变为 content 数组 |
| message_names | 增加 system 的 name 字段 |
| agent_messages | 完整首轮提示词、Skill 描述和框架运行提示，不带工具 |
| single_tool | 增加一个简单的 echo 工具定义 |
| parallel_tool_calls | 增加正式配置使用的 parallel_tool_calls=false；当前不发送该字段时跳过 |
| agent_first_input | 正式首轮的全部工具 schema，固定非流式 |
| configured_stream | 正式配置启用流式时再检查 SSE 和 stream_options，否则跳过 |
| tool_call | 强制生成 echo 工具调用，核对名称、参数和 ID |
| tool_result | 带回真实调用 ID 的模拟结果，验证 role=tool 多轮协议 |
| compression_structured_output | 检查压缩使用的 generate_structured_output 接口 |

首轮系统提示词由 `first_input.py` 统一生成；完整输入通过临时工作区走正式 Agent 装配、工具注册和运行状态注入，预检不另外手写一份简化 Agent。只使用当前源 Skill 的临时副本，不打开既有 SQLite/报告/会话，不执行取数或文件工具，也不累计正式会话 token。工具往返使用固定 echo 数据；不把“tools 字段可提交”当作“工具能被正确调用”。

只需测试模型时执行：

```bash
PYTHONPATH=src:. .venv/bin/python -m apps.auto_weekly4.preflight
# 可选：--env-file /path/to/.env --output-dir /path/to/diagnostics
# 只做模型诊断，跳过本地质量检查
bash scripts/auto_weekly4/check.sh --model-only
# 快速验证最小请求；结果标记 coverage=partial，不能当作完整兼容
bash scripts/auto_weekly4/check.sh --model-only --until minimal_chat
```

每次默认创建 `outputs/auto_weekly4/preflight/<时间-编号>/`，保存 `model_preflight.json` 和 `model_preflight.log`，包含阶段状态、耗时、请求字段名、角色顺序、content 类型、工具名称/数量、请求字节数与 SHA-256、HTTP 状态及脱敏错误；保留网关 msg/lid 和可提取的各级 Request ID。请求正文、工具参数和认证头不落盘；响应只保留白名单错误字段及脱敏摘要。完整首轮通过仍不证明长历史、约 3 万 token 的压缩或公司数据访问也能成功。

本地离线验证执行 `bash scripts/auto_weekly4/check.sh --offline`，跳过真实模型连通性检查。离线测试使用临时 SQLite、模拟模型和 Console；不连接公司模型、SQL 或统计接口，不能代替内网真实报告验收。

### 工作与压缩使用独立模型

正常工作使用 `OPENAI_MODEL=qwen3.8-27B`；上下文摘要使用
`AUTO_WEEKLY4_COMPRESSION_MODEL=Qwen3-235B-A22B-Private`，共用接口和密钥。
压缩模型容量、超时、重试次数和间隔均在 `.env` 的 COMPRESSION_MODEL 参数组中配置。
触发阈值仍依据工作模型容量；章末 finish_chapter 不调用模型。
重启恢复原会话即可使用新压缩模型，不需要清除历史摘要。

`run.sh` 不执行模型预检。`bash scripts/auto_weekly4/check.sh --model-only`
检查工作模型协议和压缩模型结构化摘要，两者结果写入同一诊断文件的 models 字段。
`check.sh --offline` 跳过所有网络检查。换模型不能保证消除网关 504，需在内网执行真实预检。
