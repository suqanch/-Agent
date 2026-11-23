import json
import unittest
from apps.auto_weekly.reporting.html_report import render_html
from apps.auto_weekly.agents.react_log import ReactLog

class DisplayTest(unittest.TestCase):
    def test_escaped_tool_parameters_are_readable_and_redacted(self):
        lines=[]
        log=ReactLog('report',1,lines.append,secrets=('secret-key',))
        log.record('工具参数',dict(text=json.dumps({'text':'中文 secret-key'})))
        self.assertIn('中文',lines[0])
        self.assertNotIn('\\u',lines[0])
        self.assertNotIn('secret-key',lines[0])

    def test_legacy_success_and_failure_html(self):
        result=dict(meta=dict(status='failed',stage='report_analysis'),report=None,
                    diagnostics=dict(reasons=['校验失败<script>']),asr={},limitations=[])
        evidence={'M/all_calls':dict(kind='metric',value=90)}
        page=render_html(result,evidence)
        self.assertIn('校验失败&lt;script&gt;',page)
        self.assertIn('分析未完成',page)
        result['meta']['status']='success'
        result['report']=dict(overview=[dict(text='数量{{M/all_calls}}',evidence_refs=['M/all_calls'])],findings=[],recommendations=[],limitations=[])
        self.assertIn('数量90',render_html(result,evidence))
