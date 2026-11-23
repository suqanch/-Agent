import unittest
from apps.auto_weekly.analysis.metrics import calculate

class CategoryOutputTest(unittest.TestCase):
    def test_categories_keep_original_values_and_duration_denominators(self):
        rows=[]
        for i,(category,duration,direction) in enumerate([('car_sales',9,'呼出'),('internal',20,'呼入'),('invalid',None,'呼出'),(None,0,'呼入')]):
            rows.append(dict(call_id=str(i),call_category=category,duration=duration,call_type=direction,start_time='2026-10-29T18:17:20',analyze_status=2))
        out=calculate(dict(calls=rows,tags=[],details=[]),dict(features={}))
        groups={r['call_category']:r for r in out['by_category']}
        self.assertEqual(sum(r['calls'] for r in groups.values()),out['all_calls'])
        self.assertEqual(groups['invalid']['duration']['observed_calls'],0)
        self.assertIsNone(groups['invalid']['duration']['mean_seconds'])
        self.assertEqual(groups[None]['duration']['mean_seconds'],0)
        self.assertEqual(groups['car_sales']['call_type_distribution'],[dict(value='呼出',calls=1)])
