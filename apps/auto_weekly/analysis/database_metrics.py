"""v2 业务指标仅执行所选数据库来源的精确规则，各原始分类独立统计。"""

from collections import defaultdict

from apps.auto_weekly.analysis.metrics import ratio


def calculate_database_metrics(datasets, mapping):
    """不使用旧业务有效范围或预约交集公式；比例分母为已判断通话。"""
    result = {}
    for name, spec in mapping["features"].items():
        entry = {
            "label": spec["label"],
            "status": spec["status"],
            "reason": spec["reason"],
            "by_category": [],
        }
        result[name] = entry
        if spec["status"] != "ready":
            continue
        source = next(s for s in spec["sources"] if s["id"] == spec["selected_source"])
        entry["source"] = source
        values = defaultdict(set)
        kind = source["source"]
        rows = datasets["tags" if kind == "tag" else "details"]
        for row in rows:
            if row["tag_name" if kind == "tag" else "label_name"] != source["name"]:
                continue
            if kind == "detail" and row["type"] != source["type"]:
                continue
            value = row[source["field"]]
            values[row["call_id"]].add((type(value), value))
        rules = {(type(r["value"]), r["value"]): r["output"] for r in spec["rules"]}
        categories = defaultdict(list)
        for row in datasets["calls"]:
            categories[row["call_category"]].append(row["call_id"])
        for category, ids in sorted(categories.items(), key=lambda p: str(p[0])):
            groups = defaultdict(set)
            conflicts = 0
            for call in ids:
                observed = {
                    v for v in values[call] if v[1] is not None and str(v[1]).strip()
                }
                if len(observed) > 1:
                    conflicts += 1
                elif len(observed) == 1:
                    value = next(iter(observed))
                    if value in rules:
                        groups[rules[value]].add(call)
            judged = sum(len(group) for group in groups.values())
            entry["by_category"].append(
                {
                    "call_category": category,
                    "all_calls": len(ids),
                    "judged_calls": judged,
                    "unknown_calls": len(ids) - judged,
                    "conflict_calls": conflicts,
                    "coverage_percent": ratio(judged, len(ids)),
                    "denominator": judged,
                    "values": [
                        {
                            "value": value,
                            "calls": len(group),
                            "percent": ratio(len(group), judged),
                        }
                        for value, group in sorted(
                            groups.items(), key=lambda p: str(p[0])
                        )
                    ],
                }
            )
    return result
