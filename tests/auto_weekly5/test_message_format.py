"""空工具参数的真实Agent/SDK往返回归。"""

import json
import os
import unittest
from dataclasses import replace
from unittest.mock import patch

import httpx
from test_flow import environment

from agentscope.agent import Agent, InjectionConfig
from agentscope.message import Msg, ToolCallBlock, ToolResultBlock, UserMsg
from agentscope.tool import TaskList, Toolkit
from apps.auto_weekly5.config import load_settings
from apps.auto_weekly5.message_format import WeeklyChatFormatter
from apps.auto_weekly5.model import build_model


class MessageFormatTests(unittest.IsolatedAsyncioTestCase):
    async def test_compression_model_inherits_stream_setting(self):
        for configured_stream in (True, False):
            with self.subTest(configured_stream=configured_stream):
                values = environment()
                values["AUTO_WEEKLY5_MODEL_STREAM"] = str(configured_stream).lower()
                with patch.dict(os.environ, values, clear=True):
                    settings = load_settings()
                model = build_model(
                    settings,
                    settings.leader,
                    purpose="compression",
                )
                try:
                    self.assertIs(model.stream, configured_stream)
                finally:
                    await model.client.close()

    async def test_only_blank_arguments_change_and_history_is_unchanged(self):
        arguments = ["", " \n\t", "{}", '{"value":"ok"}', '{"broken":']
        for mode in ("openai", "merge_user_turns"):
            with self.subTest(mode=mode):
                calls = [
                    ToolCallBlock(
                        id=f"call-{index}",
                        name="test",
                        input=value,
                        state="finished",
                    )
                    for index, value in enumerate(arguments)
                ]
                results = [
                    ToolResultBlock(
                        id=call.id,
                        name=call.name,
                        output="ok",
                        state="success",
                    )
                    for call in calls
                ]
                history = [
                    UserMsg("user", "查看任务"),
                    Msg(name="leader", role="assistant", content=[*calls, *results]),
                ]
                before = [message.model_dump(mode="json") for message in history]
                wire = await WeeklyChatFormatter(message_format=mode).format(history)
                sent = [
                    call
                    for message in wire
                    for call in message.get("tool_calls", [])
                ]
                self.assertEqual(
                    [call["function"]["arguments"] for call in sent],
                    ["{}", "{}", *arguments[2:]],
                )
                self.assertEqual(
                    [message.model_dump(mode="json") for message in history],
                    before,
                )

    async def test_empty_arguments_roundtrip_with_official_task_tool(self):
        with patch.dict(os.environ, environment(), clear=True):
            settings = load_settings("/nonexistent")

        requests = []

        def respond(request):
            body = json.loads(request.content)
            requests.append(body)
            previous = [
                call
                for message in body["messages"]
                for call in message.get("tool_calls", [])
            ]
            if previous:
                if any(
                    call["function"]["arguments"] != "{}" for call in previous
                ):
                    return httpx.Response(400, json={"error": {"message": "bad"}})
                message = {"role": "assistant", "content": "ok"}
                reason = "stop"
            else:
                message = {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": "call-empty",
                            "type": "function",
                            "function": {
                                "name": "TaskList",
                                "arguments": "",
                            },
                        }
                    ],
                }
                reason = "tool_calls"
            return httpx.Response(
                200,
                json={
                    "id": "mock",
                    "created": 0,
                    "model": body["model"],
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": reason,
                            "message": message,
                        }
                    ],
                },
            )

        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        configured = replace(
            settings,
            model=settings.model | {"stream": False, "max_retries": 0},
            client=settings.client | {"http_client": client, "max_retries": 0},
        )
        model = build_model(configured, configured.leader, purpose="reasoning")
        agent = Agent(
            name="test",
            system_prompt="查看任务后回复ok。",
            model=model,
            toolkit=Toolkit(tools=[TaskList()]),
            injection_config=InjectionConfig(inject_runtime_state=False),
        )
        try:
            result = await agent.reply(UserMsg("user", "查看任务"))
            self.assertEqual(result.finished_reason, "completed")
            self.assertEqual(len(requests), 2)
            stored = [
                call
                for message in agent.state.context
                for call in message.get_content_blocks("tool_call")
            ]
            self.assertEqual(stored[0].input, "")
            self.assertEqual(
                requests[1]["messages"][-2]["tool_calls"][0]["function"][
                    "arguments"
                ],
                "{}",
            )
        finally:
            await model.client.close()


if __name__ == "__main__":
    unittest.main()
