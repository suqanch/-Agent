"""同通话多任务合并及引用来源回归。"""
import copy
import unittest
from apps.auto_weekly.analysis.asr import select_samples, validate_review
from apps.auto_weekly.analysis.stratified import sample_from_rows
from report_test import data_fixture, review_fixture

class MergedAsrTest(unittest.TestCase):
    def test_merge_and_quote_provenance(self):
        data = data_fixture()
        row = copy.deepcopy(data['asr_segments'][0])
        row.update(id=999, task_id='task_2', begin=1, text='第二任务的原话')
        data['asr_segments'].append(row)
        data['asr_tasks'].append(dict(call_id=row['call_id'],task_id='task_2'))
        sample = select_samples(data,10)[0][0]
        self.assertEqual(sample['task_id'],sample['call_id'])
        self.assertEqual(sample['task_ids'],['task','task_2'])
        raw = review_fixture(sample)
        raw['labels'][0]['evidence'] = [dict(segment_id='999',quote='第二任务的原话')]
        validated = validate_review(raw,sample)
        quote = validated['labels'][0]['evidence'][0]
        self.assertEqual(quote['task_id'],'task_2')
        rows=[r for r in data['asr_segments'] if r['call_id']==sample['call_id']]
        stratified,reason=sample_from_rows(data,sample['call_id'],rows)
        self.assertIsNone(reason)
        self.assertEqual(stratified['segments'],sample['segments'])
        self.assertEqual(len(stratified['segments']),3)
        invalid=copy.deepcopy(sample)
        next(r for r in invalid['segments'] if r['id']==999)['call_id']='other'
        with self.assertRaises(ValueError):validate_review(raw,invalid)
