# app5 重构 TODO

## 总原则

- app5 与 app4 完全独立，不再从 `apps.auto_weekly4` 导入实现。
- 只保留 `TeamPipeline` 编排，不引入 SOP/GoalPipeline。
- 一次只修改一个点；未进入当前步骤的模块先不动。
- 业务取数、预处理和报告规则属于 V3 周报 Skill，HTML 转换由同级
  `baoyu-markdown-to-html` Skill 提供；应用只负责运行环境与 Agent 装配。

## 待处理项目

1. 简化 `main`、session 与 workspace 装配。**已实施。**
2. `config` 只读取 env 并构造模型/运行参数。**已实施最小版本。**
3. 保留并简化 `model.py`。**已实施。**
4. 业务口径与脚本归入Skill；app5宿主在模型启动前固定执行取数、
   charts和prepare，失败时不构造Team。**已实施。**
5. Leader/Worker 都使用同一 LocalWorkspace，角色规则放入 Markdown prompt。
   **已按“不额外做路径边界”实施。**
6. 删除自定义 `TaskStore/TasksTool/logs/tasks.json`；宿主一次初始化官方
   `Task`，Agent只使用`TaskGet/List/Update`。**已实施。**
7. 将 Python 内嵌 prompt 改为 app 下的 Markdown 文本。**已实施。**
8. 保留 `message_format.py` 的空工具参数兼容补丁。**已在 app5 独立实现。**
9. 保留简单 `run.log`，Agent 接入官方 `TracingMiddleware`。
   **provider/exporter 尚未配置，留作后续单独步骤。**
10. 保留 `preflight.py`。**已脱离 app4。**

## 后续分析能力（2026-11-20新增，暂不实施）

1. **P0：确定SQL聚合表的分析时点。** 先决定聚合结果是在章节任务中按章提供，
   还是六章完成后统一分析；同时明确SQL仅绘图与SQL参与经营判断的边界。具体展示
   当前收敛规则见V3 Skill的`references/chart-design-guide.md`与
   `references/markdown-contract.md`。
2. **Explorer自主探索。** 为app5增加受控Explorer，允许围绕章节已发现的经营含义、
   行动方向和待验证问题执行只读SQL探索；需先限制数据源、查询次数、扫描范围、
   超时、结果行数、引用与审计，不能把任意SQL执行权限直接交给Writer。
3. **上周对比选项。** 在scope中增加可选对比周期，分别保存本周与上周口径、快照
   时间和缺失状态；只有账号、过滤条件、接口／SQL口径可比时才生成环比结论，缺少
   对照时不把当前值写成上升或下降。

## 01：main、session 与 workspace

### 文档结论

AgentScope 2.0.11 的 `TeamPipeline` 构造参数只有 `leader`、`members` 和
`reset_members`，没有 `workspace` 参数。Workspace 应配置在 Agent 层：

- 用 `await workspace.list_tools()` 取得基于该工作区后端的工具；
- 把工具交给各 Agent 的 `Toolkit`；
- 把 `workspace` 作为 Agent 的 `offloader`；
- 最后把这些 Agent 装入 `TeamPipeline`。

因此，“team 设置 workspace”准确地说是：**TeamPipeline 中的 Leader 和各
Worker 都要明确绑定同一个 workspace 的资源；不是把 workspace 传给
`TeamPipeline(...)`。**

### 重构前 app5 怎么做

当前 `__main__.py` 创建一个会话级 `LocalWorkspace`，再把它传给
`build_team(...)`。`build_team` 没有直接使用 `workspace.list_tools()`：

- Leader 使用 app4 的 `file_tools(LeaderBoundary(...))`；
- Worker 使用 app4 的 `file_tools(TaskBoundary(...))`；
- Leader/Worker 都使用 app4 的 `SessionOffloader(workspace, boundary)`；
- `TeamPipeline` 最终只接收已经装配好的 Leader 和成员。

这个结构能工作，但 workspace、权限边界和 app4 实现缠在了一起。

### 简化目标

`main` 只做四件事：

1. 读取配置；
2. 打开或创建 session，并确保工作目录存在；
3. 打开一个会话级 `LocalWorkspace`；
4. 创建 team 并启动 console。

session 阶段不再检查：

- Skill 哈希或版本是否变化；
- 会话内 Skill 配置是否等于当前 env；
- app4 prepared 数据是否可导入；
- app4 运行状态。

### 伪代码

```python
@dataclass
class SessionContext:
    session_id: str
    workdir: Path
    state: AgentState
    resumed: bool


async def open_or_create_session(storage, settings, requested_id):
    """只处理 session 记录和工作目录，不检查 Skill 版本。"""
    if requested_id:
        record = await storage.get_session(
            settings.user_id,
            settings.agent_id,
            requested_id,
        )
        if record is None:
            raise SessionNotFound(requested_id)

        workdir = Path(record.config.cwd)
        workdir.mkdir(parents=True, exist_ok=True)
        return SessionContext(
            session_id=requested_id,
            workdir=workdir,
            state=record.state,
            resumed=True,
        )

    session_id = uuid4().hex
    workdir = settings.output / session_id
    workdir.mkdir(parents=True, exist_ok=False)
    state = AgentState(session_id=session_id)

    await storage.upsert_session(
        settings.user_id,
        settings.agent_id,
        SessionConfig(
            workspace_id=session_id,
            cwd=str(workdir),
            name=settings.session_name,
        ),
        state,
        session_id,
    )
    return SessionContext(session_id, workdir, state, resumed=False)


async def main(argv=None):
    args = parse_args(argv)
    settings = load_settings(args.env_file)

    async with open_storage(settings.sqlite) as storage:
        session = await open_or_create_session(
            storage,
            settings,
            args.session,
        )

        # 新 session 同时装入V3周报Skill和HTML Skill；恢复时检查两者都存在。
        skill_paths = [] if session.resumed else [
            str(settings.report_skill_path),
            str(settings.html_skill_path),
        ]

        async with LocalWorkspace(
            workdir=str(session.workdir),
            workspace_id=session.session_id,
            skill_paths=skill_paths,
        ) as workspace:
            team = await build_team(
                settings=settings,
                state=session.state,
                workspace=workspace,
                storage=storage,
            )
            await launch_console(agent=team)
```

`build_team` 下一步应按下面的关系装配；Leader/Worker 的不同权限放到第 5 点再处理：

```python
async def build_team(settings, state, workspace, storage):
    workspace_tools = await workspace.list_tools()

    leader = Agent(
        ...,
        toolkit=build_leader_toolkit(workspace_tools),
        offloader=workspace,
    )
    workers = [
        Agent(
            ...,
            toolkit=build_worker_toolkit(workspace_tools),
            offloader=workspace,
        ),
    ]

    return TeamPipeline(
        leader=leader,
        members=[TeamMember(agent=worker, description=...) for worker in workers],
        reset_members=True,
    )
```

### 本步骤明确不做

- 不开始拆 `config.py`、`model.py` 或 `team.py`；
- 不处理 Leader/Worker 具体文件权限；
- 不判断是否删除 `TaskStore`；
- 不修改周报 Skill 的业务取数口径。

app4 prepared 导入兼容层已经删除：app5 不再提供 `--import-prepared`，也不再
依赖 `import_prepared.py` 或旧会话来源锁。

后续决策已改为：main在构造模型前调用宿主`prepare_report_data()`；
已存在的原始结果和prepared交接会被复用，不由模型反复取数或预处理。

## 02：config 最小版本

- `.env` 和 `.env.example` 已删除 app3、app4、Embedding、旧报告预算参数及
  app5 不再使用的 `OPENAI_MODEL`。
- 保留 app5 当前确实使用的 OpenAI 连接、SSH/MySQL 连接，以及V3 Skill
  约定的四个 `AUTO_WEEKLY3_*` 报告范围字段。
- `load_settings()` 只读取一次 env 并直接构造 `Settings`；不再接受
  `require_model`、`require_scope` 或外部 `scope`。
- 暂时不做缺失值、日期范围、正数、枚举值等主动校验；类型构造失败直接上抛。
- `actions.py` 及 app4 配置别名已删除。

### Worker 上下文约定

- 一个周报 session 对应一个 `LocalWorkspace`，Leader 与所有 Worker 共享它。
- 每个 Worker 使用独立 `AgentState.session_id`，卸载目录互不覆盖。
- Worker 完成后不把完整上下文交给下一任务；最终短回复返回 Leader。
- 报告产物是后续任务的事实来源；Offloader 文件只用于压缩后的定点回查和调试。
- 当前步骤仅确认约定，Worker 生命周期将在重构 `team.py` 时实现。
