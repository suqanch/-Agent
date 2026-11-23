"""标签用途规则：采集保留原文，统计、案例和忽略用途分别处理。"""

import json
from collections import defaultdict
from pathlib import Path

from .tag_normalization import normalize_tag

POLICY_FILE = Path(__file__).resolve().parents[1] / "resources/topic_routes.json"


def tag_policy():
    """中文资源文件是唯一用途配置；未知标签不自动展开原值计数。"""
    return json.loads(POLICY_FILE.read_text(encoding="utf-8"))["统计用途"]


def usable_records(records):
    """姓名等忽略项不进入统计、抽样及prepared；不修改原始来源记录。"""
    ignored = set(tag_policy()["不参与统计与抽样"])
    return [r for r in records if r["tag_name"] not in ignored]


def aggregate_tags(records):
    """只对分布类统计原值；其他非忽略标签仅保留覆盖供专题/待归类说明。"""
    statistical = set(tag_policy()["分布统计"])
    values, coverage = defaultdict(set), defaultdict(set)
    for row in usable_records(records):
        if not str(row.get("tag_value") or "").strip():
            continue
        name = row["tag_name"]
        coverage[name].add(row["call_id"])
        if name in statistical:
            values[(name, row["tag_value"])].add(row["call_id"])
    return (
        [
            dict(tag_name=name, tag_value=value, count=len(ids))
            for (name, value), ids in sorted(values.items())
        ],
        [
            dict(tag_name=name, nonempty_calls=len(ids))
            for name, ids in sorted(coverage.items())
        ],
    )


def chapter_statistics(counts, coverage):
    """第二章只展示分布类；案例类覆盖留在专题元数据，不列入本章。"""
    statistical = set(tag_policy()["分布统计"])
    return dict(
        tags=[r for r in counts if r["tag_name"] in statistical],
        coverage=[r for r in coverage if r["tag_name"] in statistical],
    )


def prepare_tag_statistics(records):
    """从逐通原值规范化后再计数，不能直接相加已聚合的原值计数。"""
    config = json.loads(POLICY_FILE.read_text(encoding="utf-8"))
    mode = config["二章加工规则"]["员工评分统计方式"]
    if mode not in {"等级", "分数"}:
        raise ValueError("员工评分统计方式只支持等级或分数")
    statistical = set(config["统计用途"]["分布统计"])
    values, coverage = defaultdict(set), defaultdict(set)
    invalid = defaultdict(set)
    for row in usable_records(records):
        if (
            row["tag_name"] not in statistical
            or not str(row.get("tag_value") or "").strip()
        ):
            continue
        try:
            name, value = normalize_tag(row["tag_name"], row["tag_value"], mode)
        except ValueError as exc:
            invalid[(row["tag_name"], str(row["tag_value"]), str(exc))].add(
                row["call_id"]
            )
            continue
        values[(name, value)].add(row["call_id"])
        coverage[name].add(row["call_id"])
    # 按数值自身排序，避免100在20之前；同名标签必须输出同一类型。
    return dict(
        tags=[
            dict(tag_name=n, tag_value=v, count=len(ids))
            for (n, v), ids in sorted(values.items())
        ],
        coverage=[
            dict(tag_name=n, nonempty_calls=len(ids))
            for n, ids in sorted(coverage.items())
        ],
        preprocessing=dict(
            rules=config["二章加工规则"],
            omitted=config["统计用途"]["已有主表统计，不在第二章重复"],
            invalid_values=[
                dict(tag_name=n, raw_value=v, reason=r, calls=len(ids))
                for (n, v, r), ids in sorted(invalid.items())
            ],
        ),
    )
