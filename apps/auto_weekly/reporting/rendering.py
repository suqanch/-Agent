"""将运行结果渲染成现有 Markdown 报告。"""

import json

from apps.auto_weekly.analysis.evidence import render_analysis


def header(report):
    """生成报告标题与数据来源说明。

    调用：reporting.weekly。
    输入：report 为报告元信息。
    输出：Markdown 报告头字符串。
    """
    return (
        "# "
        + report["title"]
        + "\n\n状态："
        + report["status"]
        + "\n\n快照："
        + str(report["snapshot_id"] or "公司数据库直读")
        + "\n\n实际范围："
        + json.dumps(report.get("scope"), ensure_ascii=False)
        + "\n\n原采集时间："
        + str(report.get("collected_at", "未知"))
        + "\n\n数据库查询次数："
        + str(report.get("database_query_count", 0))
        + "\n"
    )


def write_report(directory, result, evidence):
    """保存可读报告。调用：报告主流程；输入：目录、分析结果和证据；输出：无，写入 report.md。"""
    meta = result["meta"]
    text = header(dict(meta, title=meta.get("title", "周期分析报告")))
    diagnostics = result.get("diagnostics", {})
    text += (
        "\n## 运行诊断\n\n"
        + "\n".join(diagnostics.get("reasons", []))
        + "\n\n日志：[run.log](run.log)\n"
    )
    for error in result.get("errors", []):
        text += (
            "\n- " + error["stage"] + " / " + error["code"] + "：" + error["message"]
        )
        details = error.get("details", {})
        if "group" in details:
            text += "；" + details["group"] + " 第" + str(details["index"] + 1) + "条"
        if details:
            text += "；" + json.dumps(details, ensure_ascii=False)
    if meta.get("workflow") == "retrieval":
        from .chapter_presentation import chapter_markdown

        text += chapter_markdown(result, evidence)
    elif result["report"]:
        text += render_analysis(result["report"], evidence)
    else:
        text += "\n报告分析未完成；已取得的结果保留。\n"
    if meta.get("workflow") == "retrieval":
        corpus = result.get("corpus", {})
        text += f"\n## 通话资料覆盖\n\n销售通话 {corpus.get('calls', 0)} 通；有可检索文本 {corpus.get('text_calls', 0)} 通；有转写 {corpus.get('asr_calls', 0)} 通。\n"
    else:
        text += (
            "\n## ASR 覆盖\n\n"
            + json.dumps(result["asr"]["coverage"], ensure_ascii=False)
            + "\n"
        )
    if result["asr"].get("stratified_summary"):
        text += (
            "\n分层抽样汇总（单位：通；仅限本层本轮样本）：\n\n"
            + json.dumps(result["asr"]["stratified_summary"], ensure_ascii=False)
            + "\n"
        )
    for record in result["asr"]["reviews"]:
        text += "\n### 通话 " + record["call_id"] + "\n\n"
        if record.get("sampling"):
            text += json.dumps(record["sampling"], ensure_ascii=False) + "\n\n"
        if record["status"] != "success":
            text += record["issue"] + "\n"
            continue
        if not record["review"].get("dimension_reviews"):
            text += "未执行维度分析 / 不可用\n"
        else:
            text += (
                json.dumps(record["review"]["dimension_reviews"], ensure_ascii=False)
                + "\n"
            )
        for item in record["review"]["labels"] + record["review"]["discoveries"]:
            text += (
                "- "
                + (
                    json.dumps(item["original_tag"], ensure_ascii=False)
                    + "："
                    + item["verdict"]
                    + "。"
                    + item["explanation"]
                    if "original_tag" in item
                    else "新发现：" + item["description"]
                )
                + "\n"
            )
            for quote in item["evidence"]:
                text += "  - " + json.dumps(quote, ensure_ascii=False) + "\n"
    text += "\n## 限制与待确认\n\n" + "\n".join(
        "- " + x
        for x in result["limitations"]
        + result["issues"]
        + (result["report"]["limitations"] if result["report"] else [])
    )
    text += "\n\n统计与核对结果见 [analysis.json](analysis.json)。\n"
    (directory / "report.md").write_text(text, encoding="utf-8")
