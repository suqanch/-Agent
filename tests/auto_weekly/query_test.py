"""No real DB or model: compiler boundaries, budgets, and actual Agent tool loop."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from apps.auto_weekly.agents.query_tools import compile_query, QueryTools
from apps.auto_weekly.agents.client import AnalysisClient
from apps.auto_weekly.agents.models import ReportAnalysis
from apps.auto_weekly.reporting.weekly import run_legacy_report as run_report
from report_test import data_fixture, report_fixture, FakeClient, SCOPE


class Cursor:
    def __init__(self, owner):self.owner=owner
    def __enter__(self):return self
    def __exit__(self,*args):return False
    def execute(self,sql,params):
        self.owner.executions.append((sql,params))
        if self.owner.fail:raise RuntimeError('SECRET')
    def fetchmany(self,size):return self.owner.rows[:size]


class Connection:
    def __init__(self):self.executions=[];self.rows=[{'n':4}];self.fail=False;self.open=True
    def cursor(self):return Cursor(self)


def source():
    value=SimpleNamespace(scope=SCOPE,mapping={},connection=Connection(),count=0,
                          incomplete=False,disconnected=False,checkpoint=None)
    value.tools=QueryTools(value)
    return value


class QueryTest(unittest.IsolatedAsyncioTestCase):
    def test_attack_rejection(self):
        for sql in ['DELETE FROM calls', 'SELECT * FROM calls', 'SELECT caller_no FROM calls',
                    'SELECT COUNT(*) FROM other.calls', 'SELECT COUNT(*) FROM calls; SELECT 1',
                    'SELECT SLEEP(1) FROM calls', 'SELECT LOAD_FILE("/etc/passwd") FROM calls',
                    'SELECT @x FROM calls', 'SELECT COUNT(*) FROM calls FOR UPDATE',
                    'SELECT COUNT(*) INTO OUTFILE "/tmp/x" FROM calls',
                    'WITH x AS (SELECT * FROM calls) SELECT * FROM x',
                    'SELECT COUNT(*) FROM calls UNION SELECT COUNT(*) FROM tags',
                    'SELECT COUNT(*) FROM (SELECT * FROM calls) x',
                    'SELECT COUNT(*) FROM calls /* bypass */']:
            with self.subTest(sql=sql), self.assertRaises(Exception):compile_query(sql,SCOPE)

    def test_scope_and_percent_binding(self):
        sql,params,limit=compile_query("SELECT COUNT(DISTINCT c.call_id) n FROM calls c JOIN tags t ON c.call_id=t.call_id WHERE t.tag_value LIKE '%强%' OR 1=1",SCOPE)
        self.assertEqual(sql.count('m.tenant_id=%s'),2)
        self.assertEqual(params.count(SCOPE['tenant_id']),2)
        self.assertIn("LIKE '%%强%%'",sql)
        self.assertIn('LIMIT 201',sql)
        self.assertEqual(limit,200)

    def test_compiled_query_really_scopes_all_tables(self):
        import sqlite3
        from apps.auto_weekly.agents.query_tools import FIELDS
        db=sqlite3.connect(':memory:')
        try:
            db.execute('CREATE TABLE call_record_analyze_result ('+','.join('`'+f+'` TEXT' for f in FIELDS['calls'])+', tenant_id TEXT)')
            db.execute('CREATE TABLE call_tag_detail (id INTEGER, call_id TEXT, tag_name TEXT, tag_value TEXT)')
            for tenant,cid,day in [('fixture','yes','2026-10-27'),('other','no','2026-10-27'),('fixture','old','2025-01-01')]:
                db.execute('INSERT INTO call_record_analyze_result (call_id,tenant_id,start_time,industry) VALUES (?,?,?,?)',(cid,tenant,day,'汽车'))
                db.execute('INSERT INTO call_tag_detail VALUES (1,?,?,?)',(cid,'营销意向','强'))
            query,params,_=compile_query('SELECT COUNT(DISTINCT c.call_id) n FROM calls c JOIN tags t ON c.call_id=t.call_id WHERE 1=1 OR 2=2',SCOPE)
            self.assertEqual(db.execute(query.replace('%s','?'),params).fetchone()[0],1)
        finally:db.close()

    def test_company_source_only_reads_selected_asr(self):
        from apps.auto_weekly.data.live import CompanySource
        from contextlib import contextmanager
        data=data_fixture();calls=[]
        @contextmanager
        def connection(*args):yield object()
        source=CompanySource(SCOPE,Path('unused'),asr_limit=1)
        def read(sql,params):
            calls.append((sql,params))
            if 'COUNT(a.id)' in sql:return data['asr_tasks']
            if 'FROM asr_result a' in sql:return [r for r in data['asr_segments'] if r['call_id']=='1']
            if 'SELECT m.id, m.call_id' in sql:return data['calls']
            if 'SELECT t.id, t.call_id' in sql:return data['tags']
            return []
        source.read=read
        with patch('apps.auto_weekly.common.config.load_config',return_value={}),patch('apps.auto_weekly.data.database.connect',connection):
            try:manifest,result,_=source.load()
            finally:source.close()
        segments=[(sql,p) for sql,p in calls if 'FROM asr_result a' in sql]
        self.assertEqual(len(segments),1)
        self.assertIn('a.call_id IN (%s)',segments[0][0])
        self.assertEqual({r['call_id'] for r in result['asr_segments']},{'1'})
        self.assertFalse(any('knowledge_' in sql or 'qa_' in sql for sql,p in calls))

    async def test_budget_truncation_failure_and_evidence(self):
        s=source();t=s.tools
        r=await t.query_analysis('SELECT COUNT(*) n FROM calls','统计')
        self.assertEqual(r['status'],'success')
        self.assertEqual(t.evidence()['Q001/rows/0/n']['value'],4)
        s.connection.rows=[{'n':i} for i in range(201)]
        self.assertEqual((await t.query_analysis('SELECT id FROM calls','过大'))['status'],'truncated')
        self.assertNotIn('Q002/rows/0/n',t.evidence())
        s.connection.fail=True
        self.assertEqual((await t.query_analysis('SELECT COUNT(*) FROM calls','失败'))['status'],'failed')
        for _ in range(3):await t.query_analysis('DELETE FROM calls','拒绝')
        self.assertEqual(len(t.records),6)
        self.assertEqual((await t.query_analysis('SELECT COUNT(*) FROM calls','超额'))['remaining'],0)
        self.assertNotIn('SECRET',json.dumps(t.records))
        self.assertEqual(len(s.connection.executions),3)

    async def test_real_agent_query_then_report(self):
        from agentscope.model import ChatResponse
        from agentscope.message import ToolCallBlock
        with tempfile.TemporaryDirectory() as tmp:
            env=Path(tmp)/'.env';env.write_text('OPENAI_API_KEY=fixture\n')
            with patch.dict('os.environ',{},clear=True):client=AnalysisClient(env)
            s=source()
            await client.configure_tools(s.tools)
            client.configure_logging(SimpleNamespace(emit=lambda _: None), Path(tmp))
            report=report_fixture()
            report['overview']=[dict(text='查询数为 {{Q001/rows/0/n}}。',evidence_refs=['Q001/rows/0/n'])]
            client.model.count_tokens=AsyncMock(return_value=50)
            client.model._call_api=AsyncMock(side_effect=[
                ChatResponse(content=[ToolCallBlock(id='query',name='query_analysis',input=json.dumps(dict(sql='SELECT COUNT(*) n FROM calls',purpose='统计')))],is_last=True),
                ChatResponse(content=[ToolCallBlock(id='final',name='GenerateStructuredOutput',input=json.dumps(report))],is_last=True)])
            try:
                result=await client.analyze('report',{'metrics':{}},ReportAnalysis)
                self.assertEqual(result,report)
                self.assertEqual(s.tools.records[0]['status'],'success')
                self.assertEqual(client.model._call_api.await_count,2)
                trace = (Path(tmp)/'react.jsonl').read_text()
                events = [json.loads(line) for line in trace.splitlines()]
                self.assertEqual(sum(e['event']=='LLM开始' for e in events),2)
                self.assertIn('query_analysis',trace)
                self.assertIn('GenerateStructuredOutput',trace)
                self.assertIn('工具结果',trace)
            finally:await client.close()

    async def test_live_orchestration_no_snapshot_read(self):
        from apps.auto_weekly.data.snapshot import INPUT_VERSION,SNAPSHOT_VERSION,REQUIRED
        s=source();s.closed=False
        data=data_fixture()
        for key in REQUIRED:data.setdefault(key,[])
        manifest=dict(scope=SCOPE,status='complete',collected_at='now',input_version=INPUT_VERSION,snapshot_version=SNAPSHOT_VERSION)
        s.load=lambda:(manifest,data,[])
        def close():s.closed=True
        s.close=close
        class Client(FakeClient):
            async def configure_tools(self,tools):self.tools=tools
            async def analyze(self,kind,payload,schema):
                if kind=='report' and not self.tools.records:await self.tools.query_analysis('SELECT COUNT(*) n FROM calls','统计')
                return await super().analyze(kind,payload,schema)
        with tempfile.TemporaryDirectory() as tmp, patch('apps.auto_weekly.data.snapshot.read_snapshot',side_effect=AssertionError('local read')):
            p,status=await run_report(Path(tmp),None,Path('apps/auto_weekly/resources/metric_mapping.json'),Path('unused'),source=s,client_factory=lambda _:Client(),skip_asr=True)
            result=json.loads((p/'analysis.json').read_text())
            self.assertEqual(result['meta']['source'],'company_database')
            self.assertEqual(result['meta']['database_query_count'],1)
            self.assertEqual(result['queries'][0]['status'],'success')
            self.assertEqual({f.name for f in p.iterdir()},{'analysis.json','report.md','report.html','run.log','mapping.json','evidence.json','evidence_diagnostics.json','report_attempts','asr_sampling.json'})
            self.assertTrue(s.closed)
