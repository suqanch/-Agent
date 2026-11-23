# 公司模型与 MySQL 数据问答

当前阶段：统一从项目根目录 `.env` 读取公司模型、MySQL 和 SSH 配置。
程序尚未连接 MySQL，也没有执行 SQL 的工具。默认模型为
`Qwen3-235B-A22B-Private`。

## 目录安排

```text
agentscope/
├── .env                    # 实际模型、MySQL 和 SSH 配置，Git 已忽略
├── .env.example            # 可提交的配置模板，不含密钥
└── examples/mysql_assistant/
    ├── README.md           # 启动说明和接入步骤
    ├── main.py             # 模型检查与终端对话入口
    └── config.py           # 读取根目录 .env，不含密钥
```

后续接入数据库时，建议再增加 `database.py`（连接、超时和只读查询）、
`tools.py`（查看表、查看结构、执行 SQL）、`schema_notes.md`（业务口径）。
需要 HTTP 服务时再增加 `api.py`；数据库访问逻辑由终端和 HTTP 入口共同调用。
目前不提前建立这些文件，避免把待实现能力误认为已经可用。

## 模型配置

使用根目录 `.env` 中的 `OPENAI_API_KEY`、`OPENAI_BASE_URL`、`OPENAI_MODEL`。
密钥原样读取，不截断、不添加 Bearer 前缀；鉴权请求头由 SDK 生成。
模型默认 `Qwen3-235B-A22B-Private`，接口默认
`https://openai.uniin.cn/openapi/v2`。可选 `OPENAI_TIMEOUT`（默认 600 秒）、
`OPENAI_MAX_RETRIES`（默认 2）调整请求行为。

MySQL 使用 `MYSQL_HOST`、`MYSQL_PORT`、`MYSQL_DATABASE`、`MYSQL_USER`、
`MYSQL_PASSWORD`、`MYSQL_SSL`，并读取 `MYSQL_REMOTE_HOST` / `MYSQL_REMOTE_PORT`。
SSH 使用 `SSH_HOST`、`SSH_PORT`、`SSH_USER`、`SSH_KEY_PATH`。
助手入口读取这些值不会自动建隧道或查库；独立连接检查脚本现已支持自动隧道。

另一个 checkout 可复制根目录 `.env.example` 为 `.env` 并填入凭证。
系统已有的同名环境变量优先于 `.env`，配置加载不会修改进程环境。
旧的 `config.json.local` 保留在本机，但已不再读取；不再使用 `COMPANY_*` 变量。
运行时也不再解析 `模型api.md`。

## 启动

需要先安装 `python-dotenv`（仓库 `pyproject.toml` 已声明依赖）。
从仓库根目录运行，沿用仓库现有 `.venv`，不需要 A2A、Redis 或 MySQL 驱动：

```bash
uv pip install --python .venv/bin/python python-dotenv
```

```bash
.venv/bin/python examples/mysql_assistant/main.py --check-config
.venv/bin/python examples/mysql_assistant/main.py --check-model
.venv/bin/python examples/mysql_assistant/main.py
```

第一条仅检查本地配置且不显示密钥、不访问网络；第二条会向公司模型发起一次
流式请求，可能产生调用费用；第三条进入终端聊天，输入 `exit` 退出。
默认 `.env` 路径相对于脚本定位，不依赖当前工作目录。
如需指定其他文件，使用 `--env-file /path/to/.env`。
`--check-config` 只显示密钥/密码是否已配置，不输出它们的值。

可访问模型不等于已经验证 tool calling。数据库工具接入时需单独验证模型能否
正确生成工具调用、接收工具结果并据此回答。

## 第一次接 MySQL，需要准备什么

已按用户提供的信息填写配置，但尚未进行网络验证：

| 信息 | 用途 | 当前情况 |
| --- | --- | --- |
| 主机地址 | 找到数据库所在机器 | `10.41.81.170` |
| 端口 | 找到机器上的 MySQL 服务 | 远端 `3306`，本机 SSH 隧道端口 `13306` |
| 库名 | 指定这台服务器上要访问的数据库 | `cop_aisalesassist` |
| 用户名、密码 | 登录数据库 | 已配置 root；Agent 查询工具接入前更换为只读账号 |
| 网络条件 | 让运行 Python 的机器能访问数据库 | 确认公司内网/VPN、来源 IP 白名单 |
| TLS 要求 | 按公司要求加密连接并校验服务器 | 按提供信息不启用 MySQL SSL |
| 可查询表及说明 | 让模型选对表、理解字段和指标 | 先选少量目标表 |

数据库凭证只保存在根目录 `.env` 中，不放入发给模型的提示词。
公司模型收到的表结构和查询结果范围，应与业务授权范围一致。

建议按以下顺序推进：

1. 验证公司模型普通对话和工具调用。
2. 验证数据库网络连通、账号登录和目标库访问。
3. 读取允许查询的表和字段结构，人工执行一条已知的只读查询。
4. 把表结构读取与 SQL 查询封装为工具，配置只读数据库权限、允许的表、
   SQL 语法检查、超时与返回行数限制。
5. 让 Agent 生成 SQL，程序检查执行，模型依据真实结果回答；使用已知答案验证。
6. 需要浏览器界面时再接 `agent_service + web_ui`；如果只有内网服务器
   能访问 MySQL，可把查询工具部署成 FastAPI 服务。

Redis 用于 AgentScope 的业务记录存储，并不是读取公司 MySQL 的必要条件。

SSH 隧道及独立数据库连接检查步骤见 [连接说明](company_setup.md)。
