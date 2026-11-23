"""章节视图、共享口径与只读取证的离线边界验证。"""
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import AsyncMock, patch

from apps.auto_weekly.agents.client import AnalysisClient
from apps.auto_weekly.agents.input_budget import InputBudget
from apps.auto_weekly.agents.models import ReportAnalysis
from apps.auto_weekly.analysis.evidence import metric_evidence
from apps.auto_weekly.reporting.section_context import EvidenceTools, compact_evidence, build_section_payload, fit_section_payload
from report_test import report_fixture


class EvidenceRetrievalTest(unittest.TestCase):
    def setUp(self):
        self.budget = InputBudget({})
        self.catalog = metric_evidence({'all_calls': 10})
        self.tools = EvidenceTools(self.catalog, {}, self.budget)

    def test_full_entry_roundtrip_and_scope_override(self):
        original = deepcopy(self.catalog)
        groups = compact_evidence(self.catalog, self.catalog, {})
        restored = {item['ref']: dict(group['shared'], **item) for group in groups for item in group['items']}
        for ref, entry in original.items():
            self.assertEqual(restored[ref]['value'], entry['value'])
            self.assertEqual(restored[ref]['definition'], entry['definition'])
        self.assertEqual(self.catalog, original)
        self.catalog['M/all_calls']['scope'] = {'industry': '特殊范围'}
        self.assertEqual(compact_evidence(self.catalog, self.catalog, {})[0]['items'][0]['scope'], {'industry': '特殊范围'})

    def test_unknown_duplicate_oversize_and_eight_limit(self):
        result = self.tools.get_evidence(['M/all_calls', 'M/all_calls', 'missing'])
        self.assertEqual(result['not_found'], ['missing'])
        self.assertEqual(len(result['evidence_sets'][0]['items']), 1)
        self.catalog['M/all_calls']['quote'] = '极长原话' * 10000
        result = self.tools.get_evidence(['M/all_calls'])
        self.assertEqual(result['not_returned'], ['M/all_calls'])
        self.assertFalse(result['evidence_sets'])
        result = self.tools.get_evidence([str(i) for i in range(12)])
        self.assertEqual(len(result['not_found']), 8)
        self.assertEqual(len(result['not_returned']), 4)
        json.loads(json.dumps(result, ensure_ascii=False))

    def test_search_pagination_and_live_catalog(self):
        self.assertEqual(self.tools.search_evidence('不存在')['results'], [])
        for i in range(10):
            self.catalog[f'Q/{i}'] = dict(self.catalog['M/all_calls'], ref=f'Q/{i}')
        first = self.tools.search_evidence('通话')
        self.assertEqual(len(first['results']), 8)
        self.assertIsNotNone(first['next_cursor'])
        self.assertTrue(self.tools.search_evidence('通话', cursor=first['next_cursor'])['results'])
        self.assertFalse(self.tools.seen)

    def test_irrelevant_mapping_and_audit_details_excluded(self):
        context = dict(catalog=self.catalog, scope={}, mapping={'features': {'intent': {'label': '意向', 'sources': [{'sql':'private.sql'}]}}}, asr={'reviews': []}, unavailable=[], limitations=[])
        payload = build_section_payload(context, 'appointment')
        self.assertNotIn('intent', payload['mapping'])
        self.assertNotIn('private.sql', json.dumps(payload))
        self.assertEqual(payload['payload_version'], 3)

    def test_large_section_moves_optional_evidence_out_of_context(self):
        template = deepcopy(self.catalog['M/all_calls'])
        for i in range(150):
            ref = f'M/sample_metrics/intent/{i}/calls'
            self.catalog[ref] = dict(template, ref=ref, name='意向通话数', context={'value':'待核对原始取值' * 250})
        context = dict(catalog=self.catalog, scope={}, mapping={'features': {}}, asr={'reviews': []}, unavailable=[], limitations=[])
        payload = build_section_payload(context, 'lead_quality')
        client = object.__new__(AnalysisClient)
        client.input_budget = self.budget
        before = deepcopy(payload)
        fitted = fit_section_payload(context, payload, client)
        self.assertLess(len(fitted['evidence_refs']), len(payload['evidence_refs']))
        self.assertEqual(payload, before)
        self.assertIn('M/all_calls', fitted['evidence_refs'])
        request = dict(prompt=client.report_prompt('report', fitted), payload=fitted, schema=ReportAnalysis.model_json_schema())
        self.assertLessEqual(self.budget.count(request), 12000)


class SectionAdapterTest(unittest.IsolatedAsyncioTestCase):
    async def test_actual_agent_uses_section_prompt_and_readonly_tools(self):
        from agentscope.model import ChatResponse
        from agentscope.message import ToolCallBlock
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp)/'.env'
            env.write_text('OPENAI_API_KEY=offline\n')
            with patch.dict('os.environ', {}, clear=True):
                client = AnalysisClient(env)
            try:
                tools = EvidenceTools(metric_evidence({'all_calls': 10}), {}, client.input_budget)
                await client.configure_evidence_tools(tools)
                client.model.count_tokens = AsyncMock(return_value=50)
                api = AsyncMock(side_effect=[ChatResponse(content=[ToolCallBlock(id='get', name='get_evidence', input=json.dumps({'ref_ids':['M/all_calls']}))], is_last=True), ChatResponse(content=[ToolCallBlock(id='x', name='GenerateStructuredOutput', input=json.dumps(report_fixture()))], is_last=True)])
                client.model._call_api = api
                request = client.prepare_report_request('report', {'section':'speech', 'payload_version':3}, ReportAnalysis)
                with patch.object(client, 'report_prompt', side_effect=AssertionError('发送时不得重新装配 prompt')):
                    await client.analyze_request(request)
                self.assertEqual(client.agents['report']._system_prompt, request.prompt)
                self.assertIn('M/all_calls', tools.seen)
                self.assertEqual(api.await_count, 2)
                self.assertIn('话术洞察', client.agents['report']._system_prompt)
                self.assertNotIn('evidence_groups 是唯一', client.agents['report']._system_prompt)
                self.assertGreater(client.last_budget['input_tokens'], 0)
            finally:
                await client.close()
