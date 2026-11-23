"""标准库Markdown子集与离线HTML/CSS报告装配。"""

import html
import json
import re
from datetime import datetime
from pathlib import Path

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
    rows, title="通话时长分布", note="来源：overview；沿用接口原档名。", unit="通"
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


def _without_title(text):
    """只移除章节自带的首个一级标题，不吞掉后续小节。"""
    return re.sub(r"\A\s*#\s+[^\n]+\n?", "", text, count=1)


def _sections(text):
    """把二、三级标题拆成可排序的内容块。"""
    text = _without_title(text)
    matches = list(re.finditer(r"(?m)^(##|###)\s+(.+?)\s*$", text))
    result = []
    if not matches:
        return [(0, "", text.strip())] if text.strip() else []
    preamble = text[: matches[0].start()].strip()
    if preamble:
        result.append((0, "", preamble))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        result.append(
            (len(match.group(1)), match.group(2).strip(), text[match.end() : end].strip())
        )
    return result


def _strip_tables(text):
    """移除与可见图表重复的 Markdown 数据表，保留表外解释。"""
    lines = text.splitlines()
    kept, index = [], 0
    while index < len(lines):
        current = lines[index].strip()
        if (
            index + 1 < len(lines)
            and "|" in current
            and re.fullmatch(r"[\s|:\-]+", lines[index + 1])
            and "-" in lines[index + 1]
        ):
            index += 2
            while index < len(lines) and "|" in lines[index] and lines[index].strip():
                index += 1
            continue
        kept.append(lines[index])
        index += 1
    return "\n".join(kept).strip()


def _content_card(title, body, class_name="card prose"):
    heading = "### " + title + "\n\n" if title else ""
    return '<div class="' + class_name + '">' + markdown(heading + body) + "</div>"


def prose(text, chapter):
    """生成章首结论、显式特色卡和其余正文。

    风险／机会／策略／治理、话术类型与 P0／P1／P2 必须由标题显式
    标记；渲染器不从正文推断。
    """
    sections = _sections(text)
    lead_index = next(
        (
            index
            for index, (_, title, _) in enumerate(sections)
            if re.search(r"核心经营判断|核心统计观察|核心判断|执行主线", title)
        ),
        0 if sections else None,
    )
    lead, featured, rest = "", [], []
    for index, (_, title, body) in enumerate(sections):
        if chapter == 1 and "基础指标" in title:
            # 同一组数已由程序 KPI 卡展示，不重复数据表。
            continue
        if chapter == 2:
            body = _strip_tables(body)
        if chapter == 4:
            body = _strip_tables(body)
        if index == lead_index:
            lead = _content_card(title, body, "section-analysis")
            continue

        decision = re.match(r"^(风险|机会|策略|治理)[：｜|]\s*(.+)$", title)
        if chapter == 1 and decision:
            key = {"风险": "risk", "机会": "opportunity", "策略": "strategy", "治理": "governance"}[
                decision.group(1)
            ]
            featured.append(
                '<article class="decision-card decision-'
                + key
                + '"><p class="card-kicker">'
                + esc(decision.group(1))
                + "</p><h3>"
                + inline(decision.group(2))
                + "</h3>"
                + markdown(body)
                + "</article>"
            )
            continue

        evidence = re.match(r"^(可复制优秀话术|需纠正话术)[：｜|]\s*(.+)$", title)
        if chapter == 5 and evidence:
            kind = "positive" if evidence.group(1) == "可复制优秀话术" else "corrective"
            featured.append(
                '<article class="evidence-card evidence-'
                + kind
                + '"><p class="card-kicker">'
                + esc(evidence.group(1))
                + "</p><h3>"
                + inline(evidence.group(2))
                + "</h3>"
                + markdown(body)
                + "</article>"
            )
            continue

        action = re.match(r"^(P[012])[：｜|]\s*(.+)$", title, re.IGNORECASE)
        if chapter == 6 and action:
            priority = action.group(1).upper()
            featured.append(
                '<article class="action-card action-'
                + priority.lower()
                + '"><span class="priority-badge">'
                + priority
                + "</span><h3>"
                + inline(action.group(2))
                + "</h3>"
                + markdown(body)
                + "</article>"
            )
            continue

        if not body:
            continue
        rest.append(_content_card(title, body))
    featured_html = (
        '<div class="decision-grid">' + "".join(featured) + "</div>"
        if chapter == 1 and featured
        else '<div class="evidence-grid">' + "".join(featured) + "</div>"
        if chapter == 5 and featured
        else '<div class="action-list">' + "".join(featured) + "</div>"
        if featured
        else ""
    )
    return lead, featured_html, rest


def overview(stats):
    funnel = stats["funnel"]
    fields = [
        ("总通话数", number(stats.get("calls_total")), "通", "来源：overview"),
        ("应答通话数", number(stats.get("answered_calls")), "通", "应答不等于业务有效"),
        (
            "应答占总通话",
            percent(funnel["overall_ratios"][1]),
            "",
            f"{number(stats.get('answered_calls'))} / {number(stats.get('calls_total'))}",
        ),
        (
            "其余三个时长档合计",
            number(stats.get("longer_calls")),
            "通",
            "排除“30秒以下”接口档；端点待确认",
        ),
        (
            "总通话时长",
            number(stats.get("duration_total_seconds")),
            "秒",
            "接口原值：" + number(stats.get("duration_total_raw")),
        ),
        (
            "平均通话时长",
            number(stats.get("duration_average_seconds")),
            "秒",
            "引用接口值；分母未明示",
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
    return cards


def tag_charts(data):
    groups = {}
    coverage = {r["tag_name"]: r["nonempty_calls"] for r in data.get("coverage", [])}
    for row in data["tags"]:
        groups.setdefault(row["tag_name"], []).append((row["tag_value"], row["count"]))
    charts = []
    for name, rows in groups.items():
        note = (
            "来源：labelValueStats，isSample=0；接口非空覆盖："
            + number(coverage.get(name))
            + " 通。等级/区间为接口原值计数合计，可能重叠，不是去重通话数；不推算占比。"
        )
        charts.append(bars(rows, name, note, unit="次"))
    detail = table(
        ["标签原名", "等级／区间／枚举", "原值计数合计（次，可重叠）"],
        [(r["tag_name"], r["tag_value"], number(r["count"])) for r in data["tags"]],
    )
    return (
        (
            '<div class="chart-grid">'
            + "".join(charts)
            + "</div>"
            + '<details class="card"><summary>核对等级与区间计数</summary>'
            + detail
            + "</details>"
            + (
                '<p class="note">部分数值没有来源区间，未逐值展开：'
                + esc("、".join(r["tag_name"] for r in data.get("ungrouped", [])))
                + "。详见本章统计边界。</p>"
                if data.get("ungrouped")
                else ""
            )
        )
        if groups
        else '<p class="note">本次未提供可展示的非样本分布类标签。</p>'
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
    result = (
        '<div class="card"><h3>通话三阶段漏斗</h3><p class="note">色块宽度仅用于区分阶段，不表示数量比例；精确数量和占总通话比例见各层。阶段差额不等于已证实业务流失。</p>'
        + '<div class="funnel-wrap">'
        + "".join(steps)
        + "</div>"
        + "</div>"
    )
    return (
        result
        + '<div class="section-analysis"><p>'
        + esc("；".join(stats["limitations"]))
        + "</p></div>"
    )


def render(run):
    from runtime.charts.render import report_fragments

    load = lambda p: json.loads(p.read_text(encoding="utf-8"))
    stats = load(run / "prepared/统计.json")
    scope = load(run / "prepared/运行范围.json")["scope"]
    period = scope["start"] + "（含）至" + scope["end"] + "（不含）"
    md = "# 企业通话营销分析报告\n\n" + period + "\n\n"
    sql_charts, chart_scripts = report_fragments(run)
    blocks, missing = [], []
    for n, title in enumerate(TITLES, 1):
        path = run / "chapters" / f"{n:02}.md"
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        if not text.strip():
            missing.append(f"{n:02}")
            text = "本章尚未完成。"
        md += "\n## " + title + "\n\n" + text + "\n"
        lead, featured, content = prose(text, n)
        extras = ""
        if n == 1:
            extras = overview(stats)
        elif n == 4:
            extras = funnel_view(stats)
        blocks.append(
            f'<section id="section-{n:02}" class="section"><h2><span class="section-no">{n:02}</span>'
            + title
            + "</h2>"
            + lead
            + extras
            + sql_charts.get(f"{n:02}", "")
            + featured
            + "".join(content)
            + "</section>"
        )
    status = "六章已齐备" if not missing else "未完成章节：" + ",".join(missing)
    appendix = [
        (
            "总体统计",
            "overview接口；标签分布为labelValueStats的非样本分布类标签，保留原名原值。",
        ),
        ("统计周期", period + "；北京时间，日期左闭右开。"),
        (
            "漏斗口径",
            "总通话→应答→除30秒以下外三档合计；恰好30秒归档待接口确认。客户意向另列，不作为通话阶段。",
        ),
        (
            "案例范围",
            "SQL限量案例，仅支持样本观察；SQL与接口不保证同一快照。isSample=1不是总体分布。",
        ),
        (
            "图表范围",
            "主报告只嵌入章节白名单中的关键图；完整图表与分子分母保留在chart_data独立核对页。图表数据不进入Agent写作上下文。",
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
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>企业通话营销分析报告</title><style>'
        + css
        + '</style></head><body><header class="header"><div class="header-inner"><p class="company">'
        + esc(account)
        + '</p><h1>企业通话营销分析报告</h1><p class="subtitle">接口统计 · 标签分布 · 原话复盘 · 经营建议</p>'
        + '<div class="header-meta"><span>统计周期：'
        + esc(period)
        + "</span><span>北京时间</span></div>"
        + '<div class="status">'
        + esc(status)
        + " · 生成时间 "
        + esc(datetime.now().isoformat(timespec="seconds"))
        + '</div><p class="source-line">数据来源：公司统计接口 + SQL聚合统计 + SQL抽样案例；样本不外推总体。</p></div></header>'
        + '<nav aria-label="报告章节"><div class="nav-inner">'
        + "".join(
            f'<a href="#section-{i:02}">{i:02} {t}</a>' for i, t in enumerate(TITLES, 1)
        )
        + '<a href="#sources">口径与来源</a></div></nav><main>'
        + "".join(blocks)
        + '<section id="sources" class="section"><h2>口径与来源</h2><div class="card">'
        + table(["项目", "说明"], appendix)
        + "</div></section></main>"
        + chart_scripts
        + "<footer>企业通话营销分析报告 · "
        + esc(period)
        + " · "
        + esc(status)
        + "</footer></body></html>"
    )
    (run / "report.md").write_text(md, encoding="utf-8")
    (run / "report.html").write_text(page, encoding="utf-8")
    state = load(run / "manifest.json")
    state["report_status"] = "complete" if not missing else "partial"
    state["missing_chapters"] = missing
    state["chart_embedded_output"] = "report.html" if sql_charts else None
    state["chart_embedded_chapters"] = sorted(sql_charts)
    (run / "manifest.json").write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(run / "report.html", status)
