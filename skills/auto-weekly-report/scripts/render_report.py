"""标准库Markdown子集与离线SVG报告装配。"""

import html
import json
import re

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
            out.append("<h3>" + inline(m[1]) + "</h3>")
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


def bars(rows):
    maximum = max([v for _, v in rows] + [1])
    height = max(50, len(rows) * 36)
    return (
        '<svg role="img" aria-label="通话时长分布" viewBox="0 0 700 '
        + str(height)
        + '">'
        + "".join(
            '<text x="0" y="'
            + str(i * 36 + 22)
            + '">'
            + esc(k)
            + '</text><rect x="150" y="'
            + str(i * 36 + 5)
            + '" width="'
            + str(450 * v / maximum)
            + '" height="22" fill="#4F46E5"/><text x="610" y="'
            + str(i * 36 + 22)
            + '">'
            + str(v)
            + "</text>"
            for i, (k, v) in enumerate(rows)
        )
        + "</svg>"
    )


def render(run):
    load = lambda p: json.loads(p.read_text(encoding="utf-8"))
    stats = load(run / "prepared/统计.json")
    scope = load(run / "prepared/运行范围.json")["scope"]
    md = (
        "# 企业通话营销分析报告\n\n"
        + scope["start"]
        + "（含）至"
        + scope["end"]
        + "（不含）\n\n"
    )
    blocks = []
    missing = []
    for n, title in enumerate(TITLES, 1):
        path = run / "chapters" / f"{n:02}.md"
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        if not text.strip():
            missing.append(f"{n:02}")
            text = "本章尚未完成。"
        md += "\n## " + title + "\n\n" + text + "\n"
        extras = ""
        if n == 1:
            fields = [
                ("总通话数", "calls_total"),
                ("有效沟通数（>10秒）", "effective_calls"),
                ("总时长（秒）", "duration_total_seconds"),
                ("平均时长（秒）", "duration_average_seconds"),
            ]
            extras = (
                '<div class="cards">'
                + "".join(
                    '<div class="card">'
                    + label
                    + "<strong>"
                    + esc(stats.get(key) if stats.get(key) is not None else "未提供")
                    + "</strong></div>"
                    for label, key in fields
                )
                + "</div>"
            )
            extras += (
                "<p>呼叫类型："
                + esc(stats.get("call_type", {}))
                + "；有效沟通占比："
                + (
                    f"{stats['effective_ratio']:.1%}"
                    if stats.get("effective_ratio") is not None
                    else "不可计算"
                )
                + "</p>"
            )
            extras += bars(list(stats["duration_bands"].items()))
        if n == 2:
            data = load(run / "prepared/02-标签统计分析.json")
            extras = (
                '<details><summary>完整规范化标签分布（各分类可能重叠）</summary><div class="table"><table><tr><th>标签</th><th>值</th><th>通话数</th></tr>'
                + "".join(
                    "<tr>"
                    + "".join(
                        "<td>" + esc(r[k]) + "</td>"
                        for k in ("tag_name", "tag_value", "count")
                    )
                    + "</tr>"
                    for r in data["tags"]
                )
                + "</table></div></details>"
            )
        if n == 4:
            funnel = stats["funnel"]
            names = ["总通话数", "有效沟通通话数（>10秒）", "中高意向通话数"]
            for j, name in enumerate(names):
                ratio = funnel["overall_ratios"][j]
                value = funnel["counts"][j]
                extras += (
                    "<p>"
                    + name
                    + "："
                    + str(value)
                    + "；占总通话 "
                    + (f"{ratio:.1%}" if ratio is not None else "不可计算")
                    + '</p><div class="track"><div style="width:'
                    + str(100 * (ratio or 0))
                    + '%"></div></div>'
                )
                if j:
                    extras += (
                        "<p>筛选差额："
                        + str(funnel["counts"][j - 1] - value)
                        + "；相邻转化率："
                        + (
                            f"{funnel['adjacent_conversion'][j - 1]:.1%}"
                            if funnel["adjacent_conversion"][j - 1] is not None
                            else "不可计算"
                        )
                        + "</p>"
                    )
            extras += (
                "<p>以上为通话筛选结构，不是真实客户流失。有效沟通中未知意向："
                + str(funnel["effective_unknown_intent"])
                + "</p>"
            )
        blocks.append(
            f'<section id="section-{n:02}"><h2>{n:02} '
            + title
            + "</h2>"
            + extras
            + markdown(text)
            + "</section>"
        )
    status = "完整" if not missing else "未完成章节：" + ",".join(missing)
    appendix = "统计周期左闭右开；总通话为分析成功记录；有效沟通严格超过10秒。正式意向仅来自detail评分，未知不归低意向。ASR仅来自稳定抽样，样本不能外推总体。姓名标签不参与统计，未声称ASR已脱敏。原始数据与来源映射保留在运行目录，正文引用不生成未经定位的跳转。"
    css = "body{margin:0;background:#F8FAFC;color:#1E293B;font:16px/1.7 system-ui}header{background:linear-gradient(100deg,#1E1B4B,#4F46E5,#818CF8);color:white;padding:40px 24px}main,nav{max-width:1320px;margin:auto;padding:20px}nav{position:sticky;top:0;background:white;display:flex;gap:18px;overflow:auto}a{color:#4F46E5}section{background:white;padding:22px;border:1px solid #E2E8F0;border-radius:12px;margin:28px 0;scroll-margin-top:90px}h2{font-size:22px}h3{font-size:17px}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}.card{background:#EEF2FF;padding:16px}.card strong{display:block;font-size:28px}.table{overflow:auto}table{border-collapse:collapse;width:100%}th,td{padding:10px;border:1px solid #E2E8F0;text-align:left;overflow-wrap:anywhere}th{background:#F1F5F9}blockquote{border-left:4px solid #818CF8;padding:12px;background:#EEF2FF}pre{white-space:pre-wrap;overflow-wrap:anywhere}svg{width:100%;max-height:400px}.track{background:#E2E8F0;height:22px}.track div{height:22px;background:#4F46E5}@media(max-width:768px){main{padding:12px}section{padding:16px}.cards{grid-template-columns:1fr 1fr}}@media print{nav{position:static}section{break-inside:auto}details>*{display:block}}"
    page = (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>企业通话营销分析报告</title><style>'
        + css
        + "</style></head><body><header><h1>企业通话营销分析报告</h1><p>"
        + esc(scope["start"] + "（含）至" + scope["end"] + "（不含）")
        + "</p><p>"
        + status
        + " · 生成时间 "
        + esc(__import__("datetime").datetime.now().isoformat(timespec="seconds"))
        + "</p></header><nav>"
        + "".join(
            f'<a href="#section-{i:02}">{i:02} {t}</a>' for i, t in enumerate(TITLES, 1)
        )
        + '<a href="#sources">口径与来源</a></nav><main>'
        + "".join(blocks)
        + '<section id="sources"><h2>口径与来源</h2><p>'
        + appendix
        + "</p></section></main></body></html>"
    )
    (run / "report.md").write_text(md, encoding="utf-8")
    (run / "report.html").write_text(page, encoding="utf-8")
    state = load(run / "manifest.json")
    state["report_status"] = "complete" if not missing else "partial"
    state["missing_chapters"] = missing
    (run / "manifest.json").write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(run / "report.html", status)
