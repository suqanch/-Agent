"""按官方组件装配独立周报 Agent；--prepare-data 可在对话前准备材料。"""

import argparse
import asyncio
import json
import logging
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from agentscope.agent import Agent
from agentscope.app.storage import AsyncSQLAlchemyStorage, SessionConfig
from agentscope.console import launch_console
from agentscope.state import AgentState
from agentscope.tool import TaskCreate, TaskGet, TaskList, TaskUpdate, Toolkit
from agentscope.workspace import LocalWorkspace

from .actions import ActionTool, FixedActions, reject_links
from .boundary import (
    WORKSPACE_INSTRUCTIONS,
    PathView,
    SessionOffloader,
    WorkspaceBoundary,
    WorkspaceFormatter,
)
from .chapter_offload import ChapterResultOffloader
from .config import ROOT, load_settings, read_skill_scope, write_skill_scope
from .file_tools import file_tools
from .first_input import system_prompt
from .model import build_model
from .observability import (
    CompressionLoggingMiddleware,
    log_runtime_settings,
    session_logging,
    workspace_path,
)
from .session import SessionPersistenceMiddleware

logger = logging.getLogger(__name__)


async def build_agent(
    settings,
    workspace,
    state,
    persistence,
    env_file,
    *,
    diagnostic=False,
    host_actions=None,
    data_prepared=False,
):
    """官方 Agent/存储配合 app4 受控入口；绝不向模型注册任意 shell。"""
    skills = await workspace.list_skills()
    skill = next(s for s in skills if s.name == settings.skill_name)
    if host_actions is None:
        boundary = WorkspaceBoundary(workspace.workdir, skill.dir, state.session_id)
        view = PathView(workspace.workdir, env_file, settings.values)
        actions = FixedActions(boundary, view, settings)
    else:
        actions = host_actions
        boundary, view = actions.boundary, actions.view
    if not diagnostic and host_actions is None:
        actions.record_version(settings.skill_path)
    workspace.instructions = WORKSPACE_INSTRUCTIONS
    # 注册的是展示副本；真正执行仍使用宿主绑定的原 Skill 位置。
    skills = [replace(skill, dir=boundary.skill)]
    prompt = system_prompt(
        settings.scope, settings.skill_name, boundary.skill, data_prepared=data_prepared
    )
    model = build_model(settings, workdir=None if diagnostic else workspace.workdir)
    model.formatter = WorkspaceFormatter(
        view=view,
        input_types=model.formatter.input_types,
        message_format=settings.message_format,
    )

    compression_model = None
    try:
        compression_model = build_model(
            settings,
            workdir=None if diagnostic else workspace.workdir,
            role="compression",
            token_usage=getattr(model, "token_usage", None),
        )
        compression_model.formatter = WorkspaceFormatter(
            view=view,
            input_types=compression_model.formatter.input_types,
            message_format=settings.message_format,
        )
        state.permission_context.mode = settings.permission
        offloader = SessionOffloader(workspace, boundary)
        chapter_offloader = ChapterResultOffloader(
            boundary, offloader, settings.agent_id
        )
        tools = file_tools(boundary, view) + [
            # 官方任务工具使用同一个 AgentState，随现有会话保存/恢复。
            TaskCreate(),
            TaskGet(),
            TaskList(),
            TaskUpdate(),
            # 章末卸载在普通/准备模式都开放，不允许模型指定文件清单或路径。
            ActionTool(
                actions,
                analysis_only=data_prepared,
                chapter_offloader=chapter_offloader,
            ),
            # data=True：注册 WeeklyData，负责 collect / export / aggregate。
            # 宿主已准备数据时只开放 aggregate，避免模型重复取数。
            ActionTool(actions, data=True, analysis_only=data_prepared),
        ]
        return Agent(
            name=settings.agent_id,
            system_prompt=prompt,
            model=model,
            compression_model=compression_model,
            toolkit=Toolkit(tools=tools, skills_or_loaders=skills),
            state=state,
            offloader=offloader,
            middlewares=([persistence] if persistence is not None else [])
            + (
                [
                    CompressionLoggingMiddleware(
                        workspace_path(workspace.workdir, settings.compression_log_dir),
                        save_summary=settings.compression_save_summary,
                    )
                ]
                if settings.compression_log_enabled
                else []
            ),
            model_config=settings.model_config,
            context_config=settings.context_config,
            react_config=settings.react_config,
            injection_config=settings.injection_config,
        )
    except BaseException:
        try:
            await model.client.close()
        finally:
            if compression_model is not None:
                await compression_model.client.close()
        raise


async def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--no-ssh", dest="no_ssh", action="store_true", default=None)
    parser.add_argument("--ssh", dest="no_ssh", action="store_false", default=None)
    parser.add_argument("--check-config", action="store_true")
    parser.add_argument(
        "--prepare-data",
        action="store_true",
        help="进入模型对话前，由宿主完成初始化、取数和预处理",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--session", help="覆盖 .env 中的会话 ID")
    mode.add_argument(
        "--new-session", action="store_true", help="忽略 .env 会话 ID，新建会话"
    )
    mode.add_argument("--list-sessions", action="store_true")
    args = parser.parse_args(argv)
    if args.prepare_data and (args.check_config or args.list_sessions):
        parser.error("--prepare-data 不能与 --check-config 或 --list-sessions 合用")
    # 列举会话不需要模型或数据库凭据。
    settings = load_settings(
        args.env_file, args.no_ssh, require_model=not args.list_sessions
    )
    session_id = None if args.new_session else (args.session or settings.session_id)
    resuming = bool(session_id)
    if args.check_config:
        if args.list_sessions:
            parser.error("--check-config 不能与 --list-sessions 合用")
        print(json.dumps(settings.public(), ensure_ascii=False, indent=2))
        return
    settings.output.mkdir(parents=True, exist_ok=True)
    settings.sqlite.parent.mkdir(parents=True, exist_ok=True)
    async with AsyncSQLAlchemyStorage(
        f"sqlite+aiosqlite:///{settings.sqlite}"
    ) as storage:
        if args.list_sessions:
            for record in await storage.list_sessions(
                settings.user_id, settings.agent_id
            ):
                print(record.id, record.config.name, record.config.cwd)
            return
        if resuming:
            record = await storage.get_session(
                settings.user_id, settings.agent_id, session_id
            )
            if record is None:
                parser.error("会话不存在；使用 --list-sessions 查看 ID")
            directory = Path(record.config.cwd)
            if not directory.is_dir():
                parser.error("会话工作区不存在")
            reject_links(directory)
            scope = json.loads((directory / "scope.json").read_text())
            settings = replace(settings, scope=scope)
            state = record.state
            print(
                f"恢复状态：session={state.session_id}，"
                f"上下文消息数={len(state.context)}",
                flush=True,
            )

        else:
            session_id = uuid4().hex
            directory = settings.output / session_id
            directory.mkdir()
            (directory / "scope.json").write_text(
                json.dumps(settings.scope, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            state = AgentState(session_id=session_id)
            print(f"current state: \n {state}")
            record = await storage.upsert_session(
                settings.user_id,
                settings.agent_id,
                config=SessionConfig(
                    workspace_id=session_id,
                    cwd=str(directory),
                    name=settings.session_name_template.format(
                        start=settings.scope["AUTO_WEEKLY2_START_DATE"],
                        end=settings.scope["AUTO_WEEKLY2_END_DATE"],
                        account_id=settings.scope["AUTO_WEEKLY2_ACCOUNT_ID"],
                    ),
                ),
                state=state,
                session_id=session_id,
            )

            print(f"record:\n {record}")
        # 同一会话限一个进程使用，避免两个终端覆盖彼此状态。
        import fcntl

        with (directory / ".session.lock").open("a") as lock, ExitStack() as cleanup:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                parser.error("该会话已在另一个进程中运行")
            log_path = cleanup.enter_context(session_logging(settings, directory))
            print(f"运行日志：{log_path}")
            log_runtime_settings(settings, args.env_file, state, resuming=resuming)
            if not resuming:
                reject_links(settings.skill_path)
            async with LocalWorkspace(
                workdir=str(directory),
                workspace_id=record.config.workspace_id,
                skill_paths=[] if resuming else [str(settings.skill_path)],
                instructions=WORKSPACE_INSTRUCTIONS,
            ) as workspace:
                skills = await workspace.list_skills()
                skill = next(s for s in skills if s.name == settings.skill_name)
                config_path = Path(skill.dir) / "config.py"
                if not resuming:
                    write_skill_scope(config_path, settings.scope)
                elif read_skill_scope(config_path) != settings.scope:
                    parser.error("Skill 副本配置与会话范围不一致；未覆盖原文件")
                boundary = WorkspaceBoundary(
                    workspace.workdir, skill.dir, state.session_id
                )
                view = PathView(
                    workspace.workdir, args.env_file.resolve(), settings.values
                )
                actions = FixedActions(boundary, view, settings)
                # 在取数前记录本次副本版本；build_agent 复用同一个 actions。
                actions.record_version(settings.skill_path)
                if args.prepare_data:
                    print("开始准备数据；此阶段不调用 LLM。", flush=True)
                    try:
                        await actions.prepare_data()
                    except Exception as exc:  # noqa: BLE001 - 启动边界统一脱敏后停止
                        message = view.text(str(exc))
                        logger.error("宿主数据准备失败：%s", message)
                        raise RuntimeError(message) from None
                    print("数据准备完成，接下来进入分析写作对话。", flush=True)
                persistence = SessionPersistenceMiddleware(
                    storage, record.id, settings.user_id, settings.agent_id
                )
                agent = await build_agent(
                    settings,
                    workspace,
                    state,
                    persistence,
                    args.env_file.resolve(),
                    host_actions=actions,
                    data_prepared=args.prepare_data,
                )
                print(
                    f"会话：{record.id}\n工作区：{directory}\n输入生成指令；exit 或 Ctrl+D 退出，Ctrl+C 中断当前回复。"
                )
                try:
                    await launch_console(agent, **settings.console)
                finally:
                    try:
                        await persistence.save(agent)
                    finally:
                        try:
                            await agent.model.client.close()
                        finally:
                            await agent.compression_model.client.close()


if __name__ == "__main__":
    asyncio.run(main())
