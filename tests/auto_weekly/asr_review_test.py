"""ASR 重构回归：多批隔离、取消时检查点及分批边界。"""
import asyncio
import contextlib
import copy
import io
import json
import tempfile
import unittest

from apps.auto_weekly.analysis.asr import select_samples
from apps.auto_weekly.common.budget import TaskBudget
from apps.auto_weekly.reporting.asr_review import batches, review_batches
from apps.auto_weekly.reporting.context import ReportRun
from report_test import FakeClient, data_fixture


def samples_fixture(count):
    template = select_samples(data_fixture(), 1)[0][0]
    samples = []
    for index in range(count):
        sample = copy.deepcopy(template)
        sample['call_id'] = f'{index:02}'
        for segment in sample['segments']:
            segment['call_id'] = sample['call_id']
        samples.append(sample)
    return samples


def prepare_run(root, count):
    run = ReportRun(root, 'fixture', TaskBudget(600))
    run.result['asr']['coverage'] = dict(tagged_calls=count, analyzed_calls=0,
        failed_calls=0, unanalyzed_calls=count, status='pending')
    return run


class AsrReviewTest(unittest.IsolatedAsyncioTestCase):
    async def test_multiple_batches_keep_order_and_retry_only_failures(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            run = prepare_run(tmp, 11)
            client = FakeClient(fail_call='00')
            try:
                await review_batches(samples_fixture(11), client, run)
                records = run.result['asr']['reviews']
                self.assertEqual([r['call_id'] for r in records], [f'{i:02}' for i in range(11)])
                self.assertEqual([len(p['calls']) for _, p in client.calls], [10, 1, 1])
                self.assertEqual(run.meta['asr_batch_attempts'], 3)
                self.assertEqual(run.coverage['analyzed_calls'], 10)
                self.assertEqual(run.coverage['failed_calls'], 1)
                self.assertEqual(run.coverage['status'], 'partial')
                self.assertEqual(len(run.evidence), 10)
                self.assertNotIn('00', {e['call_id'] for e in run.evidence.values()})
                self.assertEqual({e['call_id'] for e in client.calls[1][1]['validation_feedback']}, {'00'})
            finally:
                run.log.close()

    async def test_cancel_during_retry_keeps_successful_checkpoint(self):
        class WaitingClient(FakeClient):
            async def analyze(self, kind, payload, schema):
                if self.calls:
                    entered.set()
                    await asyncio.Event().wait()
                return await super().analyze(kind, payload, schema)

        entered = asyncio.Event()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            run = prepare_run(tmp, 2)
            client = WaitingClient(fail_call='00')
            task = asyncio.create_task(review_batches(samples_fixture(2), client, run))
            try:
                await asyncio.wait_for(entered.wait(), 2)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                saved = json.loads((run.directory/'analysis.json').read_text())
                self.assertEqual([r['call_id'] for r in saved['asr']['reviews']], ['01'])
                self.assertEqual(saved['asr']['coverage']['analyzed_calls'], 1)
                self.assertEqual(saved['asr']['coverage']['failed_calls'], 0)
                self.assertEqual({q['call_id'] for q in run.evidence.values()}, {'01'})
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                run.log.close()

    def test_batch_boundaries_and_empty_input(self):
        self.assertEqual(list(batches([])), [])
        self.assertEqual([len(b) for b in batches(samples_fixture(11))], [10, 1])
        samples = samples_fixture(3)
        for sample in samples:
            sample['segments'] = [{'text': '字' * 12000}]
        self.assertEqual([len(b) for b in batches(samples)], [2, 1])
