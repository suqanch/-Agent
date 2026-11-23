"""Chapter-scoped SQL aggregate handoff tests."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills/auto-weekly-report-v2"
sys.path.insert(0, str(SKILL))

from runtime.preprocessing.sql_analysis import write_sql_analysis_handoffs


class SqlAnalysisHandoffTests(unittest.TestCase):
    def test_writes_bounded_inputs_for_chapter_tasks(self):
        with tempfile.TemporaryDirectory() as folder:
            run = Path(folder)
            (run / "chart_data").mkdir()
            occupation = [
                {
                    "tag_name": "从事职业",
                    "tag_value": f"职业{i}",
                    "call_count": i,
                    "positive_rate": i / 20,
                    "source": {"query_id": "4_2_1", "row_index": i},
                }
                for i in range(1, 13)
            ]
            data = {
                "data_revision": "revision",
                "datasets": {
                    "tag_coverage": {
                        "entity": "call",
                        "source_queries": ["4_3_1"],
                        "rows": [
                            {"tag_name": "低覆盖", "call_count": 1},
                            {"tag_name": "高覆盖", "call_count": 20},
                        ],
                    },
                    "tag_intent": {
                        "entity": "call",
                        "source_queries": ["4_2_1"],
                        "rows": occupation
                        + [
                            {
                                "tag_name": "用户流失风险",
                                "tag_value": "高",
                                "call_count": 30,
                            },
                            {
                                "tag_name": "性别",
                                "tag_value": "男",
                                "call_count": 999,
                            },
                        ],
                    },
                    "customer_intent": {
                        "entity": "customer",
                        "source_queries": ["3_1_1"],
                        "rows": [{"intent_label": "高意向", "cnt": 4}],
                    },
                    "wechat_intent": {
                        "entity": "customer",
                        "source_queries": ["3_3_1"],
                        "rows": [{"intent_label": "高意向", "cnt": 2}],
                    },
                },
            }
            (run / "chart_data/datasets.json").write_text(
                json.dumps(data, ensure_ascii=False), encoding="utf-8"
            )
            outputs = write_sql_analysis_handoffs(run, run / "prepared")

            chapter02 = outputs["02"]
            self.assertEqual(chapter02["status"], "complete")
            self.assertEqual(chapter02["timing"], "对应章节任务开始时读取")
            self.assertEqual(
                [
                    row["call_count"]
                    for row in chapter02["datasets"]["tag_coverage"]["rows"]
                ],
                [20, 1],
            )
            groups = chapter02["datasets"]["selected_tag_intent"]["groups"]
            occupation_group = next(
                group for group in groups if group["tag_name"] == "从事职业"
            )
            self.assertEqual(occupation_group["available_categories"], 12)
            self.assertEqual(len(occupation_group["rows"]), 10)
            self.assertEqual(occupation_group["rows"][0]["call_count"], 12)
            self.assertNotIn("性别", json.dumps(chapter02, ensure_ascii=False))
            self.assertEqual(
                set(outputs["03"]["datasets"]),
                {"customer_intent", "wechat_intent"},
            )
            self.assertTrue((run / "prepared/SQL聚合分析/02.json").is_file())
            self.assertTrue((run / "prepared/SQL聚合分析/03.json").is_file())

    def test_missing_chart_data_is_explicit_not_available_input(self):
        with tempfile.TemporaryDirectory() as folder:
            run = Path(folder)
            outputs = write_sql_analysis_handoffs(run, run / "prepared")
            self.assertEqual(outputs["02"]["status"], "partial")
            self.assertEqual(
                outputs["02"]["missing_datasets"],
                ["tag_coverage", "tag_intent"],
            )
            self.assertEqual(
                outputs["03"]["missing_datasets"],
                ["customer_intent", "wechat_intent"],
            )


if __name__ == "__main__":
    unittest.main()
