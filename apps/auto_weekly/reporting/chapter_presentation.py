"""章节共用的数据表与文字呈现；不调用模型、不新增业务指标。"""

from apps.auto_weekly.analysis.evidence import TOKEN


def resolve(text, evidence):
    """MD/HTML 都从同一目录填充数字；未知占位符保持可见便于排查。"""
    return TOKEN.sub(
        lambda m: (
            str(evidence[m[1]]["value"])
            if m[1] in evidence and "value" in evidence[m[1]]
            else m[0]
        ),
        text,
    )


def chart_html(chart, evidence):
    """离线 SVG 横条配同源数据表；条长仅用于视觉归一化，不当作新比例。"""
    from html import escape

    rows = [
        (r["label"], evidence[r["ref"]]["value"], r["ref"])
        for r in chart["rows"]
        if r["ref"] in evidence
    ]
    maximum = max((value for _, value, _ in rows), default=0) or 1
    body = []
    for label, value, ref in rows:
        width = max(0, min(100, value / maximum * 100))
        body.append(
            '<tr><th scope="row">'
            + escape(str(label))
            + '</th><td><svg viewBox="0 0 100 8" role="img" aria-label="'
            + escape(f"{label}：{value}{chart['unit']}", quote=True)
            + '"><rect width="'
            + str(width)
            + '" height="8" fill="#6366f1"/></svg></td><td>'
            + escape(str(value))
            + " "
            + escape(chart["unit"])
            + "<small>"
            + escape(ref)
            + "</small></td></tr>"
        )
    return (
        '<article class="card"><h3>'
        + escape(chart["title"])
        + '</h3><div class="table-wrap"><table><thead><tr><th>分组</th><th>规模</th><th>数值</th></tr></thead><tbody>'
        + "".join(body)
        + "</tbody></table></div></article>"
    )


def chapter_markdown(result, evidence):
    """保留各章概述、发现与建议，数字和正文来源与 HTML 完全一致。"""
    from .chapter_tasks import CHAPTERS

    lines = []

    def prose(items):
        for item in items:
            lines.extend(["- " + resolve(item["text"], evidence), ""])
            for ref in item["evidence_refs"]:
                entry = evidence.get(ref, {})
                if entry.get("kind") in ("asr", "analysis_text"):
                    label = (
                        "ASR片段"
                        if entry["kind"] == "asr"
                        else "已有分析文本（非原话）"
                    )
                    lines.extend(
                        [
                            f"> {label} · 通话 {entry.get('call_id', '')} · {ref}",
                            "> " + entry["quote"].replace("\n", "\n> "),
                            "",
                        ]
                    )
                elif "value" in entry:
                    lines.extend(
                        [
                            f"  - {entry.get('name', ref)}：{entry['value']} {entry.get('unit', '')}；{ref}",
                            "",
                        ]
                    )

    if result.get("report"):
        lines.extend(["## 经营总览", ""])
        prose(result["report"]["overview"])
    for key, spec in CHAPTERS.items():
        lines.extend(["## " + spec["title"], ""])
        chapter = result.get("report_sections", {}).get(key)
        if not chapter:
            lines.extend(["本章未完成，已保留诊断与其他章节。", ""])
            continue
        prose(chapter["overview"])
        if key == "team":
            for heading, subset in (
                (
                    "团队提升",
                    [
                        i
                        for i in chapter["findings"]
                        if not i["text"].startswith("待验证发现")
                    ],
                ),
                (
                    "待验证发现",
                    [
                        i
                        for i in chapter["findings"]
                        if i["text"].startswith("待验证发现")
                    ],
                ),
            ):
                lines.extend(["### " + heading, ""])
                prose(subset)
        else:
            prose(chapter["findings"])
        for chart in result.get("section_charts", {}).get(key, []):
            lines.extend(
                [
                    "### " + chart["title"],
                    "",
                    "| 分组 | 数值 | 引用 |",
                    "| --- | --- | --- |",
                ]
            )
            for row in chart["rows"]:
                entry = evidence[row["ref"]]
                label = str(row["label"]).replace("|", "\\|").replace("\n", " ")
                lines.append(
                    f"| {label} | {entry['value']} {chart['unit']} | {row['ref']} |"
                )
            lines.append("")
        if chapter["recommendations"]:
            lines.extend(["### 本章建议", ""])
            prose(chapter["recommendations"])
    if result.get("report"):
        lines.extend(["## 行动建议", ""])
        prose(result["report"]["recommendations"])
    return "\n".join(lines)
