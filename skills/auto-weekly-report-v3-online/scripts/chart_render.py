"""章节图表装配：校验模板字段绑定、保留缺口、输出独立可核对的数据表。"""

import copy
import html
import json
import re
from pathlib import Path

from scripts.chart_data import divide, numeric, revision

MARKER = re.compile(r"^\s*<!-- chart:([A-Za-z0-9_-]+) -->\s*$")


def escape(value):
    return html.escape(str(value), quote=True)


def display(value, fmt="integer"):
    if value is None:
        return "未提供"
    if fmt == "percent_1":
        return f"{value:.1%}"
    return f"{value:,}" if type(value) in (int, float) else str(value)


def split_markers(text):
    """只识别代码块外独占一行的白名单标记；普通HTML仍由Markdown转义。"""
    parts, buffer, fenced = [], [], False
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        match = MARKER.fullmatch(line.strip()) if not fenced else None
        if match:
            parts.append(("".join(buffer), None))
            parts.append(("", match[1]))
            buffer = []
        else:
            buffer.append(line)
    parts.append(("".join(buffer), None))
    return parts


def markdown_without_charts(text):
    return "".join(chunk for chunk, marker in split_markers(text) if marker is None)


class ChartRenderer:
    def __init__(self, run):
        self.run = run
        self.diagnostics = []
        self.payloads = []
        self.used_ids = set()
        self.data = {}
        self.modern = (run / "prepared/chart_data.json").exists() or any(
            (run / "charts").glob("*.json")
        )
        if self.modern:
            try:
                self.data = json.loads(
                    (run / "prepared/chart_data.json").read_text(encoding="utf-8")
                )
                if (
                    not isinstance(self.data, dict)
                    or self.data.get("schema_version") != 1
                    or not isinstance(self.data.get("datasets"), dict)
                ):
                    raise ValueError("图表数据格式不受支持")
            except (OSError, ValueError, TypeError) as exc:
                self.problem("all", "data", str(exc))

    def problem(self, chapter, chart_id, message, severity="error"):
        self.diagnostics.append(
            dict(chapter=chapter, chart_id=chart_id, severity=severity, message=message)
        )
        return (
            '<div class="chart-gap" role="status">图表缺口：'
            + escape(message)
            + "</div>"
        )

    def chapter(self, number, text, prose):
        """有配置才插图；缺失配置不会静默恢复旧版固定图表。"""
        config_gaps = []
        try:
            config = json.loads(
                (self.run / "charts" / (number + ".json")).read_text(encoding="utf-8")
            )
            catalog = json.loads(
                (self.run / "prepared/chart_catalog" / (number + ".json")).read_text(
                    encoding="utf-8"
                )
            )
            if not isinstance(config, dict) or not isinstance(catalog, dict):
                raise ValueError("章节图表配置和目录必须是对象")
            if config.get("schema_version") != 1 or config.get("chapter") != number:
                raise ValueError("章节图表配置的版本或章节编号不匹配")
            if config.get("data_revision") != revision(self.data):
                raise ValueError("图表配置对应旧数据，请根据本次目录重建配置并核对正文")
            if not isinstance(config.get("charts"), list):
                raise ValueError("charts必须是数组")
            templates = {
                s["id"]: s
                for s in catalog["default_charts"] + catalog["candidate_charts"]
            }
            # 默认图、候选图使用同一套字段绑定；模型不覆盖数据和比例公式。
            specs = {}
            for spec in config["charts"]:
                if not isinstance(spec, dict) or not isinstance(spec.get("id"), str):
                    raise ValueError("每张图须为包含id的对象")
                chart_id = spec["id"]
                if chart_id in specs or chart_id in self.used_ids:
                    raise ValueError("重复图表ID：" + chart_id)
                specs[chart_id] = spec
            default_ids = {s["id"] for s in catalog["default_charts"]}
            omitted = default_ids - specs.keys()
            if omitted:
                config_gaps.append(
                    self.problem(
                        number, "config", "默认图未配置：" + ", ".join(sorted(omitted))
                    )
                )
        except (OSError, ValueError, TypeError, KeyError) as exc:
            return "".join(
                prose(markdown_without_charts(text), int(number))
            ) + self.problem(number, "config", str(exc))
        output, placed = config_gaps, set()
        for chunk, marker in split_markers(text):
            if marker is None:
                if chunk.strip():
                    output.extend(prose(chunk, int(number)))
                continue
            if marker in placed:
                output.append(self.problem(number, marker, "重复插入标记：" + marker))
                continue
            placed.add(marker)
            if marker not in specs:
                output.append(
                    self.problem(number, marker, "插入标记没有对应配置：" + marker)
                )
                continue
            output.append(self.card(number, specs[marker], templates.get(marker)))
        for chart_id in specs.keys() - placed:
            output.append(
                self.problem(number, chart_id, "配置没有正文插入位置：" + chart_id)
            )
        # 连续标记可以组成双列；被正文分开的图各占整行，避免半幅留白。
        grouped, figures = [], []
        for item in output + [""]:
            if item.startswith('<figure class="card report-chart"'):
                figures.append(item)
                continue
            if figures:
                grouped.append(
                    '<div class="chart-grid">' + "".join(figures) + "</div>"
                    if len(figures) > 1
                    else figures[0]
                )
                figures = []
            grouped.append(item)
        return "".join(grouped)

    def card(self, chapter, spec, template):
        chart_id = spec["id"]
        try:
            if template is None:
                raise ValueError("图表ID不在本章目录中：" + chart_id)
            for key in ("type", "dataset_id", "filter", "category", "views"):
                if spec.get(key) != template.get(key):
                    raise ValueError("图表字段绑定不符合程序模板：" + key)
            view_ids = {v["id"] for v in template["views"]}
            if spec.get("default_view") not in view_ids:
                raise ValueError("默认视图不存在")
            dataset = self.data["datasets"][spec["dataset_id"]]
            rows = [
                copy.deepcopy(row)
                for row in dataset["rows"]
                if all(row.get(key) == value for key, value in spec["filter"].items())
            ]
            category = spec["category"]["field"]
            rows = [
                r
                for r in rows
                if r.get(category) is not None and str(r[category]).strip()
            ]
            if spec["category"]["order"] == "call_count_desc":
                rows.sort(
                    key=lambda r: (
                        -(numeric(r.get("call_count")) or 0),
                        str(r[category]),
                    )
                )
            if not rows:
                raise ValueError("当前查询未提供可画图的分类数据：" + spec["title"])
            # 大于100%的结果不截断伪装为有效比例；保留原计数表并显示缺口。
            invalid_rate = any(
                numeric(row.get(s["field"])) is not None and row[s["field"]] > 1
                for v in spec["views"]
                for s in v["series"]
                if s["format"] == "percent_1"
                for row in rows
            )
            warnings = []
            payload = dict(
                spec,
                rows=rows,
                limitations=dataset.get("limitations", []),
                source_queries=dataset["source_queries"],
            )
            missing_labels = sorted(
                {
                    s["label"]
                    for view in spec["views"]
                    for s in view["series"]
                    if any(row.get(s["field"]) is None for row in rows)
                }
            )
            if missing_labels:
                warnings.append(
                    "部分分类的以下指标未提供或分母为零："
                    + "、".join(missing_labels)
                    + "；未按零绘制。"
                )
                self.problem(chapter, chart_id, warnings[-1], "warning")
            if invalid_rate:
                warnings.append("存在超过100%的比例，停用比例图；计数保留供核对。")
                payload["views"] = [v for v in spec["views"] if v["id"] == "count"]
                payload["default_view"] = "count"
                self.problem(chapter, chart_id, warnings[-1], "warning")
            if spec["type"] == "doughnut":
                if not dataset.get("composition_allowed") or not sum(
                    (numeric(r.get("call_count")) or 0) for r in rows
                ):
                    payload["type"] = "bar_vertical"
                    warnings.append(
                        "分档合计与业务池不一致、含缺失或全零，使用数量图，不计算构成占比。"
                    )
                    self.problem(chapter, chart_id, warnings[-1], "info")
                else:
                    denominator = sum(r["call_count"] for r in rows)
                    payload["composition_total"] = denominator
                    for row in rows:
                        row["composition_rate"] = divide(row["call_count"], denominator)
            self.used_ids.add(chart_id)
            title = escape(spec["title"])
            source = "SQL " + "、".join(dataset["source_queries"])
            context = "；".join(
                [
                    "来源：" + source,
                    "统计范围：" + dataset["scope"],
                    "统计对象：" + dataset["entity"],
                    "意向口径：" + dataset.get("intent_basis", "不适用"),
                ]
            )
            # 读者看到中文口径；底层英文代码只保留在JSON中。
            for key, label in (
                ("business_pool", "业务池（>10秒，排除internal/invalid）"),
                ("all_analyzed_calls", "分析记录大盘"),
                ("mixed_explicit_stages", "按阶段分别取数"),
                ("same_call_sql_score", "同通话SQL评分"),
                ("period_max_customer_score", "周期最高客户评分"),
                ("latest_business_call_sql_tier", "最新业务通话SQL分层"),
            ):
                context = context.replace(key, label)
            context = context.replace("统计对象：customer", "统计对象：客户").replace(
                "统计对象：call", "统计对象：通话"
            )
            note = "；".join(
                filter(
                    None,
                    [spec.get("note", ""), *dataset.get("limitations", []), *warnings],
                )
            )
            if "tagged_customer_total" in dataset:
                note = (
                    "命中加微标签客户总量："
                    + display(dataset["tagged_customer_total"])
                    + " 客户；"
                    + note
                )
            if spec["dataset_id"] == "duration_intent":
                note += (
                    "；时长实际边界：10<秒数<30、30≤秒数<60、60≤秒数<120、秒数≥120。"
                )
            if payload["type"] == "funnel":
                body = self.funnel(rows, dataset.get("monotonic"))
            else:
                self.payloads.append(payload)
                body = (
                    '<div class="chart-toolbar" data-controls="'
                    + escape(chart_id)
                    + '"></div>'
                    '<div class="chart-canvas-wrap"><canvas id="canvas-'
                    + escape(chart_id)
                    + '" role="img" aria-label="'
                    + title
                    + '">完整数据见下方核对表。</canvas></div>'
                    '<p class="chart-runtime-gap" role="status" hidden></p>'
                )
            return (
                '<figure class="card report-chart" id="'
                + escape(chart_id)
                + '"><figcaption>'
                + title
                + "</figcaption>"
                '<p class="note">'
                + escape(context)
                + "</p>"
                + body
                + self.data_table(dict(payload, views=spec["views"]))
                + '<p class="note">'
                + escape(note)
                + "</p></figure>"
            )
        except (ValueError, TypeError, KeyError) as exc:
            return self.problem(chapter, chart_id, str(exc))

    def data_table(self, spec):
        """可访问表与画布使用同一批行；分子、分母随指标显示，不从正文抽数字。"""
        columns = {spec["category"]["field"]: ("分类", "text")}
        for view in spec["views"]:
            for series in view["series"]:
                columns[series["field"]] = (
                    series["label"] + "（" + view["unit"] + "）",
                    series["format"],
                )
                if "numerator_field" in series:
                    columns[series["numerator_field"]] = (
                        series["label"] + "分子",
                        "integer",
                    )
                    columns[series["denominator_field"]] = ("比例分母", "integer")
        if spec["dataset_id"] == "touch_intent":
            columns["call_count"] = ("该档客户贡献通话数", "integer")
        if spec["type"] == "funnel":
            columns["overall_rate"] = ("占总通话比例", "percent_1")
        if "composition_total" in spec:
            columns["composition_rate"] = ("构成比例", "percent_1")
        head = "".join(
            '<th scope="col">' + escape(label) + "</th>"
            for label, _ in columns.values()
        )
        body = "".join(
            "<tr>"
            + "".join(
                "<td>" + escape(display(row.get(field), fmt)) + "</td>"
                for field, (_, fmt) in columns.items()
            )
            + "</tr>"
            for row in spec["rows"]
        )
        return (
            '<details class="chart-data"><summary>核对图表数据、分子与分母</summary><div class="table"><table>'
            "<thead><tr>"
            + head
            + "</tr></thead><tbody>"
            + body
            + "</tbody></table></div></details>"
        )

    def funnel(self, rows, monotonic):
        parts = []
        if not monotonic:
            parts.append(
                '<p class="chart-gap">阶段数量缺失或不单调，仅展示数量，不绘制比例轨道或相邻转化。</p>'
            )
        for index, row in enumerate(rows):
            if index and monotonic:
                previous = rows[index - 1]["call_count"]
                current = row["call_count"]
                conversion = divide(current, previous)
                loss = None if conversion is None else 1 - conversion
                parts.append(
                    '<p class="funnel-delta">阶段数量差额 '
                    + display(previous - current)
                    + " 通；相邻转化 "
                    + display(conversion, "percent_1")
                    + "（"
                    + display(current)
                    + " / "
                    + display(previous)
                    + "）；相邻减少 "
                    + display(loss, "percent_1")
                    + "</p>"
                )
            rate = row["overall_rate"] if monotonic else None
            parts.append(
                '<div class="funnel-step"><div class="funnel-meta"><span>'
                + escape(row["stage"])
                + "</span><strong>"
                + escape(display(row["call_count"]))
                + " 通</strong><span>"
                + (
                    "占总通话 " + display(rate, "percent_1")
                    if monotonic
                    else "比例不可计算"
                )
                + "</span></div>"
            )
            if monotonic:
                parts.append(
                    '<div class="funnel-track"><div class="funnel-bar" style="width:'
                    + str((rate or 0) * 100)
                    + '%"></div></div>'
                )
            parts.append("</div>")
        return '<div class="funnel-modern">' + "".join(parts) + "</div>"

    def scripts(self):
        if not self.payloads:
            return ""
        assets = Path(__file__).resolve().parents[1] / "assets"
        vendor = (assets / "vendor/chart-4.4.1.umd.min.js").read_text(encoding="utf-8")
        license_text = (assets / "vendor/Chart.js-LICENSE.md").read_text(
            encoding="utf-8"
        )
        client = (assets / "report-charts.js").read_text(encoding="utf-8")
        # 原值可能含</script>等字符；用JSON转义避免结束数据脚本标签。
        payload = (
            json.dumps(self.payloads, ensure_ascii=False, allow_nan=False)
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

    def finish(self):
        status = (
            "partial"
            if any(d["severity"] != "info" for d in self.diagnostics)
            else "complete"
        )
        (self.run / "chart_diagnostics.json").write_text(
            json.dumps(
                dict(chart_status=status, diagnostics=self.diagnostics),
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return status
