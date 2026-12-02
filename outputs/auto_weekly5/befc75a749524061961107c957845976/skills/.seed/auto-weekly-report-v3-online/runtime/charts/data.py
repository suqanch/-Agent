"""把 chart 类 SQL 结果标准化到 chart_data/；不读写 prepared/。"""

import hashlib
import json
import math

from runtime.files import read_json, read_jsonl_parts, write_json

INTENT_LABELS = {
    "LOW": "低意向",
    "MEDIUM": "中意向",
    "HIGH": "高意向",
    "UNRATED": "未匹配意向档",
}


def numeric(value):
    return (
        value
        if type(value) in (int, float) and math.isfinite(value) and value >= 0
        else None
    )


def divide(numerator, denominator):
    numerator, denominator = numeric(numerator), numeric(denominator)
    return numerator / denominator if numerator is not None and denominator else None


def _rate_rows(rows, query_id, category, customer=False, extra=()):
    denominator = "customer_count" if customer else "call_count"
    suffix = "_cust_count" if customer else "_call_count"
    prefixes = ("high_intent", "medium_intent", "positive")
    result = []
    for index, row in enumerate(rows):
        current = {name: row.get(name) for name in (category, *extra)}
        current[denominator] = numeric(row.get(denominator))
        for prefix in prefixes:
            field = prefix + suffix
            current[field] = numeric(row.get(field))
            current[prefix + "_rate"] = divide(current[field], current[denominator])
        current["source"] = {"query_id": query_id, "row_index": index}
        result.append(current)
    return result


def _query_rows(run, state):
    raw, diagnostics = {}, []
    chart_queries = [q for q in state.get("queries", []) if q.get("kind") == "chart"]
    for query in chart_queries:
        query_id = query["query_id"]
        try:
            rows = read_jsonl_parts(run / "raw" / query["key"])
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            diagnostics.append(
                {"query_id": query_id, "severity": "error", "message": str(exc)}
            )
            rows = []
        if not rows:
            diagnostics.append(
                {
                    "query_id": query_id,
                    "severity": "warning",
                    "message": "未收到可用的 part-*.jsonl 行",
                }
            )
        raw[query_id] = rows
    return raw, diagnostics


def build_chart_data(run, routes):
    """保留 SQL 行索引和分子/分母；缺失值不按 0 补齐。"""
    state = read_json(run / "manifest.json")
    raw, diagnostics = _query_rows(run, state)
    if not raw:
        status = {"chart_status": "not_available", "diagnostics": diagnostics}
        write_json(run / "chart_data/diagnostics.json", status)
        return None, status

    datasets = {}
    for name, query_id, category in (
        ("duration_intent", "3_4_1", "range_name"),
        ("time_intent", "3_5_1", "range_name"),
        ("keyword_intent", "4_4_1", "word"),
    ):
        rows = raw.get(query_id, [])
        if query_id == "4_4_1":
            rows = rows[:15]
        datasets[name] = {
            "source_queries": [query_id],
            "category_field": category,
            "entity": "call",
            "rows": _rate_rows(rows, query_id, category),
        }

    datasets["touch_intent"] = {
        "source_queries": ["3_6_1"],
        "category_field": "range_name",
        "entity": "customer",
        "rows": _rate_rows(
            raw.get("3_6_1", []),
            "3_6_1",
            "range_name",
            customer=True,
            extra=("call_count",),
        ),
    }
    for index, row in enumerate(datasets["touch_intent"]["rows"]):
        row["call_count"] = numeric(raw.get("3_6_1", [])[index].get("call_count"))

    allowed = set(routes["统计用途"]["分布统计"])
    tag_rows = _rate_rows(
        raw.get("4_2_1", []), "4_2_1", "tag_value", extra=("tag_name",)
    )
    datasets["tag_intent"] = {
        "source_queries": ["4_2_1"],
        "category_field": "tag_value",
        "entity": "call",
        "rows": [row for row in tag_rows if row.get("tag_name") in allowed],
    }
    datasets["tag_coverage"] = {
        "source_queries": ["4_3_1"],
        "category_field": "tag_name",
        "entity": "call",
        "rows": [
            {
                "tag_name": row.get("tag_name"),
                "call_count": numeric(row.get("call_count")),
                "source": {"query_id": "4_3_1", "row_index": index},
            }
            for index, row in enumerate(raw.get("4_3_1", []))
            if row.get("tag_name") in allowed
        ],
    }

    for name, query_id in (("customer_intent", "3_1_1"), ("wechat_intent", "3_3_1")):
        rows = []
        for index, row in enumerate(raw.get(query_id, [])):
            level = row.get("intentLevel")
            rows.append(
                {
                    "intentLevel": level,
                    "intent_label": INTENT_LABELS.get(level, str(level)),
                    "cnt": numeric(row.get("cnt")),
                    "source": {"query_id": query_id, "row_index": index},
                }
            )
        order = list(INTENT_LABELS)
        rows.sort(
            key=lambda row: (
                order.index(row["intentLevel"])
                if row["intentLevel"] in order
                else len(order)
            )
        )
        datasets[name] = {
            "source_queries": [query_id],
            "category_field": "intent_label",
            "entity": "customer",
            "rows": rows,
        }
    wechat_total = raw.get("3_2_1", [])
    datasets["wechat_intent"]["source_queries"].insert(0, "3_2_1")
    datasets["wechat_intent"]["tagged_customer_total"] = (
        numeric(wechat_total[0].get("wechat_count")) if wechat_total else None
    )

    main = next(iter(raw.get("2_2_1", [])), {})
    datasets["call_direction"] = {
        "source_queries": ["2_2_1"],
        "category_field": "direction",
        "entity": "call",
        "rows": [
            {
                "direction": label,
                "call_count": numeric(main.get(field)),
                "source": {"query_id": "2_2_1", "row_index": 0, "field": field},
            }
            for label, field in (("呼入", "call_in_count"), ("呼出", "call_out_count"))
        ],
    }
    total = next(iter(raw.get("2_1_1", [])), {}).get("total_call_count")
    answered = main.get("answered_count")
    business = next(iter(raw.get("business_pool", [])), {}).get("business_calls")
    counts = [numeric(value) for value in (total, answered, business)]
    monotonic = (
        all(value is not None for value in counts)
        and counts[0] >= counts[1] >= counts[2]
    )
    datasets["call_funnel"] = {
        "source_queries": ["2_1_1", "2_2_1", "business_pool"],
        "category_field": "stage",
        "entity": "call",
        "monotonic": monotonic,
        "rows": [
            {
                "stage": label,
                "call_count": count,
                "overall_rate": divide(count, counts[0]),
                "source": {"query_id": query_id, "row_index": 0},
            }
            for label, count, query_id in zip(
                ("总通话", "应答通话", "业务分析池（>10秒且排除internal/invalid）"),
                counts,
                ("2_1_1", "2_2_1", "business_pool"),
            )
        ],
    }

    data = {
        "schema_version": 1,
        "scope": state["scope"],
        "data_revision": "",
        "retention": {
            "raw": "raw/chart-*/part-*.jsonl",
            "normalized": "chart_data/datasets.json",
            "model_input": False,
        },
        "datasets": datasets,
    }
    data["data_revision"] = hashlib.sha256(
        json.dumps(data, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()
    catalog = {
        "schema_version": 1,
        "data_revision": data["data_revision"],
        "contains_values": False,
        "datasets": {
            name: {
                "category_field": dataset["category_field"],
                "numeric_fields": sorted(
                    {
                        field
                        for row in dataset["rows"]
                        for field, value in row.items()
                        if type(value) in (int, float)
                    }
                ),
                "row_count": len(dataset["rows"]),
                "source_queries": dataset["source_queries"],
            }
            for name, dataset in datasets.items()
        },
    }
    status_name = "partial" if diagnostics else "complete"
    status = {"chart_status": status_name, "diagnostics": diagnostics}
    write_json(run / "chart_data/datasets.json", data)
    write_json(run / "chart_data/catalog.json", catalog)
    write_json(run / "chart_data/diagnostics.json", status)
    return data, status
