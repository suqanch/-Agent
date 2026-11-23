"""独立离线验证，不连接公司模型或数据库。"""

import asyncio
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import AsyncMock, patch

from dotenv import dotenv_values

from agentscope.app.storage import AsyncSQLAlchemyStorage, SessionConfig
from agentscope.message import ToolCallBlock, UserMsg
from agentscope.model import ChatUsage
from agentscope.state import AgentState
from agentscope.workspace import LocalWorkspace
from apps.auto_weekly4.__main__ import build_agent, main
from apps.auto_weekly4.config import ROOT, load_settings
from apps.auto_weekly4.data import aggregate, export_query
from apps.auto_weekly4.session import SessionPersistenceMiddleware

USER_ID = "local"
AGENT_ID = "auto_weekly4"

ENV = {
    **{
        k: v
        for k, v in dotenv_values(ROOT / ".env.example").items()
        if k.startswith("AUTO_WEEKLY4_")
    },
    "OPENAI_API_KEY": "offline",
    "OPENAI_BASE_URL": "https://offline.invalid/v1",
    "OPENAI_MODEL": "offline",
    "AUTO_WEEKLY2_ACCOUNT_ID": "test",
    "AUTO_WEEKLY2_START_DATE": "2026-11-02",
    "AUTO_WEEKLY2_END_DATE": "2026-11-09",
    "AUTO_WEEKLY2_TAG_ASR_SAMPLES": "10",
}


class Tests(unittest.IsolatedAsyncioTestCase):
    async def test_sqlite_roundtrip_and_middleware(self):
        with tempfile.TemporaryDirectory() as folder:
            url = f"sqlite+aiosqlite:///{folder}/test.db"
            state = AgentState(session_id="test")
            async with AsyncSQLAlchemyStorage(url) as storage:
                await storage.upsert_session(
                    USER_ID,
                    AGENT_ID,
                    SessionConfig(workspace_id="test", cwd=folder),
                    state,
                    "test",
                )
                mw = SessionPersistenceMiddleware(storage, "test", USER_ID, AGENT_ID)

                async def reply(**kwargs):
                    state.context.append(UserMsg(name="user", content="记住这个任务"))
                    yield "event"

                agent = type("Holder", (), {"state": state})()
                self.assertEqual(
                    [e async for e in mw.on_reply(agent, {}, reply)], ["event"]
                )
            async with AsyncSQLAlchemyStorage(url) as storage:
                record = await storage.get_session(USER_ID, AGENT_ID, "test")
                self.assertIn(
                    "记住这个任务", record.state.context[0].get_text_content()
                )
                self.assertEqual(record.config.cwd, folder)
                self.assertIsNone(
                    await storage.get_session(USER_ID, AGENT_ID, "missing")
                )

    async def test_save_on_error_and_cancel_preserve_original(self):
        for error in (ValueError("original"), asyncio.CancelledError()):
            storage = type("Store", (), {"update_session_state": AsyncMock()})()
            mw = SessionPersistenceMiddleware(storage, "test", USER_ID, AGENT_ID)

            async def reply(error=error, **kwargs):
                raise error
                yield

            with self.assertRaises(type(error)):
                async for _ in mw.on_reply(
                    type("Agent", (), {"state": AgentState()})(), {}, reply
                ):
                    pass
            storage.update_session_state.assert_awaited_once()
        storage.update_session_state.side_effect = RuntimeError("save failed")
        with self.assertLogs(level="ERROR"), self.assertRaises(asyncio.CancelledError):
            async for _ in mw.on_reply(
                type("Agent", (), {"state": AgentState()})(), {}, reply
            ):
                pass

    async def test_entry_resume_and_native_assembly(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, ENV, clear=True),
        ):
            output = Path(folder) / "outputs"
            captured = []

            async def console(agent, **kwargs):
                self.assertEqual(
                    kwargs,
                    {
                        "user_name": "user",
                        "verbosity": "debug",
                        "max_tool_result_lines": 20,
                    },
                )
                captured.append(agent)

                # 从实际入口的 Toolkit 调用任务工具，验证状态注入及 SQLite 恢复。
                async def task_tool(name, **fields):
                    chunks = [
                        chunk
                        async for chunk in agent.toolkit.call_tool(
                            ToolCallBlock(
                                id=f"task-{name}", name=name, input=json.dumps(fields)
                            ),
                            agent.state,
                        )
                    ]
                    self.assertEqual(chunks[-1].state, "success")
                    return chunks[-1]

                if len(captured) == 1:
                    await task_tool(
                        "TaskCreate", subject="继续05专题", description="完成未完专题"
                    )
                    await task_tool("TaskUpdate", task_id="1", status="in_progress")
                else:
                    self.assertEqual(len(agent.state.tasks_context.tasks), 1)
                    self.assertEqual(
                        agent.state.tasks_context.tasks[0].state, "in_progress"
                    )
                    result = await task_tool("TaskGet", task_id="1")
                    self.assertIn("继续05专题", result.content[0].text)
                    await task_tool("TaskUpdate", task_id="1", status="completed")
                    result = await task_tool("TaskList")
                    self.assertIn("completed", result.content[0].text)
                agent.state.context.append(UserMsg(name="user", content="继续报告"))
                self.assertEqual(agent.model.max_retries, 8)
                self.assertEqual(
                    agent.model.retry_delay, 10 if len(captured) == 2 else 15
                )
                self.assertEqual(agent.model.client.max_retries, 0)
                self.assertEqual(agent.state.permission_context.mode.value, "bypass")
                # 正式入口必须把累计计数接入会话工作区，恢复后继续累加并落日志。
                agent.model.token_usage.record(ChatUsage(10, 2, 0))

            with (
                patch.dict(
                    os.environ,
                    {
                        "AUTO_WEEKLY4_OUTPUT_DIR": str(output),
                        "AUTO_WEEKLY4_SQLITE_PATH": str(output / "sessions.sqlite3"),
                    },
                ),
                patch("apps.auto_weekly4.__main__.launch_console", console),
                redirect_stderr(io.StringIO()) as terminal,
            ):
                await main([])
                session = captured[0].state.session_id
                workdir = output / session
                original = (workdir / "scope.json").read_bytes()
                log_path = workdir / "logs/run.log"
                usage_path = workdir / "logs/token_usage.json"
                self.assertEqual(json.loads(usage_path.read_text())["total_tokens"], 12)
                self.assertIn("新建会话", log_path.read_text())
                with patch.dict(
                    os.environ,
                    {
                        "AUTO_WEEKLY2_ACCOUNT_ID": "changed",
                        "AUTO_WEEKLY4_SESSION_ID": session,
                        "AUTO_WEEKLY4_MODEL_TIMEOUT": "30",
                        "AUTO_WEEKLY4_MODEL_RETRY_SECONDS": "10",
                    },
                ):
                    # 恢复入口必须重新读取运行参数，终端与日志均展示有效值。
                    await main(["--session", session])
                    agent = captured[1]
                    self.assertEqual(agent.model.client.timeout, 30)
                    self.assertEqual(agent.model.retry_delay, 10)
                self.assertEqual(json.loads(usage_path.read_text())["total_tokens"], 24)
                self.assertIn("会话累计输入=20 输出=4 总计=24", log_path.read_text())
                for text in (terminal.getvalue(), log_path.read_text()):
                    self.assertIn("恢复会话", text)
                    self.assertIn("AUTO_WEEKLY4_MODEL_MAX_RETRIES=8", text)
                    self.assertIn("AUTO_WEEKLY4_MODEL_TIMEOUT=30", text)
                    self.assertIn("AUTO_WEEKLY4_MODEL_RETRY_SECONDS=10", text)
                    self.assertIn(
                        f"AUTO_WEEKLY4_CONTEXT_TOKENS={ENV['AUTO_WEEKLY4_CONTEXT_TOKENS']}",
                        text,
                    )
                    self.assertIn("AUTO_WEEKLY4_MAX_ITERS=200", text)
                    self.assertNotIn("OPENAI_API_KEY", text)
                    self.assertNotIn("OPENAI_BASE_URL", text)
                self.assertEqual((workdir / "scope.json").read_bytes(), original)
                self.assertEqual(len(captured[1].state.context), 2)
                await main(["--list-sessions"])
                with self.assertRaises(SystemExit):
                    await main(["--session", "missing"])

    async def test_official_retry_count(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, ENV, clear=True),
        ):
            settings = load_settings("/nonexistent")
            async with LocalWorkspace(
                workdir=folder, skill_paths=[str(ROOT / "skills/auto-weekly-report-v2")]
            ) as workspace:
                agent = await build_agent(
                    settings,
                    workspace,
                    AgentState(),
                    SessionPersistenceMiddleware(None, "test", USER_ID, AGENT_ID),
                    ROOT / ".env",
                )
                import httpx
                import openai

                failure = openai.RateLimitError(
                    "limited",
                    response=httpx.Response(
                        429, request=httpx.Request("POST", "https://offline.invalid")
                    ),
                    body={},
                )
                try:
                    with (
                        patch.object(
                            agent.model, "_call_api", AsyncMock(side_effect=failure)
                        ) as call,
                        patch(
                            "agentscope.model._base.asyncio.sleep", AsyncMock()
                        ) as sleep,
                    ):
                        with self.assertRaises(openai.RateLimitError):
                            await agent.model([UserMsg(name="user", content="test")])
                        self.assertEqual(call.await_count, 9)
                        self.assertEqual(sleep.await_count, 8)
                        self.assertTrue(
                            all(c.args == (15,) for c in sleep.call_args_list)
                        )
                    # 压缩走结构化输出入口，同样需要对超时重试 8 次。
                    timeout = openai.APITimeoutError(
                        request=httpx.Request("POST", "https://offline.invalid")
                    )
                    with (
                        patch.object(
                            agent.model, "_call_api", AsyncMock(side_effect=timeout)
                        ) as call,
                        patch(
                            "agentscope.model._base.asyncio.sleep", AsyncMock()
                        ) as sleep,
                    ):
                        with self.assertRaises(openai.APITimeoutError):
                            await agent.model.generate_structured_output(
                                [UserMsg(name="user", content="test")],
                                {"type": "object", "properties": {}},
                            )
                        self.assertEqual(call.await_count, 9)
                        self.assertEqual(sleep.await_count, 8)
                finally:
                    await agent.model.client.close()

    async def test_data_reuse_and_union(self):
        with tempfile.TemporaryDirectory() as folder:
            run = Path(folder)
            (run / "manifest.json").write_text(
                json.dumps({"queries": [{"key": "tag-001"}]})
            )
            target = run / "raw/tag-001/part-0001.jsonl"
            target.parent.mkdir(parents=True)
            target.write_text("existing\n")
            self.assertTrue(export_query(run, "tag-001", None)["reused"])
            with self.assertRaises(ValueError):
                export_query(run, "../other", None)
            (run / "model_inputs").mkdir()
            (run / "model_inputs/引用目录.json").write_text(
                json.dumps(
                    {
                        "topics": {
                            "a": [{"call_id": "1"}],
                            "b": [{"call_id": "1"}, {"call_id": "2"}],
                        }
                    }
                )
            )
            self.assertEqual(aggregate(run, ["a", "b"])["unique_calls"], 2)

    async def test_real_agent_native_workflow_and_sqlite(self):
        from agentscope.message import TextBlock, ToolCallBlock
        from agentscope.model import ChatResponse

        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, ENV, clear=True),
        ):
            root = Path(folder)
            async with AsyncSQLAlchemyStorage(
                f"sqlite+aiosqlite:///{root / 'state.db'}"
            ) as storage:
                state = AgentState(session_id="native")
                await storage.upsert_session(
                    USER_ID,
                    AGENT_ID,
                    SessionConfig(workspace_id="native", cwd=folder),
                    state,
                    "native",
                )
                async with LocalWorkspace(
                    workdir=str(root / "work"),
                    skill_paths=[str(ROOT / "skills/auto-weekly-report-v2")],
                ) as workspace:
                    skill = (await workspace.list_skills())[0]
                    (Path(skill.dir) / "config.py").write_text(
                        "".join(
                            f"{k} = {v!r}\n"
                            for k, v in load_settings("/nonexistent").scope.items()
                        )
                    )
                    run = root / "work/report"
                    replies = [
                        ChatResponse(
                            content=[
                                ToolCallBlock(
                                    id="init",
                                    name="WeeklyWorkflow",
                                    input=json.dumps({"action": "init"}),
                                )
                            ],
                            is_last=True,
                        ),
                        ChatResponse(
                            content=[
                                ToolCallBlock(
                                    id="read",
                                    name="Read",
                                    input=json.dumps(
                                        {"file_path": "report/manifest.json"}
                                    ),
                                )
                            ],
                            is_last=True,
                        ),
                        ChatResponse(
                            content=[TextBlock(text="初始化已完成")], is_last=True
                        ),
                    ]
                    agent = await build_agent(
                        load_settings("/nonexistent"),
                        workspace,
                        state,
                        SessionPersistenceMiddleware(
                            storage, "native", USER_ID, AGENT_ID
                        ),
                        ROOT / ".env",
                    )
                    try:
                        with patch.object(
                            agent.model, "_call_api", AsyncMock(side_effect=replies)
                        ):
                            events = [
                                event
                                async for event in agent.reply_stream(
                                    UserMsg(name="user", content="离线初始化")
                                )
                            ]
                        self.assertTrue((run / "manifest.json").exists())
                        self.assertFalse(
                            any(
                                getattr(e, "type", "") == "REQUIRE_USER_CONFIRM"
                                for e in events
                            )
                        )
                        saved = await storage.get_session(USER_ID, AGENT_ID, "native")
                        self.assertIn(
                            "初始化已完成", saved.state.context[-1].get_text_content()
                        )
                    finally:
                        await agent.model.client.close()

    async def test_env_configuration_reaches_official_components(self):
        changes = {
            "AUTO_WEEKLY4_PERMISSION_MODE": "default",
            "AUTO_WEEKLY4_CONTEXT_TRIGGER_RATIO": "0.6",
            "AUTO_WEEKLY4_CONTEXT_RESERVE_RATIO": "0.3",
            "AUTO_WEEKLY4_CONTEXT_BUFFER_RATIO": "0.1",
            "AUTO_WEEKLY4_TOOL_RESULT_LIMIT": "1234",
            "AUTO_WEEKLY4_COMPRESSION_TOOL_ENABLED": "false",
            "AUTO_WEEKLY4_MAX_ITERS": "12",
            "AUTO_WEEKLY4_STRUCTURED_OUTPUT_GRACE_ITERS": "2",
            "AUTO_WEEKLY4_STOP_ON_REJECT": "false",
            "AUTO_WEEKLY4_TIMEZONE": "UTC",
            "AUTO_WEEKLY4_PARALLEL_TOOL_CALLS": "true",
            "AUTO_WEEKLY4_MODEL_STREAM": "true",
            "AUTO_WEEKLY4_NO_SSH": "true",
            "AUTO_WEEKLY4_CONSOLE_VERBOSITY": "quiet",
            "AUTO_WEEKLY4_CONSOLE_MAX_TOOL_RESULT_LINES": "none",
        }
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, ENV | changes, clear=True),
        ):
            settings = load_settings("/nonexistent")
            self.assertTrue(settings.no_ssh)
            self.assertFalse(load_settings("/nonexistent", no_ssh=False).no_ssh)
            self.assertEqual(settings.console["verbosity"], "quiet")
            self.assertIsNone(settings.console["max_tool_result_lines"])
            async with LocalWorkspace(
                workdir=folder, skill_paths=[str(settings.skill_path)]
            ) as workspace:
                agent = await build_agent(
                    settings,
                    workspace,
                    AgentState(),
                    SessionPersistenceMiddleware(None, "test", USER_ID, AGENT_ID),
                    ROOT / ".env",
                )
                try:
                    self.assertEqual(
                        agent.state.permission_context.mode.value, "default"
                    )
                    self.assertEqual(agent.context_config.trigger_ratio, 0.6)
                    self.assertEqual(agent.context_config.tool_result_limit, 1234)
                    self.assertFalse(agent.context_config.compression_tool_enabled)
                    self.assertEqual(agent.react_config.max_iters, 12)
                    self.assertFalse(agent.react_config.stop_on_reject)
                    self.assertTrue(agent.model.stream)
                finally:
                    await agent.model.client.close()

    async def test_required_env_and_invalid_configuration(self):
        with patch.dict(os.environ, ENV, clear=True):
            del os.environ["AUTO_WEEKLY4_MODEL_MAX_RETRIES"]
            with self.assertRaisesRegex(ValueError, "AUTO_WEEKLY4_MODEL_MAX_RETRIES"):
                load_settings("/nonexistent")
        for key, value in [
            ("PERMISSION_MODE", "invalid"),
            ("MODEL_STREAM", "yes"),
            ("MODEL_RETRY_SECONDS", "nan"),
            ("CONSOLE_VERBOSITY", "verbose"),
        ]:
            with (
                self.subTest(key=key),
                patch.dict(
                    os.environ, ENV | {"AUTO_WEEKLY4_" + key: value}, clear=True
                ),
                self.assertRaises(ValueError),
            ):
                load_settings("/nonexistent")

    async def test_network_accessories_use_env_without_network(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock

        from apps.auto_weekly4.data import Notices
        from apps.auto_weekly4.database import connection
        from apps.auto_weekly4.statistics import collect_statistics

        values = ENV | {
            "AUTO_WEEKLY4_STATISTICS_API_ROOT": "http://offline.invalid/custom",
            "AUTO_WEEKLY4_HTTP_TIMEOUT": "42",
            "AUTO_WEEKLY4_MYSQL_CONNECT_TIMEOUT": "17",
            "SSH_HOST": "offline.invalid",
            "SSH_USER": "offline",
            "SSH_PORT": "1234",
            "MYSQL_HOST": "offline.invalid",
            "MYSQL_PORT": "3307",
            "MYSQL_USER": "offline",
            "MYSQL_PASSWORD": "offline",
            "MYSQL_DATABASE": "offline",
            "MYSQL_SSL": "false",
        }
        process = SimpleNamespace(
            returncode=0,
            communicate=AsyncMock(
                return_value=(b'{"ok":true}\n__WEEKLY_HTTP_STATUS__=200', b"")
            ),
        )
        with (
            tempfile.TemporaryDirectory() as folder,
            patch(
                "apps.auto_weekly4.statistics.asyncio.create_subprocess_exec",
                AsyncMock(return_value=process),
            ) as create,
        ):
            result = await collect_statistics(
                values, Notices(values), "{}", "overview", Path(folder)
            )
            self.assertEqual(json.loads(Path(result["path"]).read_text()), {"ok": True})
            command = create.call_args.args
            self.assertIn("1234", command)
            self.assertIn("http://offline.invalid/custom/overview", command[-1])
            self.assertIn("--max-time 42.0", command[-1])
        with patch(
            "apps.auto_weekly4.database.pymysql.connect", MagicMock()
        ) as connect:
            with connection(SimpleNamespace(values=values, no_ssh=True)):
                pass
            self.assertEqual(connect.call_args.kwargs["connect_timeout"], 17)
            self.assertEqual(connect.call_args.kwargs["port"], 3307)

    async def test_compression_hook_and_env_switch(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, ENV, clear=True),
        ):
            settings = load_settings("/nonexistent")
            async with LocalWorkspace(
                workdir=folder, skill_paths=[str(settings.skill_path)]
            ) as workspace:
                agent = await build_agent(
                    settings,
                    workspace,
                    AgentState(),
                    SessionPersistenceMiddleware(None, "test", USER_ID, AGENT_ID),
                    ROOT / ".env",
                )

                async def implementation(**kwargs):
                    agent.state.summary = "通过官方压缩钩子生成的摘要"

                try:
                    with (
                        patch.object(
                            agent,
                            "_compress_context_impl",
                            AsyncMock(side_effect=implementation),
                        ),
                        self.assertLogs("apps.auto_weekly4.observability") as logs,
                    ):
                        await agent.compress_context()
                    self.assertIn("压缩成功", "\n".join(logs.output))
                    self.assertEqual(
                        (
                            Path(folder)
                            / settings.compression_log_dir
                            / "001-summary.md"
                        ).read_text(),
                        agent.state.summary,
                    )
                finally:
                    await agent.model.client.close()
                with patch.dict(
                    os.environ, {"AUTO_WEEKLY4_COMPRESSION_LOG_ENABLED": "false"}
                ):
                    disabled = load_settings("/nonexistent")
                agent = await build_agent(
                    disabled,
                    workspace,
                    AgentState(),
                    SessionPersistenceMiddleware(None, "test", USER_ID, AGENT_ID),
                    ROOT / ".env",
                )
                try:
                    self.assertEqual(len(agent._compress_context_middlewares), 0)
                finally:
                    await agent.model.client.close()
