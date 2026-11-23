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
    "AUTO_WEEKLY2_ACCOUNT_ID": "account",
    "AUTO_WEEKLY2_START_DATE": "2026-11-02",
    "AUTO_WEEKLY2_END_DATE": "2026-11-09",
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
        return report

    def test_accepts_complete_prepared_handoff(self):
        with tempfile.TemporaryDirectory() as folder:
            report = self.build_report(folder)
            manifest, index03, index05 = assert_prepared(report, SCOPE)
            self.assertEqual(manifest["status"], "prepared")
            self.assertEqual((len(index03), len(index05)), (5, 5))

    def test_rejects_missing_index_material_and_scope_drift(self):
        with tempfile.TemporaryDirectory() as folder:
            report = self.build_report(folder)
            (report / "prepared/03-用户洞察/01.json").unlink()
            with self.assertRaises(PreparationError):
                assert_prepared(report, SCOPE)
        with tempfile.TemporaryDirectory() as folder:
            report = self.build_report(folder)
            changed = dict(SCOPE, AUTO_WEEKLY2_ACCOUNT_ID="other")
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
