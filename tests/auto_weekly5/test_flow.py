"""app5 TeamPipeline、官方Task和LocalWorkspace的离线测试。"""

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from dotenv import dotenv_values

from agentscope.middleware import TracingMiddleware
from agentscope.state import AgentState
from agentscope.tool import TaskList, TaskUpdate
from agentscope.workspace import LocalWorkspace
from apps.auto_weekly5.config import ROOT, load_settings
from apps.auto_weekly5.middleware import CompressionLimitMiddleware
from apps.auto_weekly5.observability import (
    CompressionLoggingMiddleware,
    EventLoggingMiddleware,
)
from apps.auto_weekly5.prompts import WEEKLY_WORKSPACE_INSTRUCTIONS
from apps.auto_weekly5.team import (
    build_team,
    close_agent_models,
    close_model_clients,
    member_specs,
)


def environment():
    """构造不访问网络的app5配置。"""
    values = {
        key: value or ""
        for key, value in dotenv_values(ROOT / ".env.example").items()
        if key.startswith("AUTO_WEEKLY5_")
    }
    values.update(
        OPENAI_API_KEY="offline",
        OPENAI_BASE_URL="https://offline.invalid/v1",
        AUTO_WEEKLY3_ACCOUNT_ID="test",
        AUTO_WEEKLY3_START_DATE="2026-11-02",
        AUTO_WEEKLY3_END_DATE="2026-11-09",
        AUTO_WEEKLY3_TAG_ASR_SAMPLES="5",
    )
    return values


def tool_names(schemas):
    return {schema["function"]["name"] for schema in schemas}


class FlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_model_clients_are_closed_once_per_instance(self):
        first = SimpleNamespace(
            model="first",
            client=SimpleNamespace(close=AsyncMock()),
        )
        second = SimpleNamespace(
            model="second",
            client=SimpleNamespace(close=AsyncMock()),
        )

        await close_model_clients(first, first, second, context="test")

        first.client.close.assert_awaited_once_with()
        second.client.close.assert_awaited_once_with()

    async def test_worker_compression_is_limited_to_one_actual_compression(self):
        class Model:
            context_size = 100

            def __init__(self):
                self.tokens = 20

            async def count_tokens(self, **kwargs):
                return self.tokens

        model = Model()
        agent = SimpleNamespace(
            context_config=SimpleNamespace(trigger_ratio=0.7),
            model=model,
            state=SimpleNamespace(context=[1, 2, 3]),
            _prepare_model_input=lambda: None,
        )

        async def prepare():
            return {"messages": []}

        agent._prepare_model_input = prepare
        middleware = CompressionLimitMiddleware(max_compressions=1)
        calls = 0

        async def compress(**kwargs):
            nonlocal calls
            calls += 1
            agent.state.context.pop(0)

        await middleware.on_compress_context(
            agent,
            {"context_config": None},
            compress,
        )
        self.assertEqual(middleware.count, 1)
        self.assertEqual(calls, 1)

        # 压缩一次后，普通的每轮检查不会误伤Worker。
        model.tokens = 20
        await middleware.on_compress_context(
            agent,
            {"context_config": None},
            compress,
        )
        self.assertEqual(calls, 1)

        # 只有再次真正达到压缩阈值时才终止。
        model.tokens = 70
        with self.assertRaisesRegex(RuntimeError, "1次"):
            await middleware.on_compress_context(
                agent,
                {"context_config": None},
                compress,
            )
        self.assertEqual(calls, 1)

        # AgentScope允许在同一条message内部按block切分；这也算一次压缩。
        block_agent = SimpleNamespace(
            context_config=SimpleNamespace(trigger_ratio=0.7),
            model=Model(),
            state=SimpleNamespace(
                context=[SimpleNamespace(content=[object(), object()])]
            ),
        )

        async def prepare_blocks():
            return {"messages": []}

        async def compress_one_block(**kwargs):
            del kwargs
            block_agent.state.context[0].content.pop(0)

        block_agent._prepare_model_input = prepare_blocks
        block_middleware = CompressionLimitMiddleware(max_compressions=1)
        await block_middleware.on_compress_context(
            block_agent,
            {"context_config": None},
            compress_one_block,
        )
        self.assertEqual(block_middleware.count, 1)

    async def test_team_uses_workspace_and_official_task_tools(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, environment(), clear=True),
        ):
            settings = load_settings("/nonexistent")
            async with LocalWorkspace(
                workdir=folder,
                skill_paths=[
                    str(settings.report_skill_path),
                    str(settings.html_skill_path),
                ],
                instructions=WEEKLY_WORKSPACE_INSTRUCTIONS,
            ) as workspace:
                skill = next(
                    item
                    for item in await workspace.list_skills()
                    if item.name == settings.report_skill_name
                )
                state = AgentState(session_id="test")
                team = await build_team(
                    settings,
                    workspace,
                    state,
                    None,
                    skill,
                )
                try:
                    names = tool_names(await team.leader.toolkit.get_tool_schemas())
                    self.assertTrue(
                        {
                            "Bash",
                            "Read",
                            "Write",
                            "Edit",
                            "Glob",
                            "Grep",
                            "TaskGet",
                            "TaskList",
                            "TaskUpdate",
                            "Skill",
                        }.issubset(names),
                        names,
                    )
                    self.assertFalse(
                        {"WeeklyTasks", "WeeklyRender", "WeeklyData"} & names
                    )
                    self.assertNotIn("TaskCreate", names)
                    self.assertEqual(
                        set(team.members),
                        {"DataWorker", "ConversationWorker", "Writer"},
                    )
                    self.assertIs(team.leader.state, state)
                    self.assertEqual(
                        [type(item) for item in team.leader._reply_middlewares],
                        [TracingMiddleware, EventLoggingMiddleware],
                    )
                    self.assertEqual(
                        [
                            type(item)
                            for item in team.leader._compress_context_middlewares
                        ],
                        [CompressionLoggingMiddleware],
                    )
                    self.assertIsNot(
                        team.leader.model,
                        team.leader.compression_model,
                    )
                    self.assertEqual(team.leader.model.model, settings.leader.name)
                    self.assertEqual(
                        team.leader.compression_model.model,
                        settings.leader.name,
                    )

                    factory = team.members["DataWorker"].agent.factory
                    data_spec = team.members["DataWorker"].agent.spec
                    first = await factory.create(data_spec)
                    second = await factory.create(data_spec)
                    try:
                        self.assertNotEqual(
                            first.state.session_id,
                            second.state.session_id,
                        )
                        self.assertEqual(first.state.context, [])
                        self.assertEqual(second.state.context, [])
                        self.assertEqual(
                            [type(item) for item in first._reply_middlewares],
                            [TracingMiddleware, EventLoggingMiddleware],
                        )
                        self.assertEqual(
                            [
                                type(item)
                                for item in first._compress_context_middlewares
                            ],
                            [
                                CompressionLoggingMiddleware,
                                CompressionLimitMiddleware,
                            ],
                        )
                        worker_tools = tool_names(
                            await first.toolkit.get_tool_schemas()
                        )
                        self.assertEqual(worker_tools, {"Bash", "Read", "Write"})
                        self.assertNotIn("Skill", worker_tools)
                        first_prompt = await first._get_system_prompt()
                        self.assertIn(str(skill.dir), first_prompt)
                        self.assertNotIn("Skill查看器读取", first_prompt)
                        self.assertEqual(first.model.model, settings.worker.name)
                        self.assertEqual(
                            first.compression_model.model,
                            settings.leader.name,
                        )
                        self.assertIsNot(first.model, first.compression_model)
                        self.assertEqual(
                            first.compression_model.stream,
                            settings.model["stream"],
                        )

                        conversation = await factory.create(
                            team.members["ConversationWorker"].agent.spec
                        )
                        try:
                            conversation_tools = tool_names(
                                await conversation.toolkit.get_tool_schemas()
                            )
                            self.assertEqual(conversation_tools, {"Read", "Write"})
                        finally:
                            await factory.close(conversation)

                        writer = await factory.create(team.members["Writer"].agent.spec)
                        try:
                            writer_tools = tool_names(
                                await writer.toolkit.get_tool_schemas()
                            )
                            self.assertEqual(
                                writer_tools,
                                {"Bash", "Read", "Write"},
                            )
                            writer_prompt = await writer._get_system_prompt()
                            self.assertIn("build-chapter", writer_prompt)
                        finally:
                            await factory.close(writer)
                    finally:
                        await factory.close(first)
                        await factory.close(second)
                finally:
                    await close_agent_models(team.leader)

    def test_member_specs_make_model_and_tool_policy_explicit(self):
        with patch.dict(os.environ, environment(), clear=True):
            settings = load_settings("/nonexistent")

        specs = {spec.name: spec for spec in member_specs(settings)}
        self.assertIs(specs["DataWorker"].model, settings.worker)
        self.assertIs(specs["ConversationWorker"].model, settings.worker)
        self.assertIs(specs["Writer"].model, settings.leader)
        self.assertTrue(
            all(spec.compression_model is settings.leader for spec in specs.values())
        )
        self.assertTrue(
            all(spec.permission is settings.permission for spec in specs.values())
        )
        self.assertNotIn("Bash", specs["ConversationWorker"].allowed_tools)

    async def test_workspace_instructions_disable_project_exploration(self):
        with tempfile.TemporaryDirectory() as folder:
            async with LocalWorkspace(
                workdir=folder,
                instructions=WEEKLY_WORKSPACE_INSTRUCTIONS,
            ) as workspace:
                instructions = await workspace.get_instructions()
                self.assertIn("禁止盘点环境", instructions)
                self.assertIn("第一个工具调用", instructions)
                self.assertIn(folder, instructions)

    async def test_official_tasks_live_in_agent_state(self):
        state = AgentState(session_id="test")
        from agentscope.state import Task

        state.tasks_context.tasks = [
            Task(id="1", subject="生成第02章", description="写入02", metadata={}),
            Task(id="2", subject="生成第03章", description="写入03", metadata={}),
        ]
        await TaskUpdate().call(
            state,
            task_id="2",
            add_blocked_by=["1"],
            owner="Writer",
        )

        listing = await TaskList().call(state)
        text = listing.content[0].text
        self.assertIn("1 [pending]", text)
        self.assertIn("2 [pending]", text)
        self.assertIn("blocked by 1", text)
        self.assertEqual(len(state.tasks_context.tasks), 2)
        self.assertEqual(state.tasks_context.tasks[1].owner, "Writer")

    def test_html_build_is_skill_script_not_app_tool(self):
        plan = (
            ROOT / "skills/auto-weekly-report-v3-online/references/任务计划.md"
        ).read_text(encoding="utf-8")
        script = ROOT / "skills/auto-weekly-report-v3-online/scripts/workflow.py"
        self.assertTrue(script.is_file())
        self.assertIn("build-chapter", plan)
        self.assertIn("build-report", plan)
        self.assertNotIn(" render --run-dir report", plan)
        self.assertIn("| 16 | Writer |", plan)


if __name__ == "__main__":
    unittest.main()
