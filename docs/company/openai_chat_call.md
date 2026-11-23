# 运行 openai_chat_call.py

这个文件演示如何通过公司 OpenAI 兼容接口调用模型。默认使用
`Qwen3-235B-A22B-Private`，自动读取项目根目录 `.env`。

它不连接 MySQL，不需要启动 Redis、SSH 隧道或 FastAPI。
用户已提供模型示例的运行输出；本文整理操作步骤。本次修改不发起网络测试。

## 1. 进入项目目录

打开终端，从项目根目录使用现有 `.venv`，无需激活 conda base：

```bash
cd /Users/mileshe/Desktop/联通能力/agentscope
.venv/bin/python -c 'import agentscope, dotenv; print("依赖可导入")'
```

## 2. 准备依赖

缺少依赖时，安装到同一个 `.venv`：

```bash
uv pip install --python .venv/bin/python -e .
```

## 3. 确认根目录 .env

文件位置：

```text
agentscope/
├── .env
└── scripts/model_examples/
    ├── openai_chat_call.py
    └── _utils.py
```

`.env` 已配置，下面仅展示格式，不要用占位文字覆盖已有真实密钥：

```dotenv
OPENAI_API_KEY='你的公司模型密钥'
OPENAI_BASE_URL='https://openai.uniin.cn/openapi/v2'
OPENAI_MODEL='Qwen3-235B-A22B-Private'
```

代码会自动加载它，不需要手动执行 `source .env` 或 `export`。
密钥只填写原值，不加 `Bearer ` 前缀。
`.env` 中的 MySQL、SSH 变量可以保留，本示例不会使用它们。

终端已设置的同名环境变量优先于 `.env`。如果想明确使用文件中的配置，
可先在当前终端执行：

```bash
unset OPENAI_API_KEY OPENAI_BASE_URL OPENAI_MODEL
```

这只清除当前终端的环境变量，不会修改 `.env`。

## 4. 运行

在项目根目录执行：

```bash
.venv/bin/python scripts/model_examples/openai_chat_call.py
```

脚本会依次执行下面三个示例，不是交互式聊天；无需输入问题。
运行会调用公司模型接口。中途按 Ctrl+C 可以停止。

| 终端标记 | 正在做什么 | 观察重点 |
| --- | --- | --- |
| `=== Simple Call ===` | 问模型 1 + 1 等于多少 | 是否能返回文字并流式显示 |
| `=== Tool Call - Round 1 ===` | 问成都天气，并提供 `get_weather` 工具说明 | 返回内容中是否包含 `ToolCallBlock` |
| `=== Tool Call - Round 2 (Final) ===` | 执行本地天气函数，把结果再发给模型 | 模型是否依据工具结果回答 |
| `=== Structured Output ===` | 要求计算火车行驶距离，并返回结构化结果 | 是否包含题目、答案和步骤，答案应为 150 公里 |

天气工具返回的是函数中固定生成的“晴天、25°C”，不是实时天气。
工具选择使用 `auto`：模型如果没有请求调用工具，第二轮标记就不会出现。
普通对话成功，并不代表公司模型网关一定支持工具调用和结构化输出。
任何一个示例抛出异常，后续示例都不会继续执行。

## 5. 只运行其中一个示例

当前脚本没有 `--example` 参数。如果只想验证普通对话，可在项目根目录执行：

```bash
.venv/bin/python -c 'import sys, asyncio; sys.path.insert(0, "scripts/model_examples"); from openai_chat_call import example_simple_call; asyncio.run(example_simple_call())'
```

只运行工具调用：

```bash
.venv/bin/python -c 'import sys, asyncio; sys.path.insert(0, "scripts/model_examples"); from openai_chat_call import example_tool_call; asyncio.run(example_tool_call())'
```

只运行结构化输出：

```bash
.venv/bin/python -c 'import sys, asyncio; sys.path.insert(0, "scripts/model_examples"); from openai_chat_call import example_structured_output; asyncio.run(example_structured_output())'
```

## 6. 常见报错

| 现象 | 检查方式 |
| --- | --- |
| `No module named dotenv` | 将 `python-dotenv` 安装到实际运行所用的 Python 环境 |
| `No module named agentscope` | 在项目根目录向同一环境安装 `-e .` |
| `KeyError: 'OPENAI_API_KEY'` 或 `OPENAI_BASE_URL` | 检查根目录 `.env` 是否有对应变量，名称拼写是否正确 |
| `401` / `403` | 检查密钥是否有效、账号是否有模型访问权限 |
| 模型不存在 / `404` | 检查公司接口地址和实际模型 ID |
| `Connection error` / 超时 | 检查网络、公司模型服务访问条件和代理 |
| `socksio` 未安装 | 当前环境使用 SOCKS 代理，可安装 SOCKS 支持，或按下面方式使用 HTTP 代理 |
| 普通对话成功，后续示例报错 | 分别验证公司网关对 tool calling、结构化输出及相关参数的支持 |

需要通过现有 HTTP 代理访问时，可在当前终端设置：

```bash
unset all_proxy ALL_PROXY
export https_proxy=http://127.0.0.1:7897
export http_proxy=http://127.0.0.1:7897
```

代理软件必须正在运行。是否需要代理应按实际网络条件决定；
公司内网服务可能需要直接访问，不能把代理可用等同于公司服务可达。

`.env` 已被 Git 忽略。排查问题时不要打印或转发真实密钥。
