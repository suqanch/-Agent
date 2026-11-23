"""章末归档、失败原子性及真实 Agent/SQLite 往返；不连接模型或内网。"""

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import jsonschema
from test_app import ENV

from agentscope.app.storage import AsyncSQLAlchemyStorage, SessionConfig
from agentscope.message import (
    AssistantMsg,
    Base64Source,
    DataBlock,
    HintBlock,
    TextBlock,
    ToolCallBlock,
    ToolResultBlock,
    UserMsg,
)
from agentscope.model import ChatResponse
from agentscope.state import AgentState
from agentscope.workspace import LocalWorkspace
from apps.auto_weekly4.__main__ import build_agent
from apps.auto_weekly4.actions import ActionTool, FixedActions, fingerprint
from apps.auto_weekly4.boundary import (
    BoundaryError,
    PathView,
    SessionOffloader,
    WorkspaceBoundary,
)
from apps.auto_weekly4.chapter_offload import ChapterResultOffloader
from apps.auto_weekly4.config import ROOT, load_settings
from apps.auto_weekly4.session import SessionPersistenceMiddleware


class ChapterOffloadTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / "workspace"
        self.enterContext(patch.dict(os.environ, ENV, clear=True))
        self.settings = load_settings("/nonexistent")
        self.workspace = await self.enterAsyncContext(
            LocalWorkspace(
                workdir=str(self.root), skill_paths=[str(self.settings.skill_path)]
            )
        )
        self.skill = Path((await self.workspace.list_skills())[0].dir)
        (self.skill / "config.py").write_text(
            "".join(
                f"{key} = {value!r}\n" for key, value in self.settings.scope.items()
            )
        )
        self.boundary = WorkspaceBoundary(self.root, self.skill, "fixture")
        self.offloader = SessionOffloader(self.workspace, self.boundary)
        self.cleanup = ChapterResultOffloader(
            self.boundary, self.offloader, self.settings.agent_id
        )
        self.actions = FixedActions(
            self.boundary, PathView(self.root, ROOT / ".env", {}), self.settings
        )
        self.state = AgentState(session_id="fixture", summary="保留固定摘要")
        self.write("report/chapters/03.md", "完整的03章正文")
        self.sequence = 0

    def write(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def add_result(
        self,
        path,
        *,
        name="Read",
        output=None,
        call_state="finished",
        result_state="success",
        identifier=None,
    ):
        self.sequence += 1
        call = ToolCallBlock(
            id=identifier or f"read-{self.sequence}",
            name=name,
            state=call_state,
            input=json.dumps({"file_path" if name != "Grep" else "path": path}),
        )
        result = ToolResultBlock(
            id=call.id,
            name=name,
            state=result_state,
            output="本章证据内容" * 600 if output is None else output,
            metadata={"original_metadata": True},
        )
        self.state.context.append(
            AssistantMsg(name=self.settings.agent_id, content=[call, result])
        )
        return call, result

    def archives(self):
        return list((self.root / self.boundary.session).glob("tool_result-*.txt"))

    async def test_archive_then_replace_and_repeat_or_reread(self):
        self.state.context.extend(
            [
                UserMsg("user", "保留用户指令"),
                AssistantMsg(
                    self.settings.agent_id,
                    [TextBlock(text="保留模型分析"), HintBlock(hint="保留提示")],
                ),
            ]
        )
        original_file = self.write(
            "report/prepared/03-用户洞察/真实专题.json", "磁盘证据"
        )
        call, result = self.add_result(
            str(original_file), output=[TextBlock(text="原文" * 1800)]
        )
        original_call, original_result = call.model_dump(), result.model_dump()
        original_skill = fingerprint(self.skill)
        reply = await self.cleanup.finish("03", self.state)
        self.assertEqual(reply["offloaded_results"], 1)
        self.assertGreater(reply["removed_chars"], 0)
        archive = result.metadata["chapter_offload"]["archive_path"]
        self.assertEqual((self.root / archive).read_text(), "原文" * 1800)
        self.assertEqual(call.model_dump(), original_call)
        for key in ("id", "name", "state", "created_at", "finished_at"):
            self.assertEqual(getattr(result, key), original_result[key])
        self.assertTrue(result.metadata["original_metadata"])
        self.assertEqual(original_file.read_text(), "磁盘证据")
        self.assertEqual(fingerprint(self.skill), original_skill)
        self.assertEqual(self.state.summary, "保留固定摘要")
        self.assertIn("保留用户指令", self.state.context[0].get_text_content())
        self.assertIn("保留模型分析", self.state.context[1].get_text_content())
        self.assertEqual(
            (await self.cleanup.finish("03", self.state))["offloaded_results"], 0
        )
        self.assertEqual(len(self.archives()), 1)
        self.add_result("report/analysis/03/真实专题.json", name="Grep")
        self.assertEqual(
            (await self.cleanup.finish("03", self.state))["offloaded_results"], 1
        )

    async def test_preserve_shared_skill_failed_pending_multimodal_and_other_chapter(
        self,
    ):
        for path, kwargs in [
            ("report/prepared/统计.json", {}),
            ("report/manifest.json", {}),
            (self.boundary.skill + "/prompts/03-用户洞察.md", {}),
            ("report/prepared/05-话术分析/topic.json", {}),
            ("report/prepared", {"name": "Grep"}),
            ("report/prepared/03-用户洞察/topic.json", {"result_state": "error"}),
            ("report/prepared/03-用户洞察/topic.json", {"call_state": "pending"}),
            ("report/chapters/03.md", {"name": "Write"}),
            ("report/chapters/03.md", {"name": "Edit"}),
            ("report/analysis/03/a.json", {"output": "短结果"}),
            (
                "report/analysis/03/a.json",
                {
                    "output": [
                        DataBlock(
                            source=Base64Source(data="YQ==", media_type="image/png")
                        )
                    ]
                },
            ),
        ]:
            self.add_result(path, **kwargs)
        before = self.state.model_dump_json()
        self.assertEqual(
            (await self.cleanup.finish("03", self.state))["offloaded_results"], 0
        )
        self.assertEqual(self.state.model_dump_json(), before)
        self.assertEqual(self.archives(), [])

    async def test_all_chapter_mappings_and_unique_pair_requirement(self):
        paths = {
            "01": "report/chapters/02.md",
            "02": "report/prepared/02-标签统计分析.json",
            "03": "report/prepared/03-用户洞察/topic.json",
            "04": "report/model_inputs/04-案例.json",
            "05": "report/prepared/05-话术分析/topic.json",
            "06": "report/chapters/01.md",
        }
        for chapter, path in paths.items():
            with self.subTest(chapter=chapter):
                self.write(f"report/chapters/{chapter}.md", "完整章节")
                self.state.context = []
                self.add_result(path)
                self.assertEqual(
                    (await self.cleanup.finish(chapter, self.state))[
                        "offloaded_results"
                    ],
                    1,
                )
        self.state.context = []
        self.add_result(paths["03"], identifier="duplicate")
        self.add_result(paths["03"], identifier="duplicate")
        before = self.state.model_dump_json()
        self.assertEqual(
            (await self.cleanup.finish("03", self.state))["offloaded_results"], 0
        )
        self.assertEqual(self.state.model_dump_json(), before)

    async def test_paths_and_tool_arguments_cannot_expand_scope(self):
        for path in (
            "../escape",
            "/tmp/other-session/topic.json",
            "report/../report/analysis/03/a.json",
        ):
            self.add_result(path)
        target = self.write("report/analysis/03/a.json", "证据")
        (target.parent / "link.json").symlink_to(target)
        self.add_result("report/analysis/03/link.json")
        call, _ = self.add_result("report/analysis/03/a.json")
        call.input = "invalid json"
        self.assertEqual(
            (await self.cleanup.finish("03", self.state))["offloaded_results"], 0
        )
        tool = ActionTool(self.actions, chapter_offloader=self.cleanup)
        data = ActionTool(self.actions, data=True)
        for kwargs in (
            {},
            {"chapter": "03", "file_path": "report/analysis/03/a.json"},
            {"chapter": "../03"},
            {"chapter": 3},
        ):
            result = await tool.call(
                "finish_chapter", _agent_state=self.state, **kwargs
            )
            self.assertEqual(result.state, "error")
        self.assertEqual((await tool.call("render", chapter="03")).state, "error")
        self.assertEqual(
            (await data.call("aggregate", topics=["a"], chapter="03")).state, "error"
        )
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.validate(
                {"action": "finish_chapter", "chapter": "03", "file_path": "x"},
                tool.input_schema,
            )

    async def test_missing_empty_or_wrong_session_rejected_before_archive(self):
        self.add_result("report/analysis/03/a.json")
        for chapter, state in [
            ("02", self.state),
            ("03", None),
            ("03", AgentState(session_id="other")),
        ]:
            with self.assertRaises(BoundaryError):
                await self.cleanup.finish(chapter, state)
        self.write("report/chapters/03.md", "  \n")
        with self.assertRaises(BoundaryError):
            await self.cleanup.finish("03", self.state)
        self.assertEqual(self.archives(), [])

    async def test_archive_failure_or_cancellation_keeps_all_active_results(self):
        for cancel in (False, True):
            self.state.context = []
            self.add_result("report/analysis/03/a.json")
            self.add_result("report/analysis/03/b.json")
            before = self.state.model_dump_json()
            original = self.offloader.offload_tool_result
            reached = asyncio.Event()
            calls = 0

            async def archive(
                session, result, cancel=cancel, reached=reached, original=original
            ):
                nonlocal calls
                calls += 1
                if calls == 2:
                    if cancel:
                        reached.set()
                        await asyncio.Event().wait()
                    raise OSError("archive failed")
                return await original(session, result)

            with patch.object(
                self.offloader, "offload_tool_result", side_effect=archive
            ):
                if cancel:
                    task = asyncio.create_task(self.cleanup.finish("03", self.state))
                    await asyncio.wait_for(reached.wait(), timeout=2)
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                else:
                    with self.assertRaises(OSError):
                        await self.cleanup.finish("03", self.state)
            self.assertEqual(self.state.model_dump_json(), before)

    async def test_finish_available_in_both_modes_without_running_workflow(self):
        for analysis_only in (False, True):
            tool = ActionTool(
                self.actions,
                analysis_only=analysis_only,
                chapter_offloader=self.cleanup,
            )
            jsonschema.validate(
                {"action": "finish_chapter", "chapter": "03"}, tool.input_schema
            )
            with patch.object(
                self.actions, "workflow", new_callable=AsyncMock
            ) as workflow:
                result = await tool.call(
                    "finish_chapter", chapter="03", _agent_state=self.state
                )
                self.assertEqual(result.state, "success")
                workflow.assert_not_awaited()

    async def test_real_agent_next_request_and_sqlite_restore(self):
        # 真正执行 Read -> Write -> finish_chapter -> 下一次模型输入。
        # 归档只保留本来可见的 Read 输出（含原有 [truncated]），不补造行尾。
        evidence = self.write(
            "report/prepared/03-用户洞察/topic.json", "唯一证据标记" * 500
        )
        # 本用例让真实 Write 新建章节，避免未先 Read 就覆盖既有文件被拒绝。
        (self.root / "report/chapters/03.md").unlink()
        self.state = AgentState(session_id="fixture")
        async with AsyncSQLAlchemyStorage(
            f"sqlite+aiosqlite:///{self.root.parent / 'state.db'}"
        ) as storage:
            await storage.upsert_session(
                self.settings.user_id,
                self.settings.agent_id,
                SessionConfig(workspace_id="fixture", cwd=str(self.root)),
                self.state,
                "fixture",
            )
            persistence = SessionPersistenceMiddleware(
                storage, "fixture", self.settings.user_id, self.settings.agent_id
            )
            agent = await build_agent(
                self.settings,
                self.workspace,
                self.state,
                persistence,
                ROOT / ".env",
                data_prepared=True,
            )
            next_inputs = []
            steps = [
                ("Read", {"file_path": self.boundary.relative(evidence)}),
                (
                    "Write",
                    {"file_path": "report/chapters/03.md", "content": "完整03章"},
                ),
                ("WeeklyWorkflow", {"action": "finish_chapter", "chapter": "03"}),
            ]

            async def respond(*args, **kwargs):
                wire = await agent.model.formatter.format(kwargs["messages"])
                next_inputs.append(json.dumps(wire, ensure_ascii=False))
                index = len(next_inputs) - 1
                if index < len(steps):
                    name, arguments = steps[index]
                    return ChatResponse(
                        content=[
                            ToolCallBlock(
                                id=f"tool-{index}",
                                name=name,
                                input=json.dumps(arguments),
                            )
                        ],
                        is_last=True,
                    )
                return ChatResponse(
                    content=[TextBlock(text="章节完成，进入04")], is_last=True
                )

            try:
                with patch.object(
                    agent.model, "_call_api", AsyncMock(side_effect=respond)
                ):
                    await agent.reply(UserMsg("user", "生成03章"))
                self.assertEqual(len(next_inputs), 4)
                self.assertIn("唯一证据标记", next_inputs[1])
                self.assertNotIn("唯一证据标记", next_inputs[3])
                self.assertIn("本章工具结果已归档", next_inputs[3])
                self.assertEqual(len(self.archives()), 1)
                self.assertIn("唯一证据标记", self.archives()[0].read_text())
                self.assertIn("[truncated]", self.archives()[0].read_text())
                saved = await storage.get_session(
                    self.settings.user_id, self.settings.agent_id, "fixture"
                )
                self.assertEqual(saved.state.model_dump(), agent.state.model_dump())
                self.assertEqual(
                    (await self.cleanup.finish("03", saved.state))["offloaded_results"],
                    0,
                )
                blocks = [
                    b for m in saved.state.context for b in m.get_content_blocks()
                ]
                calls = [b.id for b in blocks if isinstance(b, ToolCallBlock)]
                results = [b.id for b in blocks if isinstance(b, ToolResultBlock)]
                self.assertCountEqual(calls, results)
                self.assertTrue(
                    all(
                        b.state == "success"
                        for b in blocks
                        if isinstance(b, ToolResultBlock)
                    )
                )
                self.assertEqual(
                    (self.root / "report/chapters/03.md").read_text(), "完整03章"
                )
            finally:
                await agent.model.client.close()
