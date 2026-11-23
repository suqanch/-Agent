"""Offline report acceptance: real manifests, deterministic fixtures, no network."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from apps.auto_weekly.data import snapshot
from apps.auto_weekly.agents.client import AnalysisClient, load_model_config
from apps.auto_weekly.agents.models import DIMENSIONS
from apps.auto_weekly.analysis.asr import select_samples, validate_review
from apps.auto_weekly.analysis.evidence import metric_evidence, validate_analysis
from apps.auto_weekly.reporting.weekly import run_legacy_report as run_report

MAPPING = Path('apps/auto_weekly/resources/metric_mapping.json')
SCOPE = {'tenant_id': 'fixture', 'account_id': None, 'industry': '汽车',
         'start_inclusive': '2026-10-26', 'end_exclusive': '2026-11-02', 'timezone': 'Asia/Shanghai'}


def data_fixture():
    return {'calls': [dict(id=i, call_id=str(i), start_time='2026-10-27T09:00:00',
                           duration=600, call_category='sales', analyze_status=2) for i in range(1, 5)],
            'tags': [dict(id=i, call_id=str(i), tag_name='营销意向', tag_value='强') for i in range(1, 5)],
            'details': [],
            'asr_tasks': [dict(call_id=str(i), task_id='task', segment_count=2, nonempty_segments=2)
                          for i in range(1, 5)],
            'asr_segments': [dict(id=i * 10 + j, call_id=str(i), task_id='task', spk=j,
                                  begin=20 if j == 1 else 0, end=30, text='我想了解车型' if j == 1 else '您好')
                             for i in range(1, 5) for j in (1, 2)]}


def review_fixture(sample):
    return {'labels': [dict(tag_id=t['tag_id'], verdict='支持', explanation='原话支持标签',
                            evidence=[dict(segment_id=sample['segments'][0]['segment_id'], quote='您好')])
                       for t in sample['tags']], 'discoveries': [],
            'dimension_reviews': [dict(dimension=d, status='本段未观察到', description='本段没有可定位的相关原话，不代表业务未发生', evidence=[]) for d in DIMENSIONS]}


def report_fixture():
    return {'overview': [{'text': '范围内通话数为 {{M/all_calls}}。', 'evidence_refs': ['M/all_calls']}],
            'findings': [], 'recommendations': [], 'limitations': []}


def expand_asr_payload(payload):
    payload = copy.deepcopy(payload)
    for call in payload.get('calls', []):
        if 'transcript' in call:
            call['segments'] = [dict(segment_id=row[0], spk=row[1], text=row[2]) for row in (json.loads(line) for line in call['transcript'].splitlines())]
            call['sampling'] = payload.get('request_context', {}).get('sampling', {})
    return payload


class FakeClient:
    def __init__(self, fail_call=None, invalid_report=False):
        from apps.auto_weekly.agents.input_budget import InputBudget
        self.input_budget = InputBudget({})
        self.last_budget = {}
        self.closed = False
        self.calls = []
        self.fail_call = fail_call
        self.invalid_report = invalid_report

    def prepare_report_request(self, kind, payload, schema):
        from apps.auto_weekly.agents.client import AnalysisClient
        return AnalysisClient.prepare_report_request(self, kind, payload, schema)

    def report_prompt(self, kind, payload):
        return AnalysisClient.report_prompt(self, kind, payload)

    async def analyze_request(self, request):
        return await self.analyze(request.kind, request.payload, request.schema)

    async def configure_evidence_tools(self, store):
        self.evidence_tools = store

    def prepare_report_input(self, kind, payload, schema):
        return payload

    async def analyze(self, kind, payload, schema):
        if kind == 'asr':
            payload = expand_asr_payload(payload)
        self.calls.append((kind, payload))
        if kind == 'asr':
            return {'reviews': [dict(call_id=c['call_id'], task_id=c['task_id'], **review_fixture(c))
                                for c in payload['calls'] if c['call_id'] != self.fail_call]}
        result = {} if self.invalid_report else report_fixture()
        return repair_response(payload, result) if kind == 'report_repair' and result else result

    async def close(self):
        self.closed = True


def write_fixture(root, data, asr=True, scope=None):
    directory = root / 'snapshots' / 'fixture'
    directory.mkdir(parents=True)
    manifest = {'snapshot_id': 'fixture', 'snapshot_version': 1, 'input_version': 1,
                'status': 'complete', 'collected_at': '2026-11-02T09:00:00+08:00',
                'source_digest': snapshot.fingerprint(), 'scope': scope or SCOPE, 'datasets': {}}
    names = list(snapshot.REQUIRED) + (list(snapshot.ASR_DATASETS) if asr else [])
    if asr:
        manifest['asr_collection'] = {'task_selection': 'all_tasks_separate'}
    for name in names:
        content = ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in data.get(name, []))
        (directory / (name + '.jsonl')).write_text(content, encoding='utf-8')
        manifest['datasets'][name] = {'file': name + '.jsonl', 'sha256': hashlib.sha256(content.encode()).hexdigest(),
                                       'row_count': len(data.get(name, [])), 'columns': snapshot.COLUMNS.get(name, []),
                                       'status': 'complete'}
    snapshot.write_json(directory / 'manifest.json', manifest)
    return directory


class SamplingTest(unittest.TestCase):
    def test_sort_limit_and_tag_filter(self):
        data = data_fixture()
        data['tags'][3]['tag_value'] = ' '
        data['tags'][2]['tag_name'] = '不允许'
        samples, coverage = select_samples(data, 1)
        self.assertEqual([s['call_id'] for s in samples], ['1'])
        self.assertEqual([s['id'] for s in samples[0]['segments']], [12, 11])
        self.assertEqual(coverage['candidate_calls'], 2)
        self.assertEqual(coverage['skipped'], [{'call_id': '2', 'reason': '超过样本数量上限'}])

    def test_multiple_tasks_missing_and_overlong(self):
        data = data_fixture()
        data['asr_tasks'].append(dict(call_id='1', task_id='other'))
        data['asr_segments'][2]['text'] = '字' * 12001
        data['asr_segments'] = [r for r in data['asr_segments'] if r['call_id'] != '3']
        samples, coverage = select_samples(data, 10)
        self.assertEqual([s['call_id'] for s in samples], ['1', '4'])
        reasons = {r['call_id']: r['reason'] for r in coverage['skipped']}
        self.assertIn('12000', reasons['2'])
        self.assertEqual(reasons['3'], '无非空 ASR 正文')

    def test_quote_validation(self):
        sample = select_samples(data_fixture(), 1)[0][0]
        result = validate_review(review_fixture(sample), sample)
        evidence = result['labels'][0]['evidence'][0]
        self.assertEqual((evidence['spk'], evidence['begin'], evidence['task_id']), (2, 0, 'task'))
        for change in ({'segment_id': '999'}, {'quote': '伪造'}, {'quote': ' '}):
            raw = review_fixture(sample)
            raw['labels'][0]['evidence'][0].update(change)
            with self.assertRaises(ValueError):
                validate_review(raw, sample)
        for field, value in [('call_id', 'other'), ('task_id', 'other')]:
            invalid_sample = copy.deepcopy(sample)
            invalid_sample['segments'][0][field] = value
            with self.assertRaises(ValueError):
                validate_review(review_fixture(sample), invalid_sample)
        for labels in ([], review_fixture(sample)['labels'] * 2):
            with self.assertRaises(ValueError):
                validate_review(dict(labels=labels, discoveries=[]), sample)

    def test_report_refs_numeric_and_pending_guard(self):
        catalog = metric_evidence({'all_calls': 4, 'intent': {'status': 'pending_mapping', 'percent': 99}})
        self.assertNotIn('M/intent/percent', catalog)
        for text, refs in [('总数 999', ['M/all_calls']), ('环比增长', ['M/all_calls']),
                           ('{{M/missing}}', ['M/all_calls']), ('总数', ['M/missing']), ('意向率较高', ['M/all_calls']),
                           ('预约率明确', ['M/all_calls'])]:
            raw = report_fixture()
            raw['overview'] = [dict(text=text, evidence_refs=refs)]
            with self.assertRaises(ValueError):
                validate_analysis(raw, catalog)
        self.assertEqual(validate_analysis(report_fixture(), catalog), report_fixture())


class ReportTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.client = FakeClient()
        self.created = []

    def factory(self, path):
        self.created.append(path)
        return self.client

    async def run_report(self, **kwargs):
        return await run_report(self.root, 'fixture', MAPPING, self.root / '.env',
                                client_factory=self.factory, **kwargs)

    async def test_old_snapshot_report_partial_and_original_untouched(self):
        original = write_fixture(self.root, data_fixture(), asr=False)
        before = {p.name: p.read_bytes() for p in original.iterdir()}
        directory, status = await self.run_report()
        self.assertEqual(status, 'partial')
        report = json.loads((directory / 'analysis.json').read_text())
        self.assertEqual(report['asr']['coverage']['status'], 'not_executed')
        self.assertEqual(self.client.calls[0][0], 'report')
        self.assertTrue(self.client.closed)
        self.assertIn('通话数为 4', (directory / 'report.md').read_text())
        self.assertIn('待确认', (directory / 'report.md').read_text())
        self.assertEqual(before, {p.name: p.read_bytes() for p in original.iterdir()})

    async def test_failure_isolation_and_credential_safety(self):
        write_fixture(self.root, data_fixture())
        self.client.fail_call = '1'
        directory, status = await self.run_report(asr_limit=2)
        self.assertEqual(status, 'partial')
        records = json.loads((directory / 'analysis.json').read_text())['asr']['reviews']
        self.assertEqual([r['status'] for r in records], ['failed', 'success'])
        report = json.loads((directory / 'analysis.json').read_text())
        self.assertEqual(report['asr']['coverage']['analyzed_calls'], 1)
        self.assertEqual(report['asr']['coverage']['unanalyzed_calls'], 3)
        self.assertEqual([[c['call_id'] for c in p['calls']] for k,p in self.client.calls if k == 'asr'], [['1','2'], ['1']])
        self.assertTrue(self.client.closed)
        self.assertFalse(any('SECRET' in p.read_text() for p in directory.rglob('*') if p.is_file()))

    async def test_incomplete_report_fields_preserve_evidence_and_close(self):
        write_fixture(self.root, data_fixture())
        self.client.invalid_report = True
        directory, status = await self.run_report(asr_limit=1)
        self.assertEqual(status, 'partial')
        self.assertIsNotNone(json.loads((directory / 'analysis.json').read_text())['metrics'])
        self.assertEqual({p.name for p in directory.iterdir()}, {'analysis.json', 'report.md', 'report.html', 'run.log', 'mapping.json', 'evidence.json', 'evidence_diagnostics.json', 'report_attempts', 'asr_attempts'})
        self.assertTrue(self.client.closed)
        self.assertIsNotNone(json.loads((directory / 'analysis.json').read_text())['report'])

    async def test_corrupt_snapshot_never_constructs_client(self):
        original = write_fixture(self.root, data_fixture())
        (original / 'calls.jsonl').write_text('{}\n')
        directory, status = await self.run_report()
        self.assertEqual(status, 'failed')
        self.assertEqual(self.created, [])
        self.assertIsNone(json.loads((directory / 'analysis.json').read_text())['metrics'])

    async def test_missing_snapshot_never_constructs_client(self):
        _, status = await self.run_report()
        self.assertEqual(status, 'failed')
        self.assertEqual(self.created, [])

    async def test_range_and_skip_asr(self):
        write_fixture(self.root, data_fixture(), scope=dict(SCOPE, industry=None, start_inclusive='2026-10-01'))
        directory, _ = await self.run_report(skip_asr=True)
        report = json.loads((directory / 'analysis.json').read_text())
        self.assertEqual(report['meta']['title'], '周期分析报告')
        self.assertTrue(all(k == 'report' for k, p in self.client.calls))
        self.assertEqual(report['asr']['coverage']['reason'], '用户跳过 ASR')

    async def test_empty_mapping_cannot_claim_business_readiness(self):
        write_fixture(self.root, data_fixture())
        mapping = self.root / 'mapping.json'
        mapping.write_text('{"version": 1, "features": {}}')
        directory, status = await run_report(self.root, 'fixture', mapping, self.root / '.env', client_factory=self.factory)
        self.assertEqual(status, 'partial')
        self.assertEqual(json.loads((directory / 'analysis.json').read_text())['asr']['coverage']['analyzed_calls'], 4)

    async def test_model_config_failure_keeps_baseline(self):
        write_fixture(self.root, data_fixture())
        def fail(path):
            raise ValueError('SECRET')
        directory, status = await run_report(self.root, 'fixture', MAPPING, self.root / '.env', client_factory=fail)
        self.assertEqual(status, 'failed')
        self.assertIsNotNone(json.loads((directory / 'analysis.json').read_text())['metrics'])
        self.assertNotIn('SECRET', (directory / 'analysis.json').read_text())

    async def test_invalid_version_and_collection_status_block_model(self):
        original = write_fixture(self.root, data_fixture())
        path = original / 'manifest.json'
        source = json.loads(path.read_text())
        for patch_values in ({'status': 'failed'}, {'snapshot_version': 999}, {'input_version': 999}):
            snapshot.write_json(path, dict(source, **patch_values))
            _, status = await self.run_report()
            self.assertEqual(status, 'failed')
            self.assertEqual(self.created, [])

    async def test_no_database_import_and_scope_mismatch(self):
        import builtins
        write_fixture(self.root, data_fixture(), asr=False)
        original_import = builtins.__import__
        def guarded(name, *args, **kwargs):
            if name in ('pymysql', 'apps.auto_weekly.data.database', 'apps.auto_weekly.common.config'):
                raise AssertionError('database access attempted')
            return original_import(name, *args, **kwargs)
        with patch('builtins.__import__', side_effect=guarded):
            _, status = await self.run_report()
        self.assertEqual(status, 'partial')
        self.created.clear()
        _, status = await self.run_report(requested_scope={'tenant_id': 'other'})
        self.assertEqual(status, 'failed')
        self.assertEqual(self.created, [])

    async def test_close_failure_marks_failed(self):
        write_fixture(self.root, data_fixture(), asr=False)
        self.client.close = AsyncMock(side_effect=RuntimeError('SECRET'))
        directory, status = await self.run_report()
        self.assertEqual(status, 'failed')
        self.client.close.assert_awaited_once()
        self.assertNotIn('SECRET', (directory / 'report.md').read_text())

    async def test_batch_limits_and_single_request_for_short_calls(self):
        from apps.auto_weekly.reporting.weekly import batches
        samples = select_samples(data_fixture(), 10)[0]
        self.assertEqual([len(b) for b in batches(samples)], [4])
        long = copy.deepcopy(samples)
        for sample in long:
            sample['segments'] = [dict(sample['segments'][0], text='字' * 12000)]
        self.assertEqual([len(b) for b in batches(long)], [2, 2])
        self.assertEqual([len(b) for b in batches(samples * 3)], [10, 2])
        write_fixture(self.root, data_fixture())
        directory, _ = await self.run_report()
        self.assertEqual(len([1 for k,p in self.client.calls if k == 'asr']), 1)
        payload = [p for k,p in self.client.calls if k == 'report'][0]
        self.assertNotIn('metrics', payload)
        self.assertEqual(payload['payload_version'], 3)
        self.assertIn('evidence_sets', payload)
        self.assertNotIn('evidence', payload)
        self.assertNotIn('asr_coverage', payload)
        self.assertEqual({p.name for p in directory.iterdir()}, {'analysis.json', 'report.md', 'report.html', 'run.log', 'mapping.json', 'evidence.json', 'evidence_diagnostics.json', 'report_attempts', 'asr_attempts', 'asr_sampling.json'})

    async def test_duplicate_and_wrong_quote_retry_only_affected_calls(self):
        write_fixture(self.root, data_fixture())
        original = self.client.analyze
        async def analyze(kind, payload, schema):
            output = await original(kind, payload, schema)
            if kind == 'asr':
                output['reviews'].append(copy.deepcopy(output['reviews'][0]))
            return output
        self.client.analyze = analyze
        directory, _ = await self.run_report(asr_limit=2)
        records = json.loads((directory / 'analysis.json').read_text())['asr']['reviews']
        self.assertEqual([r['status'] for r in records], ['failed','success'])
        self.assertEqual([[c['call_id'] for c in p['calls']] for k,p in self.client.calls if k == 'asr'], [['1','2'], ['1']])

    async def test_agent_adapter_real_structured_interface_and_context_isolation(self):
        # Real Agent and OpenAIChatModel, with only the transport mocked.
        from agentscope.model import ChatResponse
        from agentscope.message import ToolCallBlock
        from apps.auto_weekly.agents.models import ReportAnalysis
        env = self.root / '.env'
        env.write_text('OPENAI_API_KEY=fixture-key\nMYSQL_PORT=not-a-port\n')
        with patch.dict('os.environ', {}, clear=True):
            client = AnalysisClient(env)
        transport = AsyncMock()
        client.model._call_api = transport
        client.model.count_tokens = AsyncMock(return_value=50)
        close = AsyncMock(wraps=client.model.client.close)
        client.model.client.close = close
        try:
            for i in range(2):
                transport.return_value = ChatResponse(content=[ToolCallBlock(
                    id='structured', name='GenerateStructuredOutput', input=json.dumps(report_fixture()))], is_last=True)
                result = await client.analyze('report', {'evidence': {}}, ReportAnalysis)
                self.assertEqual(result, report_fixture())
            self.assertEqual(transport.await_count, 2)
            self.assertEqual(set(client.agents), {'report', 'report_repair'})
            first, second = transport.await_args_list
            self.assertEqual(len(first.kwargs['messages']), len(second.kwargs['messages']))
        finally:
            await client.close()
        close.assert_awaited_once()
        self.assertEqual(load_model_config(env)['model'], 'Qwen3-235B-A22B-Private')


if __name__ == '__main__':
    unittest.main()


def repair_response(payload, draft):
    return {"replacements": [dict(group=t["group"], index=t["index"],
        replacement=draft[t["group"]][t["index"]]) for t in payload["targets"]]}
