"""主流程注册时机与不可变请求的回归验证。"""
import contextlib
import io
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from apps.auto_weekly.agents.client import AnalysisClient
from apps.auto_weekly.agents.models import ReportAnalysis
from apps.auto_weekly.reporting.sections import refresh_generation_payload
from apps.auto_weekly.reporting.weekly import run_legacy_report as run_report
from report_test import FakeClient, MAPPING, data_fixture, write_fixture


class ExplicitFlowTest(unittest.IsolatedAsyncioTestCase):
    async def test_asr_then_register_once_then_all_chapters(self):
        events = []
        class Client(FakeClient):
            async def configure_evidence_tools(self, store):
                events.append('register_evidence')
                await super().configure_evidence_tools(store)

            async def analyze(self, kind, payload, schema):
                events.append(kind)
                return await super().analyze(kind, payload, schema)

        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            root = Path(tmp)
            write_fixture(root, data_fixture())
            client = Client()
            directory, status = await run_report(root, 'fixture', MAPPING, root/'unused', client_factory=lambda _: client)
            self.assertNotEqual(status, 'failed')
            self.assertEqual(events.count('register_evidence'), 1)
            self.assertLess(max(i for i,e in enumerate(events) if e == 'asr'), events.index('register_evidence'))
            self.assertLess(events.index('register_evidence'), events.index('report'))
            for path in (directory/'report_attempts').glob('*.json'):
                record = json.loads(path.read_text())
                self.assertEqual(record['input_prompt'], client.report_prompt('report', record['input_payload']))
                self.assertEqual(record['output_schema']['title'], 'ReportAnalysis')

    async def test_prepare_failure_does_not_reuse_previous_output(self):
        from apps.auto_weekly.agents.input_budget import InputBudgetError
        class Client(FakeClient):
            async def configure_evidence_tools(self, store):
                await super().configure_evidence_tools(store)
                self.last_report_output = {'stale': '上一章输出'}

            def prepare_report_input(self, kind, payload, schema):
                raise InputBudgetError('报告输入超过 Token 预算')

        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            root = Path(tmp)
            write_fixture(root, data_fixture())
            client = Client()
            directory, status = await run_report(root, 'fixture', MAPPING, root/'unused', skip_asr=True, client_factory=lambda _: client)
            self.assertEqual(status, 'failed')
            record = json.loads(next((directory/'report_attempts').glob('*.json')).read_text())
            self.assertIsNone(record['output'])
            self.assertFalse(record['output_available'])
            self.assertEqual(client.calls, [])

    def test_request_and_query_refresh_leave_base_unchanged(self):
        client = FakeClient()
        payload = {'section':'summary', 'scope':{}, 'evidence_refs':['M/all_calls']}
        before = deepcopy(payload)
        current, refs = refresh_generation_payload(None, None, payload)
        current['evidence_refs'].append('M/other')
        self.assertEqual(payload, before)
        self.assertEqual(refs, set())
        request = AnalysisClient.prepare_report_request(client, 'report', payload, ReportAnalysis)
        payload['evidence_refs'].clear()
        self.assertEqual(request.provided_refs, frozenset(['M/all_calls']))
        self.assertEqual(request.payload, before)
