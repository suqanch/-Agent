"""app5 模型消息格式；只修改发送副本。"""

from copy import deepcopy
from typing import Literal

from agentscope.formatter import OpenAIChatFormatter


def merge_user_turns(messages):
    """合并相邻user消息，不跨assistant或tool边界。"""
    result = []
    for message in deepcopy(messages):
        if message["role"] != "user" or not result or result[-1]["role"] != "user":
            result.append(message)
            continue
        previous = result[-1]

        def parts(content):
            if isinstance(content, str):
                return [{"type": "text", "text": content}]
            return content or []

        previous["content"] = (
            parts(previous.get("content"))
            + [{"type": "text", "text": "\n\n"}]
            + parts(message.get("content"))
        )
        if previous.get("name") != message.get("name"):
            previous.pop("name", None)
    return result


class WeeklyChatFormatter(OpenAIChatFormatter):
    """沿用原消息协议，仅将工具调用的空参数字符串规范化为合法 JSON。

    部分模型对无参工具返回 arguments=""。本地工具能把它当作 {} 执行，
    但网关在下一轮解析历史工具调用时可能拒绝空字符串。因此只修正发出的
    messages 副本，不改 Msg、工具调用 ID、结果配对或 SQLite 中的原始记录。
    """

    message_format: Literal["openai", "merge_user_turns"] = "openai"

    async def format(self, msgs):
        # 官方 formatter 已创建新的协议字典；修改这些字典不会回写 Msg。
        messages = await super().format(msgs)
        if self.message_format == "merge_user_turns":
            messages = merge_user_turns(messages)
        for message in messages:
            for call in message.get("tool_calls", []):
                function = call["function"]
                arguments = function.get("arguments")
                # 只处理空串/纯空白，不尝试修复非空的错误 JSON 或补造业务参数。
                if isinstance(arguments, str) and not arguments.strip():
                    function["arguments"] = "{}"
        return messages
