"""标准库Markdown装配：新版按章节配置生成离线Chart.js图表，兼容旧运行。"""

import html
import json
import re
from datetime import datetime
from pathlib import Path

from scripts.chart_render import ChartRenderer, markdown_without_charts

TITLES = [
    "经营总览",
    "标签统计分析",
    "用户洞察",
    "通话转化漏斗",
    "话术质量",
    "决策建议",
]


def esc(value):
    return html.escape(str(value), quote=True)


def inline(text):
    text = esc(text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", text)

    def link(m):
        url = html.unescape(m[2])
        return (
            '<a href="' + esc(url) + '">' + m[1] + "</a>"
            if url.startswith(("https://", "http://", "#"))
            else m[1] + " (" + esc(url) + ")"
        )

    return re.sub(r"\[([^\]]+)\]\(([^\s)]+)\)", link, text)


def markdown(text):
    lines = text.splitlines()
    out = []
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if not s:
            i += 1
            continue
        if s.startswith("```"):
            block = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                block.append(lines[i])
                i += 1
            out.append("<pre><code>" + esc("\n".join(block)) + "</code></pre>")
            i += 1
            continue
        if (
            i + 1 < len(lines)
            and "|" in s
            and re.fullmatch(r"[\s|:\-]+", lines[i + 1])
            and "-" in lines[i + 1]
        ):
            table = [s]
            i += 2
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                table.append(lines[i].strip())
                i += 1
            out.append('<div class="table"><table>')
            for n, row in enumerate(table):
                cell = "th" if n == 0 else "td"
                out.append(
                    "<tr>"
                    + "".join(
                        "<" + cell + ">" + inline(c.strip()) + "</" + cell + ">"
                        for c in row.strip("|").split("|")
                    )
                    + "</tr>"
                )
            out.append("</table></div>")
            continue
        m = re.match(r"^#{1,6}\s+(.+)", s)
        if m:
            level = min(6, max(3, len(s) - len(s.lstrip("#"))))
            out.append(f"<h{level}>" + inline(m[1]) + f"</h{level}>")
        elif s.startswith(">"):
            out.append("<blockquote>" + inline(s.lstrip("> ")) + "</blockquote>")
        elif re.match(r"^(?:[-*+] |\d+[.)] )", s):
            ordered = bool(re.match(r"^\d", s))
            tag = "ol" if ordered else "ul"
            items = []
            pattern = r"^\d+[.)] " if ordered else r"^[-*+] "
            while i < len(lines) and re.match(pattern, lines[i].strip()):
                items.append(
                    "<li>" + inline(re.sub(pattern, "", lines[i].strip())) + "</li>"
                )
                i += 1
            out.append("<" + tag + ">" + "".join(items) + "</" + tag + ">")
            continue
        else:
            out.append("<p>" + inline(s) + "</p>")
        i += 1
    return "\n".join(out)


def number(value):
    """None与真实零分开显示；不对原值做业务修正。"""
    if value is None:
        return "未提供"
    return f"{value:,}" if isinstance(value, (int, float)) else str(value)


def percent(value):
    return f"{value:.1%}" if value is not None else "不可计算"


def table(headers, rows):
    return (
        '<div class="table"><table><thead><tr>'
        + "".join('<th scope="col">' + esc(h) + "</th>" for h in headers)
        + "</tr></thead><tbody>"
        + "".join(
            "<tr>" + "".join("<td>" + esc(v) + "</td>" for v in row) + "</tr>"
            for row in rows
        )
        + "</tbody></table></div>"
    )


def bars(
    rows, title="通话时长分布", note="来源：SQL聚合统计；沿用SQL原档名。", unit="通"
):
    """离线HTML条形图。标签在色条外自然换行，不截断长枚举值。

    数量标签始终可见；缩放只影响条宽，不改变数据，不推算占比。
    全零时保留真实零，缺失值不画成零长度条。
    """
    rows = [(str(k), v) for k, v in rows if v is not None and str(k).strip()]
    if not rows:
        return ""
    maximum = max([v for _, v in rows] + [1]) * 1.1
    parts = []
    for key, value in rows:
        label = f"{key}：{number(value)} {unit}"
        width = max(0, min(100, value / maximum * 100))
        parts.append(
            '<div class="bar-row" title="'
            + esc(label)
            + '">'
            + '<div class="bar-label">'
            + esc(key)
            + "</div>"
            + '<div class="bar-track" aria-hidden="true"><div class="bar-fill" style="width:'
            + f"{width:.4f}"
            + '%"></div></div><div class="bar-value">'
            + esc(number(value))
            + "<span> "
            + esc(unit)
            + "</span></div></div>"
        )
    return (
        '<figure class="card chart"><figcaption>'
        + esc(title)
        + "</figcaption>"
        + '<p class="note">'
        + esc(note)
        + '</p><div class="bar-list">'
        + "".join(parts)
        + "</div></figure>"
    )


def prose(text, chapter):
    """按作者明确的三级标题分卡，不从文字推断风险或行动优先级。"""
    chunks = re.split(r"(?m)(?=^### )", text)
    out = []
    for index, chunk in enumerate(chunks):
        if not chunk.strip():
            continue
        style = "summary-block" if chapter == 6 else "card prose"
        if index == 0 and not chunk.startswith("### "):
            style = "section-analysis"
        out.append('<div class="' + style + '">' + markdown(chunk) + "</div>")
    return out


def overview(stats, legacy_charts=True):
    funnel = stats["funnel"]
    fields = [
        ("总通话数", number(stats.get("calls_total")), "通", "来源：SQL聚合统计"),
        ("应答通话数", number(stats.get("answered_calls")), "通", "应答不等于业务有效"),
        (
            "应答占总通话",
            percent(funnel["overall_ratios"][1]),
            "",
            f"{number(stats.get('answered_calls'))} / {number(stats.get('calls_total'))}",
        ),
        (
            "业务分析池通话数",
            number(stats.get("longer_calls")),
            "通",
            "duration>10且排除internal/invalid",
        ),
        (
            "总通话时长",
            number(stats.get("duration_total_seconds")),
            "秒",
            "SQL原值：" + number(stats.get("duration_total_raw")),
        ),
        (
            "平均通话时长",
            number(stats.get("duration_average_seconds")),
            "秒",
            "总秒数 / 分析通话数 "
            + number(
                stats.get("aggregate_results", {})
                .get("2_2_1", [{}])[0]
                .get("analyze_call_count")
                if stats.get("aggregate_results", {}).get("2_2_1")
                else None
            ),
        ),
    ]
    cards = (
        '<div class="overview-grid">'
        + "".join(
            '<div class="kpi"><div class="kpi-label">'
            + esc(label)
            + '</div><div class="kpi-value">'
            + esc(value)
            + "<span>"
            + esc(unit)
            + '</span></div><div class="kpi-note">'
            + esc(note)
            + "</div></div>"
            for label, value, unit, note in fields
        )
        + "</div>"
    )
    if not legacy_charts:
        return cards
    cards += '<div class="chart-grid">'
    cards += bars(stats.get("duration_bands", {}).items())
    cards += bars(
        stats.get("time_period", {}).items(),
        "通话时段分布",
        "来源：SQL 3.5；不据此推断时段转化效果。",
    )
    cards += bars(
        stats.get("call_type", {}).items(),
        "呼入与呼出",
        "来源：SQL聚合统计；未提供的方向不补零。",
    )
    return cards + "</div>"


def tag_charts(data):
    groups = {}
    coverage = {r["tag_name"]: r["nonempty_calls"] for r in data.get("coverage", [])}
    for row in data["tags"]:
        groups.setdefault(row["tag_name"], []).append((row["tag_value"], row["count"]))
    charts = []
    for name, rows in groups.items():
        note = (
            "来源：SQL 4.2/4.3；SQL非空覆盖："
            + number(coverage.get(name))
            + " 通。原值计数可能重叠，不相加替代覆盖，不推算占比。"
        )
        charts.append(bars(rows, name, note))
    detail = table(
        ["标签原名", "标签原值", "SQL计数（通）"],
        [(r["tag_name"], r["tag_value"], number(r["count"])) for r in data["tags"]],
    )
    return (
        (
            '<div class="chart-grid">'
            + "".join(charts)
            + "</div>"
            + '<details class="card"><summary>核对全部SQL结果计数</summary>'
            + detail
            + "</details>"
        )
        if groups
        else '<p class="note">本次未提供可展示的分布类标签。</p>'
    )


def funnel_view(stats):
    """三阶段数量与比例均读取prepared，不从章节文字或客户数补漏斗。"""
    data = stats["funnel"]
    steps = []
    total = data["counts"][0]
    for i, (label, count, ratio) in enumerate(
        zip(data["labels"], data["counts"], data["overall_ratios"])
    ):
        steps.append(
            '<div class="funnel-item"><div class="funnel-label">'
            + esc(label)
            + '</div><div class="funnel-value">'
            + esc(number(count))
            + ' <span>通</span></div><div class="funnel-percent">'
            + percent(ratio)
            + "<small>占总通话："
            + esc(number(count))
            + " / "
            + esc(number(total))
            + "</small></div></div>"
        )
    rows = []
    for i in (0, 1):
        a, b = data["counts"][i : i + 2]
        rows.append(
            (
                data["labels"][i] + " → " + data["labels"][i + 1],
                number(a - b) if a is not None and b is not None else "不可计算",
                f"{number(b)} / {number(a)}",
                percent(data["adjacent_conversion"][i]),
                percent(data["adjacent_loss"][i]),
            )
        )
    result = (
        '<div class="card"><h3>通话三阶段漏斗</h3><p class="note">色块宽度仅用于区分阶段，不表示数量比例；精确数量和占总通话比例见各层。阶段差额不等于已证实业务流失。</p>'
        + '<div class="funnel-wrap">'
        + "".join(steps)
        + "</div>"
        + table(
            [
                "相邻阶段",
                "数量差额（通）",
                "转化分子 / 分母",
                "相邻转化",
                "相邻减少比例",
            ],
            rows,
        )
        + "</div>"
    )
    metrics = stats.get("customer_metrics", {})
    # 不借客户数拼接漏斗，也不假设三个意向档已覆盖全部去重客户。
    labels = {
        "lowIntentCustomerCount": "低意向客户",
        "mediumIntentCustomerCount": "中意向客户",
        "highIntentCustomerCount": "高意向客户",
    }
    intent = [(label, metrics.get(key)) for key, label in labels.items()]
    result += bars(
        intent,
        "客户意向（独立客户口径）",
        "来源：SQL 3.1客户指标，单位为人；不计算占总通话比例，不补未知类别，不与SQL评分案例混用。",
        "人",
    )
    provided = [(labels.get(key, key), number(value)) for key, value in metrics.items()]
    if provided:
        result += (
            '<details class="card"><summary>核对SQL客户及员工指标</summary>'
            + table(["SQL指标", "SQL原值"], provided)
            + "</details>"
        )
    return (
        result
        + '<div class="section-analysis"><p>'
        + esc("；".join(stats["limitations"]))
        + "</p></div>"
    )


def render(run):
    load = lambda p: json.loads(p.read_text(encoding="utf-8"))
    stats = load(run / "prepared/统计.json")
    charts = ChartRenderer(run)
    scope = load(run / "prepared/运行范围.json")["scope"]
    period = scope["start"] + "（含）至" + scope["end"] + "（不含）"
    md = "# 企业通话营销分析报告\n\n" + period + "\n\n"
    blocks, missing = [], []
    for n, title in enumerate(TITLES, 1):
        path = run / "chapters" / f"{n:02}.md"
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        if not text.strip():
            missing.append(f"{n:02}")
            text = "本章尚未完成。"
        md += "\n## " + title + "\n\n" + markdown_without_charts(text) + "\n"
        content = (
            [charts.chapter(f"{n:02}", text, prose)]
            if charts.modern
            else prose(text, n)
        )
        extras = ""
        if charts.modern and n == 1:
            # 开篇判断先于KPI；图表仍由正文标记决定位置。
            prefix = re.match(
                r'(<div class="section-analysis">.*?</div>)', content[0], re.S
            )
            offset = prefix.end() if prefix else 0
            content[0] = (
                content[0][:offset] + overview(stats, False) + content[0][offset:]
            )
        elif not charts.modern and n == 1:
            extras = overview(stats)
        elif not charts.modern and n == 2:
            extras = tag_charts(load(run / "prepared/02-标签统计分析.json"))
        elif not charts.modern and n == 4:
            extras = funnel_view(stats)
        # 首段经营判断先于图表；其余正文完整保留，按明确小节呈现。
        lead = (
            content.pop(0)
            if not charts.modern
            and content
            and content[0].startswith('<div class="section-analysis">')
            else ""
        )
        blocks.append(
            f'<section id="section-{n:02}" class="section"><h2><span class="section-no">{n:02}</span>'
            + title
            + "</h2>"
            + lead
            + extras
            + "".join(content)
            + "</section>"
        )
    # Keep all collected aggregate dimensions available for audit, beyond the main charts.
    catalog = load(
        Path(__file__).resolve().parents[1] / "runtime/resources/sql_catalog.json"
    )
    query_titles = {q["key"]: q["title"] for q in catalog}
    aggregate_tables = []
    for key, records in stats.get("aggregate_results", {}).items():
        if key == "4_1_1" or not records:
            continue
        columns = list(dict.fromkeys(k for row in records for k in row))
        aggregate_tables.append(
            '<details class="card"><summary>'
            + esc(key + " " + query_titles.get(key, "业务池统计"))
            + "</summary>"
            + table(columns, [[row.get(k) for k in columns] for row in records])
            + "</details>"
        )
    blocks.append(
        '<section class="section"><h2>SQL聚合结果核对</h2>'
        + "".join(aggregate_tables)
        + "</section>"
    )
    status = "六章已齐备" if not missing else "未完成章节：" + ",".join(missing)
    chart_status = charts.finish() if charts.modern else "legacy"
    if charts.modern:
        status += " · " + (
            "图表已齐备" if chart_status == "complete" else "图表存在缺口，详见对应提示"
        )
    appendix = [
        (
            "总体统计",
            "SQL聚合查询；标签分布为SQL标签统计的分布类标签，保留SQL输出，部分标签按括号归并。",
        ),
        ("统计周期", period + "；北京时间，日期左闭右开。"),
        (
            "漏斗口径",
            "总通话→应答→业务分析池；业务池严格超过10秒。客户意向另列，不作为通话阶段。",
        ),
        (
            "案例范围",
            "SQL限量案例，仅支持样本观察；不同SQL查询不保证同一快照。案例不是总体分布。",
        ),
        (
            "证据回查",
            "原始响应见raw/，整理统计见prepared/；原话引用按专题文件名、通话/片段序号与时间，或call_id回查来源映射。",
        ),
        (
            "完成状态",
            status + "；六章齐备仅表示文件齐备，不证明数据完整或业务判断已核验。",
        ),
    ]
    css = (Path(__file__).resolve().parents[1] / "assets/report.css").read_text(
        encoding="utf-8"
    )
    account = scope.get("company_name") or scope.get("account_id") or "未提供"
    page = (
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="icon" href="data:,"><title>企业通话营销分析报告</title><style>'
        + css
        + '</style></head><body><header class="header"><div class="header-inner"><p class="company">'
        + esc(account)
        + '</p><h1>企业通话营销分析报告</h1><p class="subtitle">SQL聚合 · 标签分布 · 原话复盘 · 经营建议</p>'
        + '<div class="header-meta"><span>统计周期：'
        + esc(period)
        + "</span><span>北京时间</span></div>"
        + '<div class="status">'
        + esc(status)
        + " · 生成时间 "
        + esc(datetime.now().isoformat(timespec="seconds"))
        + '</div><p class="source-line">数据来源：SQL聚合统计 + SQL抽样案例；样本不外推总体。</p></div></header>'
        + '<nav aria-label="报告章节"><div class="nav-inner">'
        + "".join(
            f'<a href="#section-{i:02}">{i:02} {t}</a>' for i, t in enumerate(TITLES, 1)
        )
        + '<a href="#sources">口径与来源</a></div></nav><main>'
        + "".join(blocks)
        + '<section id="sources" class="section"><h2>口径与来源</h2><div class="card">'
        + table(["项目", "说明"], appendix)
        + "</div></section></main>"
        + "<footer>企业通话营销分析报告 · "
        + esc(period)
        + " · "
        + esc(status)
        + "</footer>"
        + charts.scripts()
        + "</body></html>"
    )
    (run / "report.md").write_text(md, encoding="utf-8")
    (run / "report.html").write_text(page, encoding="utf-8")
    state = load(run / "manifest.json")
    state["report_status"] = "complete" if not missing else "partial"
    state["missing_chapters"] = missing
    state["chart_status"] = chart_status
    (run / "manifest.json").write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(run / "report.html", status)
