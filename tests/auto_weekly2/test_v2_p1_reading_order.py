"""P1 主报告阅读顺序与图表收敛的离线回归测试。"""

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills/auto-weekly-report-v2"
sys.path.insert(0, str(SKILL))


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


renderer = load_module("v2_p1_renderer", SKILL / "scripts/render_report.py")
charts = load_module("v2_p1_charts", SKILL / "runtime/charts/render.py")


def chart_spec(chart_id, title, dataset_id, category, rows, chapter="02"):
    return {
        "id": chart_id,
        "title": title,
        "type": "grouped_bar",
        "dataset_id": dataset_id,
        "chapter": chapter,
        "category": {"field": category, "label": "分类", "order": "source"},
        "views": [charts._count_view()],
        "default_view": "count",
        "rows": rows,
    }


class P1ReadingOrderTest(unittest.TestCase):
    def test_explicit_cards_and_duplicate_metric_table(self):
        text = """# 第01章 经营总览

## 核心经营判断
先看结论。

## 基础指标
|指标|数值|
|---|---|
|总通话|10|

### 风险｜证据不完整
发现—依据—经营含义—行动方向。

### 机会｜可先做小范围验证
保留边界。

## 管理层如何使用这些判断
下周复盘。
"""
        lead, featured, rest = renderer.prose(text, 1)
        self.assertIn("先看结论", lead)
        self.assertNotIn("总通话", lead + featured + "".join(rest))
        self.assertIn("decision-risk", featured)
        self.assertIn("decision-opportunity", featured)
        self.assertEqual((lead + featured + "".join(rest)).count("section-analysis"), 1)

        _, evidence, _ = renderer.prose(
            "## 核心判断\n样本判断。\n\n### 可复制优秀话术｜开场\n> 客户：原话\n\n方法。",
            5,
        )
        self.assertIn("evidence-positive", evidence)
        _, actions, _ = renderer.prose(
            "## 执行主线\n先做什么。\n\n### P0｜核对口径\n**动作：** 核对。",
            6,
        )
        self.assertIn("action-p0", actions)
        self.assertIn("priority-badge", actions)

    def test_main_report_uses_curated_chart_set(self):
        with tempfile.TemporaryDirectory() as folder:
            run = Path(folder)
            (run / "chart_data").mkdir()
            (run / "prepared").mkdir()
            occupation_rows = [
                {"tag_name": "从事职业", "tag_value": f"职业{i}", "call_count": i}
                for i in range(1, 13)
            ]
            specs = [
                chart_spec(
                    "tag-coverage",
                    "标签非空覆盖量",
                    "tag_coverage",
                    "tag_name",
                    [{"tag_name": "甲", "call_count": 8}, {"tag_name": "乙", "call_count": 3}],
                ),
                chart_spec("tag-001", "从事职业原值 × 意向率", "tag_intent", "tag_value", occupation_rows),
                chart_spec(
                    "tag-002",
                    "用户流失风险原值 × 意向率",
                    "tag_intent",
                    "tag_value",
                    [
                        {"tag_name": "用户流失风险", "tag_value": "高", "call_count": 6},
                        {"tag_name": "用户流失风险", "tag_value": "低", "call_count": 12},
                    ],
                ),
                chart_spec(
                    "tag-003",
                    "是否同意添加微信原值 × 意向率",
                    "tag_intent",
                    "tag_value",
                    [
                        {"tag_name": "是否同意添加微信", "tag_value": "是", "call_count": 6},
                        {"tag_name": "是否同意添加微信", "tag_value": "否", "call_count": 12},
                    ],
                ),
                chart_spec(
                    "tag-004",
                    "用户车产状况原值 × 意向率",
                    "tag_intent",
                    "tag_value",
                    [
                        {"tag_name": "用户车产状况", "tag_value": "有车", "call_count": 6},
                        {"tag_name": "用户车产状况", "tag_value": "无车", "call_count": 12},
                    ],
                ),
                chart_spec("duration-intent", "时长档 × 意向率", "duration_intent", "range_name", [{"range_name": "30秒", "call_count": 9}], "03"),
                chart_spec("customer-intent", "客户意向档计数", "customer_intent", "intent_label", [{"intent_label": "高", "call_count": 2}, {"intent_label": "低", "call_count": 8}], "03"),
                chart_spec("wechat-intent", "加微标签记录与客户意向档", "wechat_intent", "intent_label", [{"intent_label": "高", "call_count": 1}, {"intent_label": "低", "call_count": 5}], "03"),
            ]
            datasets = {
                key: {"source_queries": [key], "rows": []}
                for key in {spec["dataset_id"] for spec in specs}
            }
            (run / "chart_data/datasets.json").write_text(
                json.dumps({"datasets": datasets}, ensure_ascii=False), encoding="utf-8"
            )
            (run / "chart_data/chart_specs.json").write_text(
                json.dumps(specs, ensure_ascii=False), encoding="utf-8"
            )
            (run / "prepared/02-标签统计分析.json").write_text(
                json.dumps(
                    {
                        "tags": [
                            {"tag_name": "用户购买意向", "tag_value": "低", "count": 10},
                            {"tag_name": "用户购买意向", "tag_value": "高", "count": 2},
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            fragments, scripts = charts.report_fragments(run)
            report = "".join(fragments.values())
            self.assertEqual(report.count('class="card report-chart'), 8)
            self.assertIn("从事职业原值数量 Top10", report)
            self.assertIn("用户购买意向等级分布", report)
            self.assertNotIn("时长档 × 意向率", report)
            self.assertNotIn("chart-data", report)
            self.assertNotIn("SQL聚合图表", report)
            self.assertNotIn('"id": "duration-intent"', scripts)
            self.assertNotIn("04", fragments)


if __name__ == "__main__":
    unittest.main()
