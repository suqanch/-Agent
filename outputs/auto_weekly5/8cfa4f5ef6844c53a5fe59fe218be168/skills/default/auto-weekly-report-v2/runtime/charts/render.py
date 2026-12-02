"""把标准化 SQL 数据画成独立静态页；页面不发起网络请求。"""

import html
import json
from pathlib import Path

from runtime.charts.data import build_chart_data, divide
from runtime.files import read_json, write_json

ROOT = Path(__file__).resolve().parents[2]
CHAPTER_BY_DATASET = {
    "call_direction": "01",
    "tag_coverage": "02",
    "tag_intent": "02",
    "customer_intent": "03",
    "wechat_intent": "03",
    "duration_intent": "03",
    "time_intent": "03",
    "touch_intent": "03",
    "keyword_intent": "03",
}


def escape(value):
    return html.escape(str(value), quote=True)


def _count_view(field="call_count", label="数量", unit="通"):
    return {
        "id": "count",
        "label": label,
        "unit": unit,
        "series": [
            {
                "field": field,
                "label": label,
                "format": "integer",
                "color_key": "primary",
                "unit": unit,
            }
        ],
    }


def _rate_view(customer=False):
    suffix = "_cust_count" if customer else "_call_count"
    denominator = "customer_count" if customer else "call_count"
    labels = (
        ("high_intent", "高意向率", "high_intent"),
        ("medium_intent", "中意向率", "medium_intent"),
        ("positive", "综合正向推进率", "positive"),
    )
    return {
        "id": "intent_rates",
        "label": "意向率",
        "unit": "%",
        "series": [
            {
                "field": prefix + "_rate",
                "label": label,
                "numerator_field": prefix + suffix,
                "denominator_field": denominator,
                "format": "percent_1",
                "color_key": color,
                "unit": "%",
            }
            for prefix, label, color in labels
        ],
    }


def _spec(
    chart_id,
    title,
    dataset_id,
    category,
    *,
    count=None,
    rates=False,
    customer=False,
    kind="grouped_bar",
    rows=None,
):
    count = (
        count or ("customer_count", "客户数", "客户")
        if customer
        else count or ("call_count", "通话数", "通")
    )
    views = [_count_view(*count)]
    if rates:
        views.append(_rate_view(customer))
    return {
        "id": chart_id,
        "title": title,
        "type": kind,
        "dataset_id": dataset_id,
        "chapter": CHAPTER_BY_DATASET[dataset_id],
        "category": {"field": category, "label": "分类", "order": "source"},
        "views": views,
        "default_view": "intent_rates" if rates else "count",
        "rows": rows,
    }


def _table(spec):
    fields = {spec["category"]["field"]: ("分类", "text")}
    for view in spec["views"]:
        for series in view["series"]:
            fields[series["field"]] = (series["label"], series["format"])
            if series.get("numerator_field"):
                fields[series["numerator_field"]] = (
                    series["label"] + "分子",
                    "integer",
                )
                fields[series["denominator_field"]] = ("比例分母", "integer")

    def display(value, format_name):
        if value is None:
            return "未提供"
        if format_name == "percent_1":
            return f"{value:.1%}"
        if format_name == "integer" and type(value) in (int, float):
            return f"{value:,}"
        return value

    head = "".join("<th>" + escape(label) + "</th>" for label, _ in fields.values())
    body = ""
    for row in spec["rows"]:
        body += (
            "<tr>"
            + "".join(
                "<td>" + escape(display(row.get(field), format_name)) + "</td>"
                for field, (_, format_name) in fields.items()
            )
            + "</tr>"
        )
    return (
        '<details class="chart-data"><summary>核对图表数据、分子与分母</summary>'
        '<div class="table"><table><thead><tr>'
        + head
        + "</tr></thead><tbody>"
        + body
        + "</tbody></table></div></details>"
    )


def _card(spec, source_queries):
    return (
        '<figure class="card report-chart" id="' + escape(spec["id"]) + '">'
        "<figcaption>" + escape(spec["title"]) + "</figcaption>"
        '<p class="note">来源：SQL '
        + escape("、".join(source_queries))
        + "；缺失值不按 0 绘制；统计关联不证明因果。</p>"
        '<div class="chart-toolbar" data-controls="' + escape(spec["id"]) + '"></div>'
        '<div class="chart-canvas-wrap"><canvas id="canvas-'
        + escape(spec["id"])
        + '" role="img" aria-label="'
        + escape(spec["title"])
        + '">完整数据见下方表格。</canvas></div>'
        '<p class="chart-runtime-gap" role="status" hidden></p>'
        + _table(spec)
        + "</figure>"
    )


def _funnel(dataset, heading_level=2):
    rows = dataset["rows"]
    monotonic = dataset["monotonic"]
    parts = []
    if not monotonic:
        parts.append('<p class="gap">阶段数量缺失或不单调，不计算转化与流失。</p>')
    for index, row in enumerate(rows):
        if index and monotonic:
            previous, current = rows[index - 1]["call_count"], row["call_count"]
            conversion = divide(current, previous)
            parts.append(
                '<p class="delta">相邻转化 '
                + f"{conversion:.1%}"
                + "；阶段数量差 "
                + f"{previous - current:,}"
                + " 通</p>"
            )
        width = (row["overall_rate"] or 0) * 100 if monotonic else 0
        parts.append(
            '<div class="funnel-step"><div><span>'
            + escape(row["stage"])
            + "</span><strong>"
            + escape(
                "未提供" if row["call_count"] is None else f'{row["call_count"]:,}'
            )
            + " 通</strong></div>"
            + (
                '<div class="track"><i style="width:' + str(width) + '%"></i></div>'
                if monotonic
                else ""
            )
            + "</div>"
        )
    sources = "、".join(dataset.get("source_queries", []))
    return (
        '<section class="card sql-funnel"><h'
        + str(heading_level)
        + '>通话三阶段漏斗</h'
        + str(heading_level)
        + '><p class="note">来源：SQL '
        + escape(sources)
        + '；阶段差额不等于已证实的业务流失。</p>'
        + "".join(parts)
        + "</section>"
    )


def _scripts(specs):
    """Return one offline Chart.js payload shared by all embedded cards."""
    if not specs:
        return ""
    vendor = (ROOT / "assets/vendor/chart-4.4.1.umd.min.js").read_text(
        encoding="utf-8"
    )
    license_text = (ROOT / "assets/vendor/Chart.js-LICENSE.md").read_text(
        encoding="utf-8"
    )
    client = (ROOT / "assets/report-charts.js").read_text(encoding="utf-8")
    payload = (
        json.dumps(specs, ensure_ascii=False, allow_nan=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    return (
        "<!-- Chart.js 4.4.1\n"
        + license_text
        + "-->\n<script>"
        + vendor
        + '</script><script type="application/json" id="report-chart-data">'
        + payload
        + "</script><script>"
        + client
        + "</script>"
    )


def report_fragments(run):
    """Build chapter-bound chart HTML without exposing chart rows to the model."""
    data_path = run / "chart_data/datasets.json"
    specs_path = run / "chart_data/chart_specs.json"
    if not data_path.is_file() or not specs_path.is_file():
        return {}, ""
    data = read_json(data_path)
    specs = read_json(specs_path)
    datasets = data.get("datasets", {})
    chapters = {}
    for chapter in ("01", "02", "03"):
        selected = [
            spec
            for spec in specs
            if spec.get("chapter") == chapter
            or (
                "chapter" not in spec
                and CHAPTER_BY_DATASET.get(spec.get("dataset_id")) == chapter
            )
        ]
        if not selected:
            continue
        cards = [
            _card(
                spec,
                datasets.get(spec["dataset_id"], {}).get("source_queries", []),
            )
            for spec in selected
        ]
        chapters[chapter] = (
            '<div class="sql-chart-section"><h3>SQL聚合图表</h3>'
            '<p class="note">图表由确定性程序根据聚合SQL结果生成，不作为Agent写作输入。</p>'
            '<div class="chart-grid sql-chart-grid">'
            + "".join(cards)
            + "</div></div>"
        )
    funnel = datasets.get("call_funnel")
    if funnel and funnel.get("rows"):
        chapters["04"] = (
            '<div class="sql-chart-section"><h3>SQL聚合图表</h3>'
            '<p class="note">该漏斗与接口口径图分开展示，不用SQL数量覆盖接口统计。</p>'
            + _funnel(funnel, heading_level=4)
            + "</div>"
        )
    embedded_specs = [
        spec
        for spec in specs
        if str(spec.get("chapter") or CHAPTER_BY_DATASET.get(spec.get("dataset_id")))
        in chapters
    ]
    return chapters, _scripts(embedded_specs)


def _specs(data):
    datasets = data["datasets"]
    result = [
        _spec(
            "direction",
            "呼入/呼出通话量",
            "call_direction",
            "direction",
            rows=datasets["call_direction"]["rows"],
        ),
        _spec(
            "customer-intent",
            "客户意向档计数",
            "customer_intent",
            "intent_label",
            count=("cnt", "客户数", "客户"),
            customer=True,
            rows=datasets["customer_intent"]["rows"],
        ),
        _spec(
            "wechat-intent",
            "加微标签记录与客户意向档",
            "wechat_intent",
            "intent_label",
            count=("cnt", "标签记录客户数", "客户"),
            customer=True,
            rows=datasets["wechat_intent"]["rows"],
        ),
        _spec(
            "duration-intent",
            "时长档 × 高/中/综合正推率",
            "duration_intent",
            "range_name",
            rates=True,
            rows=datasets["duration_intent"]["rows"],
        ),
        _spec(
            "time-intent",
            "时段 × 高/中/综合正推率",
            "time_intent",
            "range_name",
            rates=True,
            rows=datasets["time_intent"]["rows"],
        ),
        _spec(
            "touch-intent",
            "触达频次 × 客户意向率",
            "touch_intent",
            "range_name",
            rates=True,
            customer=True,
            rows=datasets["touch_intent"]["rows"],
        ),
        _spec(
            "tag-coverage",
            "标签非空覆盖量",
            "tag_coverage",
            "tag_name",
            kind="bar_horizontal",
            rows=datasets["tag_coverage"]["rows"],
        ),
        _spec(
            "keywords",
            "高频热词 Top15 × 意向率",
            "keyword_intent",
            "word",
            rates=True,
            rows=datasets["keyword_intent"]["rows"],
        ),
    ]
    grouped = {}
    for row in datasets["tag_intent"]["rows"]:
        grouped.setdefault(row["tag_name"], []).append(row)
    for index, (tag_name, rows) in enumerate(sorted(grouped.items()), 1):
        result.append(
            _spec(
                f"tag-{index:03}",
                tag_name + "原值 × 意向率",
                "tag_intent",
                "tag_value",
                rates=True,
                rows=rows,
            )
        )
    return [spec for spec in result if spec["rows"]]


def render_charts(run, routes):
    data, status = build_chart_data(run, routes)
    if data is None:
        state = read_json(run / "manifest.json")
        state["chart_status"] = status["chart_status"]
        state["chart_output"] = None
        write_json(run / "manifest.json", state)
        return None, status
    specs = _specs(data)
    cards = [
        _card(spec, data["datasets"][spec["dataset_id"]]["source_queries"])
        for spec in specs
    ]
    css = """
:root{--p:#4f46e5;--border:#dbe3ef}*{box-sizing:border-box}body{margin:0;background:#f6f8fc;color:#1e293b;font:14px/1.6 -apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif}main{max-width:1280px;margin:auto;padding:28px}h1{margin:0 0 4px}.lead,.note{color:#64748b}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px}.card{background:#fff;border:1px solid var(--border);border-radius:14px;padding:22px;box-shadow:0 3px 14px #1e293b0b;min-width:0}.report-chart figcaption,h2{font-size:18px;font-weight:700}.chart-canvas-wrap{position:relative;height:300px}.chart-toolbar{display:flex;flex-wrap:wrap;gap:8px;justify-content:flex-end;margin:12px 0}.chart-button-group{display:flex;gap:4px;align-items:center;flex-wrap:wrap;background:#f1f5f9;padding:3px;border-radius:8px}.chart-button-group button{border:0;background:transparent;color:#64748b;padding:6px 10px;border-radius:6px}.chart-button-group button[aria-pressed=true]{background:#fff;color:var(--p);box-shadow:0 1px 2px #0001}.chart-pagination span{padding:0 6px}.chart-runtime-gap,.gap{background:#fffbeb;color:#92400e;border:1px solid #fde68a;border-radius:8px;padding:10px}.chart-data{margin-top:12px}.table{overflow:auto}table{border-collapse:collapse;width:100%;font-size:12px}th,td{padding:7px;border-bottom:1px solid #e2e8f0;text-align:left;white-space:nowrap}.funnel-step{margin:10px 0;background:#f8fafc;border:1px solid var(--border);border-radius:8px;padding:12px}.funnel-step>div:first-child{display:flex;justify-content:space-between;gap:16px}.track{height:14px;background:#eef2ff;border-radius:8px;overflow:hidden;margin-top:8px}.track i{display:block;height:100%;background:linear-gradient(90deg,#4f46e5,#818cf8)}.delta{text-align:center;color:#64748b;font-size:12px}@media(max-width:850px){.grid{grid-template-columns:1fr}main{padding:16px}}@media print{body{background:#fff}.grid{grid-template-columns:1fr}.card{box-shadow:none;break-inside:auto}.chart-toolbar{display:none}}
"""
    document = (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="icon" href="data:,">'
        "<title>SQL图表数据</title><style>" + css + "</style></head><body><main>"
        '<h1>SQL 图表数据</h1><p class="lead">此页只使用 chart 查询结果，不作为 prepare 或模型写作输入。每页最多 12 个类别；类别超过 6 个或标签过长时自动横向显示。</p>'
        + _funnel(data["datasets"]["call_funnel"])
        + '<div class="grid">'
        + "".join(cards)
        + "</div></main>"
        + _scripts(specs)
        + "</body></html>"
    )
    output = run / "chart_data/charts.html"
    output.write_text(document, encoding="utf-8")
    write_json(run / "chart_data/chart_specs.json", specs)
    state = read_json(run / "manifest.json")
    state["chart_status"] = status["chart_status"]
    state["chart_output"] = "chart_data/charts.html"
    write_json(run / "manifest.json", state)
    return output, status
