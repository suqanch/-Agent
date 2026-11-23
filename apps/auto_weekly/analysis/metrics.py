"""基于通话集合和已确认映射进行确定性统计。"""

import hashlib
import json
import math
from collections import defaultdict
from datetime import datetime
from statistics import mean, median

from apps.auto_weekly.common.definitions import DETAIL_LABELS, TAGS

BOOLEAN = {
    "business_valid",
    "substantive",
    "sales",
    "service",
    "appointment_date",
    "appointment_slot",
    "customer_confirmed",
    "next_step",
    "competitor",
    "finance_mention",
    "replacement_mention",
    "quality_pass",
    "refusal",
    "source_questioned",
    "delivery_risk",
    "referral",
    "priority_pool",
}
MULTI = {"concern", "service_mention", "speech_action"}
CALL_FIELDS = {"call_category", "analyze_status", "use_recommend"}


def load_mapping(path):
    """读取并校验已确认的精确值映射规则。

    调用：reporting.cli、reporting.weekly。
    输入：path 为配置或目标文件路径。
    输出：映射字典及配置内容 SHA-256 摘要。
    """
    content = path.read_bytes()
    mapping = json.loads(content)
    if mapping.get("version") == 2:
        from apps.auto_weekly.analysis.mapping import validate_mapping

        return validate_mapping(mapping), hashlib.sha256(content).hexdigest()
    if mapping.get("version") != 1 or not isinstance(mapping.get("features"), dict):
        raise ValueError("映射配置版本或 features 格式错误")
    for feature, spec in mapping["features"].items():
        rules = spec.get("rules", [])
        if spec.get("confirmed") is True and not rules:
            raise ValueError("已确认映射必须提供规则：" + feature)
        for rule in rules:
            source = rule.get("source")
            allowed = (
                CALL_FIELDS
                if source == "call"
                else TAGS
                if source == "tag"
                else DETAIL_LABELS
                if source == "detail"
                else ()
            )
            if (
                rule.get("name") not in allowed
                or "value" not in rule
                or "output" not in rule
            ):
                raise ValueError("映射仅允许白名单来源的精确值：" + feature)
            if source == "detail" and rule.get("type") not in (1, 2):
                raise ValueError("明细映射需指定 type=1/2：" + feature)
            output = rule["output"]
            if feature in BOOLEAN and type(output) is not bool:
                raise ValueError("布尔指标 output 必须为 true/false：" + feature)
            if feature == "score":
                scale = mapping.get("score_scale")
                if (
                    not isinstance(scale, list)
                    or len(scale) != 2
                    or any(
                        type(x) not in (int, float) or not math.isfinite(x)
                        for x in scale
                    )
                    or scale[0] > scale[1]
                    or type(output) not in (int, float)
                    or not math.isfinite(output)
                    or not scale[0] <= output <= scale[1]
                ):
                    raise ValueError("评分必须确认量纲且 output 在范围内")
            elif feature not in BOOLEAN and not isinstance(output, str):
                raise ValueError("分类指标 output 必须为字符串：" + feature)
    return mapping, hashlib.sha256(content).hexdigest()


def ratio(numerator, denominator):
    """计算百分比并处理空分母。

    调用：analysis.metrics。
    输入：numerator 为分子；denominator 为分母。
    输出：百分比数值；分母为零时返回 None。
    """
    return 100 * numerator / denominator if denominator else None


def metric(ids, universe, unknown=(), status="supported"):
    """计算通话集合的数量、占比及未知数。

    调用：analysis.metrics。
    输入：ids 为通话标识集合；universe 为分母对应的通话全集；unknown 为尚不能判断的通话集合；status 为指标状态。
    输出：含状态、通话数、分母、比例和未知数的字典。
    """
    return {
        "status": status,
        "calls": len(ids),
        "denominator": len(universe),
        "percent": ratio(len(ids), len(universe)),
        "unknown_calls": len(unknown),
    }


def calculate(datasets, mapping):
    """保留全范围统计，并独立计算每个数据库原始分类的基础指标。"""
    if mapping.get("version") == 2:
        from apps.auto_weekly.analysis.database_metrics import (
            calculate_database_metrics,
        )
        from apps.auto_weekly.analysis.mapping import validate_mapping

        validate_mapping(mapping)
        # v2 不进入 v1 的业务有效范围、高意向归并和预约交集公式。
        result = _calculate_scope(datasets, {"features": {}})
        result["database_metrics"] = calculate_database_metrics(datasets, mapping)
    else:
        result = _calculate_scope(datasets, mapping)
    categories = defaultdict(list)
    for row in datasets["calls"]:
        categories[row["call_category"]].append(row)
    result["by_category"] = []
    for category, rows in sorted(categories.items(), key=lambda pair: str(pair[0])):
        durations = [
            r["duration"]
            for r in rows
            if type(r["duration"]) in (int, float)
            and math.isfinite(r["duration"])
            and r["duration"] >= 0
        ]
        directions = defaultdict(int)
        for row in rows:
            directions[row.get("call_type")] += 1
        result["by_category"].append(
            {
                "call_category": category,
                "calls": len(rows),
                "duration": {
                    "observed_calls": len(durations),
                    "missing_or_invalid_calls": len(rows) - len(durations),
                    "seconds": sum(durations),
                    "mean_seconds": mean(durations) if durations else None,
                    "median_seconds": median(durations) if durations else None,
                },
                "call_type_distribution": [
                    {"value": value, "calls": count}
                    for value, count in sorted(
                        directions.items(), key=lambda pair: str(pair[0])
                    )
                ],
            }
        )
    return result


def _calculate_scope(datasets, mapping):
    """按通话集合计算原始分布及已确认业务指标。

    调用：reporting.cli、reporting.weekly。
    输入：datasets 为通话、标签及明细数据集；mapping 为业务精确值映射规则。
    输出：紧凑统计字典；拒绝重复或范围外记录。
    """
    calls = {r["call_id"]: r for r in datasets["calls"]}
    if len(calls) != len(datasets["calls"]):
        raise ValueError("主表 call_id 重复，拒绝计算")
    all_ids = set(calls)
    tags, details = (
        defaultdict(lambda: defaultdict(set)),
        defaultdict(lambda: defaultdict(set)),
    )
    for dataset, source, key, value in [
        ("tags", tags, "tag_name", "tag_value"),
        ("details", details, "label_name", "text_result"),
    ]:
        for row in datasets[dataset]:
            if row["call_id"] not in calls:
                raise ValueError("标签或明细缺少范围内主记录")
            label = (row["type"], row[key]) if dataset == "details" else row[key]
            source[row["call_id"]][label].add(row[value])

    def distribution(values, universe):
        """归并取值并计算通话分布及非空覆盖。

        调用：analysis.metrics。
        输入：values 为连接配置或取值函数；universe 为分母对应的通话全集。
        输出：包含分母、覆盖和各取值计数的字典。
        """
        groups, covered, empty = defaultdict(set), set(), set()
        for call in universe:
            entries = values(call)
            nonempty = {v for v in entries if v is not None and str(v).strip()}
            if nonempty:
                covered.add(call)
            if entries and not nonempty:
                empty.add(call)
            for value in entries:
                groups[value].add(call)
        return {
            "denominator": len(universe),
            "nonempty_calls": len(covered),
            "coverage_percent": ratio(len(covered), len(universe)),
            "missing_or_blank_calls": len(universe - covered),
            "blank_only_calls": len(empty),
            "values": [
                dict(value=k, **metric(v, universe))
                for k, v in sorted(groups.items(), key=lambda x: str(x[0]))
            ],
        }

    raw = {
        "call_category": distribution(lambda c: {calls[c]["call_category"]}, all_ids),
        "analyze_status": distribution(lambda c: {calls[c]["analyze_status"]}, all_ids),
        "tags": {
            tag: distribution(lambda c, t=tag: tags[c].get(t, set()), all_ids)
            for tag in TAGS
        },
        "details": {
            str(kind) + ":" + label: distribution(
                lambda c, k=(kind, label): details[c].get(k, set()), all_ids
            )
            for kind, label in sorted({k for v in details.values() for k in v})
            if label in ("员工情绪", "客户情绪", "是否有效对话", "沟通占比")
        },
    }
    features = {}
    for name, spec in mapping["features"].items():
        groups, conflicts = defaultdict(set), set()
        confirmed = spec.get("confirmed") is True
        if not confirmed:
            continue
        for call, row in calls.items():
            outputs = set()
            for rule in spec.get("rules", []) if confirmed else []:
                if rule["source"] == "call":
                    values = {row.get(rule["name"])}
                elif rule["source"] == "tag":
                    values = tags[call].get(rule["name"], set())
                else:
                    values = details[call].get((rule["type"], rule["name"]), set())
                if rule["value"] in values:
                    outputs.add(rule["output"])
            if len(outputs) > 1 and name not in MULTI:
                conflicts.add(call)
            else:
                for value in outputs:
                    groups[value].add(call)
        known_ids = set().union(*groups.values()) if groups else set()
        features[name] = {
            "confirmed": confirmed,
            "groups": groups,
            "known": known_ids,
            "unknown": all_ids - known_ids,
            "conflicts": conflicts,
        }

    def selected(name, value: bool | str = True):
        """取出指定业务特征匹配目标值的通话。

        调用：analysis.metrics。
        输入：name 为查询、数据集或业务特征名称；value 为待处理值。
        输出：通话标识集合。
        """
        return features.get(name, {}).get("groups", {}).get(value, set())

    def known(name):
        """取出指定业务特征已确定的通话。

        调用：analysis.metrics。
        输入：name 为查询、数据集或业务特征名称。
        输出：通话标识集合。
        """
        return features.get(name, {}).get("known", set())

    def ready(*names):
        """检查所需业务特征是否均已确认映射。

        调用：analysis.metrics。
        输入：names 为所需业务特征名称集合。
        输出：布尔值。
        """
        return all(features.get(n, {}).get("confirmed", False) for n in names)

    coverage = {
        name: {
            "status": "confirmed" if f["confirmed"] else "pending_mapping",
            "judged_calls": len(f["known"]),
            "unknown_calls": len(f["unknown"]),
            "conflict_calls": len(f["conflicts"]),
            "coverage_percent": ratio(len(f["known"]), len(all_ids)),
        }
        for name, f in features.items()
    }

    def hours(c):
        """提取通话开始时间的小时。

        调用：analysis.metrics。
        输入：c 为通话标识。
        输出：小时值或缺失标记。
        """
        try:
            return str(datetime.fromisoformat(str(calls[c]["start_time"])).hour)
        except (ValueError, TypeError):
            return None

    def day(c):
        """提取通话开始日期。

        调用：analysis.metrics。
        输入：c 为通话标识。
        输出：日期字符串或缺失标记。
        """
        try:
            return (
                datetime.fromisoformat(str(calls[c]["start_time"])).date().isoformat()
            )
        except (ValueError, TypeError):
            return None

    def duration_band(c):
        """按通话时长划分统计区间。

        调用：analysis.metrics。
        输入：c 为通话标识。
        输出：时长区间字符串，非法或缺失时长返回 None。
        """
        d = calls[c]["duration"]
        if not isinstance(d, (int, float)) or not math.isfinite(d) or d < 0:
            return None
        return (
            "short_<150" if d < 150 else "medium_150_600" if d <= 600 else "long_>600"
        )

    durations = [
        r["duration"]
        for r in calls.values()
        if isinstance(r["duration"], (int, float))
        and math.isfinite(r["duration"])
        and r["duration"] >= 0
    ]
    result = {
        "count_unit": "call_id",
        "all_calls": len(all_ids),
        "raw": raw,
        "coverage": coverage,
        "metric_status": "pending_mapping"
        if not ready("business_valid")
        or any(v.get("confirmed") is not True for v in mapping["features"].values())
        else "mapped",
        "duration": {
            "valid_calls": len(durations),
            "invalid_or_missing_calls": len(all_ids) - len(durations),
            "seconds": sum(durations),
            "mean_seconds": mean(durations) if durations else None,
        },
        "by_day": distribution(lambda c: {day(c)}, all_ids),
        "by_hour": distribution(lambda c: {hours(c)}, all_ids),
        "duration_bands": distribution(lambda c: {duration_band(c)}, all_ids),
        "issues": [
            "仅按通话统计；多值标签不可相加。",
            "关联分布不证明因果；无成交/核销数据。",
        ],
        "unsupported": ["实际成交率", "实际到店率", "原话证据", "自动行动建议"],
    }
    if not ready("business_valid"):
        result["sample_metrics"] = {
            "status": "pending_mapping",
            "reason": "业务有效通话映射待确认，不以分析成功代替。",
        }
        from apps.auto_weekly.analysis.compact import compact_metrics

        return compact_metrics(result)
    eligible = selected("business_valid")
    excluded = selected("business_valid", False)
    result["business_scope"] = {
        "included": len(eligible),
        "excluded": len(excluded),
        "unknown": len(all_ids - eligible - excluded),
        "all": len(all_ids),
    }
    date, slot, confirm = (
        selected(n) & eligible
        for n in ("appointment_date", "appointment_slot", "customer_confirmed")
    )
    lock = date & slot & confirm
    appointment_ready = ready(
        "appointment_date", "appointment_slot", "customer_confirmed"
    )
    lock_false = eligible & (
        selected("appointment_date", False)
        | selected("appointment_slot", False)
        | selected("customer_confirmed", False)
    )
    lock_unknown = eligible - lock - lock_false
    stats = {}
    for name in sorted(BOOLEAN - {"business_valid"}):
        stats[name] = (
            metric(
                selected(name) & eligible,
                eligible,
                eligible - known(name),
                "supported" if ready(name) else "pending_mapping",
            )
            if ready(name)
            else {"status": "pending_mapping", "calls": None}
        )
    stats["appointment"] = (
        metric(lock, eligible, lock_unknown)
        if appointment_ready
        else {"status": "pending_mapping", "calls": None}
    )
    stats["appointment_conditions"] = {
        "date": sorted(date) if ready("appointment_date") else None,
        "slot": sorted(slot) if ready("appointment_slot") else None,
        "confirmed": sorted(confirm) if ready("customer_confirmed") else None,
    }
    stats["funnel"] = {
        "status": "supported" if appointment_ready else "pending_mapping",
        "definition": "date → date∩slot → date∩slot∩confirmed; nested observed evidence",
        "stages": [len(date), len(date & slot), len(lock)],
        "drop_calls": [len(date - slot), len((date & slot) - confirm)],
        "drop_percent": [
            ratio(len(date - slot), len(date)),
            ratio(len((date & slot) - confirm), len(date & slot)),
        ],
        "non_nested": {
            "slot_without_date": len(slot - date),
            "confirmed_without_date_slot": len(confirm - (date & slot)),
        },
    }
    if not appointment_ready:
        stats["funnel"] = {
            "status": "pending_mapping",
            "stages": None,
            "drop_calls": None,
        }
    # Unconfirmed appointment data never becomes a negative observation.
    high = selected("intent", "high") & eligible
    stats["high_unlocked"] = (
        metric(high & lock_false, eligible, high & lock_unknown)
        if ready("intent") and appointment_ready
        else {"status": "pending_mapping", "calls": None}
    )
    stats["high_date_slot_unconfirmed"] = (
        metric(
            high & date & slot & selected("customer_confirmed", False),
            eligible,
            high & date & slot & (eligible - known("customer_confirmed")),
        )
        if ready("intent") and appointment_ready
        else {"status": "pending_mapping", "calls": None}
    )
    if ready("quality_pass"):
        judged = known("quality_pass") & eligible
        stats["quality_pass"] = metric(
            selected("quality_pass") & eligible, judged, eligible - judged
        )
        stats["quality_pass"]["judgment_coverage_percent"] = ratio(
            len(judged), len(eligible)
        )
    score_ids = known("score") & eligible
    scores = [
        value
        for value, ids in features.get("score", {}).get("groups", {}).items()
        for _ in ids & eligible
    ]
    stats["score"] = {
        "status": "supported" if ready("score") else "pending_mapping",
        "mean": mean(scores) if scores else None,
        "median": median(scores) if scores else None,
        "judged_calls": len(score_ids),
        "coverage_percent": ratio(len(score_ids), len(eligible)),
        "scale": mapping.get("score_scale"),
        "distribution": [
            dict(value=v, **metric(ids & eligible, score_ids))
            for v, ids in sorted(
                features.get("score", {}).get("groups", {}).items(),
                key=lambda pair: str(pair[0]),
            )
        ],
    }
    for name in (
        "intent",
        "concern",
        "service_mention",
        "speech_action",
        "emotion",
        "customer_layer",
        "source",
    ):
        stats[name] = {
            "status": "supported" if ready(name) else "pending_mapping",
            "unknown_calls": len(eligible - known(name)),
            "values": [
                dict(value=v, **metric(ids & eligible, eligible))
                for v, ids in sorted(
                    features.get(name, {}).get("groups", {}).items(),
                    key=lambda pair: str(pair[0]),
                )
            ],
        }
    cross = {}
    for name in (
        "intent",
        "concern",
        "speech_action",
        "priority_pool",
        "duration_band",
        "hour",
    ):
        groups = features.get(name, {}).get("groups", {})
        if name in ("duration_band", "hour"):
            groups = defaultdict(set)
            for c in eligible:
                groups[duration_band(c) if name == "duration_band" else hours(c)].add(c)
        rows = []
        for value, ids in groups.items():
            ids = ids & eligible
            rows.append(
                {
                    "value": value,
                    "calls": len(ids),
                    "date_calls": len(ids & date)
                    if ready("appointment_date")
                    else None,
                    "slot_calls": len(ids & slot)
                    if ready("appointment_slot")
                    else None,
                    "confirmed_calls": len(ids & confirm)
                    if ready("customer_confirmed")
                    else None,
                    "date_slot_calls": len(ids & date & slot)
                    if ready("appointment_date", "appointment_slot")
                    else None,
                    "locked_calls": len(ids & lock) if appointment_ready else None,
                    "locked_percent": ratio(len(ids & lock), len(ids))
                    if appointment_ready
                    else None,
                    "appointment_unknown_calls": len(ids & lock_unknown)
                    if appointment_ready
                    else None,
                    "next_step_calls": len(ids & selected("next_step"))
                    if ready("next_step")
                    else None,
                    "next_step_percent": ratio(
                        len(ids & selected("next_step")), len(ids)
                    )
                    if ready("next_step")
                    else None,
                    "next_step_unknown_calls": len(ids - known("next_step"))
                    if ready("next_step")
                    else None,
                    "high_calls": len(ids & high) if ready("intent") else None,
                    "high_percent": ratio(len(ids & high), len(ids))
                    if ready("intent")
                    else None,
                }
            )
        cross[name] = {
            "status": "supported"
            if name in ("duration_band", "hour") or ready(name)
            else "pending_mapping",
            "rows": rows,
        }
    # Stable ordering permits byte-equivalent metrics when reusing the same snapshot.
    for block in cross.values():
        block["rows"].sort(key=lambda r: str(r["value"]))
    result["sample_metrics"], result["cross"] = stats, cross
    from apps.auto_weekly.analysis.compact import compact_metrics

    return compact_metrics(result)
