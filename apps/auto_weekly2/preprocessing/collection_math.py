"""无数据库依赖的统计与候选抽样，共用于采集和发布包。"""

import re
from collections import Counter, defaultdict
from decimal import Decimal

from .input_materials import duration_bands


def score_value(value):
    """只接受完整数字；返回(合法分数,异常类别)，保留0和10边界。"""
    if value is None or not str(value).strip():
        return None, "empty"
    text = str(value).strip()
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", text):
        # 负数是数值但越界，不把它与普通文本混为一类。
        return None, "out_of_range" if re.fullmatch(
            r"-[0-9]+(?:\.[0-9]+)?", text
        ) else "nonnumeric"
    number = Decimal(text)
    return (number, None) if 0 <= number <= 10 else (None, "out_of_range")


def derive(calls, details):
    """阶段03后派生统计；所有业务计数按独立call_id，不按明细行数。"""
    calls = {row["call_id"]: row for row in calls}
    intent = {
        row["call_id"]: row
        for row in details
        if row["type"] == 2 and row["label_name"] == "客户意向"
    }
    anomalies = Counter()
    invalid_rows, scores = [], {}
    for call_id in calls:
        if call_id not in intent:
            anomalies["missing"] += 1
            continue
        row = intent[call_id]
        score, error = score_value(row["text_result"])
        if error:
            anomalies[error] += 1
            invalid_rows.append(
                dict(call_id=call_id, value=row["text_result"], reason=error)
            )
        else:
            scores[call_id] = score
    durations = [
        r["duration"]
        for r in calls.values()
        if isinstance(r["duration"], (int, float)) and r["duration"] >= 0
    ]
    effective = {
        k
        for k, r in calls.items()
        if isinstance(r["duration"], (int, float)) and r["duration"] > 10
    }
    middle_high = {k for k, s in scores.items() if s >= 5}
    funnel = [len(calls), len(effective), len(effective & middle_high)]

    # 分母为0返回null，不能将“不可计算”写成业务零值。
    def ratio(n, d):
        return n / d if d else None

    return dict(
        calls_total=len(calls),
        effective_calls=len(effective),
        effective_ratio=ratio(len(effective), len(calls)),
        duration_total_seconds=sum(durations),
        duration_average_seconds=ratio(sum(durations), len(durations)),
        invalid_duration_calls=len(calls) - len(durations),
        call_type=dict(Counter(r["call_type"] for r in calls.values())),
        time_period=dict(Counter(str(r["time_period"]) for r in calls.values())),
        duration_bands=duration_bands(calls.values()),
        intent=dict(
            low=sum(s < 5 for s in scores.values()),
            middle_high=len(middle_high),
            judged=len(scores),
            anomalies=dict(anomalies),
        ),
        funnel=dict(
            counts=funnel,
            overall_ratios=[ratio(n, len(calls)) for n in funnel],
            adjacent_conversion=[ratio(funnel[i + 1], funnel[i]) for i in (0, 1)],
            adjacent_loss=[
                1 - ratio(funnel[i + 1], funnel[i]) if funnel[i] else None
                for i in (0, 1)
            ],
            effective_unknown_intent=len(effective - set(scores)),
        ),
    ), invalid_rows


def select_samples(rows, speech=False):
    """按call_id稳定取样，每组最多10通；跨组重复保留组别，ASR后续去重。"""
    groups = defaultdict(list)
    for row in sorted(rows, key=lambda r: r["call_id"]):
        score = row.get("score")
        names = []
        if speech:
            if score is not None and 5 <= score <= 10:
                names.append("middle_high")
            if row.get("positive_emotion"):
                names.append("positive_emotion")
        elif score is not None and 0 <= score <= 10:
            names.append("low" if score < 5 else "middle_high")
        for name in names:
            if len(groups[name]) < 10 and not any(
                r["call_id"] == row["call_id"] for r in groups[name]
            ):
                groups[name].append(dict(row, sample_group=name))
    return [r for name in sorted(groups) for r in groups[name]]
