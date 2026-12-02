# HTML 展示规范

章节作者只负责 Markdown 和 `chart-data` 意图，不直接写 HTML、CSS 或 JavaScript。完整契约见 `references/markdown-contract.md`。

每章写入 `chapters/NN.md` 后必须立即执行：

```bash
python scripts/workflow.py build-chapter --run-dir <run> --chapter chapters/NN.md
```

只有当 `html/chapters/NN.html` 生成成功，且结论、表格、图表数据可相互核对时，该章才完成。修复某章时只重新构建该章，不重跑其他章节。
