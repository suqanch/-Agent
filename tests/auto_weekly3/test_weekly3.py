"""离线行为验证：不访问公司模型、接口或数据库。"""

import asyncio
import json
import os
import tempfile
import unittest
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from email.utils import format_datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import openai

from agentscope.message import TextBlock, ToolCallBlock, UserMsg
from agentscope.model import ChatResponse, OpenAIChatModel
from agentscope.workspace import LocalWorkspace
from apps.auto_weekly3.__main__ import build_agent
from apps.auto_weekly3.config import ROOT, SCOPE_KEYS, load_settings
from apps.auto_weekly3.model import RetryingModel, is_transient, retry_delay
from apps.auto_weekly3.records import Records

ENV = {
    "OPENAI_API_KEY": 'offline-secret-"quoted"',
    "OPENAI_MODEL": "offline-model",
    "OPENAI_BASE_URL": "https://offline.invalid/v1",
    "MYSQL_PASSWORD": "offline-db-secret",
    "AUTO_WEEKLY2_ACCOUNT_ID": "offline-account",
    "AUTO_WEEKLY2_START_DATE": "2026-11-02",
    "AUTO_WEEKLY2_END_DATE": "2026-11-09",
    "AUTO_WEEKLY2_TAG_ASR_SAMPLES": "10",
}


def settings(**overrides):
    with patch.dict(os.environ, ENV | overrides, clear=True):
        return load_settings(Path("/no-such-env-file"))


def api_error(status=429, message="调用频繁", headers=None):
    response = httpx.Response(
        status, headers=headers, request=httpx.Request("POST", ENV["OPENAI_BASE_URL"])
    )
    cls = {
        429: openai.RateLimitError,
        401: openai.AuthenticationError,
        400: openai.BadRequestError,
    }.get(status, openai.APIStatusError)
    return cls(message, response=response, body={"message": message})


class ConfigTests(unittest.TestCase):
    def test_env_precedence_and_defaults(self):
        with tempfile.TemporaryDirectory() as folder:
            env = Path(folder) / ".env"
            env.write_text("AUTO_WEEKLY2_START_DATE=2026-10-01\n", encoding="utf-8")
            with patch.dict(os.environ, ENV, clear=True):
                result = load_settings(env)
        self.assertEqual(result.scope[SCOPE_KEYS[1]], "2026-11-02")
        self.assertEqual(result.retries, -1)
        self.assertNotIn(ENV["OPENAI_API_KEY"], json.dumps(result.public()))
        self.assertNotIn(ENV["OPENAI_API_KEY"], repr(result))

    def test_invalid_scope_and_retry_settings(self):
        for override in (
            {"AUTO_WEEKLY2_END_DATE": "2026-11-01"},
            {"AUTO_WEEKLY2_TAG_ASR_SAMPLES": "0"},
            {"AUTO_WEEKLY3_MODEL_MAX_RETRIES": "-2"},
            {"AUTO_WEEKLY3_MODEL_RETRY_SECONDS": "nan"},
            {"AUTO_WEEKLY3_MODEL_TIMEOUT": "0"},
        ):
            with self.subTest(override=override), self.assertRaises(ValueError):
                settings(**override)

    def test_retry_classification_and_header(self):
        self.assertTrue(is_transient(api_error()))
        self.assertTrue(is_transient(api_error(406)))
        self.assertTrue(is_transient(api_error(503, "暂时不可用")))
        self.assertFalse(is_transient(api_error(401, "调用频繁")))
        self.assertFalse(is_transient(api_error(400, "maximum context length")))
        self.assertFalse(is_transient(ValueError("bad configuration")))
        self.assertEqual(
            retry_delay(api_error(headers={"Retry-After": "300"}), 120), 300
        )
        self.assertEqual(retry_delay(api_error(headers={"Retry-After": "1"}), 120), 120)
        self.assertEqual(
            retry_delay(api_error(headers={"Retry-After": "bad"}), 120), 120
        )
        later = format_datetime(datetime.now(UTC) + timedelta(seconds=300), usegmt=True)
        self.assertGreater(
            retry_delay(api_error(headers={"Retry-After": later}), 120), 298
        )


class ModelTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.records = Records(Path(self.temp.name), secrets=ENV.values())
        self.sleep = AsyncMock()
        self.model = RetryingModel(settings(), self.records, sleep=self.sleep)
        self.addAsyncCleanup(self.model.client.close)

    async def test_unlimited_retries_then_success_and_redaction(self):
        success = ChatResponse(content=[TextBlock(text="完成")], is_last=True)
        errors = [
            api_error(message=f"调用频繁 {ENV['OPENAI_API_KEY']}") for _ in range(5)
        ]
        with patch.object(
            OpenAIChatModel, "_call_api", AsyncMock(side_effect=[*errors, success])
        ) as call:
            response = await self.model(messages=[UserMsg(name="user", content="生成")])
        self.assertEqual(response.content[0].text, "完成")
        self.assertEqual(call.await_count, 6)
        self.assertEqual(sum(c.args[0] for c in self.sleep.await_args_list), 600)
        log = self.records.path.read_text()
        self.assertNotIn(ENV["OPENAI_API_KEY"], log)
        self.assertIn("REDACTED", log)
        self.assertIn("next_attempt_at", log)

    async def test_finite_retries_and_permanent_failure(self):
        self.model.settings.retries = 1
        with (
            patch.object(
                OpenAIChatModel, "_call_api", AsyncMock(side_effect=api_error())
            ) as call,
            self.assertRaises(openai.RateLimitError),
        ):
            await self.model._call_api("offline", [])
        self.assertEqual(call.await_count, 2)
        self.sleep.reset_mock()
        with (
            patch.object(
                OpenAIChatModel, "_call_api", AsyncMock(side_effect=api_error(401))
            ) as call,
            self.assertRaises(openai.AuthenticationError),
        ):
            await self.model._call_api("offline", [])
        self.assertEqual(call.await_count, 1)
        self.sleep.assert_not_awaited()

    async def test_wait_can_be_cancelled(self):
        waiting = asyncio.Event()

        async def sleep(_):
            waiting.set()
            await asyncio.Event().wait()

        self.model.sleep = sleep
        with patch.object(
            OpenAIChatModel, "_call_api", AsyncMock(side_effect=api_error())
        ):
            task = asyncio.create_task(self.model._call_api("offline", []))
            await asyncio.wait_for(waiting.wait(), 2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertIn("model_cancelled", self.records.path.read_text())

    async def test_http_200_gateway_rate_limit(self):
        response = httpx.Response(
            200,
            json={"code": 406, "msg": "调用频繁"},
            request=httpx.Request("POST", ENV["OPENAI_BASE_URL"]),
        )
        with self.assertRaises(openai.RateLimitError):
            await self.model.check_gateway_response(response)
        # 正常生成的正文即使包含这些词，也不是限流错误。
        normal = httpx.Response(
            200, json={"choices": [{"message": {"content": "调用频繁"}}]}
        )
        await self.model.check_gateway_response(normal)


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.records = Records(self.directory, secrets=ENV.values())
        self.workspace = LocalWorkspace(
            workdir=str(self.directory),
            skill_paths=[str(ROOT / "skills/auto-weekly-report-v2")],
        )
        await self.workspace.__aenter__()
        self.addAsyncCleanup(self.workspace.__aexit__, None, None, None)
        self.original = (ROOT / "skills/auto-weekly-report-v2/config.py").read_bytes()
        self.agent, self.tools = await build_agent(
            settings(), self.workspace, self.records
        )
        self.addAsyncCleanup(self.agent.model.client.close)

    async def test_skill_copy_and_configured_agent(self):
        self.assertNotEqual(self.tools.skill_dir, ROOT / "skills/auto-weekly-report-v2")
        self.assertIn(
            "offline-account", (self.tools.skill_dir / "config.py").read_text()
        )
        self.assertEqual(
            (ROOT / "skills/auto-weekly-report-v2/config.py").read_bytes(),
            self.original,
        )
        self.assertEqual(self.agent.react_config.max_iters, 200)
        self.assertFalse(self.agent.model.stream)
        names = {
            s["function"]["name"] for s in await self.agent.toolkit.get_tool_schemas()
        }
        self.assertTrue({"Skill", "ReadFile", "RunWorkflow", "ExportQuery"} <= names)

    async def test_complete_collection_prepare_and_partial_render(self):
        manifest = (await self.tools.run_workflow("init"))["manifest"]
        request = json.loads((self.tools.run / "request.json").read_text())
        self.assertEqual(request["endTime"], "2026-11-08 23:59:59")

        from apps.auto_weekly3.statistics import MARKER

        async def spawn(*command, **kwargs):
            data = (
                {"totalCallCount": 2, "answeredCallCount": 1}
                if "overview" in command[-1]
                else []
            )
            body = json.dumps({"code": 0, "data": data}).encode()
            return SimpleNamespace(
                returncode=0,
                communicate=AsyncMock(
                    return_value=(body + MARKER + b"200", b"SSH banner")
                ),
            )

        self.tools.settings.values.update(
            SSH_HOST="offline.invalid", SSH_USER="offline"
        )
        with patch("asyncio.create_subprocess_exec", new=spawn):
            await self.tools.collect_statistics("overview")
            await self.tools.collect_statistics("labelValueStats")
        with patch(
            "asyncio.create_subprocess_exec", side_effect=AssertionError("不得重复请求")
        ):
            self.assertTrue((await self.tools.collect_statistics("overview"))["reused"])

        class Cursor:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def execute(self, sql):
                self.sql = sql

            def __iter__(self):
                return iter([])

        @contextmanager
        def fake_connection(_):
            yield SimpleNamespace(cursor=Cursor)

        with patch("apps.auto_weekly3.tools.connection", new=fake_connection):
            for query in manifest["queries"]:
                await self.tools.export_query(query["key"])
        await self.tools.run_workflow("prepare")
        result = await self.tools.run_workflow("render")
        self.assertEqual(result["manifest"]["report_status"], "partial")
        self.assertTrue((self.tools.run / "report.html").is_file())
        for i in range(1, 7):
            (self.tools.run / "chapters" / f"{i:02}.md").write_text(
                f"### 第{i}章\n离线测试内容 <证据>", encoding="utf-8"
            )
        result = await self.tools.run_workflow("render")
        self.assertEqual(result["manifest"]["report_status"], "complete")
        self.assertIn("&lt;证据&gt;", (self.tools.run / "report.html").read_text())
        self.assertTrue((self.tools.run / "report.md").is_file())

    async def test_query_integrity_and_lossless_export(self):
        manifest = (await self.tools.run_workflow("init"))["manifest"]
        key = manifest["queries"][0]["key"]
        rows = [
            {
                "call_id": "00001",
                "score": Decimal("9.10"),
                "asr_text": "原文" * 10000,
                "missing": None,
            }
        ]

        class Cursor:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def execute(self, sql):
                pass

            def __iter__(self):
                return iter(rows)

        @contextmanager
        def fake_connection(_):
            yield SimpleNamespace(cursor=Cursor)

        with patch("apps.auto_weekly3.tools.connection", new=fake_connection):
            result = await self.tools.export_query(key)
        saved = json.loads(Path(result["path"]).read_text())
        self.assertEqual(saved, {**rows[0], "score": "9.10"})
        key = manifest["queries"][1]["key"]
        (self.tools.run / "queries" / f"{key}.sql").write_text("DELETE FROM anything")
        with self.assertRaisesRegex(ValueError, "已修改"):
            await self.tools.export_query(key)
        with self.assertRaises(ValueError):
            await self.tools.export_query("../../other")

    async def test_full_read_and_topic_union(self):
        path = self.directory / "full.json"
        text = "很长的一行" * 1000
        path.write_text(text, encoding="utf-8")
        self.assertEqual(await self.tools.read_file(str(path)), text)
        path.write_text("过长" * 100000, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "不得截断"):
            await self.tools.read_file(str(path))
        with self.assertRaises(ValueError):
            await self.tools.read_file(str(ROOT / ".env"))
        reference = self.tools.run / "model_inputs/引用目录.json"
        reference.parent.mkdir(parents=True)
        reference.write_text(
            json.dumps(
                {
                    "topics": {
                        "a": [{"call_id": "1"}],
                        "b": [{"call_id": "1"}, {"call_id": "2"}],
                    }
                }
            )
        )
        self.assertEqual(
            (await self.tools.aggregate_topics(["a", "b"]))["unique_calls"], 2
        )

    async def test_agent_tool_write_and_backup_without_confirmation(self):
        path = self.tools.run / "chapters/02.md"
        calls = [
            ChatResponse(
                content=[
                    ToolCallBlock(
                        id=f"write-{content}",
                        name="Write",
                        input=json.dumps({"file_path": str(path), "content": content}),
                    )
                ],
                is_last=True,
            )
            for content in ("初稿", "修改稿")
        ]
        calls.append(ChatResponse(content=[TextBlock(text="已保存")], is_last=True))
        with patch.object(OpenAIChatModel, "_call_api", AsyncMock(side_effect=calls)):
            events = [
                event
                async for event in self.agent.reply_stream(
                    UserMsg(name="user", content="离线写入测试")
                )
            ]
        self.assertEqual(path.read_text(), "修改稿")
        self.assertEqual(
            next((self.directory / "history").rglob("02.md")).read_text(), "初稿"
        )
        self.assertFalse(
            any(getattr(e, "type", None) == "REQUIRE_USER_CONFIRM" for e in events)
        )

    async def test_tui_retry_hint_and_keyboard_interrupt(self):
        from agentscope.tui import ChatUI
        from agentscope.tui._chat import _ComposerTextArea
        from agentscope.tui._launcher import _AgentScopeTUI

        waiting = asyncio.Event()

        async def sleep(_):
            waiting.set()
            await asyncio.Event().wait()

        self.agent.model.sleep = sleep
        app = _AgentScopeTUI(self.agent, [], "user")
        with patch.object(
            OpenAIChatModel, "_call_api", AsyncMock(side_effect=api_error())
        ):
            async with app.run_test(size=(100, 30)) as pilot:
                editor = app.query_one(_ComposerTextArea)
                editor.focus()
                await pilot.press("g", "o", "enter")
                await asyncio.wait_for(waiting.wait(), 3)
                await pilot.pause()
                messages = app.query_one(ChatUI).messages
                self.assertEqual(messages[0].get_text_content(), "go")
                hints = [
                    block.hint
                    for message in messages
                    for block in message.get_content_blocks()
                    if getattr(block, "type", "") == "hint"
                ]
                self.assertTrue(any("秒后重试" in hint for hint in hints), hints)
                await pilot.press("ctrl+c")
                await pilot.pause()
                self.assertIn("model_cancelled", self.records.path.read_text())
                await pilot.press("/", "e", "x", "i", "t", "enter")


if __name__ == "__main__":
    unittest.main()
