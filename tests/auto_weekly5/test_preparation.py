"""Prepared handoff validation tests without network access."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from apps.auto_weekly5.preparation import (
    PreparationError,
    assert_prepared,
    prepare_report_data,
)

SCOPE = {
    "AUTO_WEEKLY3_ACCOUNT_ID": "account",
    "AUTO_WEEKLY3_START_DATE": "2026-11-02",
    "AUTO_WEEKLY3_END_DATE": "2026-11-09",
}


class PreparationTests(unittest.TestCase):
    def build_report(self, root):
        report = Path(root) / "report"
        (report / "prepared/03-用户洞察").mkdir(parents=True)
        (report / "prepared/05-话术分析").mkdir(parents=True)
        (report / "manifest.json").write_text(
            json.dumps(
                {
                    "status": "prepared",
                    "scope": {
                        "account_id": "account",
                        "start": "2026-11-02",
                        "end": "2026-11-09",
                    },
                }
            )
        )
        for name in ("统计.json", "02-标签统计分析.json"):
            (report / "prepared" / name).write_text("{}")
        (report / "prepared/SQL聚合分析").mkdir()
        for chapter in ("02", "03"):
            (report / f"prepared/SQL聚合分析/{chapter}.json").write_text(
                json.dumps({"chapter": chapter, "status": "complete"})
            )
        for folder in ("03-用户洞察", "05-话术分析"):
            entries = []
            for number in range(1, 6):
                filename = f"{number:02}.json"
                entries.append({"专题": f"topic-{number}", "文件": filename})
                (report / "prepared" / folder / filename).write_text("{}")
            (report / "prepared" / folder / "索引.json").write_text(
                json.dumps(entries, ensure_ascii=False)
            )
        datasets = {
            "call_direction": {
                "source_queries": ["2_2_1"],
                "category_field": "direction",
                "entity": "call",
                "rows": [{"direction": "呼出", "call_count": 8}],
            },
            "tag_coverage": {
                "source_queries": ["4_3_1"],
                "category_field": "tag_name",
                "entity": "call",
                "rows": [{"tag_name": "用户购买意向", "call_count": 6}],
            },
            "customer_intent": {
                "source_queries": ["3_1_1"],
                "category_field": "intent_label",
                "entity": "customer",
                "rows": [{"intent_label": "高意向", "cnt": 2}],
            },
            "wechat_intent": {
                "source_queries": ["3_2_1", "3_3_1"],
                "category_field": "intent_label",
                "entity": "customer",
                "rows": [{"intent_label": "高意向", "cnt": 1}],
            },
            "time_intent": {
                "source_queries": ["3_5_1"],
                "category_field": "range_name",
                "entity": "call",
                "rows": [{"range_name": "09:00-11:00", "positive_rate": 0.5}],
            },
            "call_funnel": {
                "source_queries": ["2_1_1", "2_2_1", "business_pool"],
                "category_field": "stage",
                "entity": "call",
                "monotonic": True,
                "rows": [{"stage": "总通话", "call_count": 10}],
            },
            "duration_intent": {
                "source_queries": ["3_4_1"],
                "category_field": "range_name",
                "entity": "call",
                "rows": [{"range_name": "30-60秒", "positive_rate": 0.4}],
            },
            "keyword_intent": {
                "source_queries": ["4_4_1"],
                "category_field": "word",
                "entity": "call",
                "rows": [],
            },
            "touch_intent": {
                "source_queries": ["3_6_1"],
                "category_field": "range_name",
                "entity": "customer",
                "rows": [{"range_name": "1次", "positive_rate": 0.3}],
            },
        }
        (report / "chart_data").mkdir()
        (report / "chart_data/datasets.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "data_revision": "revision-1",
                    "datasets": datasets,
                },
                ensure_ascii=False,
            )
        )
        return report

    def test_accepts_complete_prepared_handoff(self):
        with tempfile.TemporaryDirectory() as folder:
            report = self.build_report(folder)
            manifest, index03, index05 = assert_prepared(report, SCOPE)
            self.assertEqual(manifest["status"], "prepared")
            self.assertEqual((len(index03), len(index05)), (5, 5))

    def test_writes_one_bounded_json_file_per_assigned_chart(self):
        with tempfile.TemporaryDirectory() as folder:
            report = self.build_report(folder)
            from apps.auto_weekly5.preparation import write_chapter_chart_inputs

            paths = write_chapter_chart_inputs(report)
            relative = [str(path.relative_to(report)) for path in paths]
            self.assertEqual(
                relative,
                [
                    "prepared/章节图表/01/call-direction.json",
                    "prepared/章节图表/02/tag-coverage.json",
                    "prepared/章节图表/03/customer-intent.json",
                    "prepared/章节图表/03/wechat-intent.json",
                    "prepared/章节图表/03/time-intent.json",
                    "prepared/章节图表/04/call-funnel.json",
                    "prepared/章节图表/05/duration-intent.json",
                    "prepared/章节图表/05/keyword-intent.json",
                    "prepared/章节图表/06/touch-intent.json",
                ],
            )
            call_direction = json.loads(paths[0].read_text())
            self.assertEqual(call_direction["chapter"], "01")
            self.assertEqual(
                call_direction["chart_spec"]["dataset_id"], "call_direction"
            )
            self.assertEqual(
                call_direction["dataset"]["rows"],
                [{"direction": "呼出", "call_count": 8}],
            )
            self.assertEqual(call_direction["status"], "available")
            keyword = json.loads(paths[-2].read_text())
            self.assertEqual(keyword["status"], "empty")
            self.assertEqual(keyword["dataset"]["rows"], [])

    def test_rejects_missing_index_material_and_scope_drift(self):
        with tempfile.TemporaryDirectory() as folder:
            report = self.build_report(folder)
            (report / "prepared/03-用户洞察/01.json").unlink()
            with self.assertRaises(PreparationError):
                assert_prepared(report, SCOPE)
        with tempfile.TemporaryDirectory() as folder:
            report = self.build_report(folder)
            changed = dict(SCOPE, AUTO_WEEKLY3_ACCOUNT_ID="other")
            with self.assertRaises(PreparationError):
                assert_prepared(report, changed)

    def test_new_handoff_marker_requires_both_chapter_inputs(self):
        with tempfile.TemporaryDirectory() as folder:
            report = self.build_report(folder)
            manifest_path = report / "manifest.json"
            manifest = json.loads(manifest_path.read_text())
            manifest["preprocessing"] = {
                "sql_analysis_handoff": {"timing": "chapter_task"}
            }
            manifest_path.write_text(json.dumps(manifest))
            (report / "prepared/SQL聚合分析/03.json").unlink()
            with self.assertRaisesRegex(PreparationError, "03.json"):
                assert_prepared(report, SCOPE)


class PreparationFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_host_prepares_once_then_reuses_handoff(self):
        with tempfile.TemporaryDirectory() as folder:
            workdir = Path(folder)
            report = workdir / "report"
            settings = SimpleNamespace(scope=SCOPE, values={}, no_ssh=False)

            async def workflow(skill, run, action):
                self.assertEqual(run, report)
                if action == "init":
                    run.mkdir()
                    (run / "request.json").write_text("{}")
                    (run / "manifest.json").write_text(
                        json.dumps(
                            {
                                "status": "collecting",
                                "scope": {
                                    "account_id": "account",
                                    "start": "2026-11-02",
                                    "end": "2026-11-09",
                                },
                                "queries": [{"key": "q1"}, {"key": "q2"}],
                            }
                        )
                    )
                elif action == "prepare":
                    helper = PreparationTests()
                    prepared = helper.build_report(workdir)
                    self.assertEqual(prepared, report)
                return action

            async def collect(_settings, _request, source, raw):
                target = raw / source / "response.json"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("{}")

            def export(_settings, run, query):
                target = run / "raw" / query / "part-0001.jsonl"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("")

            with (
                patch(
                    "apps.auto_weekly5.preparation._run_workflow",
                    AsyncMock(side_effect=workflow),
                ) as run_workflow,
                patch(
                    "apps.auto_weekly5.preparation._collect_statistics",
                    AsyncMock(side_effect=collect),
                ) as collect_statistics,
                patch(
                    "apps.auto_weekly5.preparation._export_query",
                    Mock(side_effect=export),
                ) as export_query,
            ):
                await prepare_report_data(settings, workdir, workdir / "skill")
                self.assertEqual(
                    [call.args[2] for call in run_workflow.await_args_list],
                    ["init", "charts", "prepare"],
                )
                self.assertEqual(collect_statistics.await_count, 2)
                self.assertEqual(export_query.call_count, 2)

                run_workflow.reset_mock()
                collect_statistics.reset_mock()
                export_query.reset_mock()
                await prepare_report_data(settings, workdir, workdir / "skill")
                run_workflow.assert_not_awaited()
                collect_statistics.assert_not_awaited()
                export_query.assert_not_called()


if __name__ == "__main__":
    unittest.main()
