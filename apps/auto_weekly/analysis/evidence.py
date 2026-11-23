"""统计与原话引用的校验、数值替换及 Markdown 渲染。"""

import json
import re

from apps.auto_weekly.agents.models import ReportAnalysis
from apps.auto_weekly.common.errors import EvidenceValidationError

TOKEN = re.compile(r"\{\{([^{}]+)\}\}")


def metric_evidence(metrics):
    """为可引用统计数值构建稳定路径索引。

    调用：reporting.weekly。
    输入：metrics 为聚合指标字典。
    输出：以 M 加字段路径为键的证据字典。
    """
    from apps.auto_weekly.analysis.model_input import build_metric_catalog

    return build_metric_catalog(metrics)[0]


def _validate_analysis(raw, catalog, selection=None):
    """校验报告结构、引用和数值占位符。

    调用：reporting.weekly。
    输入：raw 为模型返回的待校验结果；catalog 为可引用证据索引。
    输出：通过校验的结构化报告字典。
    """
    analysis = ReportAnalysis.model_validate(raw).model_dump(exclude_none=True)
    for group in ("overview", "findings", "recommendations"):
        for index, item in enumerate(analysis[group]):
            if selection is not None and selection != (group, index):
                continue
            refs = item["evidence_refs"]
            if any(ref not in catalog for ref in refs):
                raise EvidenceValidationError(
                    "报告引用不存在",
                    group=group,
                    index=index,
                    references=[ref for ref in refs if ref not in catalog],
                )
            invalid_tokens = [
                ref
                for ref in TOKEN.findall(item["text"])
                if ref not in refs
                or ref not in catalog
                or catalog[ref]["kind"] != "metric"
            ]
            if invalid_tokens:
                raise EvidenceValidationError(
                    "数值占位符引用无效",
                    group=group,
                    index=index,
                    references=invalid_tokens,
                )
            try:
                validate_quantity_bindings(item["text"])
                # 只允许紧跟已校验百分比占位符的百分号；裸数字及错配单位仍拒绝。
                for ref in re.findall(r"\{\{([^{}]+)\}\}[%％]", item["text"]):
                    if catalog[ref].get("unit") not in ("%", "百分比"):
                        raise ValueError("指标名称与数值引用不匹配")
                prose = re.sub(r"(\{\{[^{}]+\}\})[%％]", r"\1", item["text"])
                check_prose(TOKEN.sub("", prose))
            except ValueError as exc:
                failure = EvidenceValidationError(
                    str(exc), group=group, index=index, references=refs
                )
                if str(exc) == "报告数字必须引用程序指标":
                    failure.details["trigger"] = numeric_span(
                        TOKEN.sub(lambda m: " " * len(m[0]), item["text"])
                    )
                raise failure from exc
            # Raw tag percentages must never be relabelled as confirmed business rates.
            for term, prefixes in {
                "意向率": ("M/sample_metrics/intent/",),
                "预约率": ("M/sample_metrics/appointment/",),
                "质检通过率": ("M/sample_metrics/quality_pass/",),
            }.items():
                if term in item["text"] and not any(
                    ref.startswith(prefixes) and ref.endswith("/percent")
                    for ref in refs
                ):
                    raise ValueError("业务率缺少已确认口径的比例证据")
            if re.search(
                r"接通率|接通占比|应答率|有效通话占比|有效通话比例|有效通话率|业务有效率",
                item["text"],
            ):
                raise EvidenceValidationError(
                    "没有接通率或有效通话比例的已确认统计口径",
                    group=group,
                    index=index,
                    references=refs,
                )
            if re.search(r"成交率|实际到店率", item["text"]):
                raise ValueError("没有成交或到店证据")
            if "{" in TOKEN.sub("", item["text"]) or "}" in TOKEN.sub("", item["text"]):
                raise ValueError("报告占位符格式错误")
    for index, text in enumerate(analysis["limitations"]):
        if selection is None or selection == ("limitations", index):
            check_prose(text)
    return analysis


def collect_analysis_errors(raw, catalog):
    """逐条执行同一校验器；结构不合法仍抛出，返回全部可定位错误。"""
    analysis = ReportAnalysis.model_validate(raw).model_dump(exclude_none=True)
    issues = []
    from apps.auto_weekly.common.errors import error_record

    for group in ("overview", "findings", "recommendations", "limitations"):
        for index, item in enumerate(analysis[group]):
            try:
                _validate_analysis(analysis, catalog, (group, index))
            except ValueError as exc:
                error = error_record(exc, "report_analysis")
                error.setdefault("details", {}).update(group=group, index=index)
                issues.append(error)
    return issues


def validate_analysis(raw, catalog):
    """保留原校验入口及异常契约。"""
    return _validate_analysis(raw, catalog)


def numeric_span(text):
    """返回首个未引用数值的位置及片段；普通中文词语按完整词屏蔽。"""
    cleaned = text
    for word in (
        "统一",
        "进一步",
        "一直",
        "一致",
        "一般",
        "一定",
        "一方面",
        "另一方面",
        "一线",
        "万一",
        "千万不要",
        "一起",
        "唯一",
        "单一",
    ):
        cleaned = cleaned.replace(word, " " * len(word))
    match = re.search(
        r"[\d%％]|[零〇一二三四五六七八九十百千万亿两壹贰叁肆伍陆柒捌玖拾]", cleaned
    )
    if match:
        return {
            "start": match.start(),
            "end": match.end(),
            "fragment": text[max(0, match.start() - 30) : match.end() + 30],
        }
    return None


def check_prose(text):
    # No free-form numeric facts or cross-period claims in this first version.
    """拒绝未引用数字及缺乏依据的跨期比较。

    调用：analysis.evidence。
    输入：text 为待检查的报告陈述文本。
    输出：无；发现不允许的陈述时抛出 ValueError。
    """
    span = numeric_span(text)
    if span:
        raise ValueError("报告数字必须引用程序指标")
    if re.search(r"环比|同比|上期|上周|去年|增长|下降|上升|提升了|降低了|准确率", text):
        raise ValueError("无比较期或总体准确率证据")


def display(entry):
    """将证据条目转换成可读文本。

    调用：analysis.evidence。
    输入：entry 为单条证据记录。
    输出：包含数值与上下文的 JSON 字符串。
    """
    if entry["kind"] == "metric":
        return json.dumps(entry, ensure_ascii=False)
    return json.dumps(entry, ensure_ascii=False)


def render_analysis(analysis, catalog):
    """渲染概况、发现和建议并填入引用数值。

    调用：reporting.weekly。
    输入：analysis 为已校验的结构化报告；catalog 为可引用证据索引。
    输出：含证据引用的 Markdown 字符串。
    """
    lines = []
    for group, title in [
        ("overview", "概况"),
        ("findings", "发现"),
        ("recommendations", "建议（待实施）"),
    ]:
        lines += ["\n## " + title, ""]
        for item in analysis[group]:
            text = TOKEN.sub(
                lambda m: (
                    str(catalog[m[1]]["value"])
                    if m[1] in catalog and "value" in catalog[m[1]]
                    else m[0]
                ),
                item["text"],
            )
            lines.append("- " + text)
            for ref in dict.fromkeys(item["evidence_refs"]):
                lines.append(
                    "  - ["
                    + ref
                    + "] "
                    + (display(catalog[ref]) if ref in catalog else "引用未找到")
                )
    return "\n".join(lines)


def validate_quantity_bindings(text: str) -> None:
    """校验已知数量句式。调用：报告校验；输入：陈述文本；输出：无，已知错配抛出 ValueError。

    只检查名称后紧接占位符的明确句式，其他自然语言仍需业务复核。
    """
    rules = {
        "(?:业务)?有效通话(?:数|量)": ("M/business_scope/included",),
        "接通率|接通占比|应答率|有效通话占比|有效通话比例|有效通话率|业务有效率": (
            "UNAVAILABLE",
        ),
        "平均(?:通话)?时长": ("M/duration/mean_seconds",),
        "通话总数|总通话数|通话数": ("M/all_calls",),
        "意向率": ("M/sample_metrics/intent/",),
        "预约率": ("M/sample_metrics/appointment/",),
        "质检通过率": ("M/sample_metrics/quality_pass/",),
    }
    for term, paths in rules.items():
        pattern = (
            r"(?:" + term + r")(?:为|是|约为|达到|共计|合计|[:：\s])*\{\{([^{}]+)\}\}"
        )
        for ref in re.findall(pattern, text):
            valid = (
                ref in paths
                if not paths[0].endswith("/")
                else ref.startswith(paths) and ref.endswith("/percent")
            )
            if not valid:
                raise ValueError("指标名称与数值引用不匹配")
