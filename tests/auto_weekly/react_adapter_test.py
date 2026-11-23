"""真实 Agent + 离线传输：可见事件、局部修复角色及输入预算均不丢失。"""
import asyncio
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from apps.auto_weekly.agents.client import AnalysisClient, load_model_config
from apps.auto_weekly.agents.models import ReportAnalysis
from apps.auto_weekly.agents.react_log import ReactLog
from apps.auto_weekly.analysis.evidence import collect_analysis_errors, metric_evidence, validate_analysis
from apps.auto_weekly.reporting.repair import ReportPatch, build_repair
from report_test import report_fixture


class AdapterTest(unittest.IsolatedAsyncioTestCase):
    async def test_real_agent_traces_initial_and_repair_with_budget(self):
        from agentscope.model import ChatResponse
        from agentscope.message import ToolCallBlock
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);env=root/'.env';env.write_text('OPENAI_API_KEY=private-key\n')
            lines=[]
            with patch.dict('os.environ',{},clear=True):client=AnalysisClient(env)
            self.assertTrue(client.model.stream)
            client.configure_logging(SimpleNamespace(emit=lines.append),root)
            client.model.count_tokens=AsyncMock(return_value=50)
            patch_value=dict(replacements=[dict(group='overview',index=0,replacement=report_fixture()['overview'][0])])
            api=AsyncMock(side_effect=[ChatResponse(content=[ToolCallBlock(id='first',name='GenerateStructuredOutput',input=json.dumps(report_fixture()))],is_last=True),ChatResponse(content=[ToolCallBlock(id='repair',name='GenerateStructuredOutput',input=json.dumps(patch_value))],is_last=True)])
            client.model._call_api=api
            try:
                result=await client.analyze('report',dict(metrics={}),ReportAnalysis)
                self.assertEqual(result,report_fixture())
                repaired=await client.analyze('report_repair',dict(targets=[]),ReportPatch)
                self.assertEqual(repaired,patch_value)
                self.assertIs(client.model._call_api,api)
                self.assertTrue(all(c.kwargs['max_completion_tokens']==client.input_budget.reserve for c in api.await_args_list))
                self.assertGreater(client.last_budget['input_tokens'],0)
                events=[json.loads(line) for line in (root/'react.jsonl').read_text().splitlines()]
                self.assertEqual({r['agent'] for r in events},{'report','report_repair'})
                for label in ('LLM开始','LLM结束','计划调用工具','工具参数','工具结果','模型结构化输出','调用结束'):self.assertIn(label,{e['event'] for e in events})
                self.assertTrue(any('模型结构化输出' in line for line in lines))
                self.assertNotIn('private-key',(root/'react.jsonl').read_text())
            finally:await client.close()

    async def test_budget_exception_restores_transport_and_flushes_trace(self):
        from agentscope.model import ChatResponse
        from agentscope.message import ToolCallBlock
        from apps.auto_weekly.agents.input_budget import InputBudgetError
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);env=root/'.env';env.write_text('OPENAI_API_KEY=private-key\n')
            with patch.dict('os.environ',{},clear=True):client=AnalysisClient(env)
            client.configure_logging(SimpleNamespace(emit=lambda _:None),root)
            client.model.count_tokens=AsyncMock(return_value=50)
            api=AsyncMock(return_value=ChatResponse(content=[ToolCallBlock(id='x',name='GenerateStructuredOutput',input=json.dumps(report_fixture()))],is_last=True))
            client.model._call_api=api
            client.input_budget.limit=0
            try:
                with self.assertRaises(InputBudgetError):await client.analyze('report',{},ReportAnalysis)
                self.assertIs(client.model._call_api,api)
                api.assert_not_awaited()
                self.assertIn('failed_or_cancelled',(root/'react.jsonl').read_text())
            finally:await client.close()

    async def test_cancel_keeps_public_partial_output(self):
        from react_log_test import event
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);env=root/'.env';env.write_text('OPENAI_API_KEY=private-key\n')
            with patch.dict('os.environ',{},clear=True):client=AnalysisClient(env)
            client.configure_logging(SimpleNamespace(emit=lambda _:None),root)
            entered=asyncio.Event()
            async def waiting(*args,**kwargs):
                yield event('MODEL_CALL_START',model_name='fixture')
                yield event('TEXT_BLOCK_DELTA',block_id='partial',delta='公开的未完成回复')
                entered.set()
                await asyncio.Event().wait()
            client.agents['report'].reply_stream=waiting
            original=client.model._call_api
            task=asyncio.create_task(client.analyze('report',{},ReportAnalysis))
            try:
                await asyncio.wait_for(entered.wait(),1)
                self.assertNotIn('公开的未完成回复',(root/'react.jsonl').read_text())
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):await task
                self.assertEqual(client.model._call_api,original)
                self.assertIn('未闭合',(root/'react.jsonl').read_text())
                self.assertIn('公开的未完成回复',(root/'react.jsonl').read_text())
            finally:
                task.cancel();await asyncio.gather(task,return_exceptions=True);await client.close()


class DiagnosticTest(unittest.TestCase):
    def test_percent_suffix_and_invalid_units(self):
        catalog=metric_evidence(dict(raw=dict(call_category=dict(denominator=20,nonempty_calls=20,coverage_percent=100,missing_or_blank_calls=0,blank_only_calls=0,values=[dict(value="sales",calls=12,percent=60)])),all_calls=20))
        draft=report_fixture();draft['overview']=[dict(text='分布为 {{M/raw/call_category/values/0/percent}}%。',evidence_refs=['M/raw/call_category/values/0/percent'])]
        validate_analysis(draft,catalog)
        for text,ref in (('分布为 {{M/all_calls}}%。','M/all_calls'),('仅1通（{{M/all_calls}}）。','M/all_calls'),('占比为 12%。','M/raw/call_category/values/0/percent')):
            draft['overview']=[dict(text=text,evidence_refs=[ref])]
            self.assertTrue(collect_analysis_errors(draft,catalog))

    def test_repair_checks_explain_hidden_errors_without_editing(self):
        draft=report_fixture()
        draft['overview']=[dict(text='仅1通（{{M/raw/tags/客户到店预约时间/nonempty_calls}}）；原话 {{A/quote}}；占比 12%。',evidence_refs=['M/missing'])]
        catalog=metric_evidence(dict(raw=dict(tags={'客户到店预约时间':dict(nonempty_calls=1)})))
        catalog['A/quote']=dict(kind='asr',quote='原话')
        errors=collect_analysis_errors(draft,catalog)
        payload=build_repair(draft,errors,dict(scope={},mapping={},limitations=[]),catalog)
        checks=payload['targets'][0]['repair_checks']
        self.assertEqual(checks['unknown_references'],['M/missing'])
        self.assertEqual(checks['non_numeric_placeholders'],['A/quote'])
        self.assertEqual([r['literal'] for r in checks['literal_quantities']],['1','12','%'])
        self.assertEqual(len(checks['placeholders_missing_from_evidence_refs']),2)
        self.assertEqual(payload['targets'][0]['original'],draft['overview'][0])

    def test_stream_config_and_terminal_failure_independent_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);env=root/'.env';env.write_text('OPENAI_API_KEY=key\nOPENAI_STREAM=false\n')
            self.assertFalse(load_model_config(env)['stream'])
            env.write_text('OPENAI_API_KEY=key\nOPENAI_STREAM=bad\n')
            with self.assertRaises(ValueError):load_model_config(env)
            def broken(_):raise OSError('closed')
            trace=ReactLog('asr',1,broken,root/'react.jsonl')
            trace.record('模型结构化输出',dict(reviews=[]))
            self.assertIn('模型结构化输出',(root/'react.jsonl').read_text())

    def test_split_secret_is_redacted_before_public_chunk(self):
        from react_log_test import event
        with tempfile.TemporaryDirectory() as tmp:
            lines=[];trace=ReactLog('report',1,lines.append,Path(tmp)/'react.jsonl',('private-key',))
            trace.event(event('TEXT_BLOCK_DELTA',block_id='b',delta='开头 private'))
            trace.last_chunk.clear()
            trace.event(event('TEXT_BLOCK_DELTA',block_id='b',delta='-key 结尾'))
            trace.event(event('TEXT_BLOCK_END',block_id='b',text='开头 private-key 结尾'))
            self.assertNotIn('private','\n'.join(lines))
            self.assertIn('[REDACTED]','\n'.join(lines))
