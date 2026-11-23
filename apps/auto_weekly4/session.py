"""会话保存中间件：将每轮结束时的官方 AgentState 写入官方存储。"""

import logging

from agentscope.middleware import MiddlewareBase

logger = logging.getLogger(__name__)


class SessionPersistenceMiddleware(MiddlewareBase):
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
            except Exception:
                if failure is None:
                    raise
                # save 已记录错误；保留原始运行异常，避免重复报错。
