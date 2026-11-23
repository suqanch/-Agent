"""Leader 与 Worker 分别绑定一个模型，推理和压缩都使用各自的模型。"""

from agentscope.credential import OpenAICredential
from agentscope.model import OpenAIChatModel

from .message_format import WeeklyChatFormatter


def build_model(settings, role):
    """创建角色模型客户端；本函数不调用模型 API。

    role：leader / worker / writer，只选择模型配置，不是传给大模型的消息角色；
    writer 与 leader 使用同一个大模型及上下文额度，但保留独立角色名，避免把
    Writer 的模型调用误识别成 Leader 调度调用；
    返回的模型交给官方 Agent(model=...)，推理与上下文压缩共用这个实例。
    """
    name = {
        "leader": settings.leader_model,
        "worker": settings.worker_model,
        "writer": settings.leader_model,
    }[role]
    # 分别复制模型参数（流式、上下文大小、模型层重试）与 SDK 参数（超时等），
    # 避免创建某个角色时原地修改 settings，影响随后创建的其他 Worker。
    options = dict(settings.model)
    options["context_size"] = (
        settings.leader_context_tokens
        if role in ("leader", "writer")
        else settings.worker_context_tokens
    )
    client = dict(settings.client)
    model = OpenAIChatModel(
        # 主从共用连接凭据和网关地址，但上面的 name 可分别配置。
        credential=OpenAICredential(
            api_key=settings.values["OPENAI_API_KEY"],
            base_url=settings.values["OPENAI_BASE_URL"],
        ),
        model=name,
        parameters=OpenAIChatModel.Parameters(**settings.model_parameters),
        client_kwargs=client,
        **options,
    )
    # 主从、压缩及预检都走同一个发送入口：兼容消息角色、规范化空工具参数，
    # 原始上下文和持久化历史保持不变。
    model.formatter = WeeklyChatFormatter(
        input_types=model.formatter.input_types,
        message_format=settings.message_format,
    )
    return model
