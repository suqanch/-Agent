# autoweekly3

独立的 AgentScope **Python 2.0.11** 应用。入口装配 `Agent`、`Toolkit`、`ContextConfig`、`ReActConfig`，最后执行 `await launch_tui(agent)`。在全屏 TUI 输入“按配置生成完整周报”，Agent 自主使用 `auto-weekly-report-v2`，完成统计接口、限量 SQL、预处理、逐专题写作及 Markdown＋离线 HTML。模型采用非流式响应，完整成功后显示；工具和重试状态实时显示。

## 安装与运行

```sh
conda activate base
cd /Users/mileshe/Desktop/联通能力/agentscope
export PATH=/opt/homebrew/bin:$PATH
export https_proxy=http://127.0.0.1:7897 http_proxy=http://127.0.0.1:7897 all_proxy=socks5://127.0.0.1:7897
python -m pip install -e '.[auto-weekly3]'
bash scripts/auto_weekly3/run.sh --check-config
bash scripts/auto_weekly3/run.sh
```

启动脚本使用当前激活环境的 `python`。已有项目 `.venv` 也可先 `source .venv/bin/activate` 后运行。安装从本仓库源码加载 2.0.11；不用旧版 `ReActAgent`、`InMemoryMemory` API。

MySQL 默认按 `.env` 的 SSH 参数建立本进程隧道，若本地端口已有服务则复用，退出不关闭已有隧道。直接连接数据库或自行管理隧道时加 `--no-ssh`。两个统计接口均通过同一组SSH配置，在远端执行curl访问内网地址，不经过外网代理；模型遵从当前进程代理环境。`--no-ssh`仅影响MySQL，统计接口仍必须使用SSH。远端需安装curl，SSH需支持密钥免交互登录且主机密钥已受信任。

启动和 `--check-config` 不连接数据库或模型。进入 TUI 后输入任务才开始取数。Enter 发送，Ctrl+C 中断当前回复（包括模型重试等待），`/exit` 退出。缺失数据库参数在实际取数时显示错误。

## 沿用根目录 .env

沿用 `OPENAI_API_KEY/BASE_URL/MODEL`、`MYSQL_*`、`SSH_*`。报告范围继续使用现有四个键：

```dotenv
AUTO_WEEKLY2_ACCOUNT_ID=你的企业账号
AUTO_WEEKLY2_START_DATE=2026-11-02
AUTO_WEEKLY2_END_DATE=2026-11-09
AUTO_WEEKLY2_TAG_ASR_SAMPLES=10
```

日期北京时间左闭右开，不自动改成最近一周。上面仅为示例，不覆盖你的现有配置。环境变量优先于 `.env`；可用 `--env-file /绝对路径/.env` 选择其他文件。

```dotenv
AUTO_WEEKLY3_MODEL_MAX_RETRIES=-1
AUTO_WEEKLY3_MODEL_RETRY_SECONDS=120
AUTO_WEEKLY3_MODEL_TIMEOUT=600
AUTO_WEEKLY3_CONTEXT_TOKENS=32768
AUTO_WEEKLY3_MAX_ITERS=200
```

`-1` 无限重试临时模型故障；`0` 不重试，正数表示首次调用之外的重试次数。429、明确的“调用频繁”（包括网关 HTTP 200 错误体）、超时、断连、408 和 5xx 会重试；鉴权、模型不存在、上下文超限及其他明确请求错误停止。`Retry-After` 支持秒和 HTTP 日期，要求等待更久时遵从它。等待每 30 秒记录剩余时间。不会反复执行之前已成功的工具。

SDK、AgentScope 模型层和 Agent 层的额外重试均关闭，只有应用适配层负责等待；上下文压缩调用也经过同一层。ReAct 的 200 轮是一次回复的推理/行动上限，不是模型重试次数。达到上限后在 TUI 输入继续，使用当前材料推进。

## Skill、产物与边界

每次启动创建 `outputs/auto_weekly3/<时间-标识>/`。`LocalWorkspace` 复制指定 Skill，宿主把 `.env` 中四个报告参数写入副本 `config.py`；原 Skill、原配置和旧报告不变。每次启动只生成该固定范围的一份报告，更换范围需要改 `.env` 后新启动。不会跨报告加载历史对话。

工作区下 `report/` 保存 Skill 的 `manifest.json`、请求、SQL、原始数据、prepared、model_inputs、analysis、chapters、`report.md`、`report.html`。`events.jsonl` 即时记录模型输入/成功响应、错误与重试、工具事件；连接密钥脱敏。更新分析稿和章节前在 `history/` 留存旧文件。TUI 会话本身不在进程重启后自动恢复。

`RunWorkflow` 代替 Skill 文档中的 shell 命令；`CollectStatistics`、`ExportQuery` 提供其中要求的 HTTP 和数据库能力。程序只执行 init 生成且未修改的 SQL，使用 MySQL 只读事务，逐行完整导出后才发布 JSONL。成功文件复用，失败临时文件不当完整结果。没有任意 SQL 或任意 shell 执行工具。数据库事务只覆盖每个查询，不宣称接口和各次 SQL 属于同一快照。

`ReadFile` 完整读取文件，不分页、不截断专题；单文件超过估算上下文的 40% 时明确报错，需调整实际支持的上下文容量或减少抽样后新建任务。token 计数沿用框架估算，不等于公司模型的真实 tokenizer。70% 上下文触发压缩，保留最近 20%，压缩失败不静默丢弃历史。原始材料和被卸载的上下文仍在磁盘。

只允许 Agent 写本次 `report/analysis` 和 `report/chapters`；完整原始数据、执行代码由宿主管理。`AggregateTopics` 从引用映射按 call_id 去重，避免直接相加专题样本数。报告遵循 Skill 的接口口径、原始标签和来源引用；不新增写作评分、内容拒绝、自动重写、通知回调或长期记忆。缺章渲染明确标为 partial。

## 文档与验证

不必每次联网读文档，也不会在生成报告时访问文档站。先查本地 `src/agentscope` 和 `docs/agentscope/2.0.11`。缓存包含官方配置与 TUI Markdown、来源时间及 SHA-256；仅明确刷新时联网：

```sh
python -m scripts.auto_weekly3.cache_docs
python -m scripts.auto_weekly3.cache_docs --refresh
bash scripts/auto_weekly3/check.sh
```

内网验收：核对 `--check-config` 的账号与日期 → 启动 TUI → 输入生成指令 → 查看完整原始文件与每章逐步落盘 → 确认 `report_status=complete` 并打开报告。若模型限流，检查等待提示及 `events.jsonl`；Ctrl+C 应停止等待。若 SQL/HTTP 失败，保留错误和缺口，在 TUI 要求重做该工具后继续。

离线测试使用模拟模型、HTTP 和数据库；通过不代表公司模型、内网权限、SQL 执行性能或实际报告质量已验证。

## 不调用模型的统计接口测试

在仓库根目录执行；复用现成request.json，输出目录必须在原运行目录之外。仅读取SSH配置，无需OPENAI或MySQL参数。失败返回非零退出码，all模式仍分别尝试两个接口。

```sh
conda activate base
python -m scripts.auto_weekly3.test_statistics \
  --run-dir outputs/auto_weekly3/20261112T091358-267663b1/report \
  --source all \
  --output-dir /tmp/weekly-statistics-test-20261112
```

结果为输出目录下raw/overview/response.json、raw/labelValueStats/response.json和events.jsonl。成功原件复用；失败记录阶段、退出码、HTTP状态、耗时及SSH stderr，失败正文单独保存。输出沿用输入请求范围；若包含11月8日，新任务的排除结束日期需为2026-11-09，不修改旧request.json。
