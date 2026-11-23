# 公司模型和数据库配置

已收到用户提供的模型运行输出；SSH 和 MySQL 实际连通性尚未确认。
本次仅修改本地代码和文档，不连接公司网络。依赖是否可用以当前 `.venv` 为准。

## 文件位置

| 文件 | 用途 |
| --- | --- |
| 根目录 `.env` | 实际模型密钥、数据库密码和 SSH 信息，Git 已忽略 |
| 根目录 `.env.example` | 不含密钥的配置模板 |
| `scripts/model_examples/openai_chat_call.py` | 自动读取根目录 `.env` 的模型示例 |
| `examples/mysql_assistant/config.py` | 统一读取根目录 `.env`，供数据库助手使用 |
| `scripts/check_mysql_connection.py` | 后续在内网验证连接，仅检查数据库身份和可见表数量 |

`.env` 会被上述模型示例、数据库助手和连接检查脚本明确加载，不会自动应用到所有示例。
环境中已经存在的同名变量优先于 `.env`。原 `OPENAI_API_KEY` 文件已加入
Git 忽略规则，保留原样；上述脚本不再使用它。

模型默认 `Qwen3-235B-A22B-Private`，接口地址
`https://openai.uniin.cn/openapi/v2`。三个模型示例都已读取公司配置，
移除了原 OpenAI 模型专用的 reasoning 参数。工具调用和结构化输出能否被
公司网关支持，仍需后续分别验证。

## 数据库连接方式

计划通过 SSH 隧道连接：

1. Python 连接本机 `127.0.0.1:13306`。
2. 本机 SSH 通过私钥连接 `cop_hadoop@10.41.14.89:22088`。
3. SSH 服务器转发到 MySQL `10.41.81.170:3306`。
4. MySQL 登录目标数据库 `cop_aisalesassist`。

这是待验证的网络路径，需要 SSH 服务器能访问 MySQL，并允许端口转发。
MySQL 使用用户提供的不启用 SSL 的配置；SSH 隧道加密本机到 SSH 服务器这一段。
SSH 服务器到 MySQL 的连接不因此自动获得 MySQL SSL。

JDBC URL 是 Java 的连接表达方式；Python 中已拆分为主机、端口、库名等配置。
自动检查脚本使用 `MYSQL_REMOTE_HOST` 和 `MYSQL_REMOTE_PORT` 建立转发，
再通过 `MYSQL_HOST=127.0.0.1` 和 `MYSQL_PORT=13306` 连接。

## 单条命令检查数据库

从项目根目录使用当前 `.venv`，无需 conda base。缺依赖时先安装：

```bash
uv pip install --python .venv/bin/python python-dotenv 'pymysql[rsa]'
```

先检查配置，不建立任何网络连接：

```bash
.venv/bin/python scripts/check_mysql_connection.py --check-config
```

在能访问公司网络时，一条命令完成 SSH 隧道和数据库检查：

```bash
.venv/bin/python scripts/check_mysql_connection.py
```

脚本读取根目录 `.env` 中的 SSH、MySQL 配置，启动本机 OpenSSH 子进程，
等待 SSH 控制连接就绪，再通过 `127.0.0.1:13306` 登录 MySQL。
检查结束、报错或 Ctrl+C 时，会关闭数据库连接并终止本次启动的 SSH 进程。
不关闭其他程序启动的 SSH 隧道，不长期驻留后台。无需另外打开终端。
本机端口被占用时明确报错，不自动使用未知服务。

已有手动隧道时，或希望直接连接 `.env` 中 `MYSQL_HOST:MYSQL_PORT`，使用：

```bash
.venv/bin/python scripts/check_mysql_connection.py --no-ssh
```

`--no-ssh` 不会自动把连接地址改成远端地址。如需直连 MySQL，请自行将
`.env` 的 `MYSQL_HOST` / `MYSQL_PORT` 改成实际数据库地址。

脚本设置当前 MySQL 会话事务为只读，查询数据库名、身份、版本及可见表/视图数量。
不读取业务行，不建表或修改业务数据。root 账号权限没有被永久限制；
正式接入 Agent 查询工具时仍需只读账号和查询约束。

## SSH 命令和每个参数

下面是原手动命令，用来理解自动隧道的工作方式。使用自动检查脚本时无需再执行：

```bash
ssh -N -T -o BatchMode=yes -o StrictHostKeyChecking=yes -o ExitOnForwardFailure=yes -o ConnectTimeout=10 -i /Users/mileshe/.ssh/id_ed25519 -p 22088 -L 127.0.0.1:13306:10.41.81.170:3306 cop_hadoop@10.41.14.89
```

| 参数 | 含义 |
| --- | --- |
| `ssh` | 使用系统 OpenSSH 客户端连接 SSH 服务器 |
| `-N` | 不执行远端命令，只建立转发通道 |
| `-T` | 不分配交互终端，不进入远端 shell |
| `-o BatchMode=yes` | 禁止交互式询问密码或私钥口令，认证失败立即报错 |
| `-o StrictHostKeyChecking=yes` | 要求 SSH 主机密钥已记录且匹配，不自动接受未知或变化的密钥 |
| `-o ExitOnForwardFailure=yes` | 本地转发监听建立失败时退出，例如本机端口被占用；不保证远端 MySQL 一定可达 |
| `-o ConnectTimeout=10` | SSH 建连超时为 10 秒，不是 SQL 查询超时 |
| `-i /Users/mileshe/.ssh/id_ed25519` | 指定本机私钥文件，公钥应已在 SSH 服务器登记 |
| `-p 22088` | SSH 服务器端口，和 MySQL 的 3306 无关 |
| `-L 127.0.0.1:13306:10.41.81.170:3306` | 本地端口转发，解释见下文 |
| `cop_hadoop@10.41.14.89` | SSH 登录用户名和服务器地址，不是 MySQL 登录身份 |

`-L` 的四段分别为：

1. `127.0.0.1`：仅在本机回环地址监听，不向局域网开放。
2. `13306`：Python 要连接的本机端口。
3. `10.41.81.170`：由 SSH 服务器访问的 MySQL 主机。
4. `3306`：远端 MySQL 端口。

程序还使用 `-M -S <临时控制套接字>` 管理本次 SSH 连接，
通过 `ssh -O check` 确认 SSH 已就绪；禁止 `ControlPersist` 让连接在退出后驻留。
`ServerAliveInterval=15` 和 `ServerAliveCountMax=2` 用于检测 SSH 连接失活。
这些都不取代后续实际 MySQL 登录检查。

## 失败时检查什么

- 私钥文件不存在：检查 `SSH_KEY_PATH`。
- 私钥有口令：先在本机执行 `ssh-add /Users/mileshe/.ssh/id_ed25519` 解锁，脚本不保存口令。
- 主机密钥未知或变化：向管理员核对 SSH 主机指纹，再由人工完成登记，不禁用校验。
- 本机端口占用：关闭自己原来启动的隧道，改用 `--no-ssh`，或修改 `MYSQL_PORT`。
- SSH 超时或认证失败：检查内网/VPN、端口、用户和私钥登记。
- SSH 成功但 MySQL 失败：检查 SSH 服务器到数据库的连通性、数据库账号、库名及权限。

模型示例运行和工具调用说明见 [openai_chat_call.md](openai_chat_call.md)。
数据库助手尚未注册 SQL 工具；连接检查成功不表示 Agent 已能自动查库。
