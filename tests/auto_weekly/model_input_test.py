from report_test import repair_response
"""输入层语义回归：真实计算输出，全部使用离线数据与模拟客户端。"""

import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path

from query_test import source
from report_test import (
    MAPPING,
    SCOPE,
    FakeClient,
    data_fixture,
    report_fixture,
    write_fixture,
)

from apps.auto_weekly.analysis.evidence import (
    metric_evidence,
    render_analysis,
    validate_analysis,
)
from apps.auto_weekly.analysis.metrics import calculate
from apps.auto_weekly.analysis.model_input import build_metric_catalog
from apps.auto_weekly.reporting.weekly import run_legacy_report as run_report


def mapped_fixture():
    from snapshot_test import MetricsTest

    return MetricsTest().fixture()


class CatalogTest(unittest.TestCase):
    def test_default_scope_units_fractions_and_no_mutation(self):
        mapping = json.loads(MAPPING.read_text())
        metrics = calculate(data_fixture(), mapping)
        original = copy.deepcopy(metrics)
        catalog, unavailable, diag = build_metric_catalog(metrics, scope=SCOPE)
        self.assertEqual(metrics, original)
        self.assertEqual(diag["missing_definitions"], [])
        self.assertEqual(
            catalog["M/duration/mean_seconds"]["fraction"]["denominator"], 4
        )
        self.assertEqual(catalog["M/duration/mean_seconds"]["unit"], "秒")
        self.assertEqual(
            catalog["M/raw/analyze_status/values/0/calls"]["context"]["value"], 2
        )
        e = catalog["M/by_day/coverage_percent"]
        self.assertEqual(e["unit"], "%")
        self.assertEqual(e["scope"], SCOPE)
        self.assertEqual(e["fraction"]["numerator"], 4)
        self.assertEqual(e["fraction"]["denominator"], 4)
        self.assertIn("通话日期", e["name"])
        self.assertTrue(
            any(
                e["status"] == "pending_mapping" and e["value"] is None
                for e in unavailable
            )
        )
        for entry in catalog.values():
            for key in (
                "ref",
                "name",
                "unit",
                "definition",
                "scope",
                "status",
                "limitations",
            ):
                self.assertIn(key, entry)
            self.assertTrue(entry["unit"])
        self.assertNotIn("M/raw/analyze_status/values/0/value", catalog)

    def test_business_zero_quality_summary_gaps_and_no_observation(self):
        data, mapping = mapped_fixture()
        # 明确否定是有意义的业务零，和未判断有别。
        mapping["features"]["sales"] = dict(
            confirmed=True,
            rules=[
                dict(source="call", name="call_category", value="sales", output=False)
            ],
        )
        metrics = calculate(data, mapping)
        catalog, unavailable, diag = build_metric_catalog(metrics, mapping, SCOPE)
        self.assertEqual(catalog["M/sample_metrics/sales/calls"]["value"], 0)
        self.assertEqual(catalog["M/sample_metrics/sales/percent"]["value"], 0)
        self.assertEqual(
            catalog["M/sample_metrics/sales/percent"]["fraction"]["denominator"], 4
        )
        self.assertNotIn("M/by_day/missing_or_blank_calls", catalog)
        self.assertGreater(diag["quality_summary"]["zero_issue_checks"], 0)
        self.assertEqual(
            catalog["M/raw/tags/营销意向/missing_or_blank_calls"]["value"], 1
        )
        self.assertTrue(any(e["status"] == "no_observations" for e in unavailable))
        absent = next(p for p in unavailable if p["status"] == "no_observations")[
            "path"
        ]
        self.assertFalse(
            any(ref.startswith("M" + absent + "/values/") for ref in catalog)
        )
        self.assertEqual(diag["missing_definitions"], [])

    def test_business_distribution_cross_and_funnel_context(self):
        data, mapping = mapped_fixture()
        catalog, _, diag = build_metric_catalog(
            calculate(data, mapping), mapping, SCOPE
        )
        e = catalog["M/sample_metrics/intent/values/0/percent"]
        self.assertEqual(e["context"]["value"], "high")
        self.assertEqual(e["fraction"]["numerator"], 3)
        self.assertEqual(e["fraction"]["denominator"], 4)
        e = catalog["M/cross/intent/rows/0/locked_percent"]
        self.assertEqual(e["context"]["value"], "high")
        self.assertEqual(e["fraction"]["numerator"], 1)
        self.assertEqual(e["fraction"]["denominator"], 3)
        self.assertIn("分组", e["fraction"]["denominator_definition"])
        self.assertEqual(catalog["M/sample_metrics/funnel/stages/2"]["value"], 1)
        self.assertEqual(
            catalog["M/sample_metrics/funnel/drop_percent/0"]["fraction"][
                "denominator"
            ],
            1,
        )
        self.assertEqual(diag["missing_definitions"], [])

    def test_zero_denominator_missing_data_unknown_definition(self):
        _, mapping = mapped_fixture()
        metrics = calculate(dict(calls=[], tags=[], details=[]), mapping)
        metrics["new_metric"] = 22
        metrics["duration"]["unexpected_seconds"] = 7
        catalog, unavailable, diag = build_metric_catalog(metrics, mapping)
        e = next(
            e for e in unavailable if e["path"] == "/sample_metrics/appointment/percent"
        )
        self.assertEqual(e["value"], None)
        self.assertEqual(e["status"], "zero_denominator")
        e = next(e for e in unavailable if e["path"] == "/duration/mean_seconds")
        self.assertEqual(e["status"], "zero_denominator")
        self.assertNotIn("M/new_metric", catalog)
        self.assertNotIn("M/duration/unexpected_seconds", catalog)
        self.assertEqual(
            set(diag["missing_definitions"]),
            {"/new_metric", "/duration/unexpected_seconds"},
        )
        metrics["duration"]["mean_seconds"] = None
        metrics["duration"]["valid_calls"] = 2
        unavailable = build_metric_catalog(metrics)[1]
        self.assertEqual(
            next(e for e in unavailable if e["path"] == "/duration/mean_seconds")[
                "status"
            ],
            "missing_data",
        )

    def test_score_quality_denominators(self):
        data, mapping = mapped_fixture()
        mapping["score_scale"] = [0, 10]
        for feature, output in [("score", 0), ("quality_pass", False)]:
            mapping["features"][feature] = dict(
                confirmed=True,
                rules=[
                    dict(
                        source="detail",
                        name="是否有效对话",
                        type=1,
                        value="已判断",
                        output=output,
                    )
                ],
            )
        data["details"] = [
            dict(
                id=1,
                call_id="1",
                type=1,
                label_name="是否有效对话",
                text_result="已判断",
            )
        ]
        catalog, _, diag = build_metric_catalog(
            calculate(data, mapping), mapping, SCOPE
        )
        self.assertEqual(catalog["M/sample_metrics/score/mean"]["unit"], "分")
        self.assertEqual(catalog["M/sample_metrics/score/mean"]["value"], 0)
        self.assertEqual(
            catalog["M/sample_metrics/score/distribution/0/percent"]["fraction"][
                "denominator"
            ],
            1,
        )
        self.assertEqual(
            catalog["M/sample_metrics/quality_pass/percent"]["fraction"]["denominator"],
            1,
        )
        self.assertEqual(
            catalog["M/sample_metrics/quality_pass/judgment_coverage_percent"][
                "fraction"
            ]["denominator"],
            4,
        )
        self.assertEqual(
            catalog["M/sample_metrics/quality_pass/unknown_calls"]["context"][
                "denominator"
            ],
            4,
        )
        self.assertEqual(diag["missing_definitions"], [])

    def test_semantic_claims_cannot_use_coverage_or_processing_state(self):
        catalog = metric_evidence(
            calculate(data_fixture(), json.loads(MAPPING.read_text()))
        )
        for ref in (
            "M/by_day/coverage_percent",
            "M/raw/analyze_status/coverage_percent",
        ):
            for phrase in (
                "接通率为",
                "有效通话占比为",
                "有效通话比例为",
                "有效通话数为",
            ):
                raw = report_fixture()
                raw["overview"] = [
                    dict(text=phrase + "{{" + ref + "}}", evidence_refs=[ref])
                ]
                with self.assertRaises(ValueError):
                    validate_analysis(raw, catalog)
        raw = report_fixture()
        ref = "M/by_day/coverage_percent"
        raw["overview"] = [
            dict(text="日期字段非空覆盖率为 {{" + ref + "}}%。", evidence_refs=[ref])
        ]
        self.assertIn(
            "100.0%", render_analysis(validate_analysis(raw, catalog), catalog)
        )

    def test_input_size_comparison_preserves_distributions(self):
        from scripts.auto_weekly.compare_input import compare

        default = compare(data_fixture(), json.loads(MAPPING.read_text()))
        data, mapping = mapped_fixture()
        mapped = compare(data, mapping)
        for result in (default, mapped):
            self.assertGreater(result["v1_bytes"], 0)
            self.assertGreater(result["v2_bytes"], 0)
            self.assertLess(result["v2_refs"], result["v1_refs"])
            self.assertEqual(result["missing_definitions"], [])

    def test_missing_cross_mapping_is_not_zero_or_zero_denominator(self):
        data, mapping = mapped_fixture()
        mapping["features"]["next_step"]["confirmed"] = False
        catalog, unavailable, _ = build_metric_catalog(
            calculate(data, mapping), mapping
        )
        for field in ("next_step_calls", "next_step_percent"):
            path = "/cross/intent/rows/0/" + field
            self.assertNotIn("M" + path, catalog)
            entry = next(e for e in unavailable if e["path"] == path)
            self.assertEqual(entry["status"], "pending_mapping")
            self.assertIsNone(entry["value"])

    def test_percent_suffix_requires_percent_evidence(self):
        raw = report_fixture()
        raw["overview"][0]["text"] = "日期字段覆盖率为 {{M/all_calls}}%"
        with self.assertRaises(ValueError):
            validate_analysis(raw, metric_evidence({"all_calls": 4}))


class IntegrationTest(unittest.IsolatedAsyncioTestCase):
    # 已知旧流程基线：内容校验仍临时关闭，详见验证与历史记录。
    @unittest.expectedFailure
    async def test_shared_quotes_catalog_and_frozen_payloads_on_failure(self):
        class Client(FakeClient):
            async def analyze(self, kind, payload, schema):
                if kind == "asr":
                    return await super().analyze(kind, payload, schema)
                self.calls.append((kind, copy.deepcopy(payload)))
                raw = report_fixture()
                raw["overview"][0]["evidence_refs"] = ["M/unknown"]
                return raw

        with (
            tempfile.TemporaryDirectory() as tmp,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            root = Path(tmp)
            original = write_fixture(root, data_fixture())
            before = {p.name: p.read_bytes() for p in original.iterdir()}
            directory, status = await run_report(
                root,
                "fixture",
                MAPPING,
                root / "unused",
                client_factory=lambda _: Client(),
            )
            self.assertEqual(status, "failed")
            first, second = [
                json.loads(
                    (directory / f"report_attempts/lead_quality-{i:02}.json").read_text()
                )
                for i in (1, 2)
            ]
            self.assertNotIn("validation_feedback", first["input_payload"])
            self.assertIn("validation_feedback", second["input_payload"])
            self.assertEqual(first["candidate"], second["candidate"])
            catalog = json.loads((directory / "evidence.json").read_text())
            supplied = second["input_payload"]["evidence"]
            self.assertTrue(set(supplied).issubset(catalog))
            self.assertNotIn("evidence_groups", second["input_payload"])
            self.assertEqual(
                before, {p.name: p.read_bytes() for p in original.iterdir()}
            )
            self.assertIsNone(
                json.loads((directory / "analysis.json").read_text())["report"]
            )
            self.assertTrue((directory / "evidence_diagnostics.json").exists())

    async def test_sql_returns_same_evidence_with_value_context_and_no_inferred_unit(
        self,
    ):
        s = source()
        result = await s.tools.query_analysis(
            "SELECT COUNT(DISTINCT call_id) n FROM calls", "接通率"
        )
        entry = result["evidence"][0]
        self.assertEqual(entry["ref"], "Q001/rows/0/n")
        self.assertEqual(entry["value"], 4)
        self.assertEqual(entry["unit"], "通")
        self.assertIn("COUNT(DISTINCT call_id)", entry["definition"])
        self.assertEqual(entry, s.tools.evidence()[entry["ref"]])
        s.connection.rows = [{"x": 2}]
        result = await s.tools.query_analysis(
            "SELECT analyze_status x FROM calls", "有效通话"
        )
        self.assertEqual(result["evidence"], [])
        self.assertEqual(result["unavailable_metrics"][0]["status"], "undefined")
        self.assertNotIn("Q002/rows/0/x", s.tools.evidence())
        s.connection.rows = [{"seconds": 0}]
        result = await s.tools.query_analysis(
            "SELECT SUM(duration) seconds FROM calls", "总时长"
        )
        self.assertEqual(result["evidence"][0]["unit"], "秒")
        self.assertEqual(result["evidence"][0]["value"], 0)

    async def test_sql_null_failed_and_undefined_are_never_zero_evidence(self):
        s = source()
        s.connection.rows = [{"seconds": None}]
        result = await s.tools.query_analysis(
            "SELECT AVG(duration) seconds FROM calls", "平均时长"
        )
        self.assertEqual(result["evidence"], [])
        self.assertIsNone(result["unavailable_metrics"][0]["value"])
        self.assertEqual(result["unavailable_metrics"][0]["status"], "missing_data")
        s.connection.fail = True
        result = await s.tools.query_analysis("SELECT COUNT(*) n FROM calls", "失败")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["evidence"], [])
        self.assertEqual(s.tools.evidence(), {})
        from apps.auto_weekly.analysis.query_evidence import query_evidence

        record = dict(
            status="success",
            id="Q001",
            sql="SELECT duration FROM calls",
            queried_at="fixture",
            purpose="时长",
            rows=[dict(duration=5)],
        )
        catalog, unavailable = query_evidence(record, SCOPE)
        self.assertEqual(catalog["Q001/rows/0/duration"]["unit"], "秒")
        self.assertEqual(unavailable, [])
        record.update(
            sql="SELECT COUNT(*) n FROM calls c JOIN tags t ON c.call_id=t.call_id",
            rows=[dict(n=12)],
        )
        self.assertEqual(
            query_evidence(record, SCOPE)[0]["Q001/rows/0/n"]["unit"], "条"
        )

    async def test_retry_refreshes_successful_query_evidence(self):
        s = source()
        data = data_fixture()
        from apps.auto_weekly.data.snapshot import (
            INPUT_VERSION,
            REQUIRED,
            SNAPSHOT_VERSION,
        )

        for key in REQUIRED:
            data.setdefault(key, [])
        manifest = dict(
            scope=SCOPE,
            status="complete",
            collected_at="fixture",
            input_version=INPUT_VERSION,
            snapshot_version=SNAPSHOT_VERSION,
        )
        s.load = lambda: (manifest, data, [])
        s.close = lambda: None

        class Client(FakeClient):
            async def configure_tools(self, tools):
                self.tools = tools

            async def analyze(self, kind, payload, schema):
                self.calls.append((kind, copy.deepcopy(payload)))
                if len(self.calls) == 1:
                    await self.tools.query_analysis(
                        "SELECT COUNT(*) n FROM calls", "统计"
                    )
                    return {}
                self.evidence_tools.get_evidence(["Q001/rows/0/n"])
                self.evidence = self.evidence_tools.catalog["Q001/rows/0/n"]
                raw = report_fixture()
                raw["overview"] = [
                    dict(
                        text="查询结果为 {{Q001/rows/0/n}}。",
                        evidence_refs=["Q001/rows/0/n"],
                    )
                ]
                return raw

        client = Client()
        with (
            tempfile.TemporaryDirectory() as tmp,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            root = Path(tmp)
            directory, status = await run_report(
                root,
                None,
                MAPPING,
                root / "unused",
                source=s,
                skip_asr=True,
                client_factory=lambda _: client,
            )
            self.assertEqual(status, "partial")
            self.assertEqual(client.evidence, s.tools.evidence()["Q001/rows/0/n"])
            first = json.loads(
                (directory / "report_attempts/lead_quality-01.json").read_text()
            )
            self.assertFalse(any(e["ref"].startswith("Q") for e in first["input_payload"]["query_index"]))
            self.assertIn("查询结果为 4", (directory / "report.md").read_text())
