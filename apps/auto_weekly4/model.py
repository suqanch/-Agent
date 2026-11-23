"""正式会话与预检共用模型装配；会话额外累计底层请求的 token 用量。"""

import asyncio
import time
from contextlib import aclosing
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from agentscope.credential import OpenAICredential
from agentscope.model import ChatResponse, OpenAIChatModel

from .diagnostics import log_model_request
from .message_format import CompatibleChatFormatter
from .token_usage import TokenUsageCounter


class UsageLoggingOpenAIChatModel(OpenAIChatModel):
    """在普通推理、压缩及结构化回退共用的请求入口计数，不改变请求参数。"""

    def __init__(
        self,
        *,
        token_usage_path,
        diagnostic_secrets=(),
        token_usage=None,
        model_role="work",
        **kwargs,
    ):
        self.token_usage = (
            token_usage
            if token_usage is not None
            else TokenUsageCounter(token_usage_path)
        )
        self.model_role = model_role
        self.diagnostic_secrets = diagnostic_secrets
        self.diagnostic_session_id = Path(token_usage_path).parent.parent.name
        super().__init__(**kwargs)

    async def _call_api(self, *args, **kwargs):
        attempt_id, started = uuid4().hex, time.monotonic()

        def diagnose(event, error=None, *, stage="api"):
            log_model_request(
                event,
                attempt_id=attempt_id,
                started=started,
                model=self.model,
                stream=self.stream,
                session_id=self.diagnostic_session_id,
                messages=kwargs.get("messages", args[1] if len(args) > 1 else None),
                tools=kwargs.get("tools", args[2] if len(args) > 2 else None),
                error=error,
                secrets=self.diagnostic_secrets,
                stage=stage,
                model_role=self.model_role,
            )

        diagnose("started")
        try:
            response = await super()._call_api(*args, **kwargs)
        except BaseException as exc:
            diagnose("failed" if isinstance(exc, Exception) else "cancelled", exc)
            # 请求失败或取消且没有返回 usage，不能声称真实消耗为零。
            self.token_usage.record(None)
            raise

        if isinstance(response, ChatResponse):
            self.token_usage.record(response.usage)
            diagnose("succeeded")
            return response

        async def stream():
            # 底层流不保证有 is_last=True；usage 可能重复携带的是累计快照。
            # 始终覆盖为最后一个有效值，在结束、异常或关闭时只结算一次。
            usage = None
            try:
                async with aclosing(response):
                    async for chunk in response:
                        if chunk.usage is not None:
                            usage = chunk.usage
                        yield chunk
            except (asyncio.CancelledError, GeneratorExit):
                diagnose("cancelled", stage="stream")
                raise
            except BaseException as exc:
                diagnose("failed", exc, stage="stream")
                raise
            else:
                diagnose("succeeded", stage="stream")
            finally:
                self.token_usage.record(usage)

        return stream()


def build_model(settings, *, workdir=None, role="work", token_usage=None):
    if role == "compression":
        settings = compression_settings(settings)
    elif role != "work":
        raise ValueError("未知模型用途")
    # 预检没有会话工作区，沿用原模型，不把预检消耗混进正式会话。
    model_class = OpenAIChatModel
    tracking = {}
    if workdir is not None:
        model_class = UsageLoggingOpenAIChatModel
        tracking["token_usage"] = token_usage
        tracking["model_role"] = role
        tracking["token_usage_path"] = Path(workdir) / "logs" / "token_usage.json"
        tracking["diagnostic_secrets"] = tuple(
            value
            for key, value in settings.values.items()
            if value
            and key.upper().endswith(("API_KEY", "PASSWORD", "SECRET", "TOKEN"))
        )
    model = model_class(
        credential=OpenAICredential(
            api_key=settings.values["OPENAI_API_KEY"],
            base_url=settings.values["OPENAI_BASE_URL"],
        ),
        model=settings.values["OPENAI_MODEL"],
        parameters=OpenAIChatModel.Parameters(**settings.model_parameters),
        **settings.model,
        client_kwargs=settings.client,
        **tracking,
    )
    # 预检、正式推理与压缩均通过同一 formatter；不在各调用点重复处理。
    model.formatter = CompatibleChatFormatter(
        input_types=model.formatter.input_types,
        message_format=settings.message_format,
    )
    return model


def compression_settings(settings):
    """压缩独立超时和重试，共用连接凭据及协议兼容设置。"""
    return replace(
        settings,
        values=settings.values
        | {"OPENAI_MODEL": settings.values["AUTO_WEEKLY4_COMPRESSION_MODEL"]},
        model=settings.model
        | {
            "stream": False,
            "context_size": settings.compression_model["context_size"],
            "max_retries": settings.compression_model["max_retries"],
            "retry_delay": settings.compression_model["retry_delay"],
        },
        client={"timeout": settings.compression_model["timeout"], "max_retries": 0},
    )
