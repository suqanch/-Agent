# 汽车销售通话周期报告

默认报告流程：**验证 snapshot → 筛选 car_sales → 统计 → 通话资料库 → 五个章节 → 行动建议 → 经营总览 → MD/HTML**。不运行前置 ASR Agent，不查询或补采数据库。

## 阅读入口

- [流程设计](../../docs/auto_weekly/流程设计.md)：阶段职责、章节规则、检索及调度。
- [数据与指标约定](../../docs/auto_weekly/数据与指标约定.md)：来源、统计单位、文本证据、索引身份及配置。
- [验证与历史记录](../../docs/auto_weekly/验证与历史记录.md)：离线验收、真实验证边界及历史文档。

每类事实只在其所属文档维护；本页只维护运行入口，不再追加旧设计正文。

## 配置与运行

在项目根目录使用 `.venv/bin/python`。依赖通过 `auto-weekly-dev` 安装，包含 qdrant-client、tokenizers 及质量检查工具。Qdrant 使用本地持久化模式，无需启动服务器。

聊天模型沿用 `.env` 的 OPENAI_*；另行配置 `EMBEDDING_BASE_URL`、`EMBEDDING_API_KEY`、`EMBEDDING_MODEL`，服务支持指定维度时可设 `EMBEDDING_DIMENSIONS`。不会自动用聊天模型或假向量代替 embedding。正文会发送到你配置的 embedding/聊天服务。

内网 embedding 配置示例（密钥填写在本地 `.env`）：

```dotenv
EMBEDDING_BASE_URL='https://openai.uniin.cn/openapi/v1'
EMBEDDING_API_KEY='填写你的密钥'
EMBEDDING_MODEL='BAAI/bge-m3'
EMBEDDING_DIMENSIONS=''
```

`BASE_URL` 使用 API 根路径，SDK 自动追加 `/embeddings`；也兼容误填完整 `/embeddings` 地址，程序会去除末尾路径。请求显式设置 `encoding_format=float`。服务省略 `index` 时，批量结果会逐条重取以确定通话归属，因此建库可能更慢。

在可访问数据库及模型服务的内网环境，从项目根目录运行完整流程（替换租户与日期，结束日期不包含）：

```bash
cd /Users/mileshe/Desktop/联通能力/agentscope
bash scripts/auto_weekly/run.sh \
  --tenant-id 000000 \
  --start 2026-07-26 --end 2026-09-02 \
  --env-file .env --report-mode retrieval \
  --include-tagged-asr \
  --task-timeout 36000 --report-timeout 36000
```

脚本固定使用项目 `.venv/bin/python`，无需手动激活。`--include-tagged-asr` 可按需省略。流程依次执行聊天模型预检、embedding 预检、快照采集、baseline、报告；任一预检失败都会在采集前停止。每次新建 `outputs/auto_weekly/pipelines/run-*/`，预检结果分别保存在 `model_preflight.json/.log` 与 `embedding_preflight.json/.log`；后者核对单条、批量响应和向量数量、有限性、非零值及维度一致性。`--report-mode legacy` 不需要 embedding，跳过其预检。

单独测试 embedding（不访问数据库，不生成报告）：

```bash
.venv/bin/python -m apps.auto_weekly.agents.preflight \
  --embedding --env-file .env \
  --output-dir outputs/auto_weekly/embedding-check
```

复用已有快照（将 ID 和目录替换为实际值）：

```bash
.venv/bin/python -m apps.auto_weekly report --snapshot-id SNAPSHOT_ID --output-dir outputs/auto_weekly --task-timeout 600 --report-timeout 600
```

`--output-dir` 下必须已有 `snapshots/ID/`。任务阶段预算覆盖读取、统计及建库；报告预算覆盖所有章节、检索和汇总。可用 `--env-file`、`--mapping-file`、`--log-level debug`。`--skip-asr` 在新流程仅排除 ASR 正文，仍索引摘要等资料。

例如重试 `run-rhTbcPE7` 的报告而不重新采集（仍会调用内网模型）：

```bash
.venv/bin/python -m apps.auto_weekly report \
  --snapshot-id 20261106T152500-cd04ff0f3b624ba6ad1ff579e86c1869 \
  --output-dir outputs/auto_weekly/pipelines/run-rhTbcPE7 \
  --env-file .env --task-timeout 600 --report-timeout 600
```

该历史快照的日期范围是 **2025-10-26 至 2026-11-02（不含）**，重试会沿用此范围；若本意是单周，请使用上面的完整流程重新采集正确日期。

报告写入新的 `runs/ID/`：analysis.json、report.md、report.html、run.log、call_documents.json、evidence.json、chapter_attempts/、work_ledger.json。模型公开工具事件写入 react.jsonl；不保存内部思考。索引位于同一输出根目录的 indexes/，与原 snapshot 分离。HTML 可离线打开，无外部 CDN。

`success` 表示已配置口径就绪、正文覆盖和全部章节完成；口径未就绪、部分通话没有任何文本、无效转写时间或部分章节失败为 `partial`；输入、embedding、最终汇总或渲染失败为 `failed`。缺少 ASR 但有摘要，不单独导致失败。状态不是模型内容已由人工验收。

报告写入不再校验模型文字中的数字、引用、单位、口径或输出字段约束，也不因此重写整章。已有结构化草稿或最终文字可直接展示，缺失展示字段补空；不存在的引用标为“引用未找到”，未知数字占位符保留原文。`report_validation=disabled` 表示正文未经这些程序校验。模型请求仍使用结构化输出格式；快照完整性、向量有效性和请求上下文预算等运行检查继续执行。

## 基础统计和旧流程

baseline/snapshot/discover-tenants 入口保留，不改变原数据库采集能力；本次实施没有执行这些联网命令。baseline 仍处理原 snapshot 全范围，新报告只处理销售子集，两者的基数可能不同。

需要复现旧 ASR 分层分析或在线 SQL 报告时，必须显式指定 `--report-mode legacy`。新流程不接受 `--asr-mode`、`--asr-limit`，不把旧抽样参数暗中改成检索参数。旧报告内容校验目前仍临时关闭，不能作为新流程的引用校验保证。

```bash
.venv/bin/python -m apps.auto_weekly report --snapshot-id SNAPSHOT_ID --report-mode legacy --asr-limit 10
```

采集脚本 `scripts/auto_weekly/run.sh` 会主动连接数据库；其报告步骤默认使用新流程，可用 `--report-mode legacy` 复现旧流程。离线检查运行 `bash scripts/auto_weekly/check.sh`。
