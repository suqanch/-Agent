---
name: auto-weekly-report-v3-online
description: 通过只读 MySQL 数据生成六章汽车行业营销周报，并在每章 Markdown 完成后生成可独立调试的交互式 HTML。适用于 V3 周报的取数、分析、章节写作、局部重建和最终发布。
---

# 汽车行业营销周报 V3 Online

沿用既有取数、预处理和六章分析边界，但不再使用固定报告渲染器。每个章节先写 Markdown，立即调用同级 `baoyu-markdown-to-html` Skill 生成独立 HTML；六章完整后使用同一构建链输出总报告。

## 必须保持的边界

- 数据库仅由 `collect` 阶段通过只读连接访问；写作阶段不重新查库。
- `prepare` 仅产生分析输入；`charts` 仅产生 `chart_data/datasets.json`，不输出 HTML。
- 模型在章节 Markdown 中不得写 `<script>`、`<style>`、事件属性或图表数值。图表只能用 `chart-data` 引用已有数据集。
- 图表类型由分析目的和数据分布决定，不按章节硬编码。
- 缺失数值保持缺失，不按 0 补齐。构建失败时不覆盖上一份成功 HTML。

## 执行流程

1. `python scripts/workflow.py init`
2. `python scripts/workflow.py collect --run-dir <run>`
3. `python scripts/workflow.py prepare --run-dir <run>`
4. `python scripts/workflow.py charts --run-dir <run>`
5. 按 `references/写作顺序.md` 和各章 prompt 写入 `chapters/NN.md`。每章写完立即执行：

   `python scripts/workflow.py build-chapter --run-dir <run> --chapter chapters/NN.md`

6. 六章通过后执行：

   `python scripts/workflow.py build-report --run-dir <run>`

7. 发布前执行：

   `python scripts/workflow.py validate-report --run-dir <run>`

## 按需读取

- 写作任意章节前读 `prompts/00-通用规则.md`、对应章节 prompt 和 `references/markdown-contract.md`。
- 选择图表时读 `references/chart-design-guide.md`；只有存在合适数据集时才添加图表。
- 调整视觉时读 `references/report-design-guide.md`；调整交互时读 `references/interaction-guide.md`。
- 查看数据字段时读 `references/prepared字段说明.md` 和 `references/图表数据说明.md`。

HTML 视觉必须修改 `assets/` 的受控模板、CSS 或 JavaScript，不在章节正文中编写页面代码。
