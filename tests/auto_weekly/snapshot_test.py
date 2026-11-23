"""Prepared verification only: not executed during this implementation stage."""
import builtins
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.auto_weekly.__main__ import main
from apps.auto_weekly.analysis.metrics import calculate, load_mapping
from apps.auto_weekly.data.snapshot import collect, read_snapshot, COLUMNS, write_json

SCOPE = {'tenant_id': 'one', 'account_id': None, 'industry': '汽车',
         'start_inclusive': '2026-10-26', 'end_exclusive': '2026-11-02', 'timezone': 'Asia/Shanghai'}


def call(i):
    return {'id': i, 'call_id': str(i), 'start_time': '2026-10-27T09:00:00',
            'duration': 600, 'call_category': 'sales', 'analyze_status': 2}


class FakeConnection:
    """Driver fixture with real fetchmany consumption and keyset page boundaries."""
    def __init__(self, count=1001, fail=False):
        self.rows = [call(i) for i in range(1, count + 1)]
        self.fail = fail
        self.params = []

    def cursor(self):
        owner = self
        class Cursor:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def execute(self, sql, params):
                owner.params.append(params)
                if owner.fail:
                    raise RuntimeError('credential-SHOULD-NOT-APPEAR')
                self.rows = []
                columns = []
                if 'SELECT m.id, m.call_id' in sql:
                    last, limit = params[-2], params[-1]
                    self.rows = [r for r in owner.rows if last is None or r['id'] > last][:limit]
                    columns = list(COLUMNS['calls'])
                elif 'SELECT t.id, t.call_id' in sql:
                    columns = list(COLUMNS['tags'])
                elif 'SELECT d.id, d.call_id' in sql:
                    columns = list(COLUMNS['details'])
                self.description = [(c,) for c in columns]
            def fetchmany(self, n):
                batch, self.rows = self.rows[:n], self.rows[n:]
                return batch
        return Cursor()


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.output = Path(self.tmp.name)
        self.directory = self.output / 'snapshots' / 'fixture'

    def collect(self, count=1001, fail=False):
        return collect(FakeConnection(count, fail), self.directory, SCOPE, {'database': 'fixture', 'endpoint_id': 'hash'})

    def test_full_pagination_and_no_overwrite(self):
        manifest = self.collect()
        self.assertEqual(manifest['status'], 'complete')
        self.assertEqual(manifest['datasets']['calls']['row_count'], 1001)
        _, datasets, issues = read_snapshot(self.directory.parent, 'fixture')
        self.assertEqual(len(datasets['calls']), 1001)
        self.assertEqual(issues, [])
        with self.assertRaises(FileExistsError):
            self.collect()

    def test_failure_not_complete_and_no_secret(self):
        manifest = self.collect(fail=True)
        self.assertEqual(manifest['status'], 'failed')
        _, datasets, issues = read_snapshot(self.directory.parent, 'fixture')
        self.assertTrue(issues)
        self.assertNotIn('calls', datasets)
        self.assertNotIn('credential-SHOULD-NOT-APPEAR', (self.directory / 'queries.jsonl').read_text())

    def test_missing_tampered_and_old_input(self):
        manifest = self.collect(2)
        (self.directory / 'tags.jsonl').unlink()
        with (self.directory / 'calls.jsonl').open('a') as out:
            out.write('{}\n')
        manifest['input_version'] = -1
        write_json(self.directory / 'manifest.json', manifest)
        _, datasets, issues = read_snapshot(self.directory.parent, 'fixture')
        self.assertNotIn('calls', datasets)
        self.assertNotIn('tags', datasets)
        self.assertTrue(any('不兼容' in issue for issue in issues))

    def test_new_collection_does_not_change_old_snapshot(self):
        self.collect(2)
        old_manifest, old_data, _ = read_snapshot(self.directory.parent, 'fixture')
        new_directory = self.directory.parent / 'new-fixture'
        collect(FakeConnection(3), new_directory, SCOPE, {'database': 'fixture', 'endpoint_id': 'hash'})
        again_manifest, again_data, _ = read_snapshot(self.directory.parent, 'fixture')
        self.assertEqual(old_manifest, again_manifest)
        self.assertEqual(old_data, again_data)
        self.assertEqual(len(read_snapshot(self.directory.parent, 'new-fixture')[1]['calls']), 3)

    def test_scope_must_match_and_traversal_rejected(self):
        self.collect(0)
        for scope in ({'tenant_id': 'other'}, {'account_id': 'other'}, {'end_exclusive': '2026-11-03'}):
            with self.assertRaises(ValueError):
                read_snapshot(self.directory.parent, 'fixture', scope)
        with self.assertRaises(ValueError):
            read_snapshot(self.directory.parent, '../fixture')

    def test_offline_reuse_no_imports_config_or_connector(self):
        self.collect(2)
        importer = builtins.__import__
        def guard(name, *args, **kwargs):
            if name in ('config', 'database', 'dotenv', 'pymysql') or name.startswith(('dotenv.', 'pymysql.')):
                raise AssertionError('offline tried credential/database import: ' + name)
            return importer(name, *args, **kwargs)
        with patch('builtins.__import__', side_effect=guard):
            for _ in range(2):
                self.assertEqual(main(['baseline', '--snapshot-id', 'fixture', '--output-dir', str(self.output),
                                       '--env-file', str(self.output / 'DOES_NOT_EXIST')]), 0)
        results = [json.loads(p.read_text()) for p in (self.output / 'runs').glob('*/analysis.json')]
        self.assertEqual(results[0]['metrics'], results[1]['metrics'])
        self.assertTrue(all(r['meta']['database_query_count'] == 0 for r in results))
        # Missing inputs are reported locally, never fetched from the DB.
        (self.directory / 'tags.jsonl').unlink()
        with patch('builtins.__import__', side_effect=guard):
            self.assertEqual(main(['baseline', '--snapshot-id', 'fixture', '--output-dir', str(self.output)]), 1)


class MetricsTest(unittest.TestCase):
    def fixture(self):
        datasets = {'calls': [call(i) for i in range(1, 5)], 'tags': [], 'details': []}
        config = json.loads(Path('apps/auto_weekly/resources/metric_mapping.json').read_text())
        # 旧版公式回归固定使用v1；不依赖当前默认v2配置。
        config = {"version": 1, "features": {"next_step": {"confirmed": False, "rules": []}}, "score_scale": None}
        def rules(name, source, field, pairs):
            config['features'][name] = {'confirmed': True, 'rules': [
                {'source': source, 'name': field, 'value': value, 'output': output} for value, output in pairs]}
        rules('business_valid', 'call', 'call_category', [('sales', True)])
        rules('intent', 'tag', '营销意向', [('强', 'high'), ('一般', 'medium')])
        rules('appointment_date', 'tag', '客户到店预约时间', [('日期', True), ('无日期', False)])
        rules('appointment_slot', 'tag', '客户到店预约时间', [('时段', True), ('无时段', False)])
        rules('customer_confirmed', 'tag', '客户是否同意到店看车', [('是', True), ('否', False)])
        rows = [('1', '营销意向', '强'), ('1', '营销意向', '强'), ('1', '客户到店预约时间', '日期'),
                ('1', '客户到店预约时间', '时段'), ('1', '客户是否同意到店看车', '是'),
                ('2', '营销意向', '强'), ('2', '客户到店预约时间', '时段'),
                ('2', '客户是否同意到店看车', '否'), ('3', '营销意向', '强'),
                ('4', '客户是否同意到店看车', '是')]
        datasets['tags'] = [dict(id=i, call_id=c, tag_name=n, tag_value=v) for i, (c,n,v) in enumerate(rows)]
        return datasets, config

    def test_no_double_count_nested_funnel_unknown_not_unlocked(self):
        datasets, config = self.fixture()
        result = calculate(datasets, config)
        stats = result['sample_metrics']
        self.assertEqual(stats['appointment']['calls'], 1)
        self.assertEqual(stats['high_unlocked']['calls'], 1)
        self.assertEqual(stats['high_unlocked']['unknown_calls'], 1)
        self.assertEqual(stats['funnel']['stages'], [1, 1, 1])
        self.assertEqual(stats['funnel']['non_nested']['slot_without_date'], 1)
        high = next(r for r in result['cross']['intent']['rows'] if r['value'] == 'high')
        self.assertEqual(high['calls'], 3)
        self.assertEqual(high['locked_calls'], 1)
        self.assertEqual(result['duration_bands']['values'][0]['value'], 'medium_150_600')

    def test_multi_details_do_not_multiply_calls(self):
        datasets, config = self.fixture()
        config['features']['next_step'] = {'confirmed': True, 'rules': [
            {'source':'detail','name':'是否有效对话','type':1,'value':'推进样本','output':True}]}
        datasets['details'] = [dict(id=i, call_id='1', type=1, label_name='是否有效对话', text_result='推进样本') for i in range(3)]
        result = calculate(datasets, config)
        self.assertEqual(result['sample_metrics']['next_step']['calls'], 1)
        self.assertEqual(next(r for r in result['cross']['intent']['rows'] if r['value']=='high')['next_step_calls'], 1)

    def test_unconfirmed_missing_conflicting_zero_denominator(self):
        datasets, config = self.fixture()
        config['features']['business_valid']['confirmed'] = False
        self.assertEqual(calculate(datasets, config)['sample_metrics']['status'], 'pending_mapping')
        config['features']['business_valid']['confirmed'] = True
        config['features']['intent']['rules'].append({'source':'tag','name':'营销意向','value':'强','output':'low'})
        result = calculate(datasets, config)
        self.assertEqual(result['coverage']['intent']['conflict_calls'], 3)
        empty = calculate({'calls': [], 'tags': [], 'details': []}, config)
        self.assertIsNone(empty['sample_metrics']['appointment']['percent'])
        self.assertEqual(empty['sample_metrics']['score']['status'], 'pending_mapping')

    def test_score_and_quality_only_judged_records(self):
        datasets, config = self.fixture()
        config['score_scale'] = [0, 10]
        config['features']['score'] = {'confirmed': True, 'rules': [
            {'source':'detail','name':'是否有效对话','type':1,'value':'评分样本','output':7}]}
        config['features']['quality_pass'] = {'confirmed': True, 'rules': [
            {'source':'detail','name':'是否有效对话','type':1,'value':'通过样本','output':True}]}
        datasets['details'] = [{'id':1,'call_id':'1','type':1,'label_name':'是否有效对话','text_result':'评分样本'},
                               {'id':2,'call_id':'2','type':1,'label_name':'是否有效对话','text_result':'通过样本'}]
        stats = calculate(datasets, config)['sample_metrics']
        self.assertEqual(stats['score']['mean'], 7)
        self.assertEqual(stats['score']['median'], 7)
        self.assertEqual(stats['score']['coverage_percent'], 25)
        self.assertEqual(stats['quality_pass']['denominator'], 1)
        self.assertEqual(stats['quality_pass']['unknown_calls'], 3)
