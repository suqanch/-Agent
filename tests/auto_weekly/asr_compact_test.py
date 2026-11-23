"""紧凑 ASR 输入、预检及服务端错误的离线回归。"""
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from openai import APIError

from apps.auto_weekly.agents.preflight import probe
from apps.auto_weekly.common.errors import error_record, model_error_details
from apps.auto_weekly.reporting.asr_input import compact_call
from report_test import data_fixture
from apps.auto_weekly.analysis.asr import select_samples


class CompactTest(unittest.TestCase):
    def test_transcript_roundtrip_newlines_and_local_metadata(self):
        sample = select_samples(data_fixture(), 1)[0][0]
        sample['segments'][0]['text'] = '原话\n[999] "不是新片段"'
        original = deepcopy(sample)
        result = compact_call(sample)
        rows = [json.loads(line) for line in result['transcript'].splitlines()]
        self.assertEqual(len(rows), len(sample['segments']))
        self.assertEqual(rows[0][2], sample['segments'][0]['text'])
        self.assertNotIn('segments', result)
        self.assertNotIn('task_ids', result)
        self.assertEqual(sample, original)
        self.assertEqual(result['call_id'], sample['call_id'])

    def test_api_error_whitelist_and_key_redaction(self):
        key = 'private-test-key'
        exc = APIError('backend failed ' + key, request=httpx.Request('POST','https://example.com', headers={'Authorization':'Bearer '+key}), body={'code':'BackendFailure','message':'failed '+key,'request_id':'req-123','prompt':'private transcript'})
        details = model_error_details(exc)
        self.assertEqual(details['code'], 'BackendFailure')
        self.assertEqual(details['request_id'], 'req-123')
        self.assertNotIn(key, json.dumps(details))
        self.assertNotIn('private transcript', json.dumps(details))
        self.assertIn('provider_error', error_record(exc,'asr_reviews')['details'])


class PreflightTest(unittest.IsolatedAsyncioTestCase):
    async def test_uses_config_stream_and_closes_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp)/'.env'
            env.write_text('OPENAI_API_KEY=offline\nOPENAI_MODEL=test-model\nOPENAI_STREAM=true\n')
            model = SimpleNamespace(client=SimpleNamespace(close=AsyncMock()))
            agent = SimpleNamespace(reply=AsyncMock(return_value=SimpleNamespace(finished_reason='completed', structured_output={'status':'ok'})))
            with patch('agentscope.model.OpenAIChatModel',return_value=model) as factory, patch('agentscope.agent.Agent',return_value=agent):
                result = await probe(env)
            self.assertEqual(result['status'], 'success')
            self.assertTrue(factory.call_args.kwargs['stream'])
            self.assertEqual(factory.call_args.kwargs['model'],'test-model')
            self.assertEqual(factory.call_args.kwargs['max_retries'],0)
            model.client.close.assert_awaited_once()

    async def test_stream_error_is_preserved_and_cleanup_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            env=Path(tmp)/'.env'
            env.write_text('OPENAI_API_KEY=offline-secret\n')
            exc=APIError('server offline-secret',request=httpx.Request('POST','https://example.com'),body={'code':'StreamError','message':'server offline-secret'})
            model=SimpleNamespace(client=SimpleNamespace(close=AsyncMock()))
            agent=SimpleNamespace(reply=AsyncMock(side_effect=exc))
            with patch('agentscope.model.OpenAIChatModel',return_value=model), patch('agentscope.agent.Agent',return_value=agent):
                with self.assertRaises(APIError):
                    await probe(env)
            record=error_record(exc,'model_preflight')
            self.assertEqual(record['details']['provider_error']['code'],'StreamError')
            self.assertNotIn('offline-secret',json.dumps(record))
            model.client.close.assert_awaited_once()


class ShellPreflightTest(unittest.TestCase):
    def test_preflight_failure_stops_before_snapshot_and_passes_env(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root/'scripts/auto_weekly'
            directory.mkdir(parents=True)
            script = directory/'run.sh'
            script.write_text(Path('scripts/auto_weekly/run.sh').read_text())
            python = root/'.venv/bin/python'
            python.parent.mkdir(parents=True)
            python.write_text('#!/bin/bash\nprintf "%s\\n" "$@" > "'+str(root/'args.txt')+'"\nexit 7\n')
            python.chmod(0o700)
            result = subprocess.run(['bash',str(script),'--tenant-id','test','--start','2026-10-26','--end','2026-11-02','--env-file',str(root/'custom.env')],capture_output=True,text=True)
            self.assertEqual(result.returncode,7)
            args=(root/'args.txt').read_text()
            self.assertIn('apps.auto_weekly.agents.preflight',args)
            self.assertIn('custom.env',args)
            self.assertNotIn('snapshot',args)
            self.assertFalse(list(root.glob('outputs/**/snapshots')))
