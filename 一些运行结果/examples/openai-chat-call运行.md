# OpenAI Chat Call 运行记录

本文整理已有运行输出，未重新运行脚本。对象输出只调整缩进与换行，保留原字段、编号、时间和返回内容。

## 阅读时的疑问

1. `Msg` 是什么结构，如何发送给模型？
2. 为什么输出中有两个 `id`，分别标识什么？

## 示例一：普通文本消息（1 + 1）

### 构造输入

```python
msgs = [
    Msg(
        name="user",
        content=[TextBlock(text="What is 1 + 1? Answer briefly.")],
        role="user",
    ),
]
print(msgs)
```

### 打印的消息对象

外层 `Msg.id` 标识整条消息，内层 `TextBlock.id` 标识一个内容块。
本段记录仅包含输入对象，没有收录模型对 1 + 1 的回答。

```python
[
    Msg(
        name='user',
        content=[
            TextBlock(
                type='text',
                text='What is 1 + 1? Answer briefly.',
                id='89f8e4022fbb45be98c349994a4902b9',
                created_at='2026-11-02T10:11:39.478683',
                finished_at=None
            )
        ],
        role='user',
        id='3e42d867af024ad5ab273a10248608f3',
        metadata={},
        created_at='2026-11-02T10:11:39.478697',
        usage=None,
        finished_at=None,
        finished_reason=None,
        structured_output=None,
        error=None
    )
]
```

## 示例二：天气工具调用

### 1. 执行命令

```bash
.venv/bin/python scripts/model_examples/openai_chat_call.py
```

原终端提示符（仅为运行位置及 Git 状态，不属于命令）：

```text
~/De/联/agentscope | main <18 !5 ?11
```

### 2. 用户输入（Msgs）

```python
[
    Msg(
        name='user',
        content=[
            TextBlock(
                type='text',
                text='What is the weather in Chengdu?',
                id='94b1517d77b84fb9b88465c746cacec4',
                created_at='2026-11-02T10:50:07.590337',
                finished_at=None
            )
        ],
        role='user',
        id='4c26b5f201ea47f8814f06c90cc0de9a',
        metadata={},
        created_at='2026-11-02T10:50:07.590356',
        usage=None,
        finished_at=None,
        finished_reason=None,
        structured_output=None,
        error=None
    )
]
```

### 3. 第一轮流式文字输出

终端阶段标记：`=== Tool Call - Round 1 ===`。
以下是模型当时返回的原文；其中 `<think>` 在本次响应中属于 `TextBlock` 的文字内容。

```text
<think>
Okay, the user is asking for the weather in Chengdu. Let me check the tools available. There's a function called get_weather that takes a city parameter. Since Chengdu is a city, I should call that function with "Chengdu" as the argument. I need to make sure the JSON is correctly formatted with the city name in the parameters. Let me structure the tool_call accordingly.
</think>
```

### 4. 完整模型响应（Model Response）

`ChatResponse.content` 同时包含文字块和工具调用块。
`is_last=True` 表示这是收集完成的响应块；不表示工具已执行。

```python
ChatResponse(
    content=[
        TextBlock(
            type='text',
            text='<think>\nOkay, the user is asking for the weather in Chengdu. Let me check the tools available. There\'s a function called get_weather that takes a city parameter. Since Chengdu is a city, I should call that function with "Chengdu" as the argument. I need to make sure the JSON is correctly formatted with the city name in the parameters. Let me structure the tool_call accordingly.\n</think>\n\n',
            id='278487c34fe244bfaf635775d9a59707',
            created_at='2026-11-02T10:50:07.984487',
            finished_at=None
        ),
        ToolCallBlock(
            type='tool_call',
            id='call_efce88db2fff4d53a2c4f4d4',
            name='get_weather',
            input='{"city": "Chengdu"}',
            state='pending',
            suggested_rules=[],
            created_at='2026-11-02T10:50:10.173810',
            finished_at=None
        )
    ],
    is_last=True,
    id='1488c7e7-b6d5-4771-a480-26bd0967029e',
    created_at='2026-11-02T10:50:11.256197',
    type='chat_response',
    usage=ChatUsage(
        input_tokens=163,
        output_tokens=107,
        time=3.621761,
        cache_creation_input_tokens=0,
        cache_input_tokens=0,
        type='chat',
        metadata=None
    ),
    finished_reason=<FinishedReason.COMPLETED: 'completed'>,
    metadata={}
)
```

### 5. 提取出的工具调用（Tool call）

| 字段 | 含义 | 本次值 |
| --- | --- | --- |
| `name` | 请求调用的工具 | `get_weather` |
| `input` | JSON 格式的参数字符串 | `{"city": "Chengdu"}` |
| `id` | 工具调用编号，用于匹配执行结果 | `call_efce88db2fff4d53a2c4f4d4` |
| `state` | 调用块记录的状态 | `pending` |

原始字段输出：

```text
type='tool_call' id='call_efce88db2fff4d53a2c4f4d4' name='get_weather' input='{"city": "Chengdu"}' state='pending' suggested_rules=[] created_at='2026-11-02T10:50:10.173810' finished_at=None
```

### 6. 放入历史的模型消息（assistant_msg）

新建一个外层 `Msg`，沿用响应里的内容块。因此外层消息编号是新的，内部文字块和工具调用编号保留。
以下是原打印字段，外层没有显示 `Msg(...)` 包装：

```text
name='assistant' content=[
    TextBlock(
        type='text',
        text='<think>\nOkay, the user is asking for the weather in Chengdu. Let me check the tools available. There\'s a function called get_weather that takes a city parameter. Since Chengdu is a city, I should call that function with "Chengdu" as the argument. I need to make sure the JSON is correctly formatted with the city name in the parameters. Let me structure the tool_call accordingly.\n</think>\n\n',
        id='278487c34fe244bfaf635775d9a59707',
        created_at='2026-11-02T10:50:07.984487',
        finished_at=None
    ),
    ToolCallBlock(
        type='tool_call',
        id='call_efce88db2fff4d53a2c4f4d4',
        name='get_weather',
        input='{"city": "Chengdu"}',
        state='pending',
        suggested_rules=[],
        created_at='2026-11-02T10:50:10.173810',
        finished_at=None
    )
] role='assistant' id='3582cdc7890f44ada82367b1dda876bd' metadata={} created_at='2026-11-02T10:50:11.256804' usage=None finished_at=None finished_reason=None structured_output=None error=None
```

### 7. 工具执行结果消息（tool_result_msg）

`ToolResultBlock.id` 与之前 `ToolCallBlock.id` 相同，用来标识这次调用的结果。
`state='success'` 是执行结果的状态，与前面调用块中保留的 `pending` 属于不同对象。
天气文字由示例函数固定生成，不是实时天气。

```text
name='tool' content=[
    ToolResultBlock(
        type='tool_result',
        id='call_efce88db2fff4d53a2c4f4d4',
        name='get_weather',
        output='The weather in Chengdu is sunny and 25°C.',
        state='success',
        metadata={},
        created_at='2026-11-02T10:50:11.256438',
        finished_at=None
    )
] role='assistant' id='693659f7f7aa474d8706be4a6cf9d45a' metadata={} created_at='2026-11-02T10:50:11.256904' usage=None finished_at=None finished_reason=None structured_output=None error=None
```

## 这份记录可以确认什么

- 模型返回了结构化 `ToolCallBlock`，请求调用 `get_weather`。
- 程序生成了包含天气结果、状态为 `success` 的 `ToolResultBlock`。
- 本记录没有收录第二轮最终回答或结构化输出示例，不能据此判断这两部分是否完成。

## 编号速查

| 编号所在对象 | 标识范围 |
| --- | --- |
| `Msg.id` | 一条聊天消息 |
| `TextBlock.id` | 一段文字内容块 |
| `ChatResponse.id` | 一份模型响应 |
| `ToolCallBlock.id` / `ToolResultBlock.id` | 同一次工具调用请求与结果，二者匹配 |
