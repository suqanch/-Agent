"""校验之后的纯程序 HTML 呈现，不调用模型，不计算新业务指标。"""

import os
from html import escape

from apps.auto_weekly.analysis.evidence import TOKEN
from apps.auto_weekly.common.paths import RESOURCE_ROOT

SECTIONS = {
    "lead_quality": "线索质量",
    "appointment": "预约推进",
    "customer_needs": "需求与异议",
    "speech": "话术洞察",
    "growth": "增长卡点",
    "team": "团队能力与表达边界",
    "exploration": "开放探索（待验证假设）",
    "other": "其他发现",
}


def h(value):
    return escape(str(value), quote=True)


def sampling_label(sampling):
    """将内部抽样元数据转换为读者可用的层与轮次。"""
    if not sampling:
        return "旧样本未记录层及轮次"
    name = (
        "意向原值「" + str(sampling["name"]) + "」"
        if sampling["kind"] == "value"
        else str(sampling["name"])
    )
    return name + " · 抽样轮次 " + str(sampling["round"])


def statement(item, evidence):
    """替换可信占位符并转义所有业务文本，附同目录的证据详情。"""
    text = TOKEN.sub(
        lambda m: (
            str(evidence[m[1]]["value"])
            if m[1] in evidence and "value" in evidence[m[1]]
            else m[0]
        ),
        item["text"],
    )
    rows = []
    for ref in dict.fromkeys(item["evidence_refs"]):
        if ref not in evidence:
            rows.append("<p>引用未找到：" + h(ref) + "</p>")
            continue
        e = evidence[ref]
        if e["kind"] in ("asr", "analysis_text"):
            source_label = (
                "已有分析文本（非客户原话）"
                if e["kind"] == "analysis_text"
                else "快照转写片段"
                if e.get("source") == "asr"
                else "已校验样本"
            )
            rows.append(
                "<blockquote>"
                + h(e["quote"])
                + "<small>"
                + h(source_label)
                + " · "
                + h(ref)
                + " · 通话 "
                + h(e.get("call_id", ""))
                + " · 任务 "
                + h(e.get("task_id", ""))
                + " · 片段 "
                + h(e.get("segment_id", ""))
                + " · 分层/轮次 "
                + h(sampling_label(e.get("sampling")))
                + "</small></blockquote>"
            )
        else:
            fraction = e.get("fraction")
            detail = (
                (
                    "；分子 "
                    + h(fraction["numerator"])
                    + " / 分母 "
                    + h(fraction["denominator"])
                    + "；"
                    + h(fraction["denominator_definition"])
                )
                if fraction
                else ""
            )
            rows.append(
                "<p><strong>"
                + h(e.get("name", ref))
                + "</strong>："
                + h(e["value"])
                + " "
                + h(e.get("unit", ""))
                + "<br>"
                + h(e.get("definition", ""))
                + detail
                + "<br><small>"
                + h(ref)
                + " · "
                + h(e.get("context", ""))
                + " · 范围："
                + h(e.get("scope", "本次范围"))
                + " · "
                + h(e.get("limitations", ""))
                + "</small></p>"
            )
    return (
        '<article class="card"><p>'
        + h(text)
        + "</p><details><summary>查看证据依据</summary>"
        + "".join(rows)
        + "</details></article>"
    )


def distribution(title, entries):
    """呈现同一分布的计数；条长是视觉比例，不新增可引用业务率。"""
    if not entries:
        return ""
    maximum = max(e["value"] for e in entries) or 1
    rows = []
    for e in entries:
        label = e.get("context", {}).get("value", e["name"])
        width = max(0, min(100, e["value"] / maximum * 100))
        rows.append(
            '<tr><th scope="row">'
            + h(label)
            + '</th><td><svg viewBox="0 0 100 8" role="img" aria-label="'
            + h(str(label) + "：" + str(e["value"]) + "通")
            + '"><rect width="100" height="8" rx="4" fill="#eef2ff"/><rect width="'
            + str(width)
            + '" height="8" rx="4" fill="#6366f1"/></svg></td><td>'
            + h(e["value"])
            + " 通<small>"
            + h(e["ref"])
            + "</small></td></tr>"
        )
    return (
        '<article class="card"><h3>'
        + h(title)
        + '</h3><p class="muted">按通话统计；多值标签可重叠，不可相加。</p><div class="table-wrap"><table><thead><tr><th>分组</th><th>规模</th><th>通话数</th></tr></thead><tbody>'
        + "".join(rows)
        + "</tbody></table></div></article>"
    )


def sampling_section(asr):
    """呈现程序汇总及已校验逐通观察；旧记录维度不可用。"""
    rows = asr.get("stratified_summary", [])
    if not rows:
        return ""
    body = '<article class="card"><p>单位：通；候选为本轮开始时剩余候选，合格仅统计已检查候选。维度分母为本层本轮成功且已执行维度分析的样本。固定配额不代表总体比例。窄屏可横向滚动查看完整表格。</p><div class="table-wrap"><table class="sampling-coverage"><thead><tr>'
    body += (
        "".join(
            "<th>" + x + "</th>"
            for x in (
                "层",
                "轮次",
                "候选",
                "已检查",
                "合格",
                "入选",
                "成功",
                "失败",
                "待完成",
                "状态",
            )
        )
        + "</tr></thead><tbody>"
    )
    for row in rows:
        body += (
            "<tr>"
            + "".join(
                "<td>"
                + h(
                    {
                        "complete": "已完成",
                        "pending": "未开始",
                        "selecting": "检查正文中",
                        "reviewing": "分析中",
                        "not_executed": "未执行",
                    }.get(row[k], row[k])
                    if k == "status"
                    else "意向原值「" + row[k] + "」"
                    if k == "name" and row["kind"] == "value"
                    else row.get(k)
                    if row.get(k) is not None
                    else "未执行"
                )
                + "</td>"
                for k in (
                    "name",
                    "round",
                    "candidate_calls",
                    "inspected_calls",
                    "eligible_calls",
                    "selected_calls",
                    "success_calls",
                    "failed_calls",
                    "pending_calls",
                    "status",
                )
            )
            + "</tr>"
        )
    body += "</tbody></table></div>"
    for row in rows:
        body += (
            "<details><summary>"
            + h(row["name"])
            + " · 轮次 "
            + h(row["round"])
            + " · 维度分母 "
            + h(row["dimension_denominator"])
            + " 通</summary>"
        )
        counts = row["dimension_status_counts"]
        body += (
            "<p>未执行维度分析 / 不可用</p>"
            if counts is None
            else "".join(
                "<p>"
                + h(d)
                + "："
                + "；".join(
                    h(status) + " " + h(count) + " 通"
                    for status, count in values.items()
                )
                + "</p>"
                for d, values in counts.items()
            )
        )
        body += "</details>"
    body += "</article>"
    for record in asr.get("reviews", []):
        if record.get("status") != "success":
            continue
        body += (
            '<article class="card"><details><summary>通话 '
            + h(record["call_id"])
            + " · "
            + h(sampling_label(record.get("sampling")))
            + "</summary>"
        )
        dimensions = record["review"].get("dimension_reviews")
        if dimensions is None:
            body += "<p>未执行维度分析 / 不可用</p>"
        for item in dimensions or []:
            body += (
                "<h3>"
                + h(item["dimension"])
                + " · "
                + h(item["status"])
                + "</h3><p>"
                + h(item["description"])
                + "</p>"
            )
            for q in item["evidence"]:
                body += (
                    "<blockquote>"
                    + h(q["quote"])
                    + "<small>"
                    + h(q["evidence_id"])
                    + " · 片段 "
                    + h(q["segment_id"])
                    + " · 时间 "
                    + h(q["begin"])
                    + "</small></blockquote>"
                )
        body += "</details></article>"
    return body


def render_html(result, evidence):
    """只读取已接受的 report；失败模型输出不会进入页面。"""
    evidence = {
        ref: dict(
            entry,
            ref=ref,
            name=entry.get("name", ref),
            unit=entry.get("unit", ""),
            definition=entry.get("definition", ""),
        )
        for ref, entry in evidence.items()
    }
    meta = result["meta"]
    scope = meta.get("scope") or {}
    report = result.get("report")
    sections = []

    def add(key, title, body):
        if body:
            sections.append((key, title, body))

    diagnostics = result.get("diagnostics", {})
    add(
        "diagnostics",
        "运行诊断",
        '<article class="card"><p>状态：'
        + h(meta["status"])
        + " · 阶段："
        + h(meta.get("stage", ""))
        + "</p><ul>"
        + "".join(
            "<li>" + h(reason) + "</li>" for reason in diagnostics.get("reasons", [])
        )
        + '</ul><p><a href="run.log">运行日志</a> · <a href="react.jsonl">ReAct 记录</a></p></article>',
    )
    kpis = []
    for ref in (
        "M/all_calls",
        "M/duration/seconds",
        "M/duration/mean_seconds",
        "M/business_scope/included",
    ):
        if ref in evidence:
            e = evidence[ref]
            kpis.append(
                '<div class="kpi"><span>'
                + h(e["name"])
                + "</span><strong>"
                + h(e["value"])
                + "<em>"
                + h(e["unit"])
                + "</em></strong><small>"
                + h(ref)
                + "</small></div>"
            )
    overview = '<div class="kpis">' + "".join(kpis) + "</div>"
    if report:
        overview += "".join(statement(i, evidence) for i in report["overview"])
    else:
        overview += '<article class="warning">分析未完成。以下仅保留可信基础信息，不展示失败模型回复。</article>'
    add("overview", "经营总览", overview)
    if report or (
        meta.get("workflow") == "retrieval" and result.get("report_sections")
    ):
        for key, title in SECTIONS.items():
            retrieval_mode = meta.get("workflow") == "retrieval"
            chapter = (
                result.get("report_sections", {}).get(key, {}) if retrieval_mode else {}
            )
            if retrieval_mode:
                from .chapter_tasks import CHAPTERS

                if key not in CHAPTERS:
                    continue
                title = CHAPTERS[key]["title"]
            items = [
                i
                for i in (report["findings"] if report else chapter.get("findings", []))
                if (i.get("section") or "other") == key
            ]
            body = "".join(statement(i, evidence) for i in chapter.get("overview", []))
            if retrieval_mode and key == "team":
                for heading, subset in (
                    (
                        "团队提升",
                        [i for i in items if not i["text"].startswith("待验证发现")],
                    ),
                    (
                        "待验证发现",
                        [i for i in items if i["text"].startswith("待验证发现")],
                    ),
                ):
                    body += (
                        "<h3>"
                        + h(heading)
                        + "</h3>"
                        + "".join(statement(i, evidence) for i in subset)
                    )
            else:
                body += "".join(statement(i, evidence) for i in items)
            if retrieval_mode:
                from .chapter_presentation import chart_html

                body += "".join(
                    chart_html(c, evidence)
                    for c in result.get("section_charts", {}).get(key, [])
                )
                if chapter.get("recommendations"):
                    body += "<h3>本章建议</h3>" + "".join(
                        statement(i, evidence) for i in chapter["recommendations"]
                    )
                if key in result.get("failed_sections", []):
                    body += '<article class="warning">本章未完成；其他已完成章节已保留。</article>'
            # 仅为实际存在的章节配图，不为凑目录生成章节或结论。
            prefixes = {
                "lead_quality": ["M/sample_metrics/intent/values/"],
                "customer_needs": ["M/sample_metrics/concern/values/"],
                "growth": ["M/duration_bands/values/"],
            }.get(key, [])
            if items and not retrieval_mode:
                for prefix in prefixes:
                    body += distribution(
                        title + "分布",
                        [
                            e
                            for ref, e in evidence.items()
                            if ref.startswith(prefix) and ref.endswith("/calls")
                        ],
                    )
                if key == "appointment":
                    stages = [
                        evidence.get("M/sample_metrics/funnel/stages/" + str(i))
                        for i in range(3)
                    ]
                    if all(stages):
                        body += distribution(
                            "预约嵌套漏斗（日期 → 日期与时段 → 客户确认交集）", stages
                        )
            add(key, title, body)
        add(
            "actions",
            "行动建议",
            "".join(
                statement(i, evidence)
                for i in (
                    report["recommendations"]
                    if report
                    else result.get("action_summary", {}).get("recommendations", [])
                )
            ),
        )
    if meta.get("workflow") == "retrieval":
        corpus = result.get("corpus", {})
        add(
            "corpus",
            "通话资料覆盖",
            '<article class="card"><p>销售通话：'
            + h(corpus.get("calls", 0))
            + " 通；有可检索文本："
            + h(corpus.get("text_calls", 0))
            + " 通；有转写："
            + h(corpus.get("asr_calls", 0))
            + " 通。</p><p>摘要、小结、AI总结与已有 ASR 合并入库；来源分别标注。原话仅代表已采集片段。</p></article>",
        )
    else:
        add(
            "asr-sampling",
            "分层抽样覆盖与原话观察",
            sampling_section(result.get("asr", {})),
        )
    limits = list(
        dict.fromkeys(
            result.get("limitations", [])
            + result.get("issues", [])
            + (report["limitations"] if report else [])
        )
    )
    definitions = "".join(
        "<tr><td>"
        + h(e["name"])
        + "</td><td>"
        + h(e["unit"])
        + "</td><td>"
        + h(e["definition"])
        + "</td></tr>"
        for e in evidence.values()
        if e["kind"] == "metric"
        and e["ref"]
        in (
            "M/all_calls",
            "M/duration/seconds",
            "M/duration/mean_seconds",
            "M/business_scope/included",
        )
    )
    add(
        "limits",
        "指标口径与阅读边界",
        '<article class="card"><ul>'
        + "".join("<li>" + h(x) + "</li>" for x in limits)
        + '</ul><div class="table-wrap"><table><thead><tr><th>指标</th><th>单位</th><th>定义</th></tr></thead><tbody>'
        + definitions
        + '</tbody></table></div><p>字段覆盖率不等于接通率；分析状态不代表业务有效性。原话仅代表已核对样本。</p><p><a href="analysis.json">结构化结果</a> · <a href="report.md">文字报告</a> · <a href="run.log">运行诊断</a></p></article>',
    )
    nav = "".join(
        '<a href="#' + key + '">' + h(title) + "</a>" for key, title, _ in sections
    )
    body = "".join(
        '<section id="' + key + '"><h2>' + h(title) + "</h2>" + content + "</section>"
        for key, title, content in sections
    )
    css = (RESOURCE_ROOT / "html/report.css").read_text(encoding="utf-8")
    title = meta.get("title", "汽车通话周期分析报告")
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'
        + h(title)
        + "</title><style>"
        + css
        + '</style></head><body><header><div class="wrap"><p>经营洞察 · 通话分析</p><h1>'
        + h(title)
        + "</h1><p>"
        + h(scope.get("start_inclusive", "未知起日"))
        + " 至 "
        + h(scope.get("end_exclusive", "未知止日"))
        + '（结束日不含）</p><div class="coverage">租户：'
        + h(scope.get("tenant_id", "未知"))
        + " · 状态："
        + h(meta["status"])
        + (
            " · 资料：摘要与已有转写按来源展示"
            if meta.get("workflow") == "retrieval"
            else " · ASR："
            + h(result.get("asr", {}).get("coverage", {}).get("status", "未执行"))
        )
        + '</div></div></header><nav><div class="wrap">'
        + nav
        + '</div></nav><main class="wrap">'
        + body
        + "</main><footer>基于本次范围内证据生成 · 建议为待实施行动</footer></body></html>"
    )


def write_html_report(directory, result, evidence):
    """最后原子写入 HTML；异常交由主流程记录失败。"""
    temporary = directory / ".report.html.tmp"
    temporary.write_text(render_html(result, evidence), encoding="utf-8")
    os.replace(temporary, directory / "report.html")
