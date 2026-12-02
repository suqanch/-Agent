"""Build small, chapter-scoped SQL aggregate inputs for report analysis."""

from copy import deepcopy
from pathlib import Path

from runtime.files import read_json, write_json

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "runtime/resources/sql_analysis_handoff.json"


def _number(row, field):
    value = row.get(field)
    return value if isinstance(value, (int, float)) else -1


def _dataset(data, name):
    value = data.get("datasets", {}).get(name)
    return value if isinstance(value, dict) else None


def _base(chapter, data, missing):
    return {
        "schema_version": 1,
        "chapter": chapter,
        "timing": "对应章节任务开始时读取",
        "status": "complete" if not missing else "partial",
        "data_revision": data.get("data_revision"),
        "source": "chart_data/datasets.json的确定性精简副本",
        "missing_datasets": missing,
        "limitations": [
            "SQL聚合使用业务池口径：duration>10且排除internal/invalid；不覆盖公司接口统计。",
            "统计关联不证明因果；通话数、客户数和标签记录数不得混用。",
            "完整chart_data、原始SQL结果和未选标签不进入模型上下文。",
        ],
    }


def _chapter02(data, config):
    coverage = _dataset(data, "tag_coverage")
    tag_intent = _dataset(data, "tag_intent")
    missing = [
        name
        for name, value in (
            ("tag_coverage", coverage),
            ("tag_intent", tag_intent),
        )
        if value is None
    ]
    result = _base("02", data, missing)
    coverage_rows = deepcopy((coverage or {}).get("rows", []))
    coverage_rows.sort(key=lambda row: _number(row, "call_count"), reverse=True)
    coverage_limit = config.get("tag_coverage_max_rows", 50)
    selected = []
    intent_rows = (tag_intent or {}).get("rows", [])
    per_tag = config.get("tag_intent_rows_per_tag", 10)
    for rule in config.get("tag_intent", []):
        tag_name = rule["tag_name"]
        rows = [deepcopy(row) for row in intent_rows if row.get("tag_name") == tag_name]
        rows.sort(key=lambda row: _number(row, "call_count"), reverse=True)
        selected.append(
            {
                "tag_name": tag_name,
                "view": rule["view"],
                "available_categories": len(rows),
                "rows": rows[:per_tag],
            }
        )
    result["datasets"] = {
        "tag_coverage": {
            "entity": (coverage or {}).get("entity", "call"),
            "source_queries": (coverage or {}).get("source_queries", []),
            "available_rows": len(coverage_rows),
            "rows": coverage_rows[:coverage_limit],
        },
        "selected_tag_intent": {
            "entity": (tag_intent or {}).get("entity", "call"),
            "source_queries": (tag_intent or {}).get("source_queries", []),
            "groups": selected,
        },
    }
    result["limitations"].append(
        "从事职业默认只按数量读取Top10；单类分母不足时不把意向率写成主要结论。"
    )
    return result


def _chapter03(data, config):
    names = config.get("datasets", [])
    missing = [name for name in names if _dataset(data, name) is None]
    result = _base("03", data, missing)
    result["datasets"] = {
        name: deepcopy(_dataset(data, name))
        for name in names
        if _dataset(data, name) is not None
    }
    result["limitations"].append(
        "客户意向档与加微标签记录是客户口径；同意或标签记录不等于实际添加成功。"
    )
    return result


def write_sql_analysis_handoffs(run, prepared):
    """Write deterministic, bounded SQL inputs consumed by tasks 1 and 7."""
    path = Path(run) / "chart_data/datasets.json"
    data = read_json(path) if path.is_file() else {"datasets": {}}
    config = read_json(CONFIG)["chapters"]
    outputs = {
        "02": _chapter02(data, config["02"]),
        "03": _chapter03(data, config["03"]),
    }
    target = Path(prepared) / "SQL聚合分析"
    for chapter, value in outputs.items():
        write_json(target / f"{chapter}.json", value)
    return outputs
