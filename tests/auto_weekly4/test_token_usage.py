"""离线验证累计恢复、流式去重、结构化回退和异常；不访问模型服务。"""

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from pydantic import BaseModel
from test_app import ENV

from agentscope.message import TextBlock, ToolCallBlock, UserMsg
from agentscope.model import ChatResponse, ChatUsage, OpenAIChatModel
from apps.auto_weekly4.config import load_settings
from apps.auto_weekly4.model import build_model
from apps.auto_weekly4.token_usage import TokenUsageCounter


def usage(input_tokens=10, output_tokens=2):
    return ChatUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        time=0,
        cache_input_tokens=5,
    )


def settings():
    with patch.dict(os.environ, ENV, clear=True):
        return load_settings("/nonexistent")


class TokenUsageTests(unittest.IsolatedAsyncioTestCase):
    async def test_two_models_share_counter(self):
        with tempfile.TemporaryDirectory() as folder:
            work = build_model(settings(), workdir=folder)
            compressor = build_model(
                settings(),
                workdir=folder,
                role="compression",
                token_usage=work.token_usage,
            )
            try:
                self.assertIs(compressor.token_usage, work.token_usage)
                self.assertEqual(compressor.model, "Qwen3-235B-A22B-Private")
                work.token_usage.record(usage())
                compressor.token_usage.record(usage())
                self.assertEqual(work.token_usage.totals["input_tokens"], 20)
            finally:
                await work.client.close()
                await compressor.client.close()

    def test_resume_corruption_and_failed_save(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "logs/token_usage.json"
            counter = TokenUsageCounter(path)
            counter.record(usage())
            restored = TokenUsageCounter(path)
            with self.assertLogs("apps.auto_weekly4.token_usage") as logs:
                restored.record(usage(20, 3))
                restored.record(None)
            saved = json.loads(path.read_text())
            self.assertEqual(
                saved,
                {
                    "recorded_calls": 2,
                    "input_tokens": 30,
                    "output_tokens": 5,
                    "total_tokens": 35,
                    "unknown_usage_calls": 1,
                },
            )
            self.assertIn("会话累计输入=30 输出=5 总计=35", "\n".join(logs.output))
            before_failure = path.read_bytes()
            with (
                patch.object(restored, "_save", side_effect=OSError("disk full")),
                self.assertLogs("apps.auto_weekly4.token_usage", level="ERROR"),
            ):
                restored.record(usage())
            self.assertEqual(path.read_bytes(), before_failure)
            restored.record(usage())
            self.assertEqual(json.loads(path.read_text())["total_tokens"], 59)
            self.assertFalse(path.with_suffix(".json.tmp").exists())
            for invalid in ('{"input_tokens": 1}', "[]", "{broken"):
                path.write_text(invalid)
                with self.assertRaisesRegex(ValueError, "未覆盖"):
                    TokenUsageCounter(path)
                self.assertEqual(path.read_text(), invalid)

    async def test_sdk_plain_and_streaming_usage(self):
        # 实际经过 SDK 和框架解析器，流式响应会重复带 usage；只能记一次。
        for stream in (False, True):
            with tempfile.TemporaryDirectory() as folder:

                def respond(request, stream=stream):
                    body = json.loads(request.content)
                    self.assertEqual(body["stream"], stream)
                    wire_usage = {
                        "prompt_tokens": 10,
                        "completion_tokens": 2,
                        "total_tokens": 12,
                        "prompt_tokens_details": {"cached_tokens": 5},
                    }
                    payload = {
                        "id": "offline",
                        "created": 0,
                        "model": "offline",
                        "usage": wire_usage,
                        "choices": [
                            {
                                "index": 0,
                                "finish_reason": "stop",
                                "delta" if stream else "message": {
                                    "role": "assistant",
                                    "content": "ok",
                                },
                            }
                        ],
                    }
                    if not stream:
                        return httpx.Response(200, json=payload)
                    self.assertTrue(body["stream_options"]["include_usage"])
                    repeat = payload | {"choices": []}
                    return httpx.Response(
                        200,
                        headers={"content-type": "text/event-stream"},
                        text="".join(
                            "data: " + json.dumps(item) + "\n\n"
                            for item in (payload, repeat, repeat)
                        )
                        + "data: [DONE]\n\n",
                    )

                configured = settings()
                configured.model["stream"] = stream
                configured.client["http_client"] = httpx.AsyncClient(
                    transport=httpx.MockTransport(respond)
                )
                model = build_model(configured, workdir=folder)
                try:
                    response = await model([UserMsg("user", "测试")])
                    if stream:
                        chunks = [chunk async for chunk in response]
                        self.assertTrue(chunks[-1].is_last)
                        response = chunks[-1]
                    self.assertEqual(response.content[0].text, "ok")
                    self.assertEqual(model.token_usage.totals["recorded_calls"], 1)
                    self.assertEqual(model.token_usage.totals["total_tokens"], 12)
                finally:
                    await model.client.close()

    async def test_structured_fallback_counts_both_requests(self):
        class Summary(BaseModel):
            result: str

        for stream in (False, True):
            with tempfile.TemporaryDirectory() as folder:
                configured = settings()
                configured.model["stream"] = stream
                model = build_model(configured, workdir=folder)
                calls = []

                async def respond(*args, stream=stream, calls=calls, **kwargs):
                    calls.append(kwargs)
                    content = (
                        [TextBlock(text="invalid structured response")]
                        if len(calls) == 1
                        else [
                            ToolCallBlock(
                                id="summary",
                                name="generate_structured_output",
                                input='{"result":"摘要"}',
                            )
                        ]
                    )
                    result = ChatResponse(
                        content=content, is_last=not stream, usage=usage()
                    )
                    if not stream:
                        return result

                    async def chunks():
                        yield result
                        yield ChatResponse(content=[], is_last=False, usage=usage())

                    return chunks()

                try:
                    with patch.object(
                        OpenAIChatModel, "_call_api", side_effect=respond
                    ):
                        result = await model.generate_structured_output(
                            [UserMsg("user", "压缩历史")], Summary
                        )
                    self.assertEqual(result.content, {"result": "摘要"})
                    self.assertEqual(len(calls), 2)
                    self.assertEqual(model.token_usage.totals["recorded_calls"], 2)
                    self.assertEqual(model.token_usage.totals["total_tokens"], 24)
                finally:
                    await model.client.close()

    async def test_failure_and_stream_close_account_once(self):
        with tempfile.TemporaryDirectory() as folder:
            model = build_model(settings(), workdir=folder)
            try:
                for error in (
                    RuntimeError("offline failure"),
                    asyncio.CancelledError(),
                ):
                    with (
                        patch.object(OpenAIChatModel, "_call_api", side_effect=error),
                        self.assertRaises(type(error)),
                    ):
                        await model._call_api("offline", [])
                self.assertEqual(model.token_usage.totals["unknown_usage_calls"], 2)

                for reported in (None, usage()):
                    closed = []

                    async def source(reported=reported, closed=closed):
                        try:
                            yield ChatResponse(
                                content=[], is_last=False, usage=reported
                            )
                            raise RuntimeError("stream interrupted")
                        finally:
                            closed.append(True)

                    with patch.object(
                        OpenAIChatModel, "_call_api", return_value=source()
                    ):
                        response = await model._call_api("offline", [])
                        await anext(response)
                        if reported is None:
                            with self.assertRaisesRegex(
                                RuntimeError, "stream interrupted"
                            ):
                                await anext(response)
                        else:
                            await response.aclose()
                        await response.aclose()
                    self.assertEqual(closed, [True])
                self.assertEqual(model.token_usage.totals["unknown_usage_calls"], 3)
                self.assertEqual(model.token_usage.totals["recorded_calls"], 1)
                self.assertEqual(model.token_usage.totals["total_tokens"], 12)
            finally:
                await model.client.close()
