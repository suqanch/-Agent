"""分层抽样验收：仅虚构数据、SQLite 及离线模型，禁止真实服务。"""
import asyncio
import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from apps.auto_weekly.agents.models import DIMENSIONS
from apps.auto_weekly.analysis.asr import validate_review
from apps.auto_weekly.analysis.model_input import build_payload
from apps.auto_weekly.analysis.stratified import sampling_plan, sample_from_rows, summarize, summary_catalog
from apps.auto_weekly.common.budget import DatabaseWorker, TaskBudget
from apps.auto_weekly.reporting.cli import main
from apps.auto_weekly.reporting.context import ReportRun
from apps.auto_weekly.reporting.stages import prepare_asr
from apps.auto_weekly.reporting.stratified_review import review_strata
from apps.auto_weekly.reporting.weekly import run_legacy_report as run_report
from report_test import FakeClient, MAPPING, SCOPE, data_fixture, review_fixture, write_fixture
import asr_test


def fixture(groups=(("强", 25), ("弱", 15), ("待联系", 8), (None, 3), (("强", "弱"), 2))):
    data = dict(calls=[], tags=[], details=[], asr_tasks=[], asr_segments=[])
    for value, count in groups:
        for _ in range(count):
            i = len(data['calls']) + 1
            cid = str(i)
            data['calls'].append(dict(id=i, call_id=cid, start_time='2026-10-27T09:00:00', duration=600, call_category='sales', analyze_status=2))
            # 重复相同原值不变成多值层。
            for raw in (() if value is None else value if isinstance(value, tuple) else (value, value)):
                data['tags'].append(dict(id=len(data['tags']) + 1, call_id=cid, tag_name='营销意向', tag_value=raw))
            data['asr_tasks'].append(dict(call_id=cid, task_id='t'+cid, nonempty_segments=1, segment_count=1))
            data['asr_segments'].append(dict(id=i, call_id=cid, task_id='t'+cid, spk=0, begin=0, end=100, text='您好，我计划下个月买车，预算十五万元。'))
    return data


class ObservingClient(FakeClient):
    async def analyze(self, kind, payload, schema):
        response = await super().analyze(kind, payload, schema)
        if kind == 'asr':
            for record in response['reviews']:
                for item in record['labels']:
                    item.update(verdict='证据不足', explanation='原话不足以判断原标签', evidence=[])
                record['dimension_reviews'][0].update(status='有观察', description='事实：客户表达下个月买车；解释：有时间表达；假设：需后续确认计划。', evidence=[dict(segment_id=next(c for c in __import__('report_test').expand_asr_payload(payload)['calls'] if c['call_id']==record['call_id'])['segments'][0]['segment_id'], quote='我计划下个月买车')])
        return response


class PlanTest(unittest.TestCase):
    def test_original_values_auxiliary_exclusivity_seed_and_order(self):
        data = fixture()
        plan = sampling_plan(data, SCOPE)
        layers = plan['layers']
        self.assertEqual({(r['kind'],r['value']):r['candidate_calls'] for r in layers}, {('value','强'):25, ('value','弱'):15, ('value','待联系'):8, ('missing',None):3, ('multiple',None):2})
        ids = [c for r in layers for c in r['candidate_order']]
        self.assertEqual(len(ids), len(set(ids)))
        reversed_data = {k:list(reversed(v)) for k,v in data.items()}
        self.assertEqual(plan, sampling_plan(reversed_data, SCOPE))
        self.assertNotEqual([r['candidate_order'] for r in layers], [r['candidate_order'] for r in sampling_plan(data,SCOPE,seed=1)['layers']])
        special = sampling_plan(fixture((("意向缺失",1),(" 强 ",1),("强",1),(None,1))), SCOPE)
        self.assertEqual(len({r['stratum_id'] for r in special['layers']}), 5)

    def test_seven_dimensions_and_transcript_only_evidence(self):
        data = data_fixture()
        sample, reason = sample_from_rows(data,'1',[r for r in data['asr_segments'] if r['call_id']=='1'])
        self.assertIsNone(reason)
        raw = review_fixture(sample)
        validate_review(raw,sample)
        for change in ('missing','duplicate','empty_observation','label_quote','foreign_segment','invalid_status'):
            invalid = copy.deepcopy(raw)
            items = invalid['dimension_reviews']
            if change == 'missing': items.pop()
            if change == 'duplicate': items[-1] = items[0]
            if change == 'empty_observation': items[0].update(status='有观察')
            if change == 'label_quote': items[0].update(status='有观察',evidence=[dict(segment_id=sample['segments'][0]['segment_id'],quote='强')])
            if change == 'foreign_segment': items[0].update(status='有观察',evidence=[dict(segment_id='outside',quote='您好')])
            if change == 'invalid_status': items[0]['status']='无需求'
            with self.subTest(change=change), self.assertRaises(ValueError): validate_review(invalid,sample)

    def test_legacy_reviews_are_unavailable_not_zero(self):
        data=fixture((("强",1),))
        plan=sampling_plan(data,SCOPE)
        layer=next(r for r in plan['layers'] if r['kind']=='value')
        layer['rounds'][0]['selected_call_ids']=['1']
        summary=summarize(plan,[dict(call_id='1',status='success',review=dict(labels=[],discoveries=[]))])
        row=next(r for r in summary if r['stratum_id']==layer['stratum_id'] and r['round']==1)
        self.assertIsNone(row['dimension_status_counts'])
        self.assertEqual(row['dimensions_unavailable_calls'],1)
        self.assertFalse(any('/dimensions/' in k for k in summary_catalog(summary)))
        payload=build_payload(dict(meta=dict(scope=SCOPE),asr=dict(reviews=[dict(call_id='1',status='success',review=dict(labels=[],discoveries=[]))]),mapping={},limitations=[]),{},[],dict(quality_summary={}))
        self.assertEqual(payload['asr_findings'][0]['dimension_analysis_status'],'未执行维度分析')

    def test_cli_conflict_and_legacy_arguments(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            main(['report','--snapshot-id','fixture','--asr-mode','stratified','--asr-limit','10'])
        self.assertEqual(raised.exception.code,2)
        for args in (['--asr-per-layer','11'],['--asr-rounds','3']):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit): main(['report','--snapshot-id','fixture']+args)
        with patch('apps.auto_weekly.reporting.weekly.run_report',new=AsyncMock(return_value=(Path('/tmp/mock'),'success'))) as mocked, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(['report','--snapshot-id','fixture','--report-mode','legacy','--asr-limit','3']),0)
            self.assertEqual(mocked.call_args.kwargs['asr_limit'],3)
            self.assertIsNone(mocked.call_args.kwargs['asr_mode'])


class IntegrationTest(unittest.IsolatedAsyncioTestCase):
    async def run_fixture(self,data,client=None,asr=True,**kwargs):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        write_fixture(root,data,asr=asr)
        client=client or ObservingClient()
        with contextlib.redirect_stderr(io.StringIO()), patch('apps.auto_weekly.data.live.CompanySource',side_effect=AssertionError('must not connect')):
            path,status=await run_report(root,'fixture',MAPPING,root/'unused',client_factory=lambda _:client,**kwargs)
        return path,json.loads((path/'analysis.json').read_text()),client,status

    async def test_quotas_two_rounds_counts_payload_and_html(self):
        path,result,client,status=await self.run_fixture(fixture())
        self.assertNotEqual(status,'failed')
        plan=result['asr']['sampling']
        expected={'强':[10,10],'弱':[10,5],'待联系':[8,0],'意向缺失':[3,0],'意向多值待核对':[2,0]}
        for layer in plan['layers']:
            self.assertEqual([len(r['selected_call_ids']) for r in layer['rounds']],expected[layer['name']])
        reviews=result['asr']['reviews']
        self.assertEqual(len(reviews),48)
        self.assertEqual(len({r['call_id'] for r in reviews}),48)
        self.assertEqual(result['metrics']['all_calls'],53)
        for row in result['asr']['stratified_summary']:
            if row['success_calls']:
                self.assertEqual(row['dimension_denominator'],row['success_calls'])
                self.assertEqual(row['dimension_status_counts'][DIMENSIONS[0]]['有观察'],row['success_calls'])
                for counts in row['dimension_status_counts'].values():self.assertEqual(sum(counts.values()),row['dimension_denominator'])
            else:self.assertIsNone(row['dimension_status_counts'])
        for kind,payload in client.calls:
            if kind!='asr':continue
            self.assertLessEqual(len(__import__('report_test').expand_asr_payload(payload)['calls']),10)
            self.assertEqual(len({(c['sampling']['stratum_id'],c['sampling']['round']) for c in __import__('report_test').expand_asr_payload(payload)['calls']}),1)
        report_payload=next(p for k,p in client.calls if k=='report')
        self.assertEqual(report_payload['payload_version'],3)
        self.assertTrue(all(isinstance(q,str) for d in report_payload['observations'] for q in d['evidence_refs']))
        html=(path/'report.html').read_text()
        for text in ('分层抽样覆盖','维度分母','意向多值待核对','我计划下个月买车','sampling-coverage'):self.assertIn(text,html)
        self.assertNotRegex(html,r'<summary>通话 [^<]*stratum_id')
        audits=list((path/'asr_attempts').glob('*.json'))
        self.assertEqual(len(audits),sum(k=='asr' for k,p in client.calls))
        self.assertTrue(all(json.loads(p.read_text())['validation'] is not None for p in audits))
        self.assertEqual(json.loads((path/'asr_sampling.json').read_text()),plan)

    async def test_invalid_body_replacement_and_model_failure_no_resampling(self):
        data=fixture((("强",8),))
        order=next(r['candidate_order'] for r in sampling_plan(data,SCOPE,per_round=2)['layers'] if r['kind']=='value')
        for r in data['asr_segments']:
            if r['call_id']==order[0]:r['text']='字'*12001
            if r['call_id']==order[1]:r['begin']=None
        for r in data['asr_segments']:
            if r['call_id']==order[2]:r['task_id']=None
        path,result,client,_=await self.run_fixture(data,ObservingClient(fail_call=order[3]),asr_per_layer=2)
        layer=next(r for r in result['asr']['sampling']['layers'] if r['kind']=='value')
        self.assertEqual(layer['rounds'][0]['selected_call_ids'],order[3:5])
        self.assertEqual(layer['rounds'][1]['selected_call_ids'],order[5:7])
        requested=[[c['call_id'] for c in p['calls']] for k,p in client.calls if k=='asr']
        self.assertEqual(requested,[order[3:5],[order[3]],order[5:7]])
        self.assertEqual(result['asr']['coverage']['failed_calls'],1)
        self.assertEqual(len(layer['inspected']),7)
        self.assertEqual({r['reason'] for r in layer['inspected'] if r['status']=='skipped'}, {'正文超过 12000 字符，未截断','片段时间无效','任务标识缺失'})
        self.assertEqual(json.loads((path/'asr_attempts/attempt-0002.json').read_text())['validation'][0]['status'],'failed')

    async def test_missing_snapshot_asr_is_unknown_and_never_backfilled(self):
        data=fixture(((None,2),("强",2)))
        path,result,client,_=await self.run_fixture(data,asr=False)
        self.assertFalse(any(k=='asr' for k,p in client.calls))
        reasons=[r['reason'] for l in result['asr']['sampling']['layers'] for r in l['inspected']]
        self.assertEqual(set(reasons),{'未采集、无法判断'})
        self.assertEqual(result['asr']['coverage']['status'],'not_executed')
        self.assertTrue(all(r['dimension_status_counts'] is None for r in result['asr']['stratified_summary']))
        # 有 ASR 数据集但历史目录仅覆盖带标签通话，也不能把无目录记录解释成无转写。
        data['asr_tasks']=[r for r in data['asr_tasks'] if r['call_id'] not in ('1','2')]
        data['asr_segments']=[r for r in data['asr_segments'] if r['call_id'] not in ('1','2')]
        _,result,_,_=await self.run_fixture(data)
        missing=next(l for l in result['asr']['sampling']['layers'] if l['kind']=='missing')
        self.assertEqual({r['reason'] for r in missing['inspected']},{'未采集、无法判断'})

    async def test_timeout_preserves_first_round_and_pending_second(self):
        class WaitingClient(ObservingClient):
            async def analyze(self,kind,payload,schema):
                if kind=='asr' and any(c['sampling']['round']==2 for c in __import__('report_test').expand_asr_payload(payload)['calls']):
                    await asyncio.Event().wait()
                return await super().analyze(kind,payload,schema)
        path,result,_,status=await self.run_fixture(fixture((("强",4),)),WaitingClient(),asr_per_layer=2,task_timeout=0.4)
        self.assertEqual(status,'failed')
        self.assertEqual(len(result['asr']['reviews']),2)
        rows=[r for r in result['asr']['stratified_summary'] if r['kind']=='value']
        self.assertEqual([r['success_calls'] for r in rows],[2,0])
        self.assertEqual(rows[1]['pending_calls'],2)
        self.assertEqual(rows[1]['status'],'reviewing')
        self.assertEqual(json.loads((path/'asr_attempts/attempt-0002.json').read_text())['status'],'failed_or_interrupted')
        evidence=json.loads((path/'evidence.json').read_text())
        self.assertEqual(len([v for v in evidence.values() if v['kind']=='asr']),2)

    async def test_character_budget_splits_round_and_preserves_context(self):
        data=fixture((("强",5),))
        for r in data['asr_segments']:r['text']+='字'*(11999-len(r['text']))
        _,result,client,_=await self.run_fixture(data)
        calls=[p['calls'] for k,p in client.calls if k=='asr']
        self.assertEqual([len(b) for b in calls],[2,2,1])
        self.assertEqual({c['sampling']['round'] for b in calls for c in b},{1})
        self.assertEqual(sum(r['success_calls'] for r in result['asr']['stratified_summary']),5)

    async def test_database_worker_accepts_lazy_read(self):
        # 确保使用真实线程封装的无参 callable 接口，而不是 mock 掩盖参数不匹配。
        worker=DatabaseWorker()
        self.addCleanup(worker.executor.shutdown,wait=True)
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        data=fixture(((None,1),("弱",1)))
        segments=data.pop('asr_segments')
        class Source:
            def read_asr(self,cid,tid):return [r for r in segments if r['call_id']==cid and r['task_id']==tid]
        with contextlib.redirect_stderr(io.StringIO()):
            run=ReportRun(tmp.name,None,TaskBudget(600));self.addCleanup(run.log.close)
            run.meta['scope']=SCOPE
            prepare_asr(run,dict(asr_collection=True),data,10,False,None,mode='stratified')
            await review_strata(data,dict(asr_collection=True),ObservingClient(),run,Source(),worker)
        self.assertEqual(run.coverage['analyzed_calls'],2)


class CompanySqlTest(unittest.IsolatedAsyncioTestCase):
    async def test_directory_includes_untagged_calls_and_scope_is_enforced(self):
        from contextlib import contextmanager
        from apps.auto_weekly.data.live import CompanySource
        from apps.auto_weekly.common.definitions import TAGS
        fixture_test=asr_test.AsrTest();fixture_test.setUp();self.addCleanup(fixture_test.doCleanups)
        db=fixture_test.db
        @contextmanager
        def connection(*args):yield object()
        source=CompanySource(SCOPE,Path('unused'))
        # Use fixture scope matching its tenant/account/date restrictions.
        from asr_test import SCOPE as DB_SCOPE
        source.scope=DB_SCOPE
        queries=[]
        def read(sql,params):
            queries.append((sql,params))
            if 'COUNT(a.id)' in sql or 'FROM asr_result a' in sql:
                return [dict(r) for r in db.execute(sql.replace('%s','?'),params)]
            if 'SELECT m.id, m.call_id' in sql:return data_fixture()['calls']
            if 'SELECT t.id, t.call_id' in sql:
                return [dict(id=r['id'],call_id=r['call_id'],tag_name=r['tag_name'],tag_value=r['tag_value']) for r in db.execute('SELECT rowid id,* FROM call_tag_detail') if r['call_id'] in ('1','2','3','4') and r['tag_name'] in TAGS]
            return []
        source.read=read
        with patch('apps.auto_weekly.common.config.load_config',return_value={}),patch('apps.auto_weekly.data.database.connect',connection):
            manifest,data,_=source.load()
            self.addCleanup(source.close)
        self.assertEqual({r['call_id'] for r in data['asr_tasks']},{'1','2','3','4'})
        self.assertEqual(data['asr_segments'],[])
        self.assertFalse(any('FROM asr_result a' in sql for sql,p in queries))
        class InlineWorker:
            async def call(self,fn):return fn()
        class Client(FakeClient):
            async def analyze(self,kind,payload,schema):
                self.calls.append((kind,payload))
                return dict(reviews=[dict(call_id=c['call_id'],task_id=c['task_id'],labels=[],discoveries=[],dimension_reviews=[dict(dimension=d,status='证据不足',description='本段不足',evidence=[]) for d in DIMENSIONS]) for c in __import__('report_test').expand_asr_payload(payload)['calls']])
        with tempfile.TemporaryDirectory() as tmp,contextlib.redirect_stderr(io.StringIO()):
            run=ReportRun(tmp,None,TaskBudget(600));self.addCleanup(run.log.close)
            run.meta['scope']=DB_SCOPE
            prepare_asr(run,manifest,data,10,False,source,mode='stratified')
            await review_strata(data,manifest,Client(),run,source,InlineWorker())
            self.assertEqual({r['call_id'] for r in run.result['asr']['reviews']},{'1','2','3'})
            self.assertEqual({r['call_id']:r['sampling']['kind'] for r in run.result['asr']['reviews']}, {'1':'value','2':'missing','3':'missing'})
        bodies=[(sql,p) for sql,p in queries if 'FROM asr_result a' in sql]
        self.assertEqual(len(bodies),4)
        for sql,params in bodies:
            self.assertIn('a.call_id=%s AND a.task_id=%s',sql)
            self.assertNotIn('EXISTS',sql)
            self.assertEqual(params[:5],('one','2026-10-26','2026-11-02','汽车','dealer'))


if __name__=='__main__':unittest.main()
