"""模型网关的消息格式适配；只改变发送副本，不改写会话历史。"""

from copy import deepcopy
from typing import Literal

from agentscope.formatter import OpenAIChatFormatter


def merge_user_turns(messages):
    """合并相邻 user 消息，返回新的 OpenAI 格式消息列表。

    输入 messages 是 OpenAIChatFormatter.format() 产出的 list[dict]，
    不是 AgentScope 的 Msg 列表。每个字典必须有 role；content 可以是
    字符串、内容分段列表（如文本、图片），也可以缺省或为 None。
    消息还可以带 name、tool_calls、tool_call_id 等字段。

    输出仍是 list[dict]，保持原有消息顺序，只有连续的 user 会合并。
    合并后的 content 是分段列表：字符串先变成文本分段，再在两条
    消息之间插入一个 text 为 "\\n\\n" 的文本分段。未参与合并的
    消息保留原有 content 结构。合并双方 name 不同时移除 name，
    其他字段沿用第一条消息；后续 user 的其他字段不会额外合并。

    例如输入：
        [{"role": "user", "content": "你好"},
         {"role": "user", "content": "请分析"}]
    返回：
        [{"role": "user", "content": [
            {"type": "text", "text": "你好"},
            {"type": "text", "text": "\\n\\n"},
            {"type": "text", "text": "请分析"}]}]

    deepcopy(messages) 先递归复制整个列表及其中的字典、分段等对象；
    for 每次取出副本中的一条消息。后续修改 content 或删除 name
    都只影响副本，不会改动调用方传入的消息及其嵌套内容。

    文本/多模态内容保持顺序；其他角色作为合并边界。
    不伪造 assistant，不把 tool 改成 user，也不跨工具结果合并消息。
    标准 OpenAI 的工具调用 ID、参数及结果配对原样保留。
    """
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

        # 保留分段边界，避免摘要、用户正文与运行提示直接粘连。
        previous["content"] = (
            parts(previous.get("content"))
            + [{"type": "text", "text": "\n\n"}]
            + parts(message.get("content"))
        )
        if previous.get("name") != message.get("name"):
            previous.pop("name", None)
    return result


class CompatibleChatFormatter(OpenAIChatFormatter):
    message_format: Literal["openai", "merge_user_turns"] = "openai"

    async def format(self, msgs):
        messages = await super().format(msgs)
        return (
            merge_user_turns(messages)
            if self.message_format == "merge_user_turns"
            else messages
        )
