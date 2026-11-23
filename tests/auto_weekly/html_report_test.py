"""HTML 内容来自已校验 JSON 与同一证据目录。"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from report_test import MAPPING, FakeClient, data_fixture, report_fixture, write_fixture

from apps.auto_weekly.analysis.evidence import metric_evidence, validate_analysis
from apps.auto_weekly.analysis.metrics import calculate
from apps.auto_weekly.reporting.html_report import render_html
from apps.auto_weekly.reporting.weekly import run_legacy_report as run_report


class HtmlTest(unittest.IsolatedAsyncioTestCase):
    def fixture(self):
        evidence = metric_evidence(
            calculate(data_fixture(), json.loads(MAPPING.read_text()))
        )
        report = validate_analysis(report_fixture(), evidence)
        result = dict(
            meta=dict(
                title='测试 <script>alert("x")</script>', status="partial", scope={}
            ),
            report=report,
            asr=dict(coverage={}),
            limitations=["映射待确认"],
            issues=[],
        )
        return result, evidence

    def test_old_new_sections_and_escaping(self):
        result, evidence = self.fixture()
        result["report"]["findings"] = [
            dict(
                text="原始分布需要核对。",
                evidence_refs=["M/all_calls"],
                section="lead_quality",
            )
        ]
        result["report"] = validate_analysis(result["report"], evidence)
        html = render_html(result, evidence)
        self.assertIn('id="lead_quality"', html)
        self.assertNotIn('id="team"', html)
        self.assertNotIn("<script>", html)
        self.assertNotIn('src="http', html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("范围内通话数为 4", html)
        self.assertIn("查看证据依据", html)
        result["report"]["findings"][0].pop("section")
        self.assertIn('id="other"', render_html(result, evidence))
        result["report"]["findings"][0]["section"] = "made_up"
        with self.assertRaises(ValueError):
            validate_analysis(result["report"], evidence)

    def test_failure_does_not_present_invalid_analysis(self):
        result, evidence = self.fixture()
        result["report"] = None
        html = render_html(result, evidence)
        self.assertIn("分析未完成", html)
        self.assertNotIn('id="actions"', html)
        self.assertIn("结构化结果", html)

    async def test_written_last_and_write_failure_marks_failed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_fixture(root, data_fixture())

            def failure(directory, *args):
                self.assertTrue((directory / "report.md").exists())
                self.assertTrue((directory / "analysis.json").exists())
                raise OSError("fixture")

            with patch(
                "apps.auto_weekly.reporting.weekly.write_html_report",
                side_effect=failure,
            ):
                directory, status = await run_report(
                    root,
                    "fixture",
                    MAPPING,
                    root / "unused",
                    skip_asr=True,
                    client_factory=lambda _: FakeClient(),
                )
            self.assertEqual(status, "failed")
            self.assertEqual(
                json.loads((directory / "analysis.json").read_text())["meta"]["status"],
                "failed",
            )

    def test_business_charts_zero_funnel_and_verified_quote(self):
        from snapshot_test import MetricsTest

        data, mapping = MetricsTest().fixture()
        evidence = metric_evidence(calculate(data, mapping))
        evidence["A/test"] = dict(kind="asr", quote="您好 <img src=x>", ref="A/test")
        result, _ = self.fixture()
        result["report"]["findings"] = [
            dict(
                text="已确认分组仅代表观察。",
                evidence_refs=["M/sample_metrics/intent/values/0/calls"],
                section="lead_quality",
            ),
            dict(
                text="预约条件不代表到店。",
                evidence_refs=["M/sample_metrics/appointment/calls"],
                section="appointment",
            ),
            dict(
                text="样本问候不能外推总体。",
                evidence_refs=["A/test"],
                section="speech",
            ),
            dict(
                text="时长不代表业务效果。",
                evidence_refs=["M/duration_bands/values/0/calls"],
                section="growth",
            ),
        ]
        result["report"] = validate_analysis(result["report"], evidence)
        html = render_html(result, evidence)
        self.assertIn("<svg", html)
        self.assertIn("预约嵌套漏斗", html)
        self.assertIn("&lt;img src=x&gt;", html)
        self.assertNotIn("<img", html)
        evidence["M/sample_metrics/funnel/stages/0"]["value"] = 0
        self.assertIn("0 通", render_html(result, evidence))
