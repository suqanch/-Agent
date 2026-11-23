"""数据库指标映射 v2；候选来源不参与判断，只有 ready 的精确规则可执行。"""

import math

FEATURES = {"intent", "appointment", "business_valid"}
STATES = {"pending_source", "pending_values", "ready"}
SOURCE_FIELDS = {
    "tag": ("call_tag_detail", "tags/records.sql", "tag_value"),
    "detail": (
        "call_record_analyze_result_detail",
        "analysis/records.sql",
        "text_result",
    ),
}


def validate_mapping(mapping):
    """校验 v2 的来源、范围和规则；不据来源名称自动启用指标。"""
    if not isinstance(mapping, dict):
        raise ValueError("mapping 必须为对象")
    if (
        mapping.get("version") != 2
        or not isinstance(mapping.get("features"), dict)
        or set(mapping["features"]) != FEATURES
    ):
        raise ValueError("v2 mapping 只允许意向、确定预约、有效通话三项")
    if mapping.get("scope") != {"group_by": "call_category", "categories": "all"}:
        raise ValueError("v2 mapping 必须按全部 call_category 原值分别统计")
    if (
        mapping.get("count_unit") != "call_id"
        or mapping.get("denominator") != "judged_calls"
    ):
        raise ValueError("v2 mapping 按call_id去重，业务分母必须为已判断通话")
    for name, spec in mapping["features"].items():
        if not isinstance(spec, dict):
            raise ValueError("指标定义必须为对象：" + name)
        if "confirmed" in spec or spec.get("status") not in STATES:
            raise ValueError("v2 mapping 使用 status，不使用 confirmed：" + name)
        for field in ("label", "definition", "reason"):
            if not isinstance(spec.get(field), str) or not spec[field].strip():
                raise ValueError("mapping 缺少文字说明：" + name + "/" + field)
        sources, rules = spec.get("sources"), spec.get("rules")
        if not isinstance(sources, list) or not sources or not isinstance(rules, list):
            raise ValueError("mapping 需列出候选 sources 和 rules：" + name)
        ids = set()
        for source in sources:
            if not isinstance(source, dict):
                raise ValueError("来源必须为对象：" + name)
            permitted = {
                "intent": {
                    ("detail", "客户意向"),
                    ("tag", "用户购买意向"),
                    ("tag", "营销意向"),
                },
                "appointment": {
                    ("tag", "客户是否同意到店看车"),
                    ("tag", "客户是否同意邀约到店看车"),
                },
                "business_valid": {("tag", "是否有效通话")},
            }
            if (source.get("source"), source.get("name")) not in permitted[name]:
                raise ValueError("不是该指标的已核对候选字段：" + name)
            kind = source.get("source")
            if kind not in SOURCE_FIELDS:
                raise ValueError("未知来源类型：" + name)
            table, sql, field = SOURCE_FIELDS[kind]
            if (
                not isinstance(source.get("id"), str)
                or source["id"] in ids
                or source.get("table") != table
                or source.get("sql") != sql
                or source.get("field") != field
                or not isinstance(source.get("name"), str)
                or not source["name"].strip()
                or not isinstance(source.get("note"), str)
                or not source["note"].strip()
            ):
                raise ValueError("来源标识、表、SQL、字段或说明无效：" + name)
            if kind == "detail" and type(source.get("type")) is not int:
                raise ValueError("明细来源必须保留 type：" + name)
            if kind == "detail" and source["type"] not in (1, 2):
                raise ValueError("明细来源 type 仅允许 1/2：" + name)
            ids.add(source["id"])
        selected = spec.get("selected_source")
        if selected is not None and selected not in ids:
            raise ValueError("selected_source 不存在：" + name)
        if (spec["status"] == "pending_source" and selected is not None) or (
            spec["status"] == "pending_values" and selected is None
        ):
            raise ValueError("来源核对状态与 selected_source 不一致：" + name)
        ready = spec["status"] == "ready"
        if ready and (selected is None or not rules):
            raise ValueError("ready 必须选定单一来源并提供实际原值规则：" + name)
        if not ready and rules:
            raise ValueError("待核对指标不能配置可执行规则：" + name)
        seen = set()
        for rule in rules:
            if not isinstance(rule, dict):
                raise ValueError("规则必须为对象：" + name)
            value, output = rule.get("value"), rule.get("output")
            if (
                set(rule) != {"value", "output"}
                or type(value) not in (str, bool, int, float)
                or (isinstance(value, str) and not value.strip())
                or (type(value) is float and not math.isfinite(value))
                or (type(value), value) in seen
            ):
                raise ValueError("规则需唯一非空原值，不允许正则或推断：" + name)
            seen.add((type(value), value))
            if name == "intent" and (
                type(output) is not type(value) or output != value
            ):
                raise ValueError("意向保留数据库原值，不自行归并等级")
            if name != "intent" and type(output) is not bool:
                raise ValueError("预约和有效通话需明确原值到布尔值的规则")
    return mapping
