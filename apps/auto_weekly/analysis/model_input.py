"""将完整本地统计转换为有定义的对外证据及 v2 模型输入，不改变统计值。"""

from collections import Counter
from copy import deepcopy

from apps.auto_weekly.analysis.metric_definitions import (
    ASR,
    CROSS,
    CROSS_RATIOS,
    DISTRIBUTIONS,
    DURATION,
    FEATURES,
    FIELDS,
    QUALITY_FIELDS,
)
from apps.auto_weekly.common.definitions import TAGS

GROUPS = (
    "basic",
    "raw_distributions",
    "business",
    "data_quality",
    "asr_quotes",
    "queries",
)
LIMIT = "按通话去重；多值分布不可相加；字段覆盖和分析状态不能证明接通或业务有效；关联不证明因果。"


def pointer(parts):
    """将结构化路径转为稳定 JSON Pointer，不改变既有引用编号。"""
    return "/" + "/".join(str(p).replace("~", "~0").replace("/", "~1") for p in parts)


def definition(parts, node, metrics, context):
    """按计算结构查表；返回名称、单位、定义、分组及比例分子分母。"""
    root, key = parts[0], parts[-1]
    label, group, spec = "", "basic", None
    denominator = context.get("denominator")
    numerator = node.get("calls") if isinstance(node, dict) else None
    denominator_definition = "范围内全部去重通话"
    if parts == ["all_calls"]:
        spec = ("通话总数", "通", "本次范围内去重 call_id 数")
    elif root == "by_category" and len(parts) >= 3 and parts[1].isdigit():
        category = metrics["by_category"][int(parts[1])]
        label = "原始通话分类（" + str(category["call_category"]) + "）"
        if len(parts) == 3 and key == "calls":
            spec = ("通话数", "通", "当前原始分类的去重call_id数")
        elif len(parts) == 4 and parts[2] == "duration":
            spec = {
                "observed_calls": (
                    "时长合格通话数",
                    "通",
                    "当前分类时长为有限非负数的通话数",
                ),
                "missing_or_invalid_calls": (
                    "时长缺失或无效通话数",
                    "通",
                    "当前分类通话数减时长合格数",
                ),
                "seconds": ("总时长", "秒", "当前分类合格时长之和"),
                "mean_seconds": (
                    "平均时长",
                    "秒",
                    "当前分类合格时长之和除以合格通话数",
                ),
                "median_seconds": ("时长中位数", "秒", "当前分类合格时长的中位数"),
            }.get(key)
            denominator = category["duration"]["observed_calls"]
            numerator = category["duration"]["seconds"]
            denominator_definition = "当前原始分类时长合格的通话"
        elif (
            len(parts) == 5 and parts[2] == "call_type_distribution" and key == "calls"
        ):
            spec = ("呼叫方向通话数", "通", "当前分类和呼叫方向的去重通话数")
    elif root == "database_metrics" and len(parts) >= 5 and parts[2] == "by_category":
        feature = metrics[root][parts[1]]
        row = feature["by_category"][int(parts[3])]
        label = feature["label"] + "（原始分类：" + str(row["call_category"]) + "）"
        group = "business"
        spec = FIELDS.get(key)
        if key == "all_calls":
            spec = ("范围通话数", "通", "当前原始分类的全部去重通话数")
        denominator = row["judged_calls"]
        numerator = node.get("calls") if isinstance(node, dict) else None
        denominator_definition = (
            "当前原始分类按所选数据库来源精确规则已判断、无多值冲突的通话"
        )
        if key == "coverage_percent":
            numerator, denominator = row["judged_calls"], row["all_calls"]
            denominator_definition = "当前原始分类的全部去重通话"
    elif root == "duration" and len(parts) == 2:
        spec = DURATION.get(key)
        denominator = metrics.get("duration", {}).get("valid_calls")
        numerator = metrics.get("duration", {}).get("seconds")
        denominator_definition = "时长为非负有限数值的通话"
    elif root == "asr_coverage" and len(parts) == 2 and key in ASR:
        name = ASR[key]
        if metrics["asr_coverage"].get("sampling_mode") == "stratified":
            name = {
                "candidate_calls": "抽样范围内候选通话数",
                "eligible_calls": "已检查候选中正文合格通话数",
                "unanalyzed_calls": "抽样范围内未成功核对通话数（含未入选）",
            }.get(key, name)
        spec = (name, "通", name + "，仅描述样本核对流程")
        group = "data_quality"
    elif root == "business_scope" and len(parts) == 2:
        names = {
            "included": "业务有效通话数",
            "excluded": "业务明确无效通话数",
            "unknown": "业务有效性未知通话数",
            "all": "业务判断全集通话数",
        }
        if key in names:
            spec = (names[key], "通", "依据已确认 business_valid 映射按通话计数")
            group = "business"
    elif root in DISTRIBUTIONS or root == "raw":
        if root == "raw":
            if len(parts) < 3:
                return None
            if parts[1] in DISTRIBUTIONS:
                label = DISTRIBUTIONS[parts[1]]
                tail = parts[2:]
            elif parts[1] in ("tags", "details") and len(parts) >= 4:
                if parts[1] == "tags" and parts[2] not in TAGS:
                    return None
                if parts[1] == "details" and parts[2] not in {
                    f"{kind}:{name}"
                    for kind in (1, 2)
                    for name in ("员工情绪", "客户情绪", "是否有效对话", "沟通占比")
                }:
                    return None
                label, tail = "原始" + parts[2], parts[3:]
            else:
                return None
        else:
            label, tail = DISTRIBUTIONS[root], parts[1:]
        if len(tail) == 1 or (
            len(tail) == 3 and tail[0] == "values" and tail[1].isdigit()
        ):
            spec = FIELDS.get(key)
            group = "raw_distributions"
    elif root == "coverage" and len(parts) == 3 and parts[1] in FEATURES:
        label, spec, group = FEATURES[parts[1]], FIELDS.get(key), "data_quality"
        denominator = metrics.get("all_calls")
        numerator = node.get("judged_calls")
    elif root == "sample_metrics" and len(parts) >= 3 and parts[1] in FEATURES:
        feature = parts[1]
        label, group = FEATURES[feature], "business"
        denominator_definition = "已确认 business_valid=true 的通话"
        denominator = context.get(
            "denominator", metrics.get("business_scope", {}).get("included")
        )
        if feature == "quality_pass" and key not in (
            "judgment_coverage_percent",
            "unknown_calls",
        ):
            denominator_definition = "业务有效范围内已判断质检的通话"
        if len(parts) == 3 or (
            len(parts) == 5
            and parts[2] in ("values", "distribution")
            and parts[3].isdigit()
        ):
            spec = FIELDS.get(key)
            if feature == "score":
                if key in ("mean", "median"):
                    spec = (
                        "平均评分" if key == "mean" else "评分中位数",
                        "分",
                        "已判断业务有效通话的映射评分统计",
                    )
                if "distribution" in parts:
                    denominator = metrics["sample_metrics"]["score"]["judged_calls"]
                    denominator_definition = "业务有效范围内已判断评分的通话"
        if feature == "quality_pass" and key == "unknown_calls":
            denominator = metrics.get("business_scope", {}).get("included")
        if key == "judgment_coverage_percent":
            numerator = node.get("denominator")
            denominator = metrics.get("business_scope", {}).get("included")
    elif root == "sample_metrics" and len(parts) >= 4 and parts[1] == "funnel":
        label, group = "预约嵌套漏斗", "business"
        funnel = metrics["sample_metrics"]["funnel"]
        stages = funnel.get("stages") or []
        if (
            len(parts) == 4
            and parts[2] in ("stages", "drop_calls", "drop_percent")
            and key.isdigit()
        ):
            i = int(key)
            names = ["日期", "日期∩时段", "日期∩时段∩客户确认"]
            if parts[2] == "stages" and i < 3:
                spec = (names[i] + "通话数", "通", "业务有效范围内的嵌套交集通话数")
            elif i < 2:
                spec = (
                    names[i]
                    + "到"
                    + names[i + 1]
                    + "流失"
                    + ("比例" if parts[2] == "drop_percent" else "通话数"),
                    "%" if parts[2] == "drop_percent" else "通",
                    "前级与后级的集合差；比例以前级为分母",
                )
                numerator = funnel["drop_calls"][i]
                denominator = stages[i]
                denominator_definition = names[i] + "通话"
        elif (
            len(parts) == 4
            and parts[2] == "non_nested"
            and key in ("slot_without_date", "confirmed_without_date_slot")
        ):
            spec = (
                "有时段无日期"
                if key == "slot_without_date"
                else "已确认但缺日期时段交集",
                "通",
                "业务有效范围内未嵌套观测通话数",
            )
    elif (
        root == "cross"
        and len(parts) == 5
        and parts[1]
        in (
            "intent",
            "concern",
            "speech_action",
            "priority_pool",
            "duration_band",
            "hour",
        )
        and parts[2] == "rows"
        and parts[3].isdigit()
    ):
        label, group = (
            FEATURES.get(
                parts[1],
                {"duration_band": "时长分段", "hour": "小时"}.get(parts[1], ""),
            ),
            "business",
        )
        denominator = node.get("calls")
        denominator_definition = "业务有效范围内当前交叉分组的通话"
        if key in CROSS:
            spec = (
                CROSS[key],
                "通",
                "业务有效范围内当前分组与已确认特征集合的交集通话数",
            )
        elif key in CROSS_RATIOS:
            numerator = node.get(CROSS_RATIOS[key])
            spec = (
                CROSS[CROSS_RATIOS[key]] + "占比",
                "%",
                "对应交集通话数 / 当前分组通话数 × 100",
            )
    if spec is None:
        return None
    name, unit, meaning = spec
    if "value" in context:
        label += "（取值=" + str(context["value"]) + "）"
    if key in QUALITY_FIELDS or key in (
        "unknown",
        "appointment_unknown_calls",
        "next_step_unknown_calls",
    ):
        group = "data_quality"
    if unit == "%":
        if key == "coverage_percent":
            numerator = node.get("nonempty_calls", node.get("judged_calls"))
        fraction = dict(
            numerator=numerator,
            denominator=denominator,
            denominator_definition=denominator_definition,
        )
    elif key == "mean_seconds":
        fraction = dict(
            numerator=numerator,
            denominator=denominator,
            denominator_definition=denominator_definition,
        )
    else:
        fraction = None
    return dict(
        name=label + name,
        unit=unit,
        definition=meaning,
        group=group,
        fraction=fraction,
        denominator=denominator,
        denominator_definition=denominator_definition,
    )


def build_metric_catalog(metrics, mapping=None, scope=None):
    """构建白名单证据、不可用状态和过滤诊断；完整统计仍由调用方保留。"""
    catalog, unavailable, missing, zero_checks = {}, [], [], []
    counts = Counter()
    mapping = mapping or {}
    for feature in mapping.get("pending_features", []):
        unavailable.append(
            dict(
                path="/mapping/" + feature,
                name=FEATURES.get(feature, feature),
                value=None,
                status="pending_mapping",
                reason="业务映射未确认",
            )
        )

    def walk(value, parts, context=None):
        context = dict(context or {})
        if isinstance(value, dict):
            if value.get("status") in (
                "pending_mapping",
                "pending_source",
                "pending_values",
            ):
                unavailable.append(
                    dict(
                        path=pointer(parts),
                        value=None,
                        status="pending_mapping",
                        reason=value.get("reason", "业务映射未确认"),
                    )
                )
                return
            context.update(
                {
                    k: v
                    for k, v in value.items()
                    if k in ("value", "denominator", "status")
                }
            )
            if "nonempty_calls" in value and not value["nonempty_calls"]:
                unavailable.append(
                    dict(
                        path=pointer(parts),
                        value=None,
                        status="no_observations",
                        reason="暂无可用观测",
                    )
                )
            for key, child in sorted(value.items()):
                if (
                    parts
                    and parts[0] == "database_metrics"
                    and key in ("source", "call_category")
                ):
                    continue
                if key in (
                    "value",
                    "scale",
                    "call_ids",
                    "unknown_call_ids",
                    "conflict_call_ids",
                    "feature_sets",
                    "appointment_conditions",
                ):
                    continue
                if value.get("nonempty_calls") == 0 and key in (
                    "values",
                    "nonempty_calls",
                    "coverage_percent",
                ):
                    counts["no_observations"] += (
                        sum(
                            type(v) in (int, float)
                            for row in child
                            for k, v in row.items()
                            if k != "value"
                        )
                        if key == "values"
                        else type(child) in (int, float)
                    )
                    continue
                walk_node(child, parts + [key], context, value)
        elif isinstance(value, list):
            for i, child in enumerate(value):
                walk_node(child, parts + [str(i)], context, {})

    def walk_node(value, parts, context, parent):
        if isinstance(value, (dict, list)):
            walk(value, parts, context)
            return
        if type(value) not in (int, float) and value is not None:
            return
        spec = definition(parts, parent, metrics, context)
        if spec is None:
            if type(value) in (int, float):
                missing.append(pointer(parts))
                unavailable.append(
                    dict(
                        path=pointer(parts),
                        value=None,
                        status="undefined",
                        reason="缺少已确认的指标定义或单位",
                    )
                )
            return
        path = pointer(parts)
        if value is None:
            required = (
                {
                    "date_calls": {"appointment_date"},
                    "slot_calls": {"appointment_slot"},
                    "confirmed_calls": {"customer_confirmed"},
                    "date_slot_calls": {"appointment_date", "appointment_slot"},
                    "locked_calls": {
                        "appointment_date",
                        "appointment_slot",
                        "customer_confirmed",
                    },
                    "locked_percent": {
                        "appointment_date",
                        "appointment_slot",
                        "customer_confirmed",
                    },
                    "appointment_unknown_calls": {
                        "appointment_date",
                        "appointment_slot",
                        "customer_confirmed",
                    },
                    "next_step_calls": {"next_step"},
                    "next_step_percent": {"next_step"},
                    "next_step_unknown_calls": {"next_step"},
                    "high_calls": {"intent"},
                    "high_percent": {"intent"},
                }.get(parts[-1], set())
                if parts[0] == "cross"
                else set()
            )
            confirmed = (
                set(mapping.get("confirmed_rules", {}))
                | set(mapping.get("ready_rules", {}))
                | {
                    k
                    for k, v in mapping.get("features", {}).items()
                    if v.get("confirmed") is True
                }
            )
            if required and not required.issubset(confirmed):
                status, reason = "pending_mapping", "所需业务映射未确认"
            elif spec["fraction"] and spec["denominator"] == 0:
                status, reason = "zero_denominator", "分母为零"
            else:
                status, reason = "missing_data", "暂无可用数据"
            unavailable.append(
                dict(
                    path=path,
                    name=spec["name"],
                    value=None,
                    status=status,
                    reason=reason,
                )
            )
            return
        if (
            spec["group"] == "data_quality"
            and value == 0
            and parts[-1]
            in QUALITY_FIELDS
            | {"unknown", "appointment_unknown_calls", "next_step_unknown_calls"}
        ):
            zero_checks.append(path)
            counts["zero_quality"] += 1
            return
        ref = "M" + path
        if parts[0] == "duration_bands" or parts[:2] == ["cross", "duration_band"]:
            context = dict(
                context,
                group_definition={
                    "short_<150": "时长小于 150 秒",
                    "medium_150_600": "时长在 150 至 600 秒，含两端",
                    "long_>600": "时长大于 600 秒",
                    None: "时长缺失、非有限或为负",
                }.get(context.get("value"), "时长非负且为有限数值时分段"),
            )
        catalog[ref] = dict(
            ref=ref,
            kind="metric",
            path=path,
            value=value,
            status="supported",
            scope=scope,
            limitations=LIMIT,
            context=dict(
                context,
                denominator=spec["denominator"],
                denominator_definition=spec["denominator_definition"],
            ),
            **{
                k: v
                for k, v in spec.items()
                if k not in ("denominator", "denominator_definition")
            },
        )

    walk(metrics, [])
    diagnostics = dict(
        missing_definitions=missing,
        filtered=dict(counts),
        quality_summary=dict(
            status="checked",
            zero_issue_checks=len(zero_checks),
            paths=zero_checks,
            limitations="程序检查摘要，不可用于推导接通率或经营效果。",
        ),
    )
    return catalog, unavailable, diagnostics


def grouped_evidence(catalog):
    """按固定类别复制同一目录；调用：payload 构建，不裁剪条目内容。"""
    groups = {g: [] for g in GROUPS}
    for entry in catalog.values():
        groups[entry["group"]].append(deepcopy(entry))
    return groups


def build_payload(result, catalog, unavailable, diagnostics):
    """报告模型只接收同一份对外证据；ASR 发现用引用关联，正文不重复传输。"""
    reviews = deepcopy(result["asr"]["reviews"])
    for record in reviews:
        if record.get("status") != "success":
            continue
        record["dimension_analysis_status"] = (
            "executed"
            if record["review"].get("dimension_reviews")
            else "未执行维度分析"
        )
        for item in (
            record["review"]["labels"]
            + record["review"]["discoveries"]
            + record["review"].get("dimension_reviews", [])
        ):
            item["evidence"] = [q["evidence_id"] for q in item["evidence"]]
    return dict(
        payload_version=2,
        scope=result["meta"]["scope"],
        evidence_groups=grouped_evidence(catalog),
        mapping=result["mapping"],
        unavailable_metrics=deepcopy(unavailable),
        asr_findings=reviews,
        asr_sampling_summary=deepcopy(result["asr"].get("stratified_summary")),
        asr_sampling=deepcopy(
            {
                k: v
                for k, v in result["asr"].get("sampling", {}).items()
                if k != "layers"
            }
        ),
        quality_summary={
            k: v for k, v in diagnostics["quality_summary"].items() if k != "paths"
        },
        limitations=result["limitations"],
    )
