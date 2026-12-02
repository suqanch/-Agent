"""V3 章节 Markdown 与 HTML 构建器之间的安全契约。"""

from __future__ import annotations

import html
import json
import re

CHART_BLOCK = re.compile(
    r"^```chart-data\s*\n(?P<payload>.*?)\n```\s*$",
    re.MULTILINE | re.DOTALL,
)
FORBIDDEN_HTML = re.compile(
    r"<\s*/?\s*(?:script|style|iframe|object|embed|link|meta)\b"
    r"|\bon[a-z]+\s*=|javascript\s*:",
    re.IGNORECASE,
)


class MarkdownContractError(ValueError):
    """Markdown 不符合 V3 结构或安全约束。"""


def reject_unsafe_html(markdown: str) -> None:
    """拒绝模型直接插入可执行页面代码。

    图表节点、CSS 和 JavaScript 只由受控构建器生成。
    """
    match = FORBIDDEN_HTML.search(markdown)
    if match:
        raise MarkdownContractError(f"Markdown 不得包含可执行 HTML：{match.group(0)!r}")


def parse_chart_blocks(markdown: str) -> list[dict]:
    """按出现顺序解析 chart-data JSON。"""
    reject_unsafe_html(markdown)
    specs = []
    for match in CHART_BLOCK.finditer(markdown):
        try:
            value = json.loads(match.group("payload"))
        except json.JSONDecodeError as exc:
            raise MarkdownContractError(
                f"chart-data JSON 无效（第 {exc.lineno} 行）：{exc.msg}"
            ) from exc
        if not isinstance(value, dict):
            raise MarkdownContractError("chart-data 顶层必须是 JSON 对象")
        specs.append(value)
    return specs


def _json_for_html(value: dict) -> str:
    return (
        json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _fallback_table(spec: dict) -> str:
    category = spec["category"]
    series = spec["series"]
    headers = [
        spec.get("category_label") or category,
        *[item["label"] for item in series],
    ]
    rows = []
    for row in spec["rows"]:
        cells = [row.get(category), *[row.get(item["field"]) for item in series]]
        rendered = "".join(
            f"<td>{html.escape('' if value is None else str(value))}</td>"
            for value in cells
        )
        rows.append(f"<tr>{rendered}</tr>")
    head = "".join(f"<th>{html.escape(str(value))}</th>" for value in headers)
    return (
        '<div class="v3-data-table" data-chart-table>'
        "<table><thead><tr>"
        + head
        + "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
    )


def chart_markup(spec: dict) -> str:
    """生成受控图表占位、静态数据表和结构化配置。"""
    chart_id = html.escape(spec["id"], quote=True)
    purpose = html.escape(spec["purpose"])
    dataset = html.escape(spec["dataset_id"])
    table = _fallback_table(spec)
    return f"""
<section class="v3-chart-card" data-v3-chart="{chart_id}">
  <div class="v3-chart-heading">
    <div><span class="v3-chart-kicker">{dataset}</span><h4>{purpose}</h4></div>
    <div class="v3-chart-toolbar" role="group" aria-label="图表视图切换">
      <button type="button" class="is-active" data-view="chart">图表</button>
      <button type="button" data-view="table">数据表</button>
    </div>
  </div>
  <div class="v3-chart-stage" data-chart-stage>
    <canvas aria-label="{purpose}" role="img"></canvas>
    <div class="v3-custom-chart" data-custom-chart></div>
  </div>
  {table}
  <script type="application/json" class="v3-chart-spec">{_json_for_html(spec)}</script>
</section>
""".strip()


def replace_chart_blocks(markdown: str, resolved_specs: list[dict]) -> str:
    """用受控 HTML 替换 chart-data；数量不一致时拒绝继续。"""
    expected = len(CHART_BLOCK.findall(markdown))
    if expected != len(resolved_specs):
        raise MarkdownContractError(
            f"chart-data 块数 {expected} 与已校验图表数 {len(resolved_specs)} 不一致"
        )
    iterator = iter(resolved_specs)
    return CHART_BLOCK.sub(lambda _: chart_markup(next(iterator)), markdown)
