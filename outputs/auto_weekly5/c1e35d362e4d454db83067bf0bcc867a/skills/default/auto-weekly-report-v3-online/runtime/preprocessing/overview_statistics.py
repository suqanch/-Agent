"""overview 接口到 prepared/统计.json 的稳定字段映射。"""

import re


def ratio(numerator, denominator):
    return numerator / denominator if numerator is not None and denominator else None


def statistics(data):
    """只映射接口指标，不将客户数转换成通话数；缺项保持 None。"""

    def count(value):
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError("接口计数须为非负整数")
        return value

    for key, value in data.items():
        if key.endswith("Count") or key == "callCountOverTenSeconds":
            count(value)

    def distribution(key):
        result = {}
        for item in data.get(key, []):
            name = item["rangeName"]
            if name in result:
                raise ValueError("接口分档重复: " + name)
            result[name] = count(item.get("callCount"))
        return result

    bands = distribution("durationDistributions")
    longer_names = ["30-60秒", "60-120秒", "120秒以上"]
    longer_calls = (
        sum(bands[name] for name in longer_names)
        if all(bands.get(name) is not None for name in longer_names)
        else None
    )
    counts = [data.get("totalCallCount"), data.get("answeredCallCount"), longer_calls]
    limitations = [
        "平均时长分母未明示；时长档端点按接口原名，恰好30秒的归档待确认。",
        "客户意向不是通话正式评分，不能与SQL候选分组互相补数。",
    ]
    invalid = any(
        first is not None and second is not None and second > first
        for first, second in zip(counts, counts[1:])
    )
    if invalid:
        limitations.append("漏斗数量不单调，保留原值，相邻转化及流失率不计算。")

    duration = data.get("totalCallDuration")
    seconds = None
    if duration is not None:
        match = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", duration)
        if match and any(match.groups()):
            hour, minute, second = [int(value or 0) for value in match.groups()]
            seconds = hour * 3600 + minute * 60 + second
        else:
            limitations.append("总时长格式无法转换为秒，保留接口原值。")

    adjacent = [
        None if invalid else ratio(counts[index + 1], counts[index]) for index in (0, 1)
    ]
    return dict(
        calls_total=counts[0],
        answered_calls=counts[1],
        longer_calls=longer_calls,
        duration_total_seconds=seconds,
        duration_total_raw=duration,
        duration_average_seconds=data.get("averageCallDuration"),
        call_type={"呼入": data.get("callInCount"), "呼出": data.get("callOutCount")},
        duration_bands=bands,
        time_period=distribution("hourDistributions"),
        customer_metrics={
            key: value
            for key, value in data.items()
            if "CustomerCount" in key or key in ("customerCount", "employeeCount")
        },
        interface_over_ten_seconds=data.get("callCountOverTenSeconds"),
        funnel=dict(
            labels=["总通话", "应答通话", "30–60秒、60–120秒、120秒以上合计"],
            counts=counts,
            overall_ratios=[ratio(value, counts[0]) for value in counts],
            adjacent_conversion=adjacent,
            adjacent_loss=[
                1 - value if value is not None else None for value in adjacent
            ],
        ),
        limitations=limitations,
        source="overview",
    )
