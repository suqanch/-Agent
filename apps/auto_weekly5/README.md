# auto_weekly5

app5 使用 AgentScope 2.0.11 的 `TeamPipeline`、`LocalWorkspace` 和官方 Task
工具。运行时固定装载 `auto-weekly-report-v3-online` 与
`baoyu-markdown-to-html` 两个 Skill。宿主在构造模型前完成SSH统计接口、
只读SQL导出、图表数据标准化和prepare，再一次性初始化16项官方Task。
app4 不参与 app5 运行。

Leader 和 Writer 默认使用 `Qwen3-235B-A22B-Private` 及 81920 token 上下文；
DataWorker 和 ConversationWorker 使用 `qwen3.8-27B` 及 30720 token 上下文。
所有 Agent 的上下文摘要都显式使用独立的 Leader 模型客户端，压缩请求与
推理请求一样遵循`AUTO_WEEKLY5_MODEL_STREAM`；两个模型客户端会分别释放。成员的模型档位、压缩档位、工具集合、
权限覆盖和职责集中定义在 `team.py` 的 `MemberSpec` 中。
每次 `TeamAssign` 都创建新 Worker Agent 和 AgentState，不把上一个任务的上下文
带入下一个任务。每个 Worker 最多完成一次上下文压缩；再次真正达到压缩
阈值时终止当前 Worker，交由 Leader 保留真实失败状态。

## 完整启动（包含 MLflow）

MLflow 是独立服务，不由 `run.sh` 自动启动。App5 通过 OTLP/HTTP 把 trace
发送给 MLflow，因此需要 MLflow 3.6.0 或更高版本。首次使用时，在 conda
`base` 环境安装一次：

```bash
conda activate base
python -m pip install "mlflow>=3.6"
```

后续每次运行使用两个终端，并都从仓库根目录开始。

终端一启动 MLflow。将工作目录切到 `outputs/mlflow`，可使 SQLite 数据库和
artifact 都保存在该目录，而不是散落在仓库根目录：

```bash
conda activate base
mkdir -p outputs/mlflow
cd outputs/mlflow
mlflow server --host 127.0.0.1 --port 5000
```

保持终端一运行。终端二先确认服务可用：

```bash
curl -fsS http://127.0.0.1:5000/health
```

返回 `OK` 后，检查 `.env` 至少包含：

```dotenv
AUTO_WEEKLY5_TRACING_ENABLED=true
AUTO_WEEKLY5_OTEL_FILE_DIR=logs/otel
AUTO_WEEKLY5_MLFLOW_TRACKING_URI=http://127.0.0.1:5000
AUTO_WEEKLY5_MLFLOW_EXPERIMENT_ID=0
```

`AUTO_WEEKLY5_MLFLOW_EXPERIMENT_ID` 必须是 MLflow 中已经存在的数字 ID。
全新的 MLflow 数据库可直接使用默认 Experiment `0`；如需独立 Experiment，
先在 <http://127.0.0.1:5000> 创建，再把其 ID 写入 `.env`。URI 和 Experiment
ID 必须同时配置或同时留空。

终端二启动 App5：

```bash
bash scripts/auto_weekly5/run.sh --check-config
bash scripts/auto_weekly5/run.sh --new-session
```

`--check-config` 只检查本地配置，不代替上面的 MLflow `/health` 检查。若需要在
正式运行前验证模型连接，可额外执行：

```bash
bash scripts/auto_weekly5/check.sh --model-only
```

新会话启动后，控制台会输出 Session ID 和工作目录。运行期间可同时查看：

- MLflow UI：<http://127.0.0.1:5000>，进入对应 Experiment 的 Traces；
- 应用日志：`outputs/auto_weekly5/<session-id>/logs/run.log`；
- 本地 trace：`outputs/auto_weekly5/<session-id>/logs/otel/traces.jsonl`；
- 本地 OTEL log：`outputs/auto_weekly5/<session-id>/logs/otel/logs.jsonl`。

恢复会话不会创建新的 Session ID，而是继续追加该 Session 的本地文件，并在
MLflow 中继续使用同一个 `session.id`：

```bash
bash scripts/auto_weekly5/run.sh --session <session-id>
```

`--list-sessions` 列出会话。会话范围从工作区的 `scope.json` 恢复；当前 `.env`
只提供运行参数。同一会话使用 `.session.lock` 防止两个进程同时运行。结束时先
正常退出 App5，等待 trace 和 log flush，再在终端一按 `Ctrl+C` 停止 MLflow。

## Agent 和工具

- Leader：LocalWorkspace 全部标准工具、按需使用的 Skill Viewer、
  `TaskGet`、`TaskList`、`TaskUpdate` 及 TeamPipeline 注册的
  `TeamAssign`。通常依据宿主已建立的Task执行，不每次全文读Skill。
- DataWorker：注册`Read + Write + Bash`，分析结构化统计，写第 02 或 04 章，并按Task命令构建章节HTML。
- ConversationWorker：只注册`Read + Write`，每次只分析一个 03 或 05
  专题，写紧凑 JSON。
- Writer：只注册`Read + Write + Bash`，汇总 01、03、05、06 章；每章立即构建独立HTML，任务16再构建完整报告。

Worker 不注册`Glob`、`Grep`、`Edit`或Skill Viewer。LocalWorkspace使用周报
专用instructions，禁止盘点环境、创建README/Git/worktree/虚拟环境/
scratch；第一个工具调用必须读任务列出的第一个文件。app5不使用
自定义路径边界、`ActionTool`或`RenderTool`。

## 16 个任务

具体任务、owner、输入、输出和依赖由宿主根据当前 Skill 版本生成，业务顺序仍与 Skill 的
`references/任务计划.md`：

1. 第 02 章；
2. 03 章五个专题（任务 2—6）；
3. 03 章汇总（任务 7）；
4. 第 04 章（任务 8）；
5. 05 章五个专题（任务 9—13）；
6. 05 章汇总（任务 14）；
7. 第 01 章（任务 15）；
8. 第 06 章并构建完整报告（任务 16）。

16项任务及依赖由宿主在prepared验证后一次写入Leader `AgentState`并保存；
恢复会话时直接复用，不追加、补建或重建。Leader首先读取`TaskList`，任务开始前置为
`in_progress`，Leader 检查目标文件存在且非空后才置为 `completed`。

章节任务写完Markdown后，通过 LocalWorkspace `Bash`运行Task中的
`build-chapter`，生成`report/html/chapters/NN.html`。任务16运行`build-report`
和`validate-report`，再检查`report/report.md`、`report/report.html`及验证结果。
App5只接受`auto-weekly-report-v3-host-2`计划；旧计划会话需新建V3会话，
不会在恢复时静默迁移或混用旧渲染流程。

第03章和第05章的所有专题均在Skill prepare阶段截为每专题最多10通，
同章内一通只分配给一个专题。

## 持久化和日志

`SessionPersistenceMiddleware` 将 Leader 的 AgentState（包括官方 Task 列表）写入 app5
的 SQLite。不再有 `TaskStore`、`TasksTool` 或 `logs/tasks.json`。

SQL聚合分析时间点固定在对应章节任务：宿主在模型启动前完成全部SQL与charts数据标准化，
Skill的prepare只生成`prepared/SQL聚合分析/02.json`和`03.json`两份有界材料；
任务1和任务7分别读取。04继续只读接口统计，01和06复用章节，不读取完整
`chart_data`。App5会把已分配图表拆成`prepared/章节图表/NN/`下的单图JSON，
章节任务只读自己的图表数据和固定规格。所有新会话统一使用
`auto-weekly-report-v3-host-2`计划。

`logs/run.log` 保留应用及AgentScope运行日志，包括上下文压缩开始和完成记录。
宿主还会将TeamPipeline事件流转为结构化`agent_event`日志：INFO包含Leader和
临时Worker的reply/model/tool开始、结束、耗时、token、tool执行状态、
text/thinking/data块边界和官方Task计数。delta流不按token逐条记录，而在
对应的end事件记录总长度。日志不复制模型正文、工具参数或工具输出，
只记录长度与状态。

达到阈值并进入自动上下文压缩时，App5会额外创建一个
`execute_tool CompressContext` Span，因此MLflow按TOOL展示；未来由模型主动调用
官方`CompressContext`工具时，则复用官方工具Span，不重复创建。Span记录统一的
模型`count_tokens()`口径，包括压缩前后、移除部分、保留部分、摘要和节省token，
并按message/block ID列出被移除部分，但不复制原文到`run.log`。原始移除内容继续
由LocalWorkspace写入`sessions/<agent-session-id>/context.jsonl`，摘要另存到
`AUTO_WEEKLY5_COMPRESSION_LOG_DIR/<agent>/<agent-session-id>/NNN-summary.md`；
默认根目录为`logs/compression`。

Agent 挂载官方 `TracingMiddleware`。App5不依赖Docker或Collector，而是直接将
OpenTelemetry trace和Python log以JSON Lines追加到当前Session目录内的
`AUTO_WEEKLY5_OTEL_FILE_DIR`，默认为`logs/otel/traces.jsonl`和
`logs/otel/logs.jsonl`。新Session使用新文件，恢复同一Session时继续追加。
每个Span都写入标准`session.id`属性，MLflow会将其映射为
`mlflow.trace.session`，用于在Experiment内按Session分组Trace。
如果`AUTO_WEEKLY5_MLFLOW_TRACKING_URI`和
`AUTO_WEEKLY5_MLFLOW_EXPERIMENT_ID`同时非空，trace还会通过OTLP/HTTP
发送到`<tracking-uri>/v1/traces`，并使用指定的MLflow Experiment。
MLflow Server只接收trace；Python log仍只写入本地`logs.jsonl`。
App5进程退出时会flush已缓冲的span和log并关闭文件。如果不需要保存，设置
`AUTO_WEEKLY5_TRACING_ENABLED=false`会同时关闭两种信号。

## 验证

```bash
bash scripts/auto_weekly5/check.sh --offline
bash scripts/auto_weekly5/check.sh --model-only
bash scripts/auto_weekly5/check.sh --model-only --role worker
```

离线检查不访问内网。模型预检只验证模型协议、工具往返及结构化输出，
不代表真实数据库、完整周报或长上下文已在当前机器验证。
