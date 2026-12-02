"""app5专用的小型Agent中间件。"""

from agentscope.middleware import MiddlewareBase


class CompressionLimitMiddleware(MiddlewareBase):
    """限制单个Worker Agent生命周期内的上下文压缩次数。"""

    def __init__(self, max_compressions=1):
        if max_compressions < 0:
            raise ValueError("max_compressions不能小于0")
        self.max_compressions = max_compressions
        self.count = 0

    @staticmethod
    def _content_units(context):
        """Count blocks, while keeping simple test doubles as one unit."""
        return sum(
            len(message.content) if hasattr(message, "content") else 1
            for message in context
        )

    async def on_compress_context(
        self,
        agent,
        input_kwargs,
        next_handler,
    ):
        """第二次真正达到阈值时终止Worker，不是每轮无条件终止。"""
        if self.count >= self.max_compressions:
            config = input_kwargs.get("context_config") or agent.context_config
            # AgentScope 2.0.11的hook未向中间件提供token数。为了区分
            # “普通压缩检查”与“第二次真的需要压缩”，这里复用当前
            # Agent的模型输入组装结果，并使用与Agent内部一致的阈值判断。
            model_input = await agent._prepare_model_input()
            tokens = await agent.model.count_tokens(**model_input)
            threshold = config.trigger_ratio * agent.model.context_size
            if tokens >= threshold:
                raise RuntimeError(
                    f"Worker已达到上下文压缩次数上限（{self.max_compressions}次）",
                )
            # 未到阈值时，原始压缩实现也只会立即返回。
            return

        before = self._content_units(agent.state.context)
        await next_handler(**input_kwargs)
        if self._content_units(agent.state.context) < before:
            self.count += 1
