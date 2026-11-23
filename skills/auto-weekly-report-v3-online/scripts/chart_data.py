"""把现有聚合结果绑定到图表模板；不查询、不挖掘文本、不用案例重算总体。"""

import hashlib
import json
import math

RATE_FIELDS = (
    ("high_intent", "高意向比例", "high_intent"),
    ("medium_intent", "中意向比例", "medium_intent"),
    ("positive", "正向意向比例", "positive"),
)
INTENT_LABELS = {
    "LOW": "低意向",
    "MEDIUM": "中意向",
    "HIGH": "高意向",
    "UNRATED": "未匹配意向档",
}


def numeric(value):
    """只接受有限的非负JSON数值；缺失和无效值保留为空，不补零。"""
    return (
        value
        if type(value) in (int, float) and math.isfinite(value) and value >= 0
        else None
    )


def divide(numerator, denominator):
    numerator, denominator = numeric(numerator), numeric(denominator)
    return numerator / denominator if numerator is not None and denominator else None


def revision(data):
    return hashlib.sha256(
        json.dumps(data, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


def count_series(field="call_count", label="通话数", unit="通"):
    return dict(
        field=field, label=label, format="integer", color_key="primary", unit=unit
    )


def rate_series(customer=False):
    denominator = "customer_count" if customer else "call_count"
    suffix = "_cust_count" if customer else "_call_count"
    return [
        dict(
            field=prefix + "_rate",
            label=label,
            numerator_field=prefix + suffix,
            denominator_field=denominator,
            format="percent_1",
            color_key=color,
            unit="%",
        )
        for prefix, label, color in RATE_FIELDS
    ]


def views(customer=False, rates=True, count_field=None, count_label=None, unit=None):
    field = count_field or ("customer_count" if customer else "call_count")
    unit = unit or ("客户" if customer else "通")
    result = [
        dict(
            id="count",
            label="客户数" if customer else "数量",
            unit=unit,
            series=[
                count_series(
                    field, count_label or ("客户数" if customer else "通话数"), unit
                )
            ],
        )
    ]
    if rates:
        result.append(
            dict(
                id="intent_rates",
                label="意向比例",
                unit="%",
                series=rate_series(customer),
            )
        )
    return result


def chart(
    chart_id,
    title,
    dataset,
    category,
    *,
    kind="grouped_bar",
    tag=None,
    rates=True,
    customer=False,
    count_field=None,
    count_label=None,
    unit=None,
    default_view=None,
    order="source",
    note="",
):
    return dict(
        id=chart_id,
        title=title,
        type=kind,
        dataset_id=dataset,
        filter={"tag_name": tag} if tag else {},
        category=dict(field=category, label="分类", order=order),
        views=views(customer, rates, count_field, count_label, unit),
        default_view=default_view or ("intent_rates" if rates else "count"),
        note=note,
    )


def normalize_dataset(
    raw,
    query,
    category,
    *,
    customer=False,
    fields=(),
    scope="business_pool",
    basis="same_call_sql_score",
):
    """保留SQL原行位置；比例直接引用各行分子，不相加高、中计数。"""
    measures = rate_series(customer)
    denominator = "customer_count" if customer else "call_count"
    counts = {denominator, *(m["numerator_field"] for m in measures)}
    rows = []
    for index, row in enumerate(raw.get(query, [])):
        result = {key: row.get(key) for key in (category, *fields)}
        for key in counts:
            result[key] = numeric(row.get(key))
        for measure in measures:
            result[measure["field"]] = divide(
                result[measure["numerator_field"]], result[denominator]
            )
        result["source"] = dict(query=query, row_index=index)
        rows.append(result)
    return dict(
        source_queries=[query],
        scope=scope,
        entity="customer" if customer else "call",
        category_field=category,
        intent_basis=basis,
        measures=measures,
        rows=rows,
        limitations=["统计关联不证明因果；缺失不是零；分类可能重叠，不相加推算总体。"],
    )


def prepare_chart_data(run, stats, routes, write):
    """prepare后可用：完整数据一个文件，章节目录提供可直接复制的字段绑定模板。"""
    raw = stats.get("aggregate_results", {})
    datasets = {}
    # 基础背景也是分析依据；只整理既有聚合结果，不给它新增图或查询。
    context_queries = (
        "1_1_1",
        "1_1_2",
        "1_2_2",
        "2_1_1",
        "2_2_1",
        "2_3_1",
        "business_pool",
    )
    datasets["operating_context"] = dict(
        source_queries=list(context_queries),
        scope="explicit_query_scopes",
        entity="mixed_context",
        intent_basis="不适用",
        rows=[
            dict(**row, source=dict(query=query, row_index=index))
            for query in context_queries
            for index, row in enumerate(raw.get(query, []))
        ],
        limitations=[
            "员工数为当前有效账号数，不是周期实际参与人数；各查询范围分别说明，不混算人效。"
        ],
    )
    for name, query, category in (
        ("duration_intent", "3_4_1", "range_name"),
        ("time_intent", "3_5_1", "range_name"),
        ("tag_intent", "4_2_1", "tag_value"),
        ("keyword_intent", "4_4_1", "word"),
    ):
        datasets[name] = normalize_dataset(
            raw, query, category, fields=("tag_name",) if name == "tag_intent" else ()
        )
    allowed = set(routes["统计用途"]["分布统计"])
    datasets["tag_intent"]["rows"] = [
        r for r in datasets["tag_intent"]["rows"] if r["tag_name"] in allowed
    ]
    datasets["touch_intent"] = normalize_dataset(
        raw,
        "3_6_1",
        "range_name",
        customer=True,
        fields=("call_count",),
        basis="period_max_customer_score",
    )
    # normalize_dataset的客户分母不能覆盖额外的通话量字段。
    for row in datasets["touch_intent"]["rows"]:
        row["call_count"] = numeric(row.get("call_count"))
    datasets["tag_coverage"] = normalize_dataset(raw, "4_3_1", "tag_name")
    datasets["tag_coverage"]["intent_basis"] = "不适用"
    datasets["tag_coverage"]["rows"] = [
        r for r in datasets["tag_coverage"]["rows"] if r["tag_name"] in allowed
    ]
    for name, query in (("customer_intent", "3_1_1"), ("wechat_intent", "3_3_1")):
        dataset = normalize_dataset(
            raw,
            query,
            "intent_label",
            fields=("intentLevel", "cnt"),
            customer=True,
            basis="latest_business_call_sql_tier",
        )
        for row in dataset["rows"]:
            row["intent_label"] = INTENT_LABELS.get(
                row["intentLevel"], str(row["intentLevel"])
            )
            row["cnt"] = numeric(row.get("cnt"))
        order = list(INTENT_LABELS)
        dataset["rows"].sort(
            key=lambda r: (
                order.index(r["intentLevel"])
                if r["intentLevel"] in order
                else len(order)
            )
        )
        dataset["limitations"] = [
            "客户跨档互斥性未由聚合结果保证；只展示计数，不推算构成占比或D级。"
        ]
        if name == "wechat_intent":
            totals = raw.get("3_2_1", [])
            dataset["tagged_customer_total"] = (
                numeric(totals[0].get("wechat_count")) if totals else None
            )
            dataset["source_queries"].insert(0, "3_2_1")
            dataset["limitations"].append(
                "加微标签记录不证明实际添加成功，不跨查询计算成功率。"
            )
        datasets[name] = dataset
    main = next(iter(raw.get("2_2_1", [])), {})
    datasets["call_direction"] = dict(
        source_queries=["2_2_1"],
        scope="all_analyzed_calls",
        entity="call",
        category_field="direction",
        rows=[
            dict(
                direction=label,
                call_count=numeric(main.get(field)),
                source=dict(query="2_2_1", row_index=0, field=field),
            )
            for label, field in (("呼入", "call_in_count"), ("呼出", "call_out_count"))
        ],
        limitations=["方向计数不自动视为覆盖全部记录，不计算构成比例。"],
    )
    counts = stats["funnel"]["counts"]
    datasets["call_funnel"] = dict(
        source_queries=["2_1_1", "2_2_1", "business_pool"],
        scope="mixed_explicit_stages",
        entity="call",
        category_field="stage",
        monotonic=all(numeric(c) is not None for c in counts)
        and counts[0] >= counts[1] >= counts[2],
        rows=[
            dict(
                stage=label,
                call_count=numeric(count),
                overall_rate=divide(count, counts[0]),
                source=dict(query=query, row_index=0),
            )
            for label, count, query in zip(
                stats["funnel"]["labels"], counts, ["2_1_1", "2_2_1", "business_pool"]
            )
        ],
        limitations=["阶段数量差额不等于已证实业务流失；客户人数不接入通话漏斗。"],
    )
    duration = datasets["duration_intent"]
    duration["limitations"] = [
        "SQL CASE时长分档；仅在分档合计与业务池一致时展示构成；时长与意向关联不证明因果。"
    ]
    values = [r["call_count"] for r in duration["rows"]]
    duration["composition_allowed"] = (
        bool(values)
        and all(v is not None for v in values)
        and sum(values) == numeric(counts[2])
    )
    duration["composition_note"] = (
        "SQL互斥时长档；构成分母为返回档位计数合计；须与本次业务池数量一致。"
    )
    scope = json.loads((run / "manifest.json").read_text(encoding="utf-8"))["scope"]
    data = dict(schema_version=1, scope=scope, datasets=datasets)
    data_revision = revision(data)
    write(run / "prepared/chart_data.json", data)

    chapter = {
        f"{n:02}": dict(
            schema_version=1,
            chapter=f"{n:02}",
            data_revision=data_revision,
            default_charts=[],
            candidate_charts=[],
            topics={},
        )
        for n in range(1, 7)
    }
    chapter["01"]["default_charts"] = [
        chart(
            "01-duration",
            "业务通话时长构成",
            "duration_intent",
            "range_name",
            kind="doughnut",
            rates=False,
            note="业务池duration>10；分档合计不一致时改画数量柱图。档名沿用SQL，边界见核对表说明。",
        ),
        chart(
            "01-direction",
            "呼入与呼出通话量",
            "call_direction",
            "direction",
            kind="bar_vertical",
            rates=False,
        ),
    ]
    chapter["02"]["default_charts"] = [
        chart(
            "02-coverage",
            "标签非空覆盖数量",
            "tag_coverage",
            "tag_name",
            kind="bar_horizontal",
            rates=False,
            order="call_count_desc",
            note="独立覆盖查询，不相加标签原值计数替代覆盖。",
        )
    ]
    for name in sorted({r["tag_name"] for r in datasets["tag_intent"]["rows"]}):
        token = hashlib.sha256(name.encode()).hexdigest()[:10]
        chapter["02"]["candidate_charts"].extend(
            [
                chart(
                    "02-dist-" + token,
                    name + "原值分布",
                    "tag_intent",
                    "tag_value",
                    tag=name,
                    kind="bar_horizontal",
                    rates=False,
                    order="call_count_desc",
                ),
                chart(
                    "02-intent-" + token,
                    name + "与同通话意向",
                    "tag_intent",
                    "tag_value",
                    tag=name,
                    order="call_count_desc",
                ),
            ]
        )
    chapter["04"]["default_charts"] = [
        chart(
            "04-funnel",
            "通话三阶段漏斗",
            "call_funnel",
            "stage",
            kind="funnel",
            rates=False,
        ),
        chart(
            "04-intent",
            "客户意向档计数",
            "customer_intent",
            "intent_label",
            kind="bar_vertical",
            rates=False,
            customer=True,
            count_field="cnt",
            count_label="客户数",
            unit="客户",
        ),
        chart(
            "04-duration-intent",
            "不同时长档的同通话意向表现",
            "duration_intent",
            "range_name",
        ),
        chart(
            "04-time-intent", "不同时段的同通话意向表现", "time_intent", "range_name"
        ),
        chart(
            "04-touch-intent",
            "触达频次与客户意向表现",
            "touch_intent",
            "range_name",
            customer=True,
            note="分母为该档客户数；采用周期内最高评分，不与最新通话客户分层混用。",
        ),
        chart(
            "04-wechat",
            "加微标签记录的客户分层",
            "wechat_intent",
            "intent_label",
            kind="bar_vertical",
            rates=False,
            customer=True,
            count_field="cnt",
            count_label="客户数",
            unit="客户",
        ),
    ]
    # 专题可用标签完全来自现有用途路由与实际统计交集，不新增采集白名单。
    actual = {r["tag_name"] for r in datasets["tag_intent"]["rows"]}
    for number, section in (("03", "用户洞察"), ("05", "话术分析")):
        for topic, tags in routes[section].items():
            candidates = []
            for tag in tags:
                if tag not in actual:
                    continue
                token = hashlib.sha256((topic + tag).encode()).hexdigest()[:10]
                count_only = number == "05" and topic == "问题表达与边界"
                default_count = number == "05" and topic in (
                    "开场与需求追问",
                    "下一步约定",
                    "综合复盘与训练建议",
                )
                spec = chart(
                    number + "-" + token,
                    tag + "与同通话意向" if not count_only else tag + "原值记录数量",
                    "tag_intent",
                    "tag_value",
                    tag=tag,
                    rates=not count_only,
                    kind="bar_horizontal" if count_only else "grouped_bar",
                    order="call_count_desc",
                    default_view="count"
                    if count_only or default_count
                    else "intent_rates",
                )
                candidates.append(spec)
            if number == "03" and topic == "需求与用车背景":
                candidates.append(
                    chart(
                        "03-keywords",
                        "关键词命中通话及同通话意向",
                        "keyword_intent",
                        "word",
                        order="call_count_desc",
                        default_view="count",
                        note="热词命中可重叠，不等于需求或异议主题频次。",
                    )
                )
            chapter[number]["topics"][topic] = [s["id"] for s in candidates]
            chapter[number]["candidate_charts"].extend(candidates)
    for number, catalog in chapter.items():
        ids = {
            s["dataset_id"]
            for s in catalog["default_charts"] + catalog["candidate_charts"]
        }
        # 章节目录只含绑定、字段和范围；实际数值按dataset_id定点读取。
        catalog["datasets"] = {
            key: {k: v for k, v in datasets[key].items() if k != "rows"}
            for key in sorted(ids)
        }
        write(run / "prepared/chart_catalog" / (number + ".json"), catalog)


def configure_charts(run, chapter, candidates=()):
    """复制程序绑定模板；模型只选ID，随后在Markdown写同名插入标记。"""
    catalog = json.loads(
        (run / "prepared/chart_catalog" / (chapter + ".json")).read_text(
            encoding="utf-8"
        )
    )
    available = {s["id"]: s for s in catalog["candidate_charts"]}
    if any(key not in available for key in candidates):
        raise ValueError("候选ID不在本章图表目录中")
    specs = catalog["default_charts"] + [
        available[key] for key in dict.fromkeys(candidates)
    ]
    result = {
        key: catalog[key] for key in ("schema_version", "chapter", "data_revision")
    }
    result["charts"] = specs
    path = run / "charts" / (chapter + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result
