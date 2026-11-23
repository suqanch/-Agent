"""使用官方TeamPipeline、Task工具和LocalWorkspace组装周报团队。"""

import logging
from uuid import uuid4

from agentscope.agent import Agent, ReActConfig
from agentscope.middleware import TracingMiddleware
from agentscope.pipeline import TeamMember, TeamPipeline
from agentscope.state import AgentState
from agentscope.tool import (
    TaskGet,
    TaskList,
    TaskUpdate,
    Toolkit,
)

from .middleware import CompressionLimitMiddleware
from .model import build_model
from .prompts import leader_prompt, worker_prompt

logger = logging.getLogger(__name__)


class WorkerFactory:
    """每次分派创建一个空白Worker，任务正文由TeamAssign完整传入。"""

    def __init__(self, settings, workspace, skill):
        self.settings = settings
        self.workspace = workspace
        self.skill = skill

    async def create(self, member):
        """创建独立模型、状态、工具箱和上下文。"""
        settings = self.settings
        state = AgentState(session_id=f"worker-{member}-{uuid4().hex}")
        state.permission_context.mode = settings.permission
        model = build_model(
            settings,
            "writer" if member == "Writer" else "worker",
        )
        # Worker不是编程助手：不给Glob/Grep/Edit，也不安装
        # Skill Viewer。只有Writer的任务16需要Bash运行渲染脚本。
        allowed = {"Read", "Write"}
        if member == "Writer":
            allowed.add("Bash")
        tools = [
            tool
            for tool in await self.workspace.list_tools()
            if tool.name in allowed
        ]
        missing = allowed - {tool.name for tool in tools}
        if missing:
            raise RuntimeError(f"LocalWorkspace缺少Worker工具：{sorted(missing)}")
        return Agent(
            name=member,
            system_prompt=worker_prompt(
                member,
                self.skill.dir,
                self.workspace.workdir,
            ),
            model=model,
            state=state,
            toolkit=Toolkit(tools=tools),
            offloader=self.workspace,
            middlewares=[
                TracingMiddleware(),
                CompressionLimitMiddleware(max_compressions=1),
            ],
            model_config=settings.model_config,
            context_config=settings.context_config,
            injection_config=settings.injection_config,
            react_config=ReActConfig(
                **(
                    settings.react_config.model_dump()
                    | {"max_iters": settings.worker_max_iters}
                )
            ),
        )

    @staticmethod
    async def close(worker):
        """每个任务完成后立即释放本次Worker模型客户端。"""
        try:
            await worker.model.client.close()
        except Exception:  # noqa: BLE001 - 关闭失败不覆盖任务回复
            logger.warning(
                "关闭Worker模型客户端失败：session=%s",
                worker.state.session_id,
            )


class FreshMember(Agent):
    """TeamMember适配器：每次TeamAssign都转给一个全新Agent。"""

    def __init__(self, name, placeholder_model, factory):
        # TeamMember要求成员是Agent；reply_stream完全由下方实现接管，
        # placeholder_model不会用于成员推理。
        super().__init__(
            name=name,
            system_prompt="每次分派创建独立Worker。",
            model=placeholder_model,
        )
        self.factory = factory

    async def reply_stream(
        self,
        inputs=None,
        structured_schema=None,
        yield_final_msg=False,
    ):
        worker = await self.factory.create(self.name)
        self.state = worker.state
        try:
            async for event in worker.reply_stream(
                inputs,
                structured_schema=structured_schema,
                yield_final_msg=yield_final_msg,
            ):
                yield event
        finally:
            await self.factory.close(worker)


async def build_team(settings, workspace, state, persistence, skill):
    """装配团队；不创建业务任务、不读取prepared、不运行Skill脚本。"""
    state.permission_context.mode = settings.permission
    leader_model = build_model(settings, "leader")
    leader_middlewares = [TracingMiddleware()]
    if persistence is not None:
        leader_middlewares.insert(0, persistence)

    leader = Agent(
        name=settings.agent_id,
        system_prompt=leader_prompt(settings, skill),
        model=leader_model,
        state=state,
        toolkit=Toolkit(
            tools=[
                *(await workspace.list_tools()),
                TaskGet(),
                TaskList(),
                TaskUpdate(),
            ],
            skills_or_loaders=[skill],
        ),
        offloader=workspace,
        middlewares=leader_middlewares,
        model_config=settings.model_config,
        context_config=settings.context_config,
        react_config=settings.react_config,
        injection_config=settings.injection_config,
    )

    factory = WorkerFactory(settings, workspace, skill)
    members = [
        TeamMember(
            agent=FreshMember("DataWorker", leader_model, factory),
            description="分析结构化统计，直接写第02或04章Markdown。",
        ),
        TeamMember(
            agent=FreshMember("ConversationWorker", leader_model, factory),
            description="分析一个03或05专题，直接写约定的专题JSON。",
        ),
        TeamMember(
            agent=FreshMember("Writer", leader_model, factory),
            description="汇总章节；任务16写第06章并按Skill命令执行render。",
        ),
    ]
    return TeamPipeline(leader=leader, members=members, reset_members=True)
