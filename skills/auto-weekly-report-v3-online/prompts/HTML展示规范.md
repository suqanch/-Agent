# HTML 展示规范

章节作者只负责 Markdown 和 `chart-data` 意图，不直接写 HTML、CSS 或 JavaScript。完整契约见 `references/markdown-contract.md`。

构建只使用当前 Skill 的 `scripts/workflow.py`。`build-chapter`、
`build-report` 和 `validate-report` 是该 Python 入口的 action，不是
`.sh` 文件。不得将任务中的正式命令改写为 `build-chapter.sh`、
`build-report.sh` 或 `validate-report.sh`。

`workflow.py` 会内部使用同级 `baoyu-markdown-to-html` Skill 将 Markdown
转为带样式 HTML，再完成图表解析、V3 页面封装和离线资产内联。
不直接调用 `baoyu-markdown-to-html/scripts/main.ts` 生成正式章节或总报告，
否则会绕过 V3 构建契约。

将 Skill 目录和报告目录分别解析为 `<skill-dir>` 和 `<run-dir>`。
每章写入 `chapters/NN.md` 后必须立即执行：

```bash
python "<skill-dir>/scripts/workflow.py" build-chapter --run-dir "<run-dir>" --chapter chapters/NN.md
```

只有当 `html/chapters/NN.html` 生成成功，且结论、表格、图表数据可相互核对时，该章才完成。修复某章时只重新构建该章，不重跑其他章节。

六章通过后依次执行：

```bash
python "<skill-dir>/scripts/workflow.py" build-report --run-dir "<run-dir>"
python "<skill-dir>/scripts/workflow.py" validate-report --run-dir "<run-dir>"
```
