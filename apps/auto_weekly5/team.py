"""使用官方TeamPipeline、Task工具和LocalWorkspace组装周报团队。"""

import logging
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from agentscope.agent import Agent, ReActConfig
from agentscope.middleware import TracingMiddleware
from agentscope.permission import PermissionMode
from agentscope.pipeline import TeamMember, TeamPipeline
from agentscope.state import AgentState
from agentscope.tool import (
    TaskGet,
    TaskList,
    TaskUpdate,
    Toolkit,
)

from .config import ModelProfile
from .middleware import CompressionLimitMiddleware
from .model import build_model
from .observability import CompressionLoggingMiddleware, EventLoggingMiddleware
from .prompts import leader_prompt, worker_prompt

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MemberSpec:
    """一个成员的模型、工具、权限和职责配置。"""

    name: str
    model: ModelProfile
    compression_model: ModelProfile
    allowed_tools: frozenset[str]
    description: str
    permission: PermissionMode | None = None


def member_specs(settings):
    """把运行时模型档位写入显式成员配置。"""
    return (
        MemberSpec(
            name="DataWorker",
            model=settings.worker,
            compression_model=settings.leader,
            allowed_tools=frozenset({"Read", "Write", "Bash"}),
            description="分析结构化统计，写第02或04章Markdown并按任务构建章节HTML。",
            permission=settings.permission,
        ),
        MemberSpec(
            name="ConversationWorker",
            model=settings.worker,
            compression_model=settings.leader,
            allowed_tools=frozenset({"Read", "Write"}),
            description="分析一个03或05专题，直接写约定的专题JSON。",
            permission=settings.permission,
        ),
        MemberSpec(
            name="Writer",
            model=settings.leader,
            compression_model=settings.leader,
            allowed_tools=frozenset({"Read", "Write", "Bash"}),
            description="汇总章节并按任务构建章节HTML；任务16还构建完整报告。",
            permission=settings.permission,
        ),
    )


async def close_model_clients(*models, context="Agent"):
    """按实例去重关闭模型客户端，关闭失败不覆盖原任务结果。"""
    seen = set()
    for model in models:
        if model is None or id(model) in seen:
            continue
        seen.add(id(model))
        try:
            await model.client.close()
        except Exception:  # noqa: BLE001 - 关闭失败不覆盖任务回复
            logger.warning(
                "关闭%s模型客户端失败：model=%s",
                context,
                getattr(model, "model", type(model).__name__),
            )


async def close_agent_models(agent):
    """关闭一个Agent拥有的推理和压缩客户端。"""
    await close_model_clients(
        agent.model,
        agent.compression_model,
        context=f"{agent.name}/{agent.state.session_id}",
    )


class WorkerFactory:
    """每次分派创建一个空白Worker，任务正文由TeamAssign完整传入。"""

    def __init__(self, settings, workspace, skill):
        self.settings = settings
        self.workspace = workspace
        self.skill = skill

    async def create(self, spec: MemberSpec):
        """创建独立模型、状态、工具箱和上下文。"""
        settings = self.settings
        state = AgentState(session_id=f"worker-{spec.name}-{uuid4().hex}")
        state.permission_context.mode = spec.permission or settings.permission
        model = None
        compression_model = None
        try:
            model = build_model(settings, spec.model, purpose="reasoning")
            compression_model = build_model(
                settings,
                spec.compression_model,
                purpose="compression",
            )
            tools = [
                tool
                for tool in await self.workspace.list_tools()
                if tool.name in spec.allowed_tools
            ]
            missing = spec.allowed_tools - {tool.name for tool in tools}
            if missing:
                raise RuntimeError(f"LocalWorkspace缺少Worker工具：{sorted(missing)}")
            middlewares = [TracingMiddleware(), EventLoggingMiddleware()]
            if settings.compression_log_enabled:
                middlewares.append(
                    CompressionLoggingMiddleware(
                        Path(self.workspace.workdir) / settings.compression_log_dir,
                        save_summary=settings.compression_save_summary,
                    )
                )
            middlewares.append(CompressionLimitMiddleware(max_compressions=1))
            return Agent(
                name=spec.name,
                system_prompt=worker_prompt(
                    spec.name,
                    self.skill.dir,
                    self.workspace.workdir,
                ),
                model=model,
                compression_model=compression_model,
                state=state,
                toolkit=Toolkit(tools=tools),
                offloader=self.workspace,
                middlewares=middlewares,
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
        except BaseException:
            await close_model_clients(
                model,
                compression_model,
                context=f"{spec.name}/{state.session_id}",
            )
            raise

    @staticmethod
    async def close(worker):
        """每个任务完成后立即释放本次Worker的两个模型客户端。"""
        await close_agent_models(worker)


class FreshMember(Agent):
    """TeamMember适配器：每次TeamAssign都转给一个全新Agent。"""

    def __init__(self, spec, registration_model, factory):
        # TeamMember要求成员是Agent；reply_stream完全由下方实现接管，
        # registration_model不会用于成员推理或压缩。
        super().__init__(
            name=spec.name,
            system_prompt="每次分派创建独立Worker。",
            model=registration_model,
        )
        self.spec = spec
        self.factory = factory

    async def reply_stream(
        self,
        inputs=None,
        structured_schema=None,
        yield_final_msg=False,
    ):
        worker = await self.factory.create(self.spec)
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
    leader_model = build_model(settings, settings.leader, purpose="reasoning")
    try:
        leader_compression_model = build_model(
            settings,
            settings.leader,
            purpose="compression",
        )
    except BaseException:
        await close_model_clients(leader_model, context="Leader构建")
        raise
    leader_middlewares = [TracingMiddleware(), EventLoggingMiddleware()]
    if settings.compression_log_enabled:
        leader_middlewares.append(
            CompressionLoggingMiddleware(
                Path(workspace.workdir) / settings.compression_log_dir,
                save_summary=settings.compression_save_summary,
            )
        )
    if persistence is not None:
        leader_middlewares.insert(0, persistence)

    try:
        leader = Agent(
            name=settings.agent_id,
            system_prompt=leader_prompt(settings, skill),
            model=leader_model,
            compression_model=leader_compression_model,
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
                agent=FreshMember(spec, leader_model, factory),
                description=spec.description,
            )
            for spec in member_specs(settings)
        ]
        return TeamPipeline(leader=leader, members=members, reset_members=True)
    except BaseException:
        await close_model_clients(
            leader_model,
            leader_compression_model,
            context="Leader构建",
        )
        raise
