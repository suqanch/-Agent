"""销售通话的确定性章节统计和图表数据，不从文本推断意向或预约。"""

import math
from collections import Counter, defaultdict
from statistics import median

from .call_documents import digest

FIELDS = {
    "lead_quality": (
        "营销意向",
        "用户购买意向",
        "客户意向",
        "客户情绪",
        "顾客态度",
        "试驾意愿",
        "客户是否同意到店看车",
        "客户到店预约时间",
        "客户是否同意邀约到店看车",
        "客户邀约到店看车预约时间",
    ),
    "customer_needs": (
        "关注点",
        "意向品牌",
        "付款方式",
        "用车场景",
        "旧车处理方式",
        "客户消费力",
    ),
    "speech": ("关注点", "付款方式", "试驾意愿", "顾客态度"),
    "team": ("客户情绪", "员工情绪", "顾客态度"),
}
BANDS = ("不足20秒", "20–39秒", "40–59秒", "60–119秒", "120秒及以上", "缺失或无效")


def build_statistics(documents, scope):
    """返回可引用指标、章节图表、分组索引；分布按原始值独立统计。

    多值可重叠；缺失与“未提及”分开。fields 中 type 和原始字段名前缀
    始终保留，不跨来源选择优先级，也不按文字相似度归并情绪。
    """
    evidence, charts, groups = {}, defaultdict(list), defaultdict(list)
    total = len(documents)

    def number(
        ref,
        value,
        name,
        unit="通",
        definition="本次 car_sales 范围去重 call_id 数",
        **extra,
    ):
        evidence[ref] = dict(
            kind="metric",
            group="chapter_statistics",
            value=value,
            name=name,
            unit=unit,
            definition=definition,
            scope=scope,
            limitations="原始字段分布不是已确认业务率；多值可重叠。",
            **extra,
        )
        return ref

    def distribution(section, key, title, categories, unit="通"):
        rows = []
        for label, value in categories:
            ref = number(
                "M/chapter/" + digest([section, key, label])[:24],
                value,
                title + "：" + label,
                unit,
                context={"value": label},
            )
            rows.append(dict(label=label, ref=ref))
        charts[section].append(dict(title=title, unit=unit, rows=rows))

    for section, names in FIELDS.items():
        keys = sorted(
            {
                key
                for doc in documents
                for key in doc["metadata"]["fields"]
                if key.split(":")[-1] in names
            }
        )
        for key in keys:
            values = defaultdict(set)
            missing = []
            for doc in documents:
                observed = doc["metadata"]["fields"].get(key, [])
                if not observed:
                    missing.append(doc["call_id"])
                for value in observed:
                    values[value].add(doc["call_id"])
            categories = [(v, len(ids)) for v, ids in sorted(values.items())]
            categories.append(("缺失或空白", len(missing)))
            distribution(section, key, key + "（多值可能重叠）", categories)
            groups[section].extend(
                dict(field=key, value=v, call_ids=sorted(ids))
                for v, ids in sorted(values.items())
            )
            groups[section].append(
                dict(field=key, value="缺失或空白", call_ids=missing)
            )
    day = Counter(
        str(doc["metadata"].get("start_time") or "缺失")[:10] for doc in documents
    )
    distribution("lead_quality", "day", "通话日期分布", sorted(day.items()))
    bands = Counter(doc["metadata"]["duration_band"] for doc in documents)
    distribution(
        "growth", "duration_calls", "通话时长分布", [(b, bands[b]) for b in BANDS]
    )
    durations = defaultdict(list)
    for doc in documents:
        value = doc["metadata"]["duration"]
        if type(value) in (int, float) and math.isfinite(value) and value >= 0:
            durations[doc["metadata"]["duration_band"]].append(value)
    distribution(
        "growth",
        "duration_cost",
        "各时长档总耗时",
        [(b, sum(durations[b])) for b in BANDS[:-1]],
        "秒",
    )
    valid = [v for rows in durations.values() for v in rows]
    if valid:
        number(
            "M/chapter/duration_median",
            median(valid),
            "通话时长中位数",
            "秒",
            "销售通话非负有限时长的中位数",
        )
    number("M/chapter/corpus_calls", total, "销售通话资料数")
    number(
        "M/chapter/asr_calls",
        sum(d["metadata"]["has_asr"] for d in documents),
        "有转写的销售通话数",
    )
    number(
        "M/chapter/text_calls",
        sum(bool(d["parts"]) for d in documents),
        "有可检索文本的销售通话数",
    )
    for b in BANDS:
        groups["growth"].append(
            dict(
                field="duration_band",
                value=b,
                call_ids=[
                    d["call_id"]
                    for d in documents
                    if d["metadata"]["duration_band"] == b
                ],
            )
        )
    return evidence, dict(charts), dict(groups)
