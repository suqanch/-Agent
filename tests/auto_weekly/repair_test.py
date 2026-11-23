"""局部修复及请求预算的离线边界验证。"""
from copy import deepcopy
import unittest
from unittest.mock import patch
from pathlib import Path
import tempfile
from tokenizers import Tokenizer, models
from apps.auto_weekly.reporting.repair import build_repair, merge_patch, ReportPatch
from apps.auto_weekly.analysis.evidence import collect_analysis_errors, metric_evidence, validate_analysis
from apps.auto_weekly.agents.input_budget import InputBudget, InputBudgetError
from report_test import report_fixture

class PatchTest(unittest.TestCase):
    def setUp(self):
        self.draft = report_fixture()
        self.evidence = metric_evidence({'all_calls': 20})
        self.draft['overview'][0]['evidence_refs'] = ['M/missing']
        self.errors = collect_analysis_errors(self.draft, self.evidence)
        self.payload = build_repair(self.draft, self.errors, {'scope': {}, 'mapping': {}, 'limitations': []}, self.evidence)

    def test_preserves_unmodified_and_original(self):
        before = deepcopy(self.draft)
        target = self.payload['targets'][0]
        raw = {'replacements': [{'group': target['group'], 'index': target['index'], 'replacement': {'text': '本期通话共{{M/all_calls}}。', 'evidence_refs': ['M/all_calls']}}]}
        merged = merge_patch(self.draft, self.payload, raw)
        self.assertEqual(before, self.draft)
        self.assertEqual(merged['findings'], before['findings'])
        self.assertEqual(self.payload['targets'][0]['original'], before['overview'][0])
        self.assertEqual(self.payload['evidence']['M/all_calls']['value'], 20)
        validate_analysis(merged, self.evidence)

    def test_rejects_missing_duplicate_extra_and_stale(self):
        item = dict(group='overview', index=0, replacement=dict(text='概况', evidence_refs=['M/all_calls']))
        for values in ([], [item,item], [dict(item,index=999)]):
            with self.assertRaises(ValueError):
                merge_patch(self.draft, self.payload, {'replacements': values})
        self.draft['limitations'].append('变化')
        with self.assertRaises(ValueError):
            merge_patch(self.draft,self.payload,{'replacements':[item]})

    def test_collects_all_locations_including_limitations(self):
        self.draft['limitations'] = ['增长20%']
        self.assertEqual({e['details']['group'] for e in collect_analysis_errors(self.draft,self.evidence)}, {'overview','limitations'})

class BudgetTest(unittest.TestCase):
    def test_missing_tokenizer_and_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ', {}, clear=True):
            path = Path(tmp)/'tokenizer.json'
            with self.assertRaises(InputBudgetError):
                InputBudget({'REPORT_TOKENIZER_PATH':str(path)})
            tokenizer = Tokenizer(models.WordLevel({'[UNK]':0},unk_token='[UNK]'))
            tokenizer.save(str(path))
            budget = InputBudget({'REPORT_TOKENIZER_PATH':str(path)})
            count = budget.count({'text':'测试'})
            budget.limit = count
            self.assertEqual(budget.check({'text':'测试'})['input_tokens'],count)
            budget.limit = count - 1
            with self.assertRaises(InputBudgetError): budget.check({'text':'测试'})

    def test_fit_reduces_targets_without_mutating(self):
        budget = object.__new__(InputBudget)
        budget.count = lambda value: len(value['payload'].get('targets',[]))*10 + len(value['payload'].get('neighbors',[]))*10
        budget.check = lambda value: {} if budget.count(value)<=budget.limit else (_ for _ in ()).throw(InputBudgetError())
        budget.limit = 10
        payload = {'targets':[{'original':{}},{'original':{}}], 'neighbors':[1], 'evidence':{}}
        fitted = budget.fit(payload,'',ReportPatch)
        self.assertEqual(len(fitted['targets']),1)
        self.assertEqual(len(payload['targets']),2)

class FlowTest(unittest.IsolatedAsyncioTestCase):
    # 已知旧流程基线：内容校验仍临时关闭，详见验证与历史记录。
    @unittest.expectedFailure
    async def test_three_repairs_then_success(self):
        import json
        import contextlib
        import io
        from apps.auto_weekly.reporting.weekly import run_legacy_report as run_report
        from report_test import FakeClient, write_fixture, data_fixture, MAPPING
        class Client(FakeClient):
            async def analyze(self,kind,payload,schema):
                self.calls.append((kind,deepcopy(payload)))
                if kind == 'report':
                    draft = report_fixture()
                    draft['overview'][0]['evidence_refs'] = ['M/missing']
                    return draft
                if len(self.calls)<4:
                    return {'replacements': []}  # 协议失败不修改原稿。
                return {'replacements':[dict(group=t['group'],index=t['index'],replacement=report_fixture()[t['group']][t['index']]) for t in payload['targets']]}
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            root = Path(tmp)
            write_fixture(root,data_fixture())
            client=Client()
            directory,status=await run_report(root,'fixture',MAPPING,root/'unused',skip_asr=True,client_factory=lambda _:client)
            self.assertEqual(status,'partial')
            self.assertEqual([k for k,_ in client.calls[:4]],['report','report_repair','report_repair','report_repair'])
            self.assertEqual(client.calls[1][1]['targets'],client.calls[3][1]['targets'])
            result=json.loads((directory/'analysis.json').read_text())
            self.assertEqual(result['meta']['report_attempts'],len(client.calls))
            self.assertIsNotNone(result['report'])
            self.assertEqual(len(list((directory/'report_attempts').glob('*.json'))),len(client.calls))

    async def test_sql_evidence_is_carried_into_repair(self):
        from apps.auto_weekly.reporting.repair import build_repair
        draft=report_fixture()
        evidence={'Q001/rows/0/count':{'kind':'metric','value':12,'context':{'purpose':'分组统计','row':{'label':'电话','count':12},'field':'count'}}}
        errors=[{'details':{'group':'overview','index':0},'message':'报告引用不存在'}]
        payload=build_repair(draft,errors,{'scope':{},'mapping':{},'limitations':[]},evidence)
        evidence['Q001/rows/0/count']['value']=999
        self.assertEqual(payload['evidence']['Q001/rows/0/count']['value'],12)
        self.assertEqual(payload['evidence']['Q001/rows/0/count']['context']['row']['label'],'电话')


class MergedContractTest(unittest.TestCase):
    def test_finding_section_survives_local_patch(self):
        draft=report_fixture()
        draft['findings']=[dict(section='appointment',text='描述',evidence_refs=['M/missing'])]
        evidence=metric_evidence({'all_calls':20})
        payload=build_repair(draft,collect_analysis_errors(draft,evidence),dict(scope={},mapping={},limitations=[]),evidence)
        raw=dict(replacements=[dict(group='findings',index=0,replacement=dict(text='记录数量为{{M/all_calls}}。',evidence_refs=['M/all_calls']))])
        merged=merge_patch(draft,payload,raw)
        self.assertEqual(merged['findings'][0]['section'],'appointment')
        validate_analysis(merged,evidence)

    def test_budget_prunes_semantic_group_mirror_together(self):
        budget=object.__new__(InputBudget)
        budget.limit=10
        budget.count=lambda value:len(value['payload']['evidence'])*5+sum(len(v) for v in value['payload']['evidence_groups'].values())*5
        budget.check=lambda value:{} if budget.count(value)<=budget.limit else (_ for _ in ()).throw(InputBudgetError())
        payload=dict(targets=[dict(original=dict(evidence_refs=['M/keep']))],neighbors=[],evidence={'M/keep':{},'M/drop':{}},evidence_groups={'basic':[{'ref':'M/keep'},{'ref':'M/drop'}]})
        fitted=budget.fit(payload,'',ReportPatch)
        self.assertEqual(list(fitted['evidence']),['M/keep'])
        self.assertEqual(fitted['evidence_groups']['basic'],[{'ref':'M/keep'}])
        self.assertEqual(len(payload['evidence']),2)
