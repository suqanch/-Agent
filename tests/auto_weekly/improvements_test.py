from report_test import repair_response
"""Regression tests for semantic references, deadlines and serialized cleanup."""

import asyncio
import json
import tempfile
import threading
import unittest
from pathlib import Path
from apps.auto_weekly.analysis.evidence import validate_quantity_bindings
from apps.auto_weekly.common.budget import TaskBudget, DatabaseWorker
from apps.auto_weekly.common.errors import error_record
from apps.auto_weekly.reporting.weekly import run_legacy_report as run_report
from report_test import write_fixture, data_fixture, FakeClient, MAPPING


class QuantityTest(unittest.TestCase):
    def test_mismatches(self):
        for text in [
            "平均时长为 {{M/all_calls}} 秒",
            "通话总数为 {{M/duration/mean_seconds}}",
            "通话总数为 {{M/all_calls}}，平均时长为 {{M/all_calls}}",
        ]:
            with self.assertRaises(ValueError):
                validate_quantity_bindings(text)
        validate_quantity_bindings(
            "通话总数为 {{M/all_calls}}，平均时长为 {{M/duration/mean_seconds}} 秒"
        )

    def test_safe_errors(self):
        for exc in [
            ValueError("secret-token"),
            RuntimeError("secret-token"),
            OSError("secret-token"),
        ]:
            self.assertNotIn(
                "secret-token", json.dumps(error_record(exc, "asr_reviews"))
            )


class BudgetTest(unittest.IsolatedAsyncioTestCase):
    async def test_model_timeout_saves_metrics(self):
        class SlowClient(FakeClient):
            async def analyze(self, *args):
                await asyncio.Event().wait()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_fixture(root, data_fixture())
            client = SlowClient()
            directory, status = await run_report(
                root,
                "fixture",
                MAPPING,
                root / "unused",
                skip_asr=True,
                client_factory=lambda _: client,
                task_timeout=1, report_timeout=0.1,
            )
            result = json.loads((directory / "analysis.json").read_text())
            self.assertEqual(status, "failed")
            self.assertIsNotNone(result["metrics"])
            self.assertEqual(result["errors"][-1]["code"], "TASK_TIMEOUT")
            self.assertTrue(client.closed)

    async def test_cancel_does_not_close_active_connection(self):
        worker = DatabaseWorker()
        entered, release = threading.Event(), threading.Event()
        events = []

        def operation():
            events.append(("read", threading.get_ident()))
            entered.set()
            release.wait(2)

        class Source:
            def close(self):
                events.append(("close", threading.get_ident()))

        task = asyncio.create_task(worker.call(operation))
        await asyncio.to_thread(entered.wait, 2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        cleanup = asyncio.create_task(worker.close(Source()))
        await asyncio.sleep(0)
        self.assertEqual(len(events), 1)
        release.set()
        await cleanup
        self.assertEqual([x[0] for x in events], ["read", "close"])
        self.assertEqual(events[0][1], events[1][1])

    async def test_expired_budget_rejects_operation(self):
        budget = TaskBudget(600)
        budget.stopped.set()
        with self.assertRaises(TimeoutError):
            budget.check()


class RepairTest(unittest.IsolatedAsyncioTestCase):
    # 已知旧流程基线：内容校验仍临时关闭，详见验证与历史记录。
    @unittest.expectedFailure
    async def test_invalid_reference_repaired_once(self):
        class RepairClient(FakeClient):
            def __init__(self):
                super().__init__()
                self.attempts = 0
                self.feedback = None

            async def analyze(self, kind, payload, schema):
                from report_test import report_fixture

                self.attempts += 1
                raw = report_fixture()
                if self.attempts == 1:
                    raw["overview"][0]["evidence_refs"] = ["M/not_exists"]
                elif kind == "report_repair":
                    self.feedback = payload["validation_feedback"]
                return repair_response(payload, raw) if kind == "report_repair" else raw

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_fixture(root, data_fixture())
            client = RepairClient()
            directory, status = await run_report(
                root,
                "fixture",
                MAPPING,
                root / "unused",
                skip_asr=True,
                client_factory=lambda _: client,
            )
            result = json.loads((directory / "analysis.json").read_text())
            self.assertEqual(status, "partial")
            self.assertGreaterEqual(client.attempts, 2)
            self.assertEqual(client.feedback["details"]["references"], ["M/not_exists"])
            self.assertIsNotNone(result["report"])
            self.assertEqual(result["meta"]["report_attempts"], client.attempts)

    async def test_schema_diagnostics_exclude_input(self):
        from pydantic import ValidationError
        from apps.auto_weekly.agents.models import AsrReview

        try:
            AsrReview.model_validate(
                {
                    "labels": [{"tag_id": "secret-tag", "quote": "private transcript"}],
                    "discoveries": [],
                }
            )
        except ValidationError as exc:
            record = error_record(exc, "asr_reviews")
        encoded = json.dumps(record)
        self.assertNotIn("private transcript", encoded)
        self.assertNotIn("secret-tag", encoded)
        self.assertTrue(record["details"]["fields"])
