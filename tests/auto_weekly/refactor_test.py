"""报告重构：主协程检查点、取消隔离、日志容错和心跳成本。"""
import asyncio
import contextlib
import io
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from apps.auto_weekly.agents.query_tools import QueryTools
from apps.auto_weekly.common.budget import TaskBudget
from apps.auto_weekly.common.diagnostics import RunLog
from apps.auto_weekly.reporting.context import ReportRun
from apps.auto_weekly.reporting.weekly import run_legacy_report as run_report
from report_test import FakeClient, MAPPING, data_fixture, write_fixture


class RefactorTest(unittest.IsolatedAsyncioTestCase):
    async def test_query_checkpoint_runs_on_event_loop(self):
        threads = []
        source = SimpleNamespace(checkpoint=lambda: threads.append(threading.get_ident()))
        tools = QueryTools(source)
        worker_threads = []
        def query(*_):
            worker_threads.append(threading.get_ident())
            return {'status': 'success'}
        tools._query = query
        await tools.query_analysis('unused', 'fixture')
        self.assertEqual(threads, [threading.get_ident()])
        self.assertNotEqual(worker_threads[0], threads[0])

    async def test_cancelled_query_never_publishes_late_result(self):
        entered, release, finished = threading.Event(), threading.Event(), threading.Event()
        published = []
        tools = QueryTools(SimpleNamespace(checkpoint=lambda: published.append(True)))
        def query(*_):
            entered.set()
            release.wait(2)
            finished.set()
            return {'status': 'success'}
        tools._query = query
        task = asyncio.create_task(tools.query_analysis('unused', 'fixture'))
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait, 2))
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        finally:
            release.set()
            await asyncio.to_thread(finished.wait, 2)
        self.assertEqual(published, [])

    async def test_log_preview_and_output_failures_do_not_prevent_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_fixture(root, data_fixture())
            client = FakeClient()
            with patch.object(RunLog, 'watch', side_effect=RuntimeError('preview')), \
                 patch.object(RunLog, 'emit', side_effect=OSError('output')):
                directory, status = await run_report(root, 'fixture', MAPPING, root/'unused',
                    skip_asr=True, client_factory=lambda _: client)
            self.assertEqual(status, 'partial')
            self.assertTrue(client.closed)
            self.assertTrue((directory/'analysis.json').exists())
            self.assertTrue((directory/'report.md').exists())

    async def test_heartbeat_does_not_scan_variables(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            result = dict(meta=dict(stage='waiting', asr_batch_attempts=0, report_attempts=0), errors=[])
            log = RunLog(Path(tmp), result, TaskBudget(600))
            sleep = asyncio.sleep
            async def short_sleep(_):
                await sleep(0.001)
            with patch('apps.auto_weekly.common.diagnostics.asyncio.sleep', short_sleep), \
                 patch.object(log, 'watch') as watch:
                task = asyncio.create_task(log.heartbeat())
                await sleep(0.01)
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                watch.assert_not_called()
            log.close()

    async def test_published_queries_are_detached_from_worker_records(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            source = SimpleNamespace(count=1, tools=SimpleNamespace(records=[{'rows': [{'n': 1}]}], evidence=lambda: {}))
            run = ReportRun(tmp, None, TaskBudget(600), source)
            source.checkpoint()
            source.tools.records[0]['rows'][0]['n'] = 2
            self.assertEqual(run.result['queries'][0]['rows'][0]['n'], 1)
            run.log.close()
