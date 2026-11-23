# 公司 MySQL 数据库助手

从项目根目录使用当前 `.venv`，无需 conda base：

```bash
.venv/bin/python examples/mysql_assistant/main.py --check-config
.venv/bin/python examples/mysql_assistant/main.py --check-model
.venv/bin/python examples/mysql_assistant/main.py
```

统一读取根目录 `.env`，默认 `Qwen3-235B-A22B-Private`。
此入口尚未注册 SQL 查询工具。

数据库连接检查已支持自动建立和关闭 SSH 隧道，无需另开终端：

```bash
.venv/bin/python scripts/check_mysql_connection.py
```

详细说明统一放在 `docs/company`：

- [助手配置与后续接入](../../docs/company/mysql_assistant.md)
- [连接检查、SSH 参数和故障处理](../../docs/company/company_setup.md)
- [模型示例运行方法](../../docs/company/openai_chat_call.md)
