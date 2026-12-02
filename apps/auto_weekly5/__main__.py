"""app5：打开会话工作区，装配 TeamPipeline 并启动交互控制台。"""

import argparse
import asyncio
import fcntl
import json
import logging
from dataclasses import replace
from pathlib import Path

from agentscope.app.storage import AsyncSQLAlchemyStorage
from agentscope.console import launch_console
from agentscope.workspace import LocalWorkspace

from .config import ROOT, load_settings
from .observability import session_logging
from .preparation import prepare_report_data
from .prompts import WEEKLY_WORKSPACE_INSTRUCTIONS
from .session import (
    SessionNotFound,
    SessionPersistenceMiddleware,
    open_or_create_session,
)
from .task_plan import initialize_fixed_tasks
from .team import build_team, close_agent_models
from .tracing import setup_telemetry

# python -m 时模块名为 __main__，仍接入 app5 的持久日志处理器。
logger = logging.getLogger("apps.auto_weekly5")


def write_json(path, value):
    """写入宿主自身的小型JSON文件；不属于周报业务工具。"""
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def read_json(path):
    """读取会话范围配置。"""
    return json.loads(path.read_text(encoding="utf-8"))


async def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--no-ssh", dest="no_ssh", action="store_true", default=None)
    parser.add_argument("--ssh", dest="no_ssh", action="store_false")
    parser.add_argument("--check-config", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--session")
    mode.add_argument("--new-session", action="store_true")
    mode.add_argument("--list-sessions", action="store_true")
    args = parser.parse_args(argv)
    settings = load_settings(args.env_file, args.no_ssh)
    if args.check_config:
        print(json.dumps(settings.public(), ensure_ascii=False, indent=2))
        return
    settings.output.mkdir(parents=True, exist_ok=True)
    settings.sqlite.parent.mkdir(parents=True, exist_ok=True)
    async with AsyncSQLAlchemyStorage(
        f"sqlite+aiosqlite:///{settings.sqlite}"
    ) as storage:
        if args.list_sessions:
            for row in await storage.list_sessions(settings.user_id, settings.agent_id):
                print(row.id, row.config.name, row.config.cwd)
            return
        requested_id = (
            None if args.new_session else (args.session or settings.session_id)
        )
        try:
            session = await open_or_create_session(
                storage,
                settings,
                requested_id,
            )
        except SessionNotFound:
            parser.error("会话不存在；使用 --list-sessions 查看")
        identity = session.session_id
        directory = session.workdir
        state = session.state
        resuming = session.resumed
        if resuming:
            scope_path = directory / "scope.json"
            if not scope_path.is_file():
                parser.error("会话缺少 scope.json")
            settings = replace(settings, scope=read_json(scope_path))
        else:
            write_json(directory / "scope.json", settings.scope)
        with (directory / ".session.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                parser.error("该 app5 会话已在运行")
            with session_logging(settings, directory):
                # 有效参数写日志和终端；values 含连接凭据，不能直接输出。
                logger.info(
                    "%s app5 会话：%s leader=%s worker=%s "
                    "leader_max_iters=%d worker_max_iters=%d timeout=%gs "
                    "model_retries=%d leader_context=%d worker_context=%d "
                    "format=%s scope=%s",
                    "恢复" if resuming else "新建",
                    identity,
                    settings.leader_model,
                    settings.worker_model,
                    settings.react_config.max_iters,
                    settings.worker_max_iters,
                    settings.client["timeout"],
                    settings.model["max_retries"],
                    settings.leader_context_tokens,
                    settings.worker_context_tokens,
                    settings.message_format,
                    json.dumps(settings.scope, ensure_ascii=False),
                )
                async with LocalWorkspace(
                    workdir=str(directory),
                    workspace_id=identity,
                    skill_paths=(
                        []
                        if resuming
                        else [
                            str(settings.report_skill_path),
                            str(settings.html_skill_path),
                        ]
                    ),
                    instructions=WEEKLY_WORKSPACE_INSTRUCTIONS,
                ) as workspace:
                    skills = await workspace.list_skills()
                    skill = next(
                        (s for s in skills if s.name == settings.report_skill_name),
                        None,
                    )
                    if skill is None:
                        parser.error("工作区缺少 V3 周报 Skill")
                    if not any(
                        candidate.name == settings.html_skill_name
                        for candidate in skills
                    ):
                        parser.error("工作区缺少 baoyu Markdown-to-HTML Skill")
                    config = Path(skill.dir) / "config.py"
                    expected = "".join(
                        f"{k} = {v!r}\n" for k, v in settings.scope.items()
                    )
                    if not resuming:
                        config.write_text(expected, encoding="utf-8")
                    print(
                        f"会话：{identity}\n工作区：{directory}",
                        flush=True,
                    )
                    persistence = SessionPersistenceMiddleware(
                        storage, identity, settings.user_id, settings.agent_id
                    )
                    telemetry = setup_telemetry(settings, identity, directory)
                    # Data collection and preprocessing are deterministic host
                    # work.  No model client or agent is constructed until the
                    # complete prepared handoff exists.
                    try:
                        _, index03, index05 = await prepare_report_data(
                            settings,
                            directory,
                            Path(skill.dir),
                        )
                    except BaseException:
                        if telemetry is not None:
                            telemetry.shutdown()
                        raise
                    try:
                        tasks_created = initialize_fixed_tasks(
                            state,
                            index03,
                            index05,
                            Path(skill.dir),
                        )
                        if tasks_created:
                            await storage.update_session_state(
                                user_id=settings.user_id,
                                agent_id=settings.agent_id,
                                session_id=identity,
                                state=state,
                            )
                            logger.info(
                                "宿主一次性初始化16项官方Task：session=%s",
                                identity,
                            )
                    except BaseException:
                        if telemetry is not None:
                            telemetry.shutdown()
                        raise
                    try:
                        team = await build_team(
                            settings,
                            workspace,
                            state,
                            persistence,
                            skill,
                        )
                    except BaseException:
                        if telemetry is not None:
                            telemetry.shutdown()
                        raise
                    try:
                        await persistence.save(team.leader)
                        print(
                            "数据已prepared且固定任务已就绪；"
                            "输入生成指令开始；"
                            "任务进度由官方Task工具保存；"
                            "exit 退出。",
                            flush=True,
                        )
                        await launch_console(team, **settings.console)
                    finally:
                        try:
                            await persistence.save(team.leader)
                        finally:
                            try:
                                await close_agent_models(team.leader)
                            finally:
                                if telemetry is not None:
                                    telemetry.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
