"""按配置档位分别构造推理模型和上下文压缩模型。"""

from typing import Literal

from agentscope.credential import OpenAICredential
from agentscope.model import OpenAIChatModel

from .config import ModelProfile
from .message_format import WeeklyChatFormatter


def build_model(
    settings,
    profile: ModelProfile,
    *,
    purpose: Literal["reasoning", "compression"] = "reasoning",
):
    """按档位和用途创建独立模型客户端；本函数不调用模型 API。

    ``profile`` 只包含模型名称和上下文额度。推理与压缩用途都遵循
    ``AUTO_WEEKLY5_MODEL_STREAM``，但使用独立模型客户端。
    """
    if purpose not in {"reasoning", "compression"}:
        raise ValueError(f"未知模型用途：{purpose}")

    options = dict(settings.model)
    options["context_size"] = profile.context_tokens
    client = dict(settings.client)
    model = OpenAIChatModel(
        credential=OpenAICredential(
            api_key=settings.values["OPENAI_API_KEY"],
            base_url=settings.values["OPENAI_BASE_URL"],
        ),
        model=profile.name,
        parameters=OpenAIChatModel.Parameters(**settings.model_parameters),
        client_kwargs=client,
        **options,
    )
    # 推理、压缩及预检都走同一个发送入口：兼容消息角色、规范化空工具参数，
    # 原始上下文和持久化历史保持不变。
    model.formatter = WeeklyChatFormatter(
        input_types=model.formatter.input_types,
        message_format=settings.message_format,
    )
    return model
