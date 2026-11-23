"""逐章刷新离线报告，原文不做验收，HTML 保持转义。"""

import json
from html import escape
from pathlib import Path

from markdown_it import MarkdownIt


def write(path, content):
    path = Path(path)
    temporary = path.with_name("." + path.name + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def save_json(path, obj):
    write(path, json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def chart(title, rows):
    maximum = max((r["count"] for r in rows), default=1) or 1
    return (
        "<details><summary>"
        + escape(title)
        + "</summary>"
        + "".join(
            "<div>"
            + escape(str(r["value"]))
            + f" <meter min='0' max='{maximum}' value='{r['count']}'></meter> {r['count']}</div>"
            for r in rows
        )
        + "</details>"
    )


def render(directory, state, stats):
    md = (
        "# 通话周期分析报告\n\n"
        + json.dumps(state["scope"], ensure_ascii=False)
        + "\n\n"
    )
    md += "状态：" + state["status"] + "；通话口径：分析成功记录。\n\n"
    md += f"通话数：{stats.get('calls', {}).get('total', 0)}\n\n"
    renderer = MarkdownIt("commonmark", {"html": False})
    body = renderer.render(md)
    for key, title in [("summary", "经营总览与行动建议")] + [
        (k, v["title"]) for k, v in state["chapters"].items()
    ]:
        text = (
            state.get("summary", "")
            if key == "summary"
            else state["chapters"][key]["text"]
        )
        if text:
            block = "## " + title + "\n\n" + text + "\n\n"
            md += block
            body += renderer.render(block)
            calls = stats.get("calls", {})
            fields = (
                [
                    ("call_type", "呼叫类型"),
                    ("start_date", "开始日期"),
                    ("end_date", "结束日期"),
                    ("time_period", "通话时段"),
                ]
                if key == "summary"
                else [("duration_bands", "通话时长")]
                if key == "growth"
                else []
            )
            for field, label in fields:
                body += chart(label, calls.get(field, []))
            if key != "summary" and stats:
                from .statistics import related_stats

                related = related_stats(stats, key)
                for source in ("details", "tags"):
                    for name, distribution in related[source]["distributions"].items():
                        rows = [
                            dict(
                                value=r.get("text_result", r.get("tag_value")),
                                count=r["count"],
                            )
                            for r in distribution["items"]
                        ]
                        body += chart(name + "（原值前20项，完整结果见附录）", rows)
    if state["errors"]:
        block = "## 运行记录\n\n" + "\n".join("- " + e for e in state["errors"]) + "\n"
        md += block
        body += renderer.render(block)
    write(directory / "report.md", md)
    body += (
        "<details><summary>完整原值统计附录</summary><pre>"
        + escape(json.dumps(stats, ensure_ascii=False, indent=2, default=str))
        + "</pre></details>"
    )
    write(
        directory / "report.html",
        '<!doctype html><html lang="zh"><meta charset="utf-8"><title>通话周期分析报告</title><style>body{max-width:1080px;margin:40px auto;padding:20px;font:16px/1.8 system-ui;color:#243247}pre{white-space:pre-wrap;overflow-wrap:anywhere}h2{border-bottom:2px solid #ddd}meter{width:40%}details{padding:12px;border:1px solid #ddd}blockquote{border-left:3px solid #687;padding-left:15px}</style><main>'
        + body
        + "</main></html>",
    )
    save_json(directory / "state.json", state)
