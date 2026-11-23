"""统计输出的紧凑化处理。"""


def compact_metrics(value):
    """递归去除通话名单与重复的统计字段。

    调用：analysis.metrics、reporting.results。
    输入：value 为待处理值。
    输出：紧凑统计结构，不改变保留的数值。
    """
    if isinstance(value, list):
        return [compact_metrics(v) for v in value]
    if not isinstance(value, dict):
        return value
    if value.get("status") == "pending_mapping":
        return {"status": "pending_mapping"}
    out = {
        k: compact_metrics(v)
        for k, v in value.items()
        if k
        not in (
            "call_ids",
            "unknown_call_ids",
            "conflict_call_ids",
            "feature_sets",
            "appointment_conditions",
        )
    }
    if "values" in out and "denominator" in out:
        for row in out["values"]:
            row.pop("denominator", None)
            row.pop("status", None)
            row.pop("unknown_calls", None)
    return out
