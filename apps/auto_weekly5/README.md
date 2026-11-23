# auto_weekly5

app5 使用 AgentScope 2.0.11 的 `TeamPipeline`、`LocalWorkspace` 和官方 Task
工具。宿主在构造模型前按 v2 Skill 的固定流程完成SSH统计接口、
只读SQL导出、charts和prepare，再一次性初始化16项官方Task。
app4 不参与 app5 运行。

Leader 和 Writer 默认使用 `Qwen3-235B-A22B-Private` 及 81920 token 上下文；
DataWorker 和 ConversationWorker 使用 `qwen3.8-27B` 及 30720 token 上下文。
每次 `TeamAssign` 都创建新 Worker Agent 和 AgentState，不把上一个任务的上下文
带入下一个任务。每个 Worker 最多完成一次上下文压缩；再次真正达到压缩
阈值时终止当前 Worker，交由 Leader 保留真实失败状态。

## 运行

从仓库根目录执行：

```bash
bash scripts/auto_weekly5/run.sh --check-config
bash scripts/auto_weekly5/run.sh --new-session
```

恢复会话：

```bash
bash scripts/auto_weekly5/run.sh --session <session-id>
```

`--list-sessions` 列出会话。会话范围从工作区的 `scope.json` 恢复；当前 `.env`
只提供运行参数。同一会话使用 `.session.lock` 防止两个进程同时运行。

## Agent 和工具

- Leader：LocalWorkspace 全部标准工具、按需使用的 Skill Viewer、
  `TaskGet`、`TaskList`、`TaskUpdate` 及 TeamPipeline 注册的
  `TeamAssign`。通常依据宿主已建立的Task执行，不每次全文读Skill。
- DataWorker：只注册`Read + Write`，分析结构化统计，写第 02 或 04 章。
- ConversationWorker：只注册`Read + Write`，每次只分析一个 03 或 05
  专题，写紧凑 JSON。
- Writer：只注册`Read + Write + Bash`，汇总 01、03、05、06 章；仅
  任务 16 运行 Skill 渲染脚本。

Worker 不注册`Glob`、`Grep`、`Edit`或Skill Viewer。LocalWorkspace使用周报
专用instructions，禁止盘点环境、创建README/Git/worktree/虚拟环境/
scratch；第一个工具调用必须读任务列出的第一个文件。app5不使用
自定义路径边界、`ActionTool`或`RenderTool`。

## 16 个任务

具体任务、owner、输入、输出和依赖统一存在 v2 Skill 的
`references/任务计划.md`：

1. 第 02 章；
2. 03 章五个专题（任务 2—6）；
3. 03 章汇总（任务 7）；
4. 第 04 章（任务 8）；
5. 05 章五个专题（任务 9—13）；
6. 05 章汇总（任务 14）；
7. 第 01 章（任务 15）；
8. 第 06 章并渲染（任务 16）。

16项任务及依赖由宿主在prepared验证后一次写入Leader `AgentState`并保存；
恢复会话时直接复用，不追加、补建或重建。Leader首先读取`TaskList`，任务开始前置为
`in_progress`，Leader 检查目标文件存在且非空后才置为 `completed`。

任务 16 由 Writer 写完 06 章后，通过 LocalWorkspace `Bash` 运行宿主
写入Task的`python "<skill.dir>/scripts/workflow.py" render --run-dir report`，然后检查 `report/report.md` 与
`report/report.html`。渲染能力因此跟随 Skill，不是 app5 硬编码工具。

第03章和第05章的所有专题均在Skill prepare阶段截为每专题最多10通，
同章内一通只分配给一个专题。

## 持久化和日志

`SessionPersistenceMiddleware` 将 Leader 的 AgentState（包括官方 Task 列表）写入 app5
的 SQLite。不再有 `TaskStore`、`TasksTool` 或 `logs/tasks.json`。

SQL聚合分析时间点固定在对应章节任务：宿主在模型启动前完成全部SQL与charts，
Skill的prepare只生成`prepared/SQL聚合分析/02.json`和`03.json`两份有界材料；
任务1和任务7分别读取。04继续只读接口统计，01和06复用章节，不读取完整
`chart_data`。新会话使用host-2任务计划；host-1旧会话保持原计划，不自动迁移。

`logs/run.log` 保留基本运行日志。Agent 挂载官方 `TracingMiddleware`；如需要
OpenTelemetry 已通过OTLP/HTTP导出到`AUTO_WEEKLY5_OTEL_ENDPOINT`，默认为
VS Code OpenTelemetry插件的`http://127.0.0.1:4318/v1/traces`。运行前需在插件
中启动receiver；进程退出时会flush已缓冲span。如果不需要导出，设置
`AUTO_WEEKLY5_TRACING_ENABLED=false`。

## 验证

```bash
bash scripts/auto_weekly5/check.sh --offline
bash scripts/auto_weekly5/check.sh --model-only
bash scripts/auto_weekly5/check.sh --model-only --role worker
```

离线检查不访问内网。模型预检只验证模型协议、工具往返及结构化输出，
不代表真实数据库、完整周报或长上下文已在当前机器验证。
