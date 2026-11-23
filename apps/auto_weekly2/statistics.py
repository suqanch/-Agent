"""三类原值统计，不计算业务率。"""

from collections import Counter

TOPICS = {
    "lead_quality": ("意向", "预约", "到店", "试驾"),
    "customer_needs": ("品牌", "关注", "预算", "付款", "消费", "场景", "异议"),
    "speech": ("态度", "情绪", "话术", "关注"),
    "growth": ("预约", "到店", "意向"),
    "team": ("态度", "情绪", "建议"),
}


def related_stats(stats, chapter):
    """按章节挑选相关原值，不改变统计；返回名称目录以便模型补查。"""
    result = dict(calls=stats["calls"], tag_records=stats["tag_records"])
    for source, field in (("details", "label_name"), ("tags", "tag_name")):
        names = list(dict.fromkeys(r[field] for r in stats[source]))
        selected = [n for n in names if any(t in n for t in TOPICS[chapter])]
        result[source] = dict(
            names=names,
            distributions={n: read_stats(stats, source, n) for n in selected},
        )
    return result


def distribution(values):
    counts = Counter(values)
    return [
        dict(value=k, count=v)
        for k, v in sorted(counts.items(), key=lambda x: (-x[1], str(x[0])))
    ]


def calculate(calls, details, tags):
    calls = list({r["call_id"]: r for r in calls}.values())
    durations = [
        r["duration"]
        for r in calls
        if isinstance(r["duration"], (int, float)) and r["duration"] >= 0
    ]

    def band(value):
        if not isinstance(value, (int, float)) or value < 0:
            return "缺失或无效"
        return next(
            label
            for bound, label in [
                (20, "不足20秒"),
                (40, "20–39秒"),
                (60, "40–59秒"),
                (120, "60–119秒"),
                (float("inf"), "120秒及以上"),
            ]
            if value < bound
        )

    def day(value):
        return str(value)[:10] if value is not None else None

    return dict(
        calls=dict(
            total=len(calls),
            call_type=distribution(r["call_type"] for r in calls),
            duration_total=sum(durations),
            duration_average=sum(durations) / len(durations) if durations else None,
            duration_bands=distribution(band(r["duration"]) for r in calls),
            start_date=distribution(day(r["start_time"]) for r in calls),
            end_date=distribution(day(r["end_time"]) for r in calls),
            time_period=distribution(r["time_period"] for r in calls),
        ),
        details=details,
        tags=tags,
        tag_records=sum(r["count"] for r in tags),
    )


def read_stats(stats, source="calls", name=None, offset=0, limit=20):
    if source not in ("calls", "details", "tags"):
        return dict(error="source 必须为 calls/details/tags")
    rows = stats[source]
    if isinstance(rows, dict):
        return rows
    if name is not None:
        rows = [r for r in rows if r.get("label_name", r.get("tag_name")) == name]
    offset, limit = max(0, int(offset)), max(1, min(int(limit), 20))
    return dict(
        items=rows[offset : offset + limit],
        total=len(rows),
        next_offset=offset + limit if len(rows) > offset + limit else None,
    )
