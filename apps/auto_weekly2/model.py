"""串行聊天工具循环；直接返回文字，不做报告验收。"""

import asyncio
import json
import random
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from openai import AsyncOpenAI, RateLimitError

from .resources import load_tools

TOOLS = load_tools()


def retry_seconds(exc):
    header = (
        exc.response.headers.get("retry-after") if exc.response is not None else None
    )
    if header:
        try:
            return max(0, float(header))
        except ValueError:
            try:
                return max(
                    0,
                    (
                        parsedate_to_datetime(header) - datetime.now(timezone.utc)
                    ).total_seconds(),
                )
            except (ValueError, TypeError):
                pass
    return 120 + random.uniform(0, 5)


class Model:
    def __init__(self, values, log, sleep=asyncio.sleep):
        self.client = AsyncOpenAI(
            api_key=values["OPENAI_API_KEY"],
            base_url=values.get("OPENAI_BASE_URL")
            or "https://openai.uniin.cn/openapi/v2",
            timeout=float(values.get("OPENAI_TIMEOUT") or 180),
            max_retries=0,
        )
        self.name = values.get("OPENAI_MODEL") or "deepseek-v4-flash-czf0"
        self.log, self.sleep = log, sleep

    async def request(self, messages, tools):
        for attempt in range(3):
            self.log(
                "model_input",
                dict(
                    model=self.name, messages=messages, tools=tools, attempt=attempt + 1
                ),
            )
            try:
                result = await self.client.chat.completions.create(
                    model=self.name,
                    messages=messages,
                    **({"tools": tools, "parallel_tool_calls": False} if tools else {}),
                )
                self.log("model_output", result.model_dump(mode="json"))
                return result.choices[0].message
            except RateLimitError as exc:
                if attempt == 2:
                    raise
                delay = retry_seconds(exc)
                while delay > 0:
                    step = min(delay, 30)
                    self.log(
                        "rate_limit_wait",
                        dict(remaining_seconds=round(delay), attempt=attempt + 1),
                    )
                    await self.sleep(step)
                    delay -= step

    async def chapter(self, prompt, payload, functions, progress):
        messages = [
            dict(role="system", content=prompt),
            dict(
                role="user",
                content=json.dumps(payload, ensure_ascii=False, default=str),
            ),
        ]
        prose = []
        try:
            for turn in range(10):
                message = await self.request(
                    messages, TOOLS if functions and turn < 9 else []
                )
                messages.append(message.model_dump(exclude_none=True))
                if message.content:
                    prose.append(message.content)
                    progress("\n\n".join(prose))
                if not message.tool_calls:
                    break
                for call in message.tool_calls:
                    self.log(
                        "tool_input",
                        dict(
                            name=call.function.name, arguments=call.function.arguments
                        ),
                    )
                    try:
                        args = json.loads(call.function.arguments)
                        result = functions[call.function.name](**args)
                    except Exception as exc:
                        result = dict(error=type(exc).__name__, message=str(exc))
                    self.log(
                        "tool_output", dict(name=call.function.name, result=result)
                    )
                    messages.append(
                        dict(
                            role="tool",
                            tool_call_id=call.id,
                            content=json.dumps(result, ensure_ascii=False, default=str),
                        )
                    )
            return "\n\n".join(prose)
        finally:
            if prose:
                progress("\n\n".join(prose))

    async def close(self):
        await self.client.close()
