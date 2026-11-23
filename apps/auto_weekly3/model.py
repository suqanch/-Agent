"""在模型 API 边界持续重试，覆盖普通推理与上下文压缩。"""

import asyncio
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from uuid import uuid4

import httpx
import openai

from agentscope.credential import OpenAICredential
from agentscope.model import OpenAIChatModel

RATE_WORDS = ("调用频繁", "请求过于频繁", "请求频繁", "rate limit", "too many requests")


def is_transient(exc):
    """鉴权/上下文等配置错误优先停止；兼容公司网关非 429 的限流错误。"""
    status = getattr(exc, "status_code", None)
    body = str(getattr(exc, "body", "") or exc).lower()
    if status in (401, 403, 404) or any(
        word in body
        for word in (
            "context_length",
            "context length",
            "maximum context",
            "invalid_api_key",
        )
    ):
        return False
    return (
        isinstance(exc, (openai.APIConnectionError, openai.APITimeoutError))
        or status in (408, 429)
        or (status is not None and 500 <= status < 600)
        or any(word in body for word in RATE_WORDS)
    )


def retry_delay(exc, minimum):
    """Retry-After 支持秒和 HTTP 日期；不会缩短配置的等待间隔。"""
    response = getattr(exc, "response", None)
    header = response.headers.get("retry-after") if response is not None else None
    if header:
        try:
            seconds = float(header)
        except ValueError:
            try:
                seconds = (
                    parsedate_to_datetime(header) - datetime.now(UTC)
                ).total_seconds()
            except (ValueError, TypeError, OverflowError):
                seconds = minimum
        if 0 <= seconds < float("inf"):
            return max(minimum, seconds)
    return minimum


class RetryingModel(OpenAIChatModel):
    """只重试一次 API 调用，不重跑已执行的 SQL、文件写入或工作流。"""

    def __init__(self, settings, records, *, sleep=asyncio.sleep):
        self.settings, self.records, self.sleep = settings, records, sleep
        super().__init__(
            credential=OpenAICredential(
                api_key=settings.values["OPENAI_API_KEY"],
                base_url=settings.values["OPENAI_BASE_URL"],
            ),
            model=settings.values["OPENAI_MODEL"],
            parameters=self.Parameters(parallel_tool_calls=False),
            stream=False,
            max_retries=0,
            context_size=settings.context_size,
            client_kwargs={
                "timeout": settings.timeout,
                "max_retries": 0,
                "http_client": httpx.AsyncClient(
                    timeout=settings.timeout,
                    event_hooks={"response": [self.check_gateway_response]},
                ),
            },
        )

    @staticmethod
    async def check_gateway_response(response: httpx.Response):
        """网关可能以 HTTP 200 返回 {code, msg} 限流错误。"""
        if response.status_code != 200:
            return
        await response.aread()
        try:
            body = response.json()
        except ValueError:
            return
        if isinstance(body, dict) and not body.get("choices"):
            message = str(
                body.get("msg") or body.get("message") or body.get("error") or ""
            )
            if any(word in message.lower() for word in RATE_WORDS):
                raise openai.RateLimitError(message, response=response, body=body)

    async def _call_api(
        self, model_name, messages, tools=None, tool_choice=None, **kwargs
    ):
        call_id = uuid4().hex
        self.records.write(
            "model_input",
            call_id=call_id,
            model=model_name,
            messages=[m.model_dump(mode="json") for m in messages],
            tools=tools,
            tool_choice=tool_choice,
        )
        attempt = 0
        while True:
            attempt += 1
            self.records.status(
                f"模型调用 {call_id[:8]}：第 {attempt} 次尝试",
                call_id=call_id,
                attempt=attempt,
            )
            try:
                result = await super()._call_api(
                    model_name, messages, tools, tool_choice, **kwargs
                )
                self.records.write(
                    "model_output",
                    call_id=call_id,
                    attempt=attempt,
                    response=result,
                )
                return result
            except asyncio.CancelledError:
                self.records.write("model_cancelled", call_id=call_id, attempt=attempt)
                raise
            except Exception as exc:
                retry = is_transient(exc) and (
                    self.settings.retries == -1 or attempt <= self.settings.retries
                )
                self.records.write(
                    "model_error",
                    call_id=call_id,
                    attempt=attempt,
                    error_type=type(exc).__name__,
                    error=str(exc),
                    retry=retry,
                )
                if not retry:
                    raise
                delay = retry_delay(exc, self.settings.retry_seconds)
                next_at = (datetime.now(UTC) + timedelta(seconds=delay)).isoformat()
                self.records.status(
                    f"模型临时故障（{type(exc).__name__}），{delay:g} 秒后重试；下次 {next_at}",
                    call_id=call_id,
                    attempt=attempt,
                    wait_seconds=delay,
                    next_attempt_at=next_at,
                )
                try:
                    remaining = delay
                    while remaining > 0:
                        step = min(remaining, 30)
                        await self.sleep(step)
                        remaining -= step
                        if remaining > 0:
                            self.records.status(
                                f"等待重试：剩余 {remaining:g} 秒",
                                call_id=call_id,
                                attempt=attempt,
                            )
                except asyncio.CancelledError:
                    self.records.write(
                        "model_cancelled", call_id=call_id, attempt=attempt
                    )
                    raise
