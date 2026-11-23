"""真实文件、受控 subprocess 和 SDK mock 验证；不访问内网或模型服务。"""

import asyncio
import copy
import json
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import jsonschema
from test_app import ENV

from agentscope.message import (
    AssistantMsg,
    ToolCallBlock,
    ToolResultBlock,
    UserMsg,
)
from agentscope.permission import PermissionMode
from agentscope.state import AgentState
from agentscope.tool import Toolkit
from agentscope.workspace import LocalWorkspace
from apps.auto_weekly4.__main__ import build_agent
from apps.auto_weekly4.actions import (
    ActionTool,
    FixedActions,
    fingerprint,
    reject_links,
)
from apps.auto_weekly4.boundary import (
    BoundaryError,
    PathView,
    SessionOffloader,
    WorkspaceBoundary,
    WorkspaceFormatter,
)
from apps.auto_weekly4.config import ROOT, load_settings
from apps.auto_weekly4.file_tools import file_tools
from apps.auto_weekly4.session import SessionPersistenceMiddleware


class BoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve() / "session"
        self.skill = self.root / "skills/default/auto-weekly-report-v2"
        shutil.copytree(ROOT / "skills/auto-weekly-report-v2", self.skill)
        with patch.dict(os.environ, ENV, clear=True):
            self.settings = load_settings("/nonexistent")
        (self.skill / "config.py").write_text(
            "".join(
                f"{key} = {value!r}\n" for key, value in self.settings.scope.items()
            )
        )
        self.boundary = WorkspaceBoundary(self.root, self.skill, "fixture")
        self.view = PathView(
            self.root, ROOT / ".env", {"OPENAI_API_KEY": "secret-for-test-123"}
        )
        self.tools = {t.name: t for t in file_tools(self.boundary, self.view)}
        self.actions = FixedActions(self.boundary, self.view, self.settings)

    def write(self, relative, value):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)
        return path

    async def test_relative_read_write_edit_and_protected_evidence(self):
        state = AgentState(session_id="fixture")
        result = await self.tools["Write"].call(
            file_path="report/chapters/02.md", content="原稿", _agent_state=state
        )
        self.assertNotEqual(result.state, "error")
        result = await self.tools["Read"].call(
            file_path="report/chapters/02.md", _agent_state=state
        )
        self.assertIn("原稿", result.content[0].text)
        result = await self.tools["Edit"].call(
            file_path="report/chapters/02.md",
            old_string="原稿",
            new_string="新稿",
            _agent_state=state,
        )
        self.assertNotEqual(result.state, "error")
        self.assertEqual((self.root / "report/chapters/02.md").read_text(), "新稿")
        for name in (
            "report/raw/source.json",
            "report/prepared/source.json",
            "report/queries/q.sql",
            "report/manifest.json",
            "report/report.html",
            self.boundary.skill + "/config.py",
        ):
            original = self.write(name, "原件")
            result = await self.tools["Write"].call(file_path=name, content="覆盖")
            self.assertEqual(result.state, "error", name)
            self.assertEqual(original.read_text(), "原件")

    async def test_all_file_tools_reject_escape_and_absolute_paths(self):
        self.write("report/analysis/ok.txt", "source")
        for name in (
            "../other/file",
            str(self.root / "report/analysis/ok.txt"),
            "C:/Users/file",
            "report/../../file",
            "report-else/file",
            ".env",
            "logs/run.log",
            "sessions/other/context.jsonl",
            "skills/.seed/auto-weekly-report-v2/config.py",
        ):
            for tool in ("Read", "Write", "Edit", "Glob", "Grep"):
                with self.subTest(path=name, tool=tool):
                    if tool in {"Glob", "Grep"}:
                        args = {
                            "path": name,
                            "pattern": "*" if tool == "Glob" else "source",
                        }
                    else:
                        args = {"file_path": name}
                        if tool == "Write":
                            args["content"] = "x"
                        elif tool == "Edit":
                            args.update(old_string="source", new_string="x")
                    result = await self.tools[tool].call(**args)
                    self.assertEqual(result.state, "error")
        self.assertEqual((self.root / "report/analysis/ok.txt").read_text(), "source")

    async def test_searches_filter_internal_files_and_other_sessions(self):
        self.write("report/prepared/专题.json", "needle")
        self.write("logs/private.txt", "needle")
        self.write("skills/.seed/private.txt", "needle")
        self.write("sessions/other/context.jsonl", "needle")
        (self.root / "report/link.txt").symlink_to(self.root / "logs/private.txt")
        result = await self.tools["Glob"].call(pattern="**/*", head_limit=0)
        text = result.content[0].text
        self.assertIn("report/prepared/专题.json", text)
        for excluded in ("logs/", ".seed/", "sessions/other", "link.txt"):
            self.assertNotIn(excluded, text)
        result = await self.tools["Grep"].call(pattern="needle")
        self.assertEqual(result.state, "success")
        self.assertIn("report/prepared/专题.json", result.content[0].text)
        self.assertNotIn("private.txt", result.content[0].text)
        self.assertNotIn(str(self.root), result.content[0].text)

    async def test_links_are_refused_for_io_and_workflow(self):
        target = self.write("report/analysis/target.txt", "source")
        link = self.root / "report/analysis/link.txt"
        link.symlink_to(target)
        for name in ("link.txt",):
            result = await self.tools["Read"].call(file_path="report/analysis/" + name)
            self.assertEqual(result.state, "error")
        with self.assertRaises(BoundaryError):
            self.actions.check()
        link.unlink()
        os.link(target, link)
        result = await self.tools["Write"].call(
            file_path="report/analysis/link.txt", content="overwrite"
        )
        self.assertEqual(result.state, "error")
        self.assertEqual(target.read_text(), "source")
        with self.assertRaises(BoundaryError):
            reject_links(self.root)

    async def test_empty_lookup_and_empty_page_have_different_states(self):
        self.write("report/prepared/01.json", "source")
        self.write("report/prepared/02.json", "source")
        for tool, pattern in (("Glob", "*.missing"), ("Grep", "not-present")):
            result = await self.tools[tool].call(
                pattern=pattern, path="report/prepared"
            )
            self.assertEqual(result.state, "error")
            self.assertEqual(result.metadata["reason"], "no_matches")
            self.assertEqual(result.metadata["match_count"], 0)
        for tool, pattern in (("Glob", "*.json"), ("Grep", "source")):
            result = await self.tools[tool].call(
                pattern=pattern, path="report/prepared", offset=50
            )
            self.assertEqual(result.state, "success")
            self.assertEqual(result.metadata["returned_count"], 0)

    async def test_toolkit_rejects_host_arguments_and_arbitrary_execution(self):
        toolkit = Toolkit(
            tools=list(self.tools.values())
            + [ActionTool(self.actions), ActionTool(self.actions, data=True)]
        )
        schemas = await toolkit.get_tool_schemas()
        self.assertEqual(
            {s["function"]["name"] for s in schemas},
            {"Read", "Write", "Edit", "Glob", "Grep", "WeeklyWorkflow", "WeeklyData"},
        )
        schema = next(
            s["function"]["parameters"]
            for s in schemas
            if s["function"]["name"] == "WeeklyData"
        )
        for key in ("env_file", "run_dir", "sql", "command", "script"):
            with self.assertRaises(jsonschema.ValidationError):
                jsonschema.validate({"action": "export", key: "arbitrary"}, schema)
        state = AgentState(session_id="fixture")
        state.permission_context.mode = PermissionMode.BYPASS
        chunks = [
            c
            async for c in toolkit.call_tool(
                ToolCallBlock(
                    id="deny",
                    name="Write",
                    input=json.dumps({"file_path": "../escape", "content": "x"}),
                ),
                state,
            )
        ]
        self.assertEqual(chunks[-1].state, "error")

    async def test_fixed_workflow_prepares_and_renders_partial_report(self):
        original = fingerprint(self.skill)
        await self.actions.workflow("init")
        manifest = json.loads((self.root / "report/manifest.json").read_text())
        for source, data in (
            ("overview", {"totalCallCount": 0, "answeredCallCount": 0}),
            ("labelValueStats", []),
        ):
            self.write(
                f"report/raw/{source}/response.json",
                json.dumps({"code": 0, "data": data}),
            )
        for query in manifest["queries"]:
            self.write(f"report/raw/{query['key']}/part-0001.jsonl", "")
        await self.actions.workflow("prepare")
        result = await self.tools["Read"].call(
            file_path="report/prepared/03-用户洞察/索引.json"
        )
        self.assertIn("预算与决策条件", result.content[0].text)
        await self.tools["Write"].call(
            file_path="report/chapters/02.md",
            content="### 标签统计\n\n真实空组，不补造材料。",
        )
        await self.actions.workflow("render")
        final = json.loads((self.root / "report/manifest.json").read_text())
        self.assertEqual(final["report_status"], "partial")
        self.assertTrue(list((self.root / "report").glob("*.html")))
        self.assertEqual(fingerprint(self.skill), original)
        with self.assertRaisesRegex(BoundaryError, "重复 init"):
            await self.actions.workflow("init")

    async def test_fixed_data_missing_key_empty_export_and_scope(self):
        await self.actions.workflow("init")
        tool = ActionTool(self.actions, data=True)
        with patch(
            "apps.auto_weekly4.actions.export_query",
            return_value={
                "rows": 0,
                "path": str(self.root / "report/raw/tag-001/part-0001.jsonl"),
            },
        ) as export:
            for args in (
                {"action": "export"},
                {"action": "export", "query": "../escape"},
                {"action": "collect", "query": "tag-001"},
            ):
                self.assertEqual((await tool.call(**args)).state, "error")
            export.assert_not_called()
            result = await tool.call(action="export", query="tag-001")
            self.assertEqual(result.state, "success")
            self.assertEqual(json.loads(result.content[0].text)["rows"], 0)
            self.assertNotIn(str(self.root), result.content[0].text)
        self.write(
            "report/model_inputs/引用目录.json",
            json.dumps(
                {
                    "topics": {
                        "a": [{"call_id": "c"}],
                        "b": [{"call_id": "c"}, {"call_id": "d"}],
                    }
                }
            ),
        )
        result = await tool.call(action="aggregate", topics=["a", "b"])
        self.assertEqual(json.loads(result.content[0].text)["unique_calls"], 2)
        with patch(
            "apps.auto_weekly4.actions.collect_statistics",
            AsyncMock(return_value={"reused": True}),
        ) as collect:
            result = await tool.call(action="collect", source="overview")
            self.assertEqual(result.state, "success")
            self.assertEqual(collect.await_args.args[0], self.settings.values)

    async def test_readonly_skill_and_source_drift_do_not_upgrade_session(self):
        original = fingerprint(self.skill)
        for name in (
            "SKILL.md",
            "config.py",
            "scripts/workflow.py",
            "references/写作顺序.md",
            "assets/report.css",
        ):
            result = await self.tools["Read"].call(
                file_path=self.boundary.skill + "/" + name
            )
            self.assertNotEqual(result.state, "error", name)
            denied = await self.tools["Write"].call(
                file_path=self.boundary.skill + "/" + name, content="modify"
            )
            self.assertEqual(denied.state, "error")
        self.actions.record_version(ROOT / "skills/auto-weekly-report-v2")
        self.assertEqual(fingerprint(self.skill), original)
        # 模拟宿主在本轮执行中替换代码：固定动作必须拒绝，而不是静默执行新代码。
        (self.skill / "config.py").write_text("raise RuntimeError('changed')")
        result = await ActionTool(self.actions).call(action="init")
        self.assertEqual(result.state, "error")

    async def test_workflow_child_receives_no_credentials(self):
        from apps.auto_weekly4 import actions

        original = actions.asyncio.create_subprocess_exec
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "credential-must-not-inherit"}),
            patch(
                "apps.auto_weekly4.actions.asyncio.create_subprocess_exec",
                wraps=original,
            ) as create,
        ):
            await self.actions.workflow("init")
        self.assertNotIn("OPENAI_API_KEY", create.call_args.kwargs["env"])
        self.assertIn("-I", create.call_args.args)
        self.assertIn("-B", create.call_args.args)

    async def test_cancelled_export_finishes_atomic_write_before_return(self):
        await self.actions.workflow("init")
        started, release, finished = (
            threading.Event(),
            threading.Event(),
            threading.Event(),
        )

        def export(*args):
            started.set()
            release.wait(3)
            finished.set()
            return {"rows": 0}

        with patch("apps.auto_weekly4.actions.export_query", side_effect=export):
            task = asyncio.create_task(self.actions.data("export", query="tag-001"))
            self.assertTrue(await asyncio.to_thread(started.wait, 3))
            task.cancel()
            release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertTrue(finished.is_set())

    async def test_model_projection_preserves_original_history_and_tool_pairs(self):
        absolute = str(self.root / "report/manifest.json")
        message = AssistantMsg(
            "agent",
            content=[
                ToolCallBlock(
                    id="old", name="Read", input=json.dumps({"file_path": absolute})
                ),
                ToolResultBlock(
                    id="old",
                    name="Read",
                    output=f"{absolute}; {ROOT / '.env'}; secret-for-test-123",
                    state="error",
                ),
            ],
        )
        before = message.model_dump_json()
        formatter = WorkspaceFormatter(view=self.view)
        formatted = await formatter.format([message])
        text = json.dumps(formatted, ensure_ascii=False)
        self.assertNotIn(str(self.root), text)
        self.assertNotIn(str(ROOT), text)
        self.assertNotIn("secret-for-test-123", text)
        self.assertIn("report/manifest.json", text)
        self.assertEqual(
            formatted[0]["tool_calls"][0]["id"], formatted[1]["tool_call_id"]
        )
        self.assertEqual(message.model_dump_json(), before)

    async def test_offloader_uses_current_session_and_relative_references(self):
        async with LocalWorkspace(workdir=str(self.root), skill_paths=[]) as workspace:
            offloader = SessionOffloader(workspace, self.boundary)
            history = [UserMsg("user", "原文保留")]
            path = await offloader.offload_context("fixture", history)
            self.assertEqual(path, "sessions/fixture/context.jsonl")
            result = await self.tools["Read"].call(file_path=path)
            self.assertIn("原文保留", result.content[0].text)
            block = ToolResultBlock(
                id="valid", name="Read", output="工具原文", state="success"
            )
            path = await offloader.offload_tool_result("fixture", block)
            self.assertEqual((self.root / path).read_text(), "工具原文")
            with self.assertRaises(BoundaryError):
                await offloader.offload_context("other", history)
            block.id = "../../outside"
            with self.assertRaises(BoundaryError):
                await offloader.offload_tool_result("fixture", block)

    async def test_wire_projection_keeps_arguments_json_and_image_data(self):
        formatter = WorkspaceFormatter(view=self.view)
        raw = json.dumps(
            {"file_path": str(self.root / "report/用户洞察.json")}, ensure_ascii=True
        )
        message = AssistantMsg(
            "agent", content=[ToolCallBlock(id="unicode", name="Read", input=raw)]
        )
        formatted = await formatter.format([message])
        arguments = json.loads(formatted[0]["tool_calls"][0]["function"]["arguments"])
        self.assertEqual(arguments["file_path"], "report/用户洞察.json")
        image = "data:image/png;base64,secret-for-test-123"
        self.assertEqual(self.view.project(image), image)

    async def test_full_agent_wire_request_hides_host_paths(self):
        requests = []

        def respond(request):
            requests.append(json.loads(request.content))
            return httpx.Response(
                200,
                json={
                    "id": "offline",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "offline",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "ok"},
                            "finish_reason": "stop",
                        }
                    ],
                },
            )

        self.settings.client["http_client"] = httpx.AsyncClient(
            transport=httpx.MockTransport(respond)
        )
        state = AgentState(session_id="wire")
        state.summary = (
            f"原范围继续；文件 {self.root}/report/manifest.json；配置 {ROOT}/.env"
        )
        before = copy.deepcopy(state.summary)
        async with LocalWorkspace(workdir=str(self.root), skill_paths=[]) as workspace:
            agent = await build_agent(
                self.settings,
                workspace,
                state,
                SessionPersistenceMiddleware(None, "wire", "local", "auto_weekly4"),
                ROOT / ".env",
            )
            try:
                await agent.model(**(await agent._prepare_model_input()))
                wire = json.dumps(requests, ensure_ascii=False)
                self.assertNotIn(str(self.root), wire)
                self.assertNotIn(str(ROOT), wire)
                names = {t["function"]["name"] for t in requests[0]["tools"]}
                self.assertNotIn("Bash", names)
                self.assertIn("WeeklyWorkflow", names)
                self.assertEqual(state.summary, before)
            finally:
                await agent.model.client.close()
