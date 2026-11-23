"""app5 TeamPipeline、官方Task和LocalWorkspace的离线测试。"""

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from dotenv import dotenv_values

from agentscope.state import AgentState
from agentscope.tool import TaskList, TaskUpdate
from agentscope.workspace import LocalWorkspace
from apps.auto_weekly5.config import ROOT, load_settings
from apps.auto_weekly5.middleware import CompressionLimitMiddleware
from apps.auto_weekly5.prompts import WEEKLY_WORKSPACE_INSTRUCTIONS
from apps.auto_weekly5.team import build_team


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
        AUTO_WEEKLY2_ACCOUNT_ID="test",
        AUTO_WEEKLY2_START_DATE="2026-11-02",
        AUTO_WEEKLY2_END_DATE="2026-11-09",
        AUTO_WEEKLY2_TAG_ASR_SAMPLES="5",
    )
    return values


def tool_names(schemas):
    return {schema["function"]["name"] for schema in schemas}


class FlowTests(unittest.IsolatedAsyncioTestCase):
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

    async def test_team_uses_workspace_and_official_task_tools(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, environment(), clear=True),
        ):
            settings = load_settings("/nonexistent")
            async with LocalWorkspace(
                workdir=folder,
                skill_paths=[str(settings.skill_path)],
                instructions=WEEKLY_WORKSPACE_INSTRUCTIONS,
            ) as workspace:
                skill = next(iter(await workspace.list_skills()))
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

                    factory = team.members["DataWorker"].agent.factory
                    first = await factory.create("DataWorker")
                    second = await factory.create("DataWorker")
                    try:
                        self.assertNotEqual(
                            first.state.session_id,
                            second.state.session_id,
                        )
                        self.assertEqual(first.state.context, [])
                        self.assertEqual(second.state.context, [])
                        worker_tools = tool_names(
                            await first.toolkit.get_tool_schemas()
                        )
                        self.assertEqual(worker_tools, {"Read", "Write"})
                        self.assertNotIn("Skill", worker_tools)
                        first_prompt = await first._get_system_prompt()
                        self.assertIn(str(skill.dir), first_prompt)
                        self.assertNotIn("Skill查看器读取", first_prompt)

                        writer = await factory.create("Writer")
                        try:
                            writer_tools = tool_names(
                                await writer.toolkit.get_tool_schemas()
                            )
                            self.assertEqual(
                                writer_tools,
                                {"Bash", "Read", "Write"},
                            )
                            writer_prompt = await writer._get_system_prompt()
                            self.assertIn(
                                f'{skill.dir}/scripts/workflow.py',
                                writer_prompt,
                            )
                        finally:
                            await factory.close(writer)
                    finally:
                        await factory.close(first)
                        await factory.close(second)
                finally:
                    await team.leader.model.client.close()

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

    def test_render_is_skill_script_not_app_tool(self):
        plan = (
            ROOT
            / "skills/auto-weekly-report-v2/references/任务计划.md"
        ).read_text(encoding="utf-8")
        script = ROOT / "skills/auto-weekly-report-v2/scripts/workflow.py"
        self.assertTrue(script.is_file())
        self.assertIn(
            'python "<skill.dir>/scripts/workflow.py" render --run-dir report',
            plan,
        )
        self.assertIn("| 16 | Writer |", plan)


if __name__ == "__main__":
    unittest.main()
