"""模拟 HTTP 响应验证真实 SDK 请求；不访问内网。"""

import asyncio
import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import httpx
from test_app import ENV

from apps.auto_weekly4.config import ROOT, load_settings
from apps.auto_weekly4.preflight import main, probe


def reply(body):
    """响应真实 SDK，分别覆盖纯聊天、强制工具调用和结构化输出。"""
    names = [t["function"]["name"] for t in body.get("tools", [])]
    message = {"role": "assistant", "content": "ok"}
    reason = "stop"
    forced = body.get("tool_choice", {})
    forced_name = (
        forced.get("function", {}).get("name") if isinstance(forced, dict) else None
    )
    if forced_name == "preflight_echo" or "generate_structured_output" in names:
        name = (
            "preflight_echo"
            if forced_name == "preflight_echo"
            else "generate_structured_output"
        )
        message = {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "index": 0,
                    "id": "call-probe",
                    "type": "function",
                    "function": {
                        "name": name,
                        "arguments": json.dumps(
                            {"value": "ok"}
                            if name == "preflight_echo"
                            else {"status": "ok"}
                        ),
                    },
                }
            ],
        }
        reason = "tool_calls"
    choice = {"index": 0, "finish_reason": reason}
    if body.get("stream"):
        choice["delta"] = message
        event = {"id": "probe", "created": 0, "model": "offline", "choices": [choice]}
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text="data: " + json.dumps(event) + "\n\ndata: [DONE]\n\n",
        )
    choice["message"] = message
    return httpx.Response(
        200, json={"id": "probe", "created": 0, "model": "offline", "choices": [choice]}
    )


def configured(responder, *, stream=False, timeout=0.5):
    with patch.dict(os.environ, ENV, clear=True):
        settings = load_settings("/nonexistent")
    client = httpx.AsyncClient(transport=httpx.MockTransport(responder))
    return replace(
        settings,
        model=settings.model | {"stream": stream},
        client=settings.client | {"http_client": client, "timeout": timeout},
    ), client


class PreflightTests(unittest.IsolatedAsyncioTestCase):
    async def test_stages_isolate_wire_fields_and_use_actual_first_input(self):
        for stream in (False, True):
            requests = []

            def respond(request, requests=requests):
                body = json.loads(request.content)
                requests.append(body)
                return reply(body)

            settings, client = configured(respond, stream=stream, timeout=2)
            with redirect_stdout(io.StringIO()):
                result = await probe(settings)
            self.assertEqual(result["status"], "success", result)
            self.assertEqual(result["coverage"], "full")
            self.assertEqual(len(requests), 19 if stream else 18)
            phases = {}
            index = 0
            for check in result["checks"]:
                if check["status"] == "skipped":
                    continue
                phases[check["phase"]] = requests[index]
                index += 1
            self.assertEqual(
                [m["role"] for m in phases["minimal_chat"]["messages"]], ["user"]
            )
            self.assertIsInstance(phases["minimal_chat"]["messages"][0]["content"], str)
            self.assertEqual(
                [m["role"] for m in phases["system_text"]["messages"]],
                ["system", "user"],
            )
            self.assertIsInstance(
                phases["content_parts"]["messages"][0]["content"], list
            )
            self.assertNotIn("name", phases["content_parts"]["messages"][0])
            self.assertIn("name", phases["message_names"]["messages"][0])
            self.assertNotIn("tools", phases["agent_messages"])
            self.assertEqual(len(phases["single_tool"]["tools"]), 1)
            self.assertNotIn("parallel_tool_calls", phases["single_tool"])
            self.assertIs(phases["parallel_tool_calls"]["parallel_tool_calls"], False)
            first = phases["agent_first_input"]
            self.assertEqual(
                {t["function"]["name"] for t in first["tools"]},
                {
                    "Skill",
                    "Read",
                    "Write",
                    "Edit",
                    "Glob",
                    "Grep",
                    "WeeklyWorkflow",
                    "WeeklyData",
                    "CompressContext",
                    "TaskCreate",
                    "TaskGet",
                    "TaskList",
                    "TaskUpdate",
                },
            )
            self.assertIn("manifest", json.dumps(first["messages"]))
            self.assertIn("system-reminder", json.dumps(first["messages"]))
            self.assertNotIn(
                str(ROOT), json.dumps(first["messages"], ensure_ascii=False)
            )
            self.assertFalse(first["stream"])
            if stream:
                self.assertTrue(phases["configured_stream"]["stream"])
            self.assertEqual(phases["tool_result"]["messages"][-1]["role"], "tool")
            self.assertEqual(
                phases["compression_structured_output"]["tools"][0]["function"]["name"],
                "generate_structured_output",
            )
            self.assertNotIn("你好", json.dumps(result, ensure_ascii=False))
            self.assertTrue(client.is_closed)
            self.assertEqual(settings.model["max_retries"], 8)

    async def test_error_is_redacted_and_continues_without_retry(self):
        requests = []

        def respond(request):
            requests.append(request)
            return httpx.Response(
                429,
                json={
                    "error": {
                        "code": "limited",
                        "message": "server offline-secret",
                        "private_prompt": "do not save this",
                    }
                },
            )

        settings, client = configured(respond)
        settings.values["OPENAI_API_KEY"] = "offline-secret"
        with redirect_stdout(io.StringIO()):
            result = await probe(settings)
        self.assertEqual(result["phase"], "minimal_chat")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error"]["http_status"], 429)
        self.assertEqual(result["error"]["provider_code"], "limited")
        self.assertGreater(len(requests), 1)
        self.assertIn("tool_call", result["failed_phases"])
        self.assertEqual(result["checks"][-2]["status"], "skipped")
        self.assertNotIn("offline-secret", json.dumps(result))
        self.assertNotIn("do not save this", json.dumps(result))
        self.assertTrue(client.is_closed)

    async def test_total_deadline_and_failed_structured_phase(self):
        async def hang(request):
            await asyncio.Event().wait()

        settings, client = configured(hang, timeout=0.01)
        with redirect_stdout(io.StringIO()):
            result = await probe(settings)
        self.assertEqual(result["error"]["type"], "TimeoutError")
        self.assertTrue(client.is_closed)

        def respond(request):
            body = json.loads(request.content)
            if any(
                t["function"]["name"] == "generate_structured_output"
                for t in body.get("tools", [])
            ):
                raise httpx.ReadTimeout("offline timeout", request=request)
            return reply(body)

        settings, client = configured(respond, timeout=2)
        with redirect_stdout(io.StringIO()):
            result = await probe(settings)
        self.assertEqual(result["phase"], "compression_structured_output")
        self.assertEqual(result["error"]["type"], "APITimeoutError")
        self.assertTrue(client.is_closed)

    async def test_parameter_failure_preserves_gateway_ids_and_stage(self):
        def respond(request):
            body = json.loads(request.content)
            if "parallel_tool_calls" in body:
                return httpx.Response(
                    400,
                    json={
                        "code": 14,
                        "msg": "Internal Server Error Request Id: 8f38f118-3710-4cd6-832c-6f96ebec98cb",
                        "lid": "524b01c1-7f24-48b3-85cf-c49de89b0734",
                    },
                )
            return reply(body)

        settings, _ = configured(respond, timeout=2)
        with redirect_stdout(io.StringIO()):
            result = await probe(settings)
        self.assertEqual(result["phase"], "parallel_tool_calls")
        self.assertEqual(result["checks"][-2]["status"], "passed")
        self.assertIn("parallel_tool_calls", result["failed_phases"])
        self.assertIn("parallel_tool_calls", result["recommendation"])
        self.assertEqual(
            result["error"]["provider_lid"], "524b01c1-7f24-48b3-85cf-c49de89b0734"
        )
        self.assertIn("8f38f118", result["error"]["provider_msg"])
        self.assertEqual(
            next(c for c in result["checks"] if c["phase"] == "parallel_tool_calls")[
                "requests"
            ][0]["http_status"],
            400,
        )

    async def test_partial_minimal_check_does_not_require_skill(self):
        settings, client = configured(
            lambda request: reply(json.loads(request.content))
        )
        settings.skill_path = Path("/nonexistent")
        with redirect_stdout(io.StringIO()):
            result = await probe(settings, until="minimal_chat")
        self.assertEqual(result["status"], "success", result)
        self.assertEqual(result["coverage"], "partial")
        self.assertEqual(len(result["checks"]), 1)
        self.assertTrue(client.is_closed)

    async def test_diagnostics_never_execute_actions_or_create_report_storage(self):
        settings, _ = configured(
            lambda request: reply(json.loads(request.content)), timeout=2
        )
        with tempfile.TemporaryDirectory() as folder:
            settings = replace(
                settings,
                output=Path(folder) / "reports",
                sqlite=Path(folder) / "sessions.sqlite3",
            )
            with (
                patch(
                    "apps.auto_weekly4.actions.FixedActions.workflow",
                    side_effect=AssertionError("must not execute workflow"),
                ),
                patch(
                    "apps.auto_weekly4.actions.FixedActions.data",
                    side_effect=AssertionError("must not collect data"),
                ),
                redirect_stdout(io.StringIO()),
            ):
                result = await probe(settings)
            self.assertEqual(result["status"], "success", result)
            self.assertFalse(settings.output.exists())
            self.assertFalse(settings.sqlite.exists())


class EntryTests(unittest.TestCase):
    def test_model_only_partial_arguments_and_invalid_combinations(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            script = root / "scripts/auto_weekly4/check.sh"
            script.parent.mkdir(parents=True)
            script.write_text((ROOT / "scripts/auto_weekly4/check.sh").read_text())
            python = root / ".venv/bin/python"
            python.parent.mkdir(parents=True)
            python.write_text('#!/bin/bash\nprintf "%s\\n" "$@" > args.txt\nexit 0\n')
            python.chmod(0o700)
            result = subprocess.run(
                [
                    "bash",
                    str(script),
                    "--model-only",
                    "--until",
                    "minimal_chat",
                    "--output-dir",
                    "diagnostic folder",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            args = (root / "args.txt").read_text()
            self.assertIn("diagnostic folder", args)
            self.assertIn("minimal_chat", args)
            self.assertNotIn("unittest", args)
            for arguments in (
                ["--until", "minimal_chat"],
                ["--offline", "--model-only"],
            ):
                result = subprocess.run(
                    ["bash", str(script), *arguments],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 2)

    def test_check_stops_before_tests_on_preflight_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            script = root / "scripts/auto_weekly4/check.sh"
            script.parent.mkdir(parents=True)
            script.write_text((ROOT / "scripts/auto_weekly4/check.sh").read_text())
            python = root / ".venv/bin/python"
            python.parent.mkdir(parents=True)
            python.write_text('#!/bin/bash\nprintf "%s\\n" "$@" > args.txt\nexit 7\n')
            python.chmod(0o700)
            result = subprocess.run(
                ["bash", str(script), "--env-file", "custom env"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 7)
            args = (root / "args.txt").read_text()
            self.assertIn("apps.auto_weekly4.preflight", args)
            self.assertIn("custom env", args)
            self.assertNotIn("unittest", args)
            result = subprocess.run(
                ["bash", str(script), "--offline"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 7)
            args = (root / "args.txt").read_text()
            self.assertIn("unittest", args)
            self.assertNotIn("preflight", args)

    def test_cli_keeps_failed_diagnostics(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, {}, clear=True),
        ):
            with redirect_stdout(io.StringIO()):
                code = main(["--env-file", "/nonexistent", "--output-dir", folder])
            self.assertEqual(code, 1)
            result = json.loads((Path(folder) / "model_preflight.json").read_text())
            self.assertEqual(result["status"], "failed")
            self.assertTrue((Path(folder) / "model_preflight.log").exists())
