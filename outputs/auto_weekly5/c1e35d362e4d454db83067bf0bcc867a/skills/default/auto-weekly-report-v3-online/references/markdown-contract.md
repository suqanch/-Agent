# V3 Markdown 契约

## 职责分离

- Markdown 决定报告讲什么：标题、结论、证据表和引用。
- `chart-data` 决定要如何观察已有数据，不存放图表数值。
- `chart_data/datasets.json` 是图表数值的唯一来源。
- `prepared/图表目录.json` 只暴露可用数据集、字段和行数，供章节作者选择；它不包含数值。
- `assets/` 和 HTML 构建器决定如何呈现。

## 允许的章节内容

使用 GFM 标题、段落、列表、引用、表格、强调和普通链接。章节文件名固定为 `01.md`—`06.md`。

禁止在 Markdown 中写入：

- `<script>`、`<style>`、`<iframe>`、`<object>`、`<embed>`、`<link>` 和 `<meta>`。
- `onclick=` 等事件属性或 `javascript:` URL。
- 任意来源的图表 JavaScript 配置。
- 在 `chart-data` 里复制 `x`、`data`、`rows` 等数值数组。

## chart-data

示例：

````markdown
```chart-data
{
  "id": "chapter02_call_direction",
  "purpose": "对比呼入与呼出通话量",
  "type": "doughnut",
  "dataset_id": "call_direction",
  "category": "direction",
  "category_label": "呼叫方向",
  "series": [
    {"field": "call_count", "label": "通话量", "unit": "通"}
  ],
  "interactions": {
    "tooltip": true,
    "legend": true,
    "view_switch": true
  }
}
```
````

必填字段：

| 字段 | 约束 |
|---|---|
| `id` | 在当前 HTML 中唯一，字母开头，只用字母、数字、`_` 和 `-` |
| `purpose` | 说明要回答的分析问题，不是装饰性标题 |
| `dataset_id` | `chart_data/datasets.json` 中现有数据集 |
| `series` | 1—6 个现有数值字段；比率字段保持 0—1 原值 |

`category` 默认使用数据集的 `category_field`；`type` 默认 `auto`。允许类型见 `chart-design-guide.md`。

## 章节完成条件

1. Markdown 中的结论可以回溯到指定输入或引用。
2. `chart-data` 能绑定到已有数据集，且不包含重复数值。
3. `build-chapter` 成功，`html/chapters/NN.html` 可独立打开。
4. HTML 中不显示 `chart-data` 代码块，断网时仍可看数据表。
