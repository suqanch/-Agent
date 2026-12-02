"""app5 会话生命周期：创建/恢复工作目录并持久化 Leader 状态。"""

import logging
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from agentscope.app.storage import SessionConfig
from agentscope.event import UserInterruptEvent
from agentscope.middleware import MiddlewareBase
from agentscope.state import AgentState

logger = logging.getLogger(__name__)
interrupt_logger = logging.getLogger("apps.auto_weekly5.events")


class SessionNotFound(ValueError):
    """请求恢复的 app5 会话不存在。"""


@dataclass(frozen=True)
class SessionContext:
    """main 启动后所需的最小会话信息。"""

    session_id: str
    workdir: Path
    state: AgentState
    resumed: bool


async def open_or_create_session(storage, settings, requested_id=None):
    """恢复已有会话，或创建一个与工作目录一一对应的新会话。

    这里只处理官方 session 记录和工作目录；不读取、比较或更新 Skill。
    """
    if requested_id:
        record = await storage.get_session(
            settings.user_id,
            settings.agent_id,
            requested_id,
        )
        if record is None:
            raise SessionNotFound(requested_id)
        workdir = Path(record.config.cwd)
        workdir.mkdir(parents=True, exist_ok=True)
        return SessionContext(requested_id, workdir, record.state, resumed=True)

    session_id = uuid4().hex
    workdir = settings.output / session_id
    workdir.mkdir(parents=True, exist_ok=False)
    state = AgentState(session_id=session_id)
    await storage.upsert_session(
        settings.user_id,
        settings.agent_id,
        SessionConfig(
            workspace_id=session_id,
            cwd=str(workdir),
            name=settings.session_name_template.format(
                start=settings.scope["AUTO_WEEKLY3_START_DATE"],
                end=settings.scope["AUTO_WEEKLY3_END_DATE"],
                account_id=settings.scope["AUTO_WEEKLY3_ACCOUNT_ID"],
            ),
        ),
        state,
        session_id,
    )
    return SessionContext(session_id, workdir, state, resumed=False)


class SessionPersistenceMiddleware(MiddlewareBase):
    """每轮结束时将 Leader 的官方 AgentState 写回官方存储。"""

    def __init__(self, storage, session_id, user_id, agent_id):
        self.user_id = user_id
        self.agent_id = agent_id
        self.storage = storage
        self.session_id = session_id

    async def save(self, agent):
        try:
            await self.storage.update_session_state(
                user_id=self.user_id,
                agent_id=self.agent_id,
                session_id=self.session_id,
                state=agent.state,
            )
        except Exception:
            logger.exception("会话保存失败：session=%s", self.session_id)
            raise

    async def on_reply(self, agent, input_kwargs, next_handler):
        inputs = input_kwargs.get("inputs")
        is_interrupt = isinstance(inputs, UserInterruptEvent)
        if is_interrupt:
            pending = agent.state.get_awaiting_tool_calls(agent.name)
            interrupt_logger.info(
                "interrupt_cleanup_started session=%s reply_id=%s "
                "pending_count=%d pending_tools=%s pending_tool_call_ids=%s",
                self.session_id,
                inputs.reply_id,
                len(pending),
                ",".join(tool.name for tool in pending) or "none",
                ",".join(tool.id for tool in pending) or "none",
            )

        failure = None
        try:
            async for event in next_handler(**input_kwargs):
                yield event
        except BaseException as exc:
            failure = exc
            raise
        finally:
            try:
                await self.save(agent)
            except Exception as save_failure:
                if is_interrupt:
                    interrupt_logger.error(
                        "interrupt_cleanup_failed session=%s reply_id=%s "
                        "persisted=false error_type=%s",
                        self.session_id,
                        inputs.reply_id,
                        type(save_failure).__name__,
                    )
                if failure is None:
                    raise
                # save 已记录错误；保留原始运行异常，避免覆盖真正失败原因。
            else:
                if is_interrupt:
                    remaining = agent.state.get_awaiting_tool_calls(agent.name)
                    if failure is not None or remaining:
                        error_type = (
                            type(failure).__name__
                            if failure is not None
                            else "PendingToolCalls"
                        )
                        interrupt_logger.error(
                            "interrupt_cleanup_failed session=%s reply_id=%s "
                            "persisted=true pending_count=%d "
                            "pending_tool_call_ids=%s error_type=%s",
                            self.session_id,
                            inputs.reply_id,
                            len(remaining),
                            ",".join(tool.id for tool in remaining) or "none",
                            error_type,
                        )
                    else:
                        interrupt_logger.info(
                            "interrupt_cleanup_completed session=%s "
                            "reply_id=%s persisted=true pending_count=0",
                            self.session_id,
                            inputs.reply_id,
                        )

