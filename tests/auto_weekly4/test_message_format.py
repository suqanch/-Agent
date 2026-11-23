"""验证严格角色网关的请求适配；只使用离线 SDK transport。"""

import copy
import json
import os
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

import httpx
from test_app import ENV

from agentscope.message import (
    AssistantMsg,
    HintBlock,
    SystemMsg,
    TextBlock,
    ToolCallBlock,
    ToolResultBlock,
    UserMsg,
)
from apps.auto_weekly4.boundary import PathView, WorkspaceFormatter
from apps.auto_weekly4.config import ROOT, load_settings
from apps.auto_weekly4.message_format import CompatibleChatFormatter, merge_user_turns
from apps.auto_weekly4.preflight import probe


class MessageFormatTests(unittest.IsolatedAsyncioTestCase):
    def inputs(self):
        return [
            SystemMsg("system", "系统规则"),
            UserMsg("user", "历史摘要"),
            UserMsg("user", "继续任务"),
            AssistantMsg(
                "agent", [HintBlock(hint="<system-reminder>当前时间</system-reminder>")]
            ),
        ]

    async def test_user_summary_and_runtime_hint_are_one_turn(self):
        messages = self.inputs()
        original = [m.model_dump_json() for m in messages]
        wire = await CompatibleChatFormatter(message_format="merge_user_turns").format(
            messages
        )
        self.assertEqual([m["role"] for m in wire], ["system", "user"])
        text = "".join(p["text"] for p in wire[1]["content"])
        self.assertEqual(
            text, "历史摘要\n\n继续任务\n\n<system-reminder>当前时间</system-reminder>"
        )
        self.assertEqual([m.model_dump_json() for m in messages], original)

    async def test_openai_mode_keeps_existing_protocol(self):
        wire = await CompatibleChatFormatter(message_format="openai").format(
            self.inputs()
        )
        self.assertEqual([m["role"] for m in wire], ["system", "user", "user", "user"])

    async def test_tool_pairs_and_assistant_boundaries_are_preserved(self):
        messages = self.inputs() + [
            AssistantMsg(
                "agent",
                [
                    ToolCallBlock(
                        id="call-1",
                        name="Read",
                        input='{"file_path":"report/manifest.json"}',
                    ),
                    ToolResultBlock(
                        id="call-1", name="Read", output="工具结果", state="success"
                    ),
                    TextBlock(text="继续分析"),
                ],
            ),
            UserMsg("user", "新要求"),
        ]
        wire = await CompatibleChatFormatter(message_format="merge_user_turns").format(
            messages
        )
        self.assertEqual(
            [m["role"] for m in wire],
            ["system", "user", "assistant", "tool", "assistant", "user"],
        )
        self.assertEqual(wire[2]["tool_calls"][0]["id"], wire[3]["tool_call_id"])
        self.assertEqual(wire[3]["content"], "工具结果")

    async def test_text_and_multimodal_parts_keep_order(self):
        image = {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}}
        wire = [
            {"role": "user", "name": "first", "content": "正文"},
            {
                "role": "user",
                "name": "second",
                "content": [image, {"type": "text", "text": "图片说明"}],
            },
        ]
        before = copy.deepcopy(wire)
        merged = merge_user_turns(wire)
        self.assertEqual(
            merged[0]["content"],
            [
                {"type": "text", "text": "正文"},
                {"type": "text", "text": "\n\n"},
                image,
                {"type": "text", "text": "图片说明"},
            ],
        )
        self.assertNotIn("name", merged[0])
        self.assertEqual(wire, before)

    async def test_workspace_projection_and_role_adapter_work_together(self):
        view = PathView(ROOT / "tmp/session", ROOT / ".env", {})
        formatter = WorkspaceFormatter(view=view, message_format="merge_user_turns")
        messages = self.inputs()
        messages.append(UserMsg("user", str(ROOT / ".env")))
        wire = await formatter.format(messages)
        self.assertEqual([m["role"] for m in wire], ["system", "user"])
        self.assertNotIn(str(ROOT), json.dumps(wire))

    async def test_preflight_mock_requires_real_agent_role_sequence(self):
        requests = []

        def respond(request):
            body = json.loads(request.content)
            requests.append(body)
            self.assertEqual(
                str(request.url), "https://offline.invalid/v1/chat/completions"
            )
            self.assertIn(
                [m["role"] for m in body["messages"]],
                [
                    ["user"],
                    ["system", "user"],
                    ["user", "assistant", "user"],
                    ["system", "user", "user"],
                ],
            )
            message = {"role": "assistant", "content": "ok"}
            reason = "stop"
            if body.get("tools"):
                message = {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "probe",
                            "type": "function",
                            "function": {
                                "name": "generate_structured_output",
                                "arguments": '{"status":"ok"}',
                            },
                        }
                    ],
                }
                reason = "tool_calls"
            return httpx.Response(
                200,
                json={
                    "id": "offline",
                    "created": 0,
                    "model": "offline",
                    "choices": [
                        {"index": 0, "message": message, "finish_reason": reason}
                    ],
                },
            )

        with patch.dict(
            os.environ,
            ENV | {"AUTO_WEEKLY4_MESSAGE_FORMAT": "merge_user_turns"},
            clear=True,
        ):
            settings = load_settings("/nonexistent")
        settings.model["stream"] = False
        settings.client["http_client"] = httpx.AsyncClient(
            transport=httpx.MockTransport(respond)
        )
        with redirect_stdout(StringIO()):
            result = await probe(settings, until="agent_messages")
        self.assertEqual(result["status"], "success", result)
        self.assertEqual(result["message_format"], "merge_user_turns")
        self.assertEqual(len(requests), 12)
        self.assertIn("system-reminder", json.dumps(requests[-1]["messages"]))

    def test_mode_validation_and_public_config(self):
        with (
            patch.dict(
                os.environ, ENV | {"AUTO_WEEKLY4_MESSAGE_FORMAT": "invalid"}, clear=True
            ),
            self.assertRaisesRegex(ValueError, "MESSAGE_FORMAT"),
        ):
            load_settings("/nonexistent")
        with patch.dict(
            os.environ,
            ENV | {"AUTO_WEEKLY4_MESSAGE_FORMAT": "merge_user_turns"},
            clear=True,
        ):
            settings = load_settings("/nonexistent")
        self.assertEqual(settings.public()["message_format"], "merge_user_turns")
