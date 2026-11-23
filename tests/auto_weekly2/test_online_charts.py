"""online图表契约、离线边界与可独立打开的演示报告（全部为固定测试数据）。"""

import copy
import importlib
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills/auto-weekly-report-v2-online"
sys.path.insert(0, str(SKILL))
data_module = importlib.import_module("scripts.chart_data")
render_module = importlib.import_module("scripts.render_report")


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def row(label, count, high, medium, positive):
    return dict(
        range_name=label,
        call_count=count,
        high_intent_call_count=high,
        medium_intent_call_count=medium,
        positive_call_count=positive,
    )


def fixture(run):
    """真实SQL字段的有限固定样本，不连接数据库，不调用模型。"""
    run.mkdir(parents=True, exist_ok=True)
    scope = dict(
        account_id="offline-fixture",
        company_name="离线图表演示（固定测试数据）",
        start="2026-11-01",
        end="2026-11-08",
    )
    write(run / "manifest.json", dict(scope=scope, status="prepared"))
    raw = {
        "2_1_1": [dict(total_call_count=120)],
        "2_2_1": [
            dict(
                analyze_call_count=110,
                answered_count=100,
                total_seconds=4400,
                call_in_count=20,
                call_out_count=90,
            )
        ],
        "business_pool": [dict(business_calls=80)],
        "3_1_1": [
            dict(intentLevel=k, cnt=n)
            for k, n in [("LOW", 40), ("MEDIUM", 20), ("HIGH", 10)]
        ],
        "3_2_1": [dict(wechat_count=20)],
        "3_3_1": [
            dict(intentLevel=k, cnt=n)
            for k, n in [("LOW", 5), ("MEDIUM", 10), ("HIGH", 4), ("UNRATED", 1)]
        ],
        "3_4_1": [
            row("30秒以下", 10, 1, 3, 4),
            row("30-60秒", 20, 4, 6, 9),
            row("60-120秒", 30, 6, 12, 18),
            row("120秒以上", 20, 4, 8, 12),
        ],
        "3_5_1": [
            row(label, count, 1, 2, 3)
            for label, count in [
                ("08:00-10:00", 10),
                ("10:00-12:00", 10),
                ("12:00-14:00", 10),
                ("14:00-16:00", 20),
                ("16:00-18:00", 10),
                ("18:00-20:00", 10),
                ("20:00-08:00", 10),
            ]
        ],
        "3_6_1": [
            dict(
                range_name=label,
                customer_count=c,
                call_count=n,
                high_intent_cust_count=2,
                medium_intent_cust_count=3,
                positive_cust_count=6,
            )
            for label, c, n in [
                ("单次触达客户（周期内1通·首次建联/首拨为主）", 20, 20),
                ("多次回访客户（周期内2-3通·持续跟进回访）", 10, 24),
                ("高频深度回访客户（周期内4通及以上·深度促单）", 8, 36),
            ]
        ],
        "4_2_1": [],
        "4_3_1": [],
        "4_4_1": [
            dict(
                word=f"演示关键词{i:02}：长分类文字用于移动端换行核验",
                call_count=30 - i,
                high_intent_call_count=1,
                medium_intent_call_count=2,
                positive_call_count=4,
            )
            for i in range(15)
        ],
    }
    tag_values = {
        "从事职业": ["技术人员", "其他职业"],
        "用户购买预算": ["15万元", "20万元"],
        "客户情绪": ["平静", "好奇"],
        "试驾意愿": ["愿意", "待确认"],
        "沟通占比": ["员工50%客户50%", "员工70%客户30%"],
        "员工情绪": ["积极情绪", "中性情绪"],
        "员工是否加微信": ["是", "否"],
        "员工违规用语": ["有记录", "未涉及"],
        "员工通话评分及分析依据": ["优秀", "一般"],
    }
    for tag, values in tag_values.items():
        for value in values:
            raw["4_2_1"].append(
                dict(
                    tag_name=tag,
                    tag_value=value,
                    call_count=20,
                    high_intent_call_count=4,
                    medium_intent_call_count=6,
                    positive_call_count=9,
                )
            )
        raw["4_3_1"].append(dict(tag_name=tag, call_count=35))
    counts = [120, 100, 80]
    stats = dict(
        calls_total=120,
        answered_calls=100,
        longer_calls=80,
        duration_total_seconds=4400,
        duration_total_raw="4400秒",
        duration_average_seconds=40,
        call_type={"呼入": 20, "呼出": 90},
        duration_bands={},
        time_period={},
        customer_metrics={},
        limitations=["全部为固定测试数据，不代表真实经营表现。"],
        funnel=dict(
            labels=["总通话", "应答通话", "业务分析池（>10秒且排除internal/invalid）"],
            counts=counts,
            overall_ratios=[1, 100 / 120, 80 / 120],
            adjacent_conversion=[100 / 120, 0.8],
            adjacent_loss=[1 - 100 / 120, 0.2],
        ),
        aggregate_results=raw,
    )
    write(run / "prepared/统计.json", stats)
    write(run / "prepared/运行范围.json", dict(scope=scope))
    write(run / "prepared/02-标签统计分析.json", dict(tags=[], coverage=[]))
    routes = json.loads((SKILL / "runtime/resources/topic_routes.json").read_text())
    data_module.prepare_chart_data(run, stats, routes, write)
    for n in range(1, 7):
        chapter = f"{n:02}"
        catalog = json.loads(
            (run / f"prepared/chart_catalog/{chapter}.json").read_text()
        )
        candidates = []
        if chapter == "02":
            candidates = [
                s["id"]
                for s in catalog["candidate_charts"]
                if s["type"] == "bar_horizontal"
            ][:2]
            candidates += [
                s["id"]
                for s in catalog["candidate_charts"]
                if s["type"] == "grouped_bar"
            ][:1]
        elif chapter in ("03", "05"):
            for topic, ids in catalog["topics"].items():
                if ids:
                    candidates.append(
                        "03-keywords" if topic == "需求与用车背景" else ids[0]
                    )
        config = data_module.configure_charts(run, chapter, candidates)
        text = (
            "本页用于离线图形验收，所有数字均为固定测试数据，不代表真实经营结论。\n\n"
        )
        text += "### 分析正文\n\n正文、原话引用和图表分别保留。特殊字符 < & 应安全显示。\n\n"
        text += "> 测试引用：标签记录不是实际行动完成。\n\n"
        for spec in config["charts"]:
            text += (
                "### "
                + spec["title"]
                + "\n\n"
                + "<!-- chart:"
                + spec["id"]
                + " -->\n\n"
            )
            text += "图表下方可以核对分类、数值和分子分母；统计关系不能解释为因果。\n\n"
        if n == 6:
            text += "### P2 数据复盘安排\n\n|动作|建议角色|观察指标|\n|---|---|---|\n|核对来源与分母|数据维护|本期已记录字段|\n"
        p = run / f"chapters/{chapter}.md"
        p.parent.mkdir(exist_ok=True)
        p.write_text(text)
    return stats, routes


class OnlineChartTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.run = Path(self.tmp.name) / "run"
        self.stats, self.routes = fixture(self.run)

    def data(self):
        return json.loads((self.run / "prepared/chart_data.json").read_text())

    def test_ratios_sources_and_population(self):
        datasets = self.data()["datasets"]
        duration = datasets["duration_intent"]["rows"][1]
        self.assertEqual(duration["positive_rate"], 9 / 20)  # 不用4+6替代SQL的9。
        self.assertEqual(duration["source"], dict(query="3_4_1", row_index=1))
        touch = datasets["touch_intent"]["rows"][1]
        self.assertEqual(touch["high_intent_rate"], 2 / 10)
        self.assertEqual(touch["call_count"], 24)
        self.assertTrue(datasets["duration_intent"]["composition_allowed"])
        self.assertEqual(self.data()["scope"]["account_id"], "offline-fixture")
        self.assertEqual(datasets["tag_coverage"]["rows"][0]["call_count"], 35)

    def test_missing_zero_and_excluded_tags(self):
        self.stats["aggregate_results"]["3_4_1"] = [
            row("空分母", 0, 0, 0, 0),
            dict(range_name="缺失"),
        ]
        self.stats["aggregate_results"]["4_2_1"].extend(
            [
                dict(tag_name="用户姓名", tag_value="不可进入图表", call_count=1),
                dict(
                    tag_name="用户异议分析",
                    tag_value="长文本不是主题统计",
                    call_count=1,
                ),
            ]
        )
        data_module.prepare_chart_data(self.run, self.stats, self.routes, write)
        rows = self.data()["datasets"]["duration_intent"]["rows"]
        self.assertEqual(rows[0]["call_count"], 0)
        self.assertIsNone(rows[0]["high_intent_rate"])
        self.assertIsNone(rows[1]["call_count"])
        self.assertNotIn("不可进入图表", json.dumps(self.data(), ensure_ascii=False))
        self.assertNotIn(
            "长文本不是主题统计", json.dumps(self.data(), ensure_ascii=False)
        )

    def test_render_all_chapters_and_safe_json(self):
        path = self.run / "charts/03.json"
        config = json.loads(path.read_text())
        config["charts"][0]["title"] = '</script><script>alert("x")</script> 中文<&'
        write(path, config)
        render_module.render(self.run)
        page = (self.run / "report.html").read_text()
        self.assertIn("Chart.js v4.4.1", page)
        self.assertIn("Permission is hereby granted", page)
        self.assertNotIn("<script src=", page)
        self.assertNotIn("sourceMappingURL=", page)
        self.assertNotIn('<script>alert("x")', page)
        self.assertIn("\\u003c/script\\u003e", page)
        self.assertIn("业务分析池通话数", page)
        self.assertNotIn("其余三个时长档合计", page)
        self.assertNotIn("<!-- chart:", (self.run / "report.md").read_text())
        self.assertEqual(
            json.loads((self.run / "manifest.json").read_text())["chart_status"],
            "complete",
        )
        self.assertEqual(
            json.loads((self.run / "chart_diagnostics.json").read_text())[
                "diagnostics"
            ],
            [],
        )

    def test_stale_binding_marker_and_duplicate_keep_prose(self):
        path = self.run / "charts/02.json"
        config = json.loads(path.read_text())
        config["charts"][0]["views"][0]["series"][0]["field"] = "invented_count"
        write(path, config)
        config = json.loads((self.run / "charts/03.json").read_text())
        config["data_revision"] = "old"
        write(self.run / "charts/03.json", config)
        config = json.loads((self.run / "charts/04.json").read_text())
        config["charts"].append(copy.deepcopy(config["charts"][0]))
        write(self.run / "charts/04.json", config)
        text = self.run / "chapters/01.md"
        text.write_text(text.read_text().replace("<!-- chart:01-direction -->", ""))
        render_module.render(self.run)
        diagnostics = json.loads((self.run / "chart_diagnostics.json").read_text())
        messages = " ".join(item["message"] for item in diagnostics["diagnostics"])
        for phrase in ("字段绑定", "旧数据", "重复图表ID", "没有正文插入位置"):
            self.assertIn(phrase, messages)
        self.assertEqual(diagnostics["chart_status"], "partial")
        self.assertIn("特殊字符", (self.run / "report.md").read_text())

    def test_nonmonotonic_funnel_and_ring_fallback(self):
        self.stats["funnel"]["counts"] = [120, 100, 150]
        data_module.prepare_chart_data(self.run, self.stats, self.routes, write)
        for n in range(1, 7):
            data_module.configure_charts(self.run, f"{n:02}")
        render_module.render(self.run)
        page = (self.run / "report.html").read_text()
        self.assertIn("数量缺失或不单调", page)
        self.assertIn("使用数量图", page)
        self.assertNotIn('class="funnel-bar"', page)

    def test_markers_inside_code_and_legacy(self):
        text = "正文\n<!-- chart:one -->\n```html\n<!-- chart:example -->\n```\n"
        clean = render_module.markdown_without_charts(text)
        self.assertNotIn("chart:one", clean)
        self.assertIn("chart:example", clean)
        (self.run / "prepared/chart_data.json").unlink()
        for path in (self.run / "charts").glob("*.json"):
            path.unlink()
        render_module.render(self.run)
        self.assertEqual(
            json.loads((self.run / "manifest.json").read_text())["chart_status"],
            "legacy",
        )

    def test_cli_dataset_slice(self):
        result = subprocess.run(
            [
                sys.executable,
                str(SKILL / "scripts/workflow.py"),
                "chart-data",
                "--run-dir",
                str(self.run),
                "--dataset-id",
                "tag_intent",
                "--tag-name",
                "员工情绪",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = json.loads(result.stdout)["rows"]
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r["tag_name"] == "员工情绪" for r in rows))

    def test_adjacent_charts_grid_and_invalid_config_keep_text(self):
        (self.run / "chapters/01.md").write_text(
            "开篇判断保留。\n\n<!-- chart:01-duration -->\n\n<!-- chart:01-direction -->\n"
        )
        (self.run / "charts/06.json").write_text("[]")
        render_module.render(self.run)
        page = (self.run / "report.html").read_text()
        self.assertIn('<div class="chart-grid"><figure', page)
        self.assertIn("开篇判断保留", page)
        self.assertIn("配置和目录必须是对象", page)
        self.assertIn("本页用于离线图形验收", page)

    def test_invalid_rate_does_not_clip_or_lose_source_counts(self):
        self.stats["aggregate_results"]["3_4_1"][0]["high_intent_call_count"] = 11
        data_module.prepare_chart_data(self.run, self.stats, self.routes, write)
        data_module.configure_charts(self.run, "04")
        render_module.render(self.run)
        page = (self.run / "report.html").read_text()
        payloads = json.loads(
            re.search(r'id="report-chart-data">(.*?)</script>', page, re.S)[1]
        )
        chart = next(c for c in payloads if c["id"] == "04-duration-intent")
        self.assertEqual(chart["default_view"], "count")
        self.assertEqual(chart["rows"][0]["high_intent_rate"], 1.1)
        self.assertEqual(chart["rows"][0]["high_intent_call_count"], 11)
        self.assertIn("110.0%", page)  # 原异常值仍在核对表，图不会把它压到100%。
        self.assertIn("停用比例图", page)


if __name__ == "__main__":
    if "--preview-dir" in sys.argv:
        target = Path(sys.argv[sys.argv.index("--preview-dir") + 1]).resolve()
        fixture(target)
        render_module.render(target)
        print(target / "report.html")
    else:
        unittest.main()
