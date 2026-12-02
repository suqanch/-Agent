"""接口标签只输出等级、原有区间和短枚举；不展开括号中的详细数值。"""

import re
from collections import defaultdict


def interval_value(name, value):
    """只取原标签已有的等级/区间，不根据评分或金额另设业务分界。"""
    text = str(value).strip().replace("（", "(").replace("）", ")")
    # 如“一般(61.0)”→“一般”、“10000-15000(15000.0)”→“10000-15000”。
    text = re.sub(r"\s*\([+-]?\d+(?:\.\d+)?\)\s*$", "", text).strip()
    # 单个数值没有来源区间，不能冒充一个区间，也不再逐值统计。
    if re.fullmatch(r"[+-]?\d+(?:\.\d+)?\s*(?:[%％]|岁|元|万)?", text):
        return None
    if name == "沟通占比":
        # 双方的精确占比组合也不是区间；没有原区间时只记录未分组计数。
        if re.search(r"\d+(?:\.\d+)?[%％]", text) and not re.search(
            r"[-—–~～至]|以上|以下", text
        ):
            return None
    return text or None


def tag_statistics(data, routes):
    """合计接口值计数；接口没有call_id，合计不声称是去重通话数。"""
    policy = routes["统计用途"]
    known = (
        set(policy["分布统计"])
        | set(policy["仅作案例分析材料"])
        | set(routes["背景用途"])
        | set(policy["已有主表统计，不在第二章重复"])
    )
    tags, coverage, unknown, ungrouped = [], [], [], []
    names = set()
    for group in data:
        name = group["labelName"]
        if name in names:
            raise ValueError("重复标签组: " + name)
        names.add(name)
        if name in policy["不参与统计与抽样"]:
            continue
        if group.get("isSample") not in (0, 1):
            raise ValueError("缺少或非法isSample")
        if name not in known:
            # 只记未知标签名；完整原响应已在raw，不再复制长文本。
            unknown.append(name)
        if group["isSample"] == 1:
            continue
        count = group.get("callCount")
        if type(count) is not int or count < 0:
            raise ValueError("标签覆盖须为非负整数")
        coverage.append(dict(tag_name=name, nonempty_calls=count))
        if name not in policy["分布统计"]:
            continue
        grouped = defaultdict(int)
        omitted_count = omitted_values = 0
        for item in group["labelValueStats"]:
            if (
                item["tagName"] != name
                or type(item["callCount"]) is not int
                or item["callCount"] < 0
            ):
                raise ValueError("标签原值字段错误")
            value = interval_value(name, item["tagValue"])
            if value is None:
                omitted_values += 1
                omitted_count += item["callCount"]
            else:
                grouped[value] += item["callCount"]
        tags.extend(
            dict(tag_name=name, tag_value=value, count=count)
            for value, count in sorted(grouped.items())
        )
        if omitted_values:
            ungrouped.append(
                dict(tag_name=name, value_count=omitted_values, count=omitted_count)
            )
    return (
        dict(
            tags=tags,
            coverage=[r for r in coverage if r["tag_name"] in policy["分布统计"]],
            ungrouped=ungrouped,
            preprocessing={
                "rules": "仅保留原有等级/区间及枚举；不保留括号中的详细数值",
                "count_unit": "接口原值计数合计（可能重叠，不是区间内去重通话数）",
                "coverage": "标签覆盖沿用接口callCount，不能由区间计数相加得到",
                "ungrouped": "没有来源区间的纯数值不逐值展开，不推测金额单位或自设分界",
            },
        ),
        coverage,
        unknown,
    )
