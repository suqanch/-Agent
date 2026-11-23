# 企业通话周报 Skill：部署与运行

## 环境准备

需要Python 3.9及以上版本，以及公司智能体已有的SQL查询、完整结果导出、文件读写和脚本执行能力。本包仅使用Python标准库，无需pip安装依赖，无需.env文件、数据库连接配置或模型密钥。

在目标运行环境检查Python：

```bash
python --version
```

若该环境使用`python3`命令，请将下文的`python`统一替换为`python3`。若未安装Python或版本过低，先通过公司批准的软件源准备Python 3.9+；本包不代替平台安装Python。

## 上传与配置

将`auto-weekly-report.zip`上传到公司平台的Skill导入入口，入口文件为解压目录内的`SKILL.md`。平台需能读取包内相对文件并执行Python脚本；具体导入界面以公司平台为准。

如需在终端手工解压检查，可执行：

```bash
python -m zipfile -e auto-weekly-report.zip ./weekly-report-package
cd weekly-report-package/auto-weekly-report
python scripts/workflow.py --help
```

已有未压缩目录时，直接进入`auto-weekly-report`目录即可。修改`config.py`中的四项业务参数：

```python
AUTO_WEEKLY2_ACCOUNT_ID = "8aa9ae929ed5c056019ef8c602a60653"
AUTO_WEEKLY2_START_DATE = "2026-10-26"
AUTO_WEEKLY2_END_DATE = "2026-11-26"
AUTO_WEEKLY2_TAG_ASR_SAMPLES = 10
```

日期包含开始、不包含结束。抽样上限只影响新采集；既有运行沿用其manifest记录。

## 首次运行

让公司智能体读取[SKILL.md](SKILL.md)，可使用以下指令：

> 使用本Skill，按config.py完成六阶段取数、预处理、专题分析与六章报告，输出report.md和离线report.html。逐阶段保存结果，严格遵循取数格式和提示词顺序；未完成时说明具体缺口。

脚本命令如下，**必须在对应数据导出或正文生成完成后再执行下一步**：

```bash
python scripts/workflow.py init
```

记下打印的运行目录；以下命令中的`运行目录`替换为该实际路径。先让公司智能体执行生成的01—05 SQL，按[取数格式](references/取数格式.md)保存JSONL分片及完成回执，然后执行：

```bash
python scripts/workflow.py select --run-dir "运行目录"
```

再让公司智能体执行生成的06 ASR SQL并保存结果与回执，然后执行：

```bash
python scripts/workflow.py prepare --run-dir "运行目录"
```

按[写作顺序](references/写作顺序.md)完成专题分析及`chapters/01.md`至`06.md`，最后执行：

```bash
python scripts/workflow.py render --run-dir "运行目录"
```

最终文件位于该运行目录的`report.md`和`report.html`。HTML可本地打开，不依赖外网。缺章时也可生成部分报告，manifest中的`report_status`为`partial`；不可当成完整报告。

这些命令不自动访问数据库或调用模型：SQL执行、结果导出和逐章写作由公司智能体负责。运行中间文件、来源映射及章节正文应保留，便于追溯和继续处理。
