"""模型诊断的离线验证：真实 SDK 错误、重试、流、取消及日志故障。"""

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import openai
from test_app import ENV

from agentscope.message import TextBlock, UserMsg
from agentscope.model import ChatResponse, ChatUsage, OpenAIChatModel
from apps.auto_weekly4.config import load_settings
from apps.auto_weekly4.diagnostics import safe_error
from apps.auto_weekly4.model import build_model
from apps.auto_weekly4.observability import session_logging

LOGGER = "apps.auto_weekly4.diagnostics"
INNER_ID = "b9e05fc0-edc4-46a7-8de9-52717790885b"
OUTER_ID = "524b01c1-7f24-48b3-85cf-c49de89b0734"


def diagnostic_records(logs):
    return [
        json.loads(record.getMessage().split("：", 1)[1]) for record in logs.records
    ]


class DiagnosticsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "session-test"
        with patch.dict(os.environ, ENV, clear=True):
            self.settings = load_settings("/nonexistent")
        self.settings.values["OPENAI_API_KEY"] = "private-api-key"
        self.settings.values["MYSQL_PASSWORD"] = "private-password"
        self.settings.model["stream"] = False
        self.settings.model["max_retries"] = 0

    def model(self, responder=None):
        if responder is not None:
            self.settings.client["http_client"] = httpx.AsyncClient(
                transport=httpx.MockTransport(responder)
            )
        model = build_model(self.settings, workdir=self.folder)
        self.addAsyncCleanup(model.client.close)
        return model

    async def test_sdk_error_saved_at_info_with_ids_and_redaction(self):
        def respond(request):
            return httpx.Response(
                400,
                headers={"x-request-id": OUTER_ID},
                json={
                    "code": 14,
                    "msg": "nested exception is io.netty.handler.timeout."
                    f"ReadTimeoutException Request Id: {INNER_ID} "
                    "private-api-key private-password Bearer bearer-secret "
                    "https://url-user:url-password@example.invalid/path",
                    "private_prompt": "response-private-content",
                },
            )

        model = self.model(respond)
        with (
            session_logging(self.settings, self.folder),
            self.assertRaises(openai.BadRequestError),
        ):
            await model([UserMsg("user", "input-private-content")])
        text = (self.folder / "logs/run.log").read_text()
        for value in (INNER_ID, OUTER_ID, "ReadTimeoutException", '"http_status": 400'):
            self.assertIn(value, text)
        for value in (
            "private-api-key",
            "private-password",
            "bearer-secret",
            "url-password",
            "response-private-content",
            "input-private-content",
        ):
            self.assertNotIn(value, text)
        line = next(line for line in text.splitlines() if "模型请求诊断：" in line)
        record = json.loads(line.split("模型请求诊断：", 1)[1])
        self.assertEqual(record["event"], "failed")
        self.assertEqual(record["session_id"], "session-test")
        self.assertEqual(record["message_count"], 1)
        self.assertEqual(record["tool_count"], 0)
        self.assertEqual(record["stage"], "api")
        self.assertGreater(record["elapsed_seconds"], 0)
        self.assertTrue(record["stack"])
        self.assertEqual(model.token_usage.totals["unknown_usage_calls"], 1)

    async def test_retries_keep_separate_attempts_and_original_budget(self):
        self.settings.model["max_retries"] = 2
        model = self.model()
        response = httpx.Response(
            429, request=httpx.Request("POST", "https://offline.invalid")
        )
        failure = openai.RateLimitError("limited", response=response, body={})
        success = ChatResponse(content=[TextBlock(text="ok")], is_last=True)
        with (
            patch.object(
                OpenAIChatModel, "_call_api", side_effect=[failure, failure, success]
            ) as call,
            patch("agentscope.model._base.asyncio.sleep") as sleep,
            self.assertLogs(LOGGER, level="DEBUG") as logs,
        ):
            result = await model([UserMsg("user", "test")])
        self.assertIs(result, success)
        self.assertEqual(call.await_count, 3)
        self.assertEqual(sleep.await_count, 2)
        records = diagnostic_records(logs)
        self.assertEqual(
            [r["event"] for r in records],
            [
                "started",
                "failed",
                "started",
                "failed",
                "started",
                "succeeded",
            ],
        )
        self.assertEqual(len({r["attempt_id"] for r in records}), 3)
        self.assertEqual(records[0]["attempt_id"], records[1]["attempt_id"])

    async def test_timeout_preserves_cause_and_does_not_invent_request_id(self):
        model = self.model()
        error = openai.APITimeoutError(
            request=httpx.Request("POST", "https://offline.invalid")
        )
        error.__cause__ = RuntimeError("upstream private-api-key")
        with (
            patch.object(OpenAIChatModel, "_call_api", side_effect=error),
            self.assertLogs(LOGGER, level="ERROR") as logs,
            self.assertRaises(openai.APITimeoutError) as caught,
        ):
            await model._call_api("offline", [])
        self.assertIs(caught.exception, error)
        record = diagnostic_records(logs)[0]
        self.assertEqual(record["error"]["type"], "APITimeoutError")
        self.assertNotIn("request_id", record["error"])
        self.assertEqual(record["causes"][0]["message"], "upstream [REDACTED]")

    async def test_cancel_and_stream_failure_close_and_account_once(self):
        model = self.model()
        cancelled = asyncio.CancelledError()
        with (
            patch.object(OpenAIChatModel, "_call_api", side_effect=cancelled),
            self.assertLogs(LOGGER, level="INFO") as logs,
            self.assertRaises(asyncio.CancelledError) as caught,
        ):
            await model._call_api("offline", [])
        self.assertIs(caught.exception, cancelled)
        self.assertEqual(diagnostic_records(logs)[0]["event"], "cancelled")

        model.stream = True
        for outcome in (RuntimeError("stream failed"), asyncio.CancelledError(), None):
            closed = []

            async def source(outcome=outcome, closed=closed):
                try:
                    yield ChatResponse(
                        content=[], is_last=False, usage=ChatUsage(10, 2, 0)
                    )
                    if outcome is not None:
                        raise outcome
                finally:
                    closed.append(True)

            with (
                patch.object(OpenAIChatModel, "_call_api", return_value=source()),
                self.assertLogs(LOGGER, level="INFO") as logs,
            ):
                stream = await model._call_api("offline", [])
                await anext(stream)
                if outcome is None:
                    await stream.aclose()
                else:
                    with self.assertRaises(type(outcome)) as caught:
                        await anext(stream)
                    self.assertIs(caught.exception, outcome)
                await stream.aclose()
            record = diagnostic_records(logs)[0]
            self.assertEqual(record["stage"], "stream")
            self.assertEqual(
                record["event"],
                "failed" if isinstance(outcome, RuntimeError) else "cancelled",
            )
            self.assertEqual(closed, [True])
        self.assertEqual(model.token_usage.totals["unknown_usage_calls"], 1)
        self.assertEqual(model.token_usage.totals["recorded_calls"], 3)
        self.assertEqual(model.token_usage.totals["total_tokens"], 36)

    async def test_diagnostic_handler_failure_preserves_result_and_exception(self):
        model = self.model()
        error = RuntimeError("original failure")
        success = ChatResponse(content=[], is_last=True)
        with (
            patch.object(OpenAIChatModel, "_call_api", side_effect=[error, success]),
            patch(f"{LOGGER}.logger.log", side_effect=OSError("disk full")),
            patch(f"{LOGGER}.logger.isEnabledFor", return_value=True),
        ):
            with self.assertRaises(RuntimeError) as caught:
                await model._call_api("offline", [])
            self.assertIs(caught.exception, error)
            self.assertIs(await model._call_api("offline", []), success)

    def test_long_error_retains_tail_ids_and_redacts_before_extraction(self):
        error = RuntimeError("x" * 1500 + f" Request Id: {INNER_ID}")
        record = safe_error(error)
        self.assertLessEqual(len(record["message"]), 1000)
        self.assertEqual(record["request_ids"], [INNER_ID])
        self.assertNotIn("request_ids", safe_error(error, INNER_ID))
