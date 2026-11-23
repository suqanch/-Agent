"""压缩诊断和日志生命周期验证，不调用模型网络。"""

import asyncio
import logging
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from agentscope import logger as official_logger
from agentscope.message import UserMsg
from agentscope.state import AgentState
from apps.auto_weekly4.observability import (
    CompressionLoggingMiddleware,
    session_logging,
)


class ObservabilityTests(unittest.IsolatedAsyncioTestCase):
    async def test_compression_waiting_stops_after_success_error_or_cancel(self):
        real_sleep = asyncio.sleep
        for error in (None, RuntimeError("failed"), asyncio.CancelledError()):
            waiting_logged = asyncio.Event()
            waiting_tasks = []

            async def fast_sleep(seconds, waiting_tasks=waiting_tasks):
                self.assertEqual(seconds, 10)
                waiting_tasks.append(asyncio.current_task())
                await real_sleep(0)

            def capture(message, *args, waiting_logged=waiting_logged):
                if "压缩仍在处理" in message:
                    waiting_logged.set()

            async def compress(error=error, waiting_logged=waiting_logged, **kwargs):
                await asyncio.wait_for(waiting_logged.wait(), timeout=1)
                if error is not None:
                    raise error

            middleware = CompressionLoggingMiddleware("/unused", save_summary=False)
            agent = SimpleNamespace(state=AgentState(session_id="waiting-test"))
            with (
                patch("apps.auto_weekly4.observability.asyncio.sleep", fast_sleep),
                patch("apps.auto_weekly4.observability.logger.info", side_effect=capture),
                patch("apps.auto_weekly4.observability.logger.warning"),
                patch("apps.auto_weekly4.observability.logger.exception"),
            ):
                if error is None:
                    await middleware.on_compress_context(agent, {}, compress)
                else:
                    with self.assertRaises(type(error)):
                        await middleware.on_compress_context(agent, {}, compress)
                self.assertTrue(waiting_logged.is_set())
                self.assertTrue(waiting_tasks)
                self.assertTrue(all(task.done() for task in waiting_tasks))

    async def test_official_and_application_logs_append_and_cleanup(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = SimpleNamespace(log_level="INFO", log_file="logs/run.log")
            saved = official_logger.handlers[:]
            for number in (1, 2):
                with session_logging(settings, folder) as path:
                    official_logger.info("framework-%d", number)
                    logging.getLogger("apps.auto_weekly4.session").error(
                        "save-error-%d", number
                    )
                self.assertEqual(official_logger.handlers, saved)
            text = path.read_text()
            for value in ("framework-1", "framework-2", "save-error-1", "save-error-2"):
                self.assertEqual(text.count(value), 1)
            self.assertEqual(path, Path(folder) / "logs/run.log")

    async def test_compression_success_skip_resume_and_disabled_summary(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            agent = SimpleNamespace(
                state=AgentState(
                    session_id="test", context=[UserMsg(name="user", content="old")]
                )
            )

            async def compress(**kwargs):
                agent.state.summary = "压缩摘要"
                agent.state.context = []

            middleware = CompressionLoggingMiddleware(directory, save_summary=True)
            with self.assertLogs(
                "apps.auto_weekly4.observability", level="INFO"
            ) as logs:
                await middleware.on_compress_context(agent, {}, compress)
            self.assertEqual((directory / "001-summary.md").read_text(), "压缩摘要")
            self.assertIn("messages=1->0", "\n".join(logs.output))
            with self.assertLogs(
                "apps.auto_weekly4.observability", level="DEBUG"
            ) as logs:
                await middleware.on_compress_context(agent, {}, compress)
            self.assertIn("压缩跳过", "\n".join(logs.output))
            self.assertNotIn("压缩成功", "\n".join(logs.output))
            agent.state.context = [UserMsg(name="user", content="new")]
            # 模拟恢复后重新构造中间件，序号不能覆盖旧摘要。
            await CompressionLoggingMiddleware(
                directory, save_summary=True
            ).on_compress_context(agent, {}, compress)
            self.assertTrue((directory / "002-summary.md").exists())
            agent.state.context = [UserMsg(name="user", content="new")]
            await CompressionLoggingMiddleware(
                directory, save_summary=False
            ).on_compress_context(agent, {}, compress)
            self.assertEqual(len(list(directory.glob("*-summary.md"))), 2)

    async def test_failure_cancel_and_attachment_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            middleware = CompressionLoggingMiddleware(folder, save_summary=True)
            agent = SimpleNamespace(state=AgentState())
            for error in (RuntimeError("summary failed"), asyncio.CancelledError()):

                async def fail(error=error, **kwargs):
                    raise error

                with (
                    self.assertLogs("apps.auto_weekly4.observability") as logs,
                    self.assertRaises(type(error)),
                ):
                    await middleware.on_compress_context(agent, {}, fail)
                self.assertNotIn("压缩成功", "\n".join(logs.output))

            async def compress(**kwargs):
                agent.state.summary = "done"

            with (
                patch.object(
                    middleware, "_save_summary", side_effect=OSError("disk full")
                ),
                self.assertLogs("apps.auto_weekly4.observability") as logs,
            ):
                await middleware.on_compress_context(agent, {}, compress)
            self.assertIn("摘要文件保存失败", "\n".join(logs.output))
            self.assertEqual(agent.state.summary, "done")
