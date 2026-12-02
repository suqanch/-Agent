"""V3 图表意图的校验、数据绑定与保守型自动选型。"""

from __future__ import annotations

import math
import re

from runtime.files import read_json

ALLOWED_TYPES = {
    "auto",
    "kpi",
    "line",
    "area",
    "bar",
    "horizontal-bar",
    "grouped-bar",
    "stacked-bar",
    "doughnut",
    "pareto",
    "funnel",
    "table",
}
ID_PATTERN = re.compile(r"[a-zA-Z][a-zA-Z0-9_-]{2,63}\Z")


class ChartSpecError(ValueError):
    """图表意图无法安全地绑定到已准备数据。"""


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ChartSpecError(f"{field} 必须是非空字符串")
    return value.strip()


def _numeric(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _infer_type(dataset_id, dataset, series, row_count):
    if dataset_id == "call_funnel" and dataset.get("monotonic"):
        return "funnel"
    if len(series) > 1:
        return "grouped-bar"
    if row_count <= 6:
        return "horizontal-bar"
    return "line"


def _series(value, rows, category):
    if value is None:
        candidates = []
        for key in rows[0] if rows else ():
            if key == category or key == "source":
                continue
            if any(_numeric(row.get(key)) for row in rows):
                candidates.append({"field": key, "label": key})
        value = candidates[:4]
    if not isinstance(value, list) or not value:
        raise ChartSpecError("series 必须是非空数组")
    if len(value) > 6:
        raise ChartSpecError("单张图表最多允许 6 个序列")
    result = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ChartSpecError(f"series[{index}] 必须是对象")
        field = _text(item.get("field"), f"series[{index}].field")
        if not any(_numeric(row.get(field)) for row in rows):
            raise ChartSpecError(f"数据集中没有可用数值字段 {field!r}")
        result.append(
            {
                "field": field,
                "label": _text(item.get("label", field), f"series[{index}].label"),
                "unit": str(item.get("unit", "")),
            }
        )
    return result


def resolve_chart_specs(raw_specs, datasets_document):
    """仅从 datasets.json 绑定数值，不接受 Markdown 内联数据。"""
    datasets = datasets_document.get("datasets")
    if not isinstance(datasets, dict):
        raise ChartSpecError("chart_data/datasets.json 缺少 datasets 对象")
    resolved = []
    seen = set()
    for index, raw in enumerate(raw_specs):
        chart_id = _text(raw.get("id"), f"chart[{index}].id")
        if not ID_PATTERN.fullmatch(chart_id):
            raise ChartSpecError(f"图表 id 无效：{chart_id!r}")
        if chart_id in seen:
            raise ChartSpecError(f"图表 id 重复：{chart_id}")
        seen.add(chart_id)
        dataset_id = _text(raw.get("dataset_id"), f"chart[{index}].dataset_id")
        if dataset_id not in datasets:
            raise ChartSpecError(f"未知数据集：{dataset_id}")
        dataset = datasets[dataset_id]
        rows = dataset.get("rows")
        if not isinstance(rows, list) or not rows:
            raise ChartSpecError(f"数据集 {dataset_id} 没有可展示的行")
        category = raw.get("category") or dataset.get("category_field")
        category = _text(category, f"chart[{index}].category")
        if not any(category in row for row in rows):
            raise ChartSpecError(f"数据集 {dataset_id} 不包含分类字段 {category!r}")
        series = _series(raw.get("series"), rows, category)
        chart_type = raw.get("type", "auto")
        if chart_type not in ALLOWED_TYPES:
            raise ChartSpecError(f"不支持的图表类型：{chart_type}")
        if chart_type == "auto":
            chart_type = _infer_type(dataset_id, dataset, series, len(rows))
        interactions = raw.get("interactions") or {}
        if not isinstance(interactions, dict):
            raise ChartSpecError("interactions 必须是对象")
        resolved.append(
            {
                "schema_version": 1,
                "id": chart_id,
                "purpose": _text(raw.get("purpose"), f"chart[{index}].purpose"),
                "type": chart_type,
                "dataset_id": dataset_id,
                "data_revision": datasets_document.get("data_revision"),
                "category": category,
                "category_label": str(raw.get("category_label", category)),
                "series": series,
                "rows": rows,
                "interactions": {
                    "tooltip": bool(interactions.get("tooltip", True)),
                    "legend": bool(interactions.get("legend", len(series) > 1)),
                    "view_switch": bool(interactions.get("view_switch", True)),
                },
            }
        )
    return resolved


def load_and_resolve(run, raw_specs):
    return resolve_chart_specs(raw_specs, read_json(run / "chart_data/datasets.json"))
